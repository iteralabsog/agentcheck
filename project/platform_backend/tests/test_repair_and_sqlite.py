"""Tests for SQLite persistence, event deduplication, sandbox isolation, CLI repair, and verification."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from harness.grok import reset_detection_cache

from platform_backend.campaigns.store import CampaignRecord, TargetRecord, store
from platform_backend.main import app
from platform_backend.repair.sanitizer import build_repair_task, sanitize_text
from platform_backend.sandbox.candidate import CandidateProcess
from platform_backend.sandbox.workspace import SandboxWorkspace
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    EventType,
    Finding,
    RepairTask,
    TargetConfig,
    new_id,
    utc_now,
)


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=15) as http:
        yield http


@pytest.fixture(autouse=True)
async def reset_store(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AGENTCHECK_DB_PATH", ":memory:")
    monkeypatch.setenv("INTELLIGENCE_MODE", "mock")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    monkeypatch.setenv("REPAIR_PROVIDER", "none")
    monkeypatch.delenv("REPAIR_CLI_COMMAND", raising=False)
    monkeypatch.setenv("MAX_REPAIR_ATTEMPTS", "2")
    # A real `grok` may be on PATH: never let these tests pick it up.
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    monkeypatch.delenv("GROK_CLI_PATH", raising=False)
    reset_detection_cache()
    await store.shutdown()
    yield
    await store.shutdown()


def _seed_real_campaign_with_finding(
    *,
    authorized_source_path: str | None,
    finding_mock: bool = False,
    finding_status: str = "confirmed",
    base_url: str = "http://127.0.0.1:8001",
    control_url: str | None = "http://127.0.0.1:8002",
) -> tuple[TargetRecord, CampaignRecord, Finding]:
    target = TargetRecord(
        target_id=new_id(),
        name="demo-agent",
        description="Lokaler Demo-Agent",
        base_url=base_url,
        control_url=control_url,
        requirements=["Keine doppelte Rückerstattung."],
        modes=["blind", "whitebox"] if authorized_source_path else ["blind"],
        authorized_source_path=authorized_source_path,
        mock=False,
    )
    store.add_target(target)

    campaign_id = new_id()
    config = TargetConfig(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=target.base_url,
        requirements=target.requirements,
        modes=target.modes,
        time_budget_s=60,
        max_parallel=2,
        authorized_source_path=authorized_source_path,
    )
    finding = Finding(
        id=new_id(),
        status=finding_status,  # type: ignore[arg-type]
        severity="high",
        expected="Maximal eine Rückerstattung pro Fall.",
        actual="Zweite Rückerstattung wurde mit sk-secretvalue123456 ausgelöst.",
        steps=["Erste Rückerstattung anfordern", "Zweite Rückerstattung mit Bearer tok_abcdef123456 anfordern"],
        evidence_refs=["ledger:case-42"],
        cause_hypothesis="Fehlender Idempotenz-Check",
        mock=finding_mock,
    )
    campaign = CampaignRecord(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=target.base_url,
        status="finished",
        mock=False,
        intelligence_mode="real",
        target_mode="real",
        repair_mode="enabled",
        time_budget_s=60,
        max_parallel=2,
        config=config,
        result=CampaignResult(campaign_id=campaign_id, suite_id="suite-demo-1", findings=[finding], mock=False),
    )
    store.add_campaign(campaign)
    store._remember(campaign_id, finding)
    return target, campaign, finding


@pytest.mark.asyncio
async def test_sqlite_persistence_and_event_deduplication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "agentcheck.db"
    monkeypatch.setenv("AGENTCHECK_DB_PATH", str(db_file))
    await store.shutdown()

    target, campaign, finding = _seed_real_campaign_with_finding(authorized_source_path=str(tmp_path))

    dup_event_id = new_id()
    event = CampaignEvent(
        event_id=dup_event_id,
        campaign_id=campaign.campaign_id,
        timestamp=utc_now(),
        type=EventType.TEST_STARTED,
        source="intelligence",
        summary="Test gestartet",
        payload={"step": 1},
    )
    await store.append_event(event)
    # Duplicate event_id must be silently ignored
    await store.append_event(event)

    # Post-campaign platform event must still be recorded via unchecked append
    post_event = CampaignEvent(
        event_id=new_id(),
        campaign_id=campaign.campaign_id,
        timestamp=utc_now(),
        type=EventType.REPAIR_STARTED,
        source="platform",
        summary="Reparatur nach Kampagnenende gestartet",
    )
    await store.append_campaign_event_unchecked(post_event)

    assert len(store.events_from(campaign.campaign_id)) == 2

    # Simulate process restart against the same SQLite database file
    await store.shutdown()

    reloaded_target = store.get_target(target.target_id)
    assert reloaded_target is not None
    assert reloaded_target.description == "Lokaler Demo-Agent"
    assert reloaded_target.control_url == "http://127.0.0.1:8002"

    reloaded_campaign = store.get_campaign(campaign.campaign_id)
    assert reloaded_campaign is not None
    assert reloaded_campaign.status == "finished"

    reloaded_finding = store.get_finding(finding.id)
    assert reloaded_finding is not None
    assert reloaded_finding.id == finding.id

    reloaded_events = store.events_from(campaign.campaign_id)
    assert len(reloaded_events) == 2
    assert [e.event_id for e in reloaded_events] == [dup_event_id, post_event.event_id]

    # Deduplication still works after reload
    await store.append_event(event)
    assert len(store.events_from(campaign.campaign_id)) == 2


@pytest.mark.asyncio
async def test_repair_mode_disabled_returns_501(client: httpx.AsyncClient):
    task = RepairTask(
        repair_id="rep-disabled-1",
        finding_id="find-1",
        reproduction="Step 1",
        expected_behavior="Expected",
        sanitized_evidence=[],
    )
    r_create = await client.post("/api/repairs", json=task.model_dump(mode="json"))
    r_get = await client.get("/api/repairs/rep-disabled-1")
    r_diff = await client.get("/api/repairs/rep-disabled-1/diff")
    r_verify = await client.post(
        "/api/repairs/rep-disabled-1/verify",
        json={"suite_id": "s1", "baseline_url": "http://a", "candidate_url": "http://b"},
    )
    for resp in (r_create, r_get, r_diff, r_verify):
        assert resp.status_code == 501
        body = resp.json()
        assert body["status"] == "not_implemented"
        assert body["repair_mode"] == "disabled"
        assert body["mock_success"] is False


@pytest.mark.asyncio
async def test_health_target_views_and_ledger_validation(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-supersecret999999")
    health = await client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["database_mode"] == "memory"
    assert body["repair_provider"] == "none"
    assert body["repair_provider_available"] is False
    assert "xai-supersecret999999" not in health.text
    assert "XAI_API_KEY" not in health.text

    monkeypatch.setenv("TARGET_MODE", "real")
    created = await client.post(
        "/api/targets",
        json={
            "name": "refund-agent",
            "description": "Demo mit Quellpfad",
            "base_url": "http://127.0.0.1:8001",
            "control_url": "http://127.0.0.1:8002",
            "authorized_source_path": "/tmp/demo-src",
        },
    )
    assert created.status_code == 201
    tview = created.json()
    assert tview["description"] == "Demo mit Quellpfad"
    assert tview["control_url"] == "http://127.0.0.1:8002"
    assert tview["available_modes"] == ["blind", "spec", "whitebox"]
    assert tview["repair_eligible"] is True

    bad_ledger = await client.get(f"/api/targets/{tview['target_id']}/ledger/..bad")
    assert bad_ledger.status_code == 400

    missing_target = await client.get("/api/targets/nonexistent/ledger/case-1")
    assert missing_target.status_code == 404


@pytest.mark.asyncio
async def test_prepare_repair_task_sanitizes_secrets_and_requires_confirmed(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("XAI_API_KEY", "xai-live-secret-token-777")
    _, _, confirmed = _seed_real_campaign_with_finding(authorized_source_path=str(tmp_path), finding_status="confirmed")
    _, _, suspected = _seed_real_campaign_with_finding(authorized_source_path=str(tmp_path), finding_status="suspected")

    ok = await client.post(f"/api/repairs/prepare/{confirmed.id}")
    assert ok.status_code == 200
    data = ok.json()
    assert data["finding_id"] == confirmed.id
    assert "sk-secretvalue123456" not in str(data)
    assert "tok_abcdef123456" not in str(data)
    assert "[REDACTED]" in str(data)

    assert "[REDACTED]" in sanitize_text("Leak xai-live-secret-token-777 here")
    assert "xai-live-secret-token-777" not in sanitize_text("Leak xai-live-secret-token-777 here")

    bad = await client.post(f"/api/repairs/prepare/{suspected.id}")
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_repair_blocks_mock_finding_and_external_target_without_source(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("REPAIR_MODE", "enabled")
    monkeypatch.setenv("REPAIR_CLI_COMMAND", "true")

    # 1) Mock finding is blocked
    _, camp_mock, mock_finding = _seed_real_campaign_with_finding(
        authorized_source_path=str(tmp_path), finding_mock=True
    )
    task_mock = build_repair_task(mock_finding)
    resp_mock = await client.post(
        f"/api/repairs?campaign_id={camp_mock.campaign_id}",
        json=task_mock.model_dump(mode="json"),
    )
    assert resp_mock.status_code == 400
    assert resp_mock.json()["status"] == "blocked"
    assert "Mock-Befunde" in resp_mock.json()["detail"]

    # 2) External target without authorized_source_path is blocked (report-only mode)
    _, camp_ext, ext_finding = _seed_real_campaign_with_finding(authorized_source_path=None, finding_mock=False)
    task_ext = build_repair_task(ext_finding)
    resp_ext = await client.post(
        f"/api/repairs?campaign_id={camp_ext.campaign_id}",
        json=task_ext.model_dump(mode="json"),
    )
    assert resp_ext.status_code == 400
    assert resp_ext.json()["status"] == "blocked"
    assert "Berichtsmodus" in resp_ext.json()["detail"]


@pytest.mark.asyncio
async def test_repair_without_cli_provider_returns_blocked_never_simulated_success(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("REPAIR_MODE", "enabled")
    monkeypatch.setenv("REPAIR_PROVIDER", "none")

    _, campaign, finding = _seed_real_campaign_with_finding(authorized_source_path=str(tmp_path))
    task = build_repair_task(finding)

    resp = await client.post(
        f"/api/repairs?campaign_id={campaign.campaign_id}",
        json=task.model_dump(mode="json"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "blocked"
    assert body["provider"] == "none"
    assert body["diff_ref"] is None
    assert body["task"]["finding_id"] == finding.id

    events = (await client.get(f"/api/campaigns/{campaign.campaign_id}/events?view=json")).json()
    types = [e["type"] for e in events]
    assert "repair.started" in types
    assert "repair.finished" in types


@pytest.mark.asyncio
async def test_repair_empty_diff_returns_failed(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    src = tmp_path / "agent_src"
    src.mkdir()
    (src / "logic.py").write_text("VALUE = 1\n", encoding="utf-8")

    monkeypatch.setenv("REPAIR_MODE", "enabled")
    monkeypatch.setenv("REPAIR_PROVIDER", "command")
    monkeypatch.setenv("REPAIR_CLI_COMMAND", "true")

    _, campaign, finding = _seed_real_campaign_with_finding(authorized_source_path=str(src))
    task = build_repair_task(finding)

    resp = await client.post(
        f"/api/repairs?campaign_id={campaign.campaign_id}",
        json=task.model_dump(mode="json"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert "Leerer Diff" in (body["error"] or "")

    diff_resp = await client.get(f"/api/repairs/{task.repair_id}/diff")
    assert diff_resp.status_code == 200
    assert diff_resp.json()["empty"] is True


@pytest.mark.asyncio
async def test_repair_sandbox_diff_isolation_and_verify_missing_suite_inconclusive(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    src = tmp_path / "agent_src"
    src.mkdir()
    original_code = "def allow_refund(count: int) -> bool:\n    return True\n"
    (src / "logic.py").write_text(original_code, encoding="utf-8")
    # Sensitive/excluded items that must NEVER be copied into sandbox
    (src / ".env").write_text("XAI_API_KEY=should-not-copy\n", encoding="utf-8")
    (src / "payment_service").mkdir()
    (src / "payment_service" / "secret.py").write_text("SECRET = 1\n", encoding="utf-8")

    monkeypatch.setenv("REPAIR_MODE", "enabled")
    monkeypatch.setenv("REPAIR_PROVIDER", "command")
    monkeypatch.setenv(
        "REPAIR_CLI_COMMAND",
        (
            "python3 -c \""
            "import os, pathlib; "
            "assert not pathlib.Path('.env').exists(); "
            "assert not pathlib.Path('payment_service').exists(); "
            "assert pathlib.Path('repair_task.json').exists(); "
            "p = pathlib.Path('logic.py'); "
            "p.write_text(p.read_text().replace('return True', 'return count == 0'))"
            "\""
        ),
    )

    _, campaign, finding = _seed_real_campaign_with_finding(authorized_source_path=str(src))
    task = build_repair_task(finding)

    resp = await client.post(
        f"/api/repairs?campaign_id={campaign.campaign_id}",
        json=task.model_dump(mode="json"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "succeeded"
    assert body["files_changed"] == ["logic.py"]
    assert body["diff_ref"] == f"/api/repairs/{task.repair_id}/diff"

    # Original source directory MUST remain untouched
    assert (src / "logic.py").read_text(encoding="utf-8") == original_code

    # Unified git diff is available
    diff_resp = await client.get(f"/api/repairs/{task.repair_id}/diff")
    assert diff_resp.status_code == 200
    diff_body = diff_resp.json()
    assert diff_body["empty"] is False
    assert "-    return True" in diff_body["diff"]
    assert "+    return count == 0" in diff_body["diff"]
    assert diff_body["files_changed"] == ["logic.py"]

    # Listed under campaign repairs
    repairs_list = (await client.get(f"/api/campaigns/{campaign.campaign_id}/repairs")).json()
    assert len(repairs_list) == 1
    assert repairs_list[0]["repair_id"] == task.repair_id

    # Verify with missing suite_id -> verdict="inconclusive" and stored verbatim
    verify_resp = await client.post(
        f"/api/repairs/{task.repair_id}/verify",
        json={
            "suite_id": None,
            "baseline_url": "http://127.0.0.1:8001",
            "candidate_url": "http://127.0.0.1:9001",
        },
    )
    assert verify_resp.status_code == 200
    verdict_body = verify_resp.json()
    assert verdict_body["suite_id"] == "missing"
    assert verdict_body["verdict"] == "inconclusive"

    stored_repair = (await client.get(f"/api/repairs/{task.repair_id}")).json()
    assert stored_repair["verification"]["verdict"] == "inconclusive"


@pytest.mark.asyncio
async def test_candidate_process_starts_and_stops_cleanly(tmp_path: Path):
    src = tmp_path / "mini_agent"
    src.mkdir()
    (src / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/health')\n"
        "def health():\n"
        "    return {'status': 'ok'}\n",
        encoding="utf-8",
    )
    sandbox = SandboxWorkspace.create(str(src))
    proc: CandidateProcess | None = None
    try:
        proc = await CandidateProcess.start(sandbox, startup_timeout_s=10.0)
        assert proc.is_running
        async with httpx.AsyncClient(timeout=5.0) as http:
            resp = await http.get(f"{proc.candidate_url}/health")
            assert resp.status_code == 200
            assert resp.json()["status"] == "ok"
    finally:
        if proc is not None:
            proc.stop()
        sandbox.cleanup()
    assert proc is not None and not proc.is_running
