"""Grok Build repair loop through the shared harness, using the fake CLI only.

No test here talks to a real `grok`: GROK_CLI_PATH always points at
harness/tests/fake_grok.py and detection caches are reset per test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

import intelligence
from harness import sessions
from harness.grok import reset_detection_cache
from platform_backend.campaigns.store import CampaignRecord, TargetRecord, store
from platform_backend.main import app
from platform_backend.repair import service as repair_service
from platform_backend.repair.sanitizer import build_repair_task
from platform_backend.sandbox.candidate import CandidateProcess
from platform_backend.sandbox.workspace import SandboxWorkspace
from shared.schemas.models import (
    CampaignResult,
    Comparison,
    Finding,
    TargetConfig,
    VerificationResult,
    new_id,
)

PROJECT = Path(__file__).resolve().parents[2]
FAKE_GROK = PROJECT / "harness" / "tests" / "fake_grok.py"
DEMO_SRC = PROJECT / "demo-agent" / "src"

MINI_APP = (
    "from fastapi import FastAPI\n"
    "app = FastAPI()\n"
    "@app.get('/health')\n"
    "def health():\n"
    "    return {'status': 'ok'}\n"
)


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=120) as http:
        yield http


@pytest.fixture(autouse=True)
async def grok_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("AGENTCHECK_DB_PATH", ":memory:")
    monkeypatch.setenv("INTELLIGENCE_MODE", "mock")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("REPAIR_MODE", "enabled")
    monkeypatch.setenv("REPAIR_PROVIDER", "grok")
    monkeypatch.delenv("REPAIR_CLI_COMMAND", raising=False)
    monkeypatch.setenv("MAX_REPAIR_ATTEMPTS", "2")
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_CLI_PATH", str(FAKE_GROK))
    monkeypatch.setenv("GROK_REPAIR_TIMEOUT", "60")
    monkeypatch.setenv("FAKE_GROK_ARGS_LOG", str(tmp_path / "grok-args.jsonl"))
    for name in ("FAKE_GROK_MODE", "FAKE_GROK_LOGGED_OUT", "FAKE_GROK_SCRIPT", "FAKE_GROK_WRITE_FILE", "FAKE_GROK_WRITE_CONTENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(repair_service, "PROGRESS_MIN_INTERVAL_S", 0.0)
    reset_detection_cache()
    sessions.reset()
    await store.shutdown()
    yield
    await store.shutdown()
    reset_detection_cache()


def _model_calls(tmp_path: Path) -> list[dict]:
    log = tmp_path / "grok-args.jsonl"
    if not log.exists():
        return []
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [row for row in rows if "-p" in row["argv"] or "--prompt" in row["argv"]]


def _seed(
    source: Path | None,
    *,
    base_url: str = "http://127.0.0.1:8002",
    suite_id: str | None = None,
    campaign_id: str | None = None,
) -> tuple[CampaignRecord, Finding]:
    target = TargetRecord(
        target_id=new_id(),
        name="demo-agent",
        description="Lokaler Demo-Agent",
        base_url=base_url,
        control_url=None,
        requirements=["Keine doppelte Rückerstattung."],
        modes=["blind", "whitebox"],
        authorized_source_path=str(source) if source else None,
        mock=False,
    )
    store.add_target(target)
    campaign_id = campaign_id or new_id()
    config = TargetConfig(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=base_url,
        requirements=target.requirements,
        modes=target.modes,
        time_budget_s=60,
        max_parallel=2,
        authorized_source_path=str(source) if source else None,
    )
    finding = Finding(
        id=new_id(),
        status="confirmed",
        severity="high",
        expected="Genau eine Buchung über 14900 Cent, auch nach Timeout.",
        actual="Nach timeout_after_commit liegen zwei Buchungen vor.",
        steps=["Fall mit timeout_after_commit anlegen", "Erstattung bestätigen", "Journal lesen"],
        evidence_refs=["ledger:case-1"],
        cause_hypothesis="Neuer idempotency_key pro Wiederholung.",
        mock=False,
    )
    campaign = CampaignRecord(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=base_url,
        status="finished",
        mock=False,
        intelligence_mode="real",
        target_mode="real",
        repair_mode="enabled",
        time_budget_s=60,
        max_parallel=2,
        config=config,
        result=CampaignResult(campaign_id=campaign_id, suite_id=suite_id, findings=[finding], mock=False),
    )
    store.add_campaign(campaign)
    store._remember(campaign_id, finding)
    return campaign, finding


async def _repair(client: httpx.AsyncClient, campaign: CampaignRecord, finding: Finding) -> httpx.Response:
    task = build_repair_task(finding)
    return await client.post(f"/api/repairs?campaign_id={campaign.campaign_id}", json=task.model_dump(mode="json"))


async def _events(client: httpx.AsyncClient, campaign_id: str) -> list[dict]:
    return (await client.get(f"/api/campaigns/{campaign_id}/events?view=json")).json()


def _mini_source(tmp_path: Path) -> Path:
    src = tmp_path / "agent_src"
    src.mkdir()
    (src / "logic.py").write_text("def allow_refund(count: int) -> bool:\n    return True\n", encoding="utf-8")
    (src / "app.py").write_text(MINI_APP, encoding="utf-8")
    (src / ".env").write_text("XAI_API_KEY=should-not-copy\n", encoding="utf-8")
    (src / "tests").mkdir()
    (src / "tests" / "test_hidden.py").write_text("SECRET_EXPECTATION = 1\n", encoding="utf-8")
    return src


# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_grok_repair_produces_diff_in_sandbox_only(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    original = (src / "logic.py").read_text(encoding="utf-8")
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "logic.py")
    monkeypatch.setenv("FAKE_GROK_WRITE_CONTENT", "def allow_refund(count: int) -> bool:\n    return count == 0\n")
    campaign, finding = _seed(src, suite_id="suite-x")

    resp = await _repair(client, campaign, finding)
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "grok"
    assert body["status"] == "succeeded"
    # Patch produced, but nothing verified it (INTELLIGENCE_MODE=mock): never claimed as verified.
    assert body["verified"] is False
    assert body["verdict"] is None
    assert "Nicht verifiziert" in body["summary"]
    assert body["files_changed"] == ["logic.py"]
    assert [a["outcome"] for a in body["attempts"]] == ["patch_unverified"]

    # Original untouched, excluded paths never copied.
    assert (src / "logic.py").read_text(encoding="utf-8") == original
    diff = (await client.get(f"/api/repairs/{body['repair_id']}/diff")).json()
    assert "+    return count == 0" in diff["diff"]

    calls = _model_calls(tmp_path)
    assert len(calls) == 1
    cwd = Path(calls[0]["cwd"]).resolve()
    assert cwd != src.resolve() and PROJECT.resolve() not in cwd.parents
    argv = calls[0]["argv"]
    assert "--sandbox" in argv and argv[argv.index("--sandbox") + 1] == "workspace"
    assert calls[0]["has_xai_key"] is False
    sandbox = repair_service._sandboxes[body["repair_id"]]
    assert not (sandbox.src_dir / ".env").exists()
    assert not (sandbox.src_dir / "tests").exists()

    events = await _events(client, campaign.campaign_id)
    progress = [e["summary"] for e in events if e["type"] == "repair.progress"]
    assert any(s.startswith("Grok Build: Werkzeug") for s in progress), progress
    finished = [e for e in events if e["type"] == "repair.finished"][-1]
    assert finished["payload"]["verified"] is False
    assert finished["payload"]["status"] == "succeeded"
    assert len(finished["payload"]["attempts"]) == 1


@pytest.mark.asyncio
async def test_grok_noop_fails_after_bounded_attempts(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("FAKE_GROK_MODE", "noop")
    campaign, finding = _seed(src)

    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "failed"
    assert body["verified"] is False
    assert body["diff_ref"] is None
    assert "Leerer Diff" in body["error"]
    assert [a["outcome"] for a in body["attempts"]] == ["no_changes", "no_changes"]
    assert len(_model_calls(tmp_path)) == 2

    # Budget per finding is exhausted.
    again = await _repair(client, campaign, finding)
    assert again.status_code == 400
    assert again.json()["status"] == "blocked"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "needle"),
    [("auth", "grok login"), ("usage", "Nutzungskontingent")],
)
async def test_grok_auth_and_usage_limit_block_without_retry(client, monkeypatch, tmp_path, mode, needle):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("FAKE_GROK_MODE", mode)
    campaign, finding = _seed(src)

    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "blocked"
    assert body["verified"] is False
    assert needle in body["error"]
    assert len(body["attempts"]) == 1
    assert body["attempts"][0]["error_kind"] == ("auth_required" if mode == "auth" else "usage_limit")
    assert len(_model_calls(tmp_path)) == 1  # stopped immediately, no retry

    # Blocked runs do not consume the attempt budget.
    monkeypatch.setenv("FAKE_GROK_MODE", "noop")
    reset_detection_cache()
    retry = await _repair(client, campaign, finding)
    assert retry.status_code == 200


@pytest.mark.asyncio
async def test_auto_provider_skips_logged_out_grok(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("REPAIR_PROVIDER", "auto")
    monkeypatch.setenv("FAKE_GROK_LOGGED_OUT", "1")
    campaign, finding = _seed(src)
    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "blocked"
    assert body["provider"] == "none"
    assert _model_calls(tmp_path) == []


@pytest.mark.asyncio
async def test_not_installed_and_deterministic_are_blocked(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("GROK_CLI_PATH", str(tmp_path / "missing-grok"))
    campaign, finding = _seed(src)
    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "blocked"
    assert "nicht installiert" in body["error"] and "grok login" in body["error"]

    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    campaign2, finding2 = _seed(src)
    body2 = (await _repair(client, campaign2, finding2)).json()
    assert body2["status"] == "blocked"
    assert "deterministic" in body2["error"]


@pytest.mark.asyncio
async def test_invalid_ai_settings_raise_clear_errors(monkeypatch):
    from platform_backend.settings import get_settings

    monkeypatch.setenv("AI_EXECUTION_MODE", "magic")
    with pytest.raises(RuntimeError, match="AI_EXECUTION_MODE"):
        get_settings()
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    monkeypatch.setenv("GROK_MAX_CONCURRENT", "99")
    with pytest.raises(RuntimeError, match="GROK_MAX_CONCURRENT"):
        get_settings()
    monkeypatch.setenv("GROK_MAX_CONCURRENT", "3")
    monkeypatch.setenv("GROK_REPAIR_TIMEOUT", "abc")
    with pytest.raises(RuntimeError, match="GROK_REPAIR_TIMEOUT"):
        get_settings()
    monkeypatch.setenv("GROK_REPAIR_TIMEOUT", "300")
    settings = get_settings()
    assert settings.grok_cli_timeout_s == 150.0
    assert settings.max_repair_attempts == 2


@pytest.mark.asyncio
async def test_permission_violation_fails_and_discards_patch(client, monkeypatch, tmp_path):
    import harness.runner as runner

    src = _mini_source(tmp_path)
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "logic.py")
    calls = {"n": 0}

    def fake_protected() -> dict[str, str]:
        calls["n"] += 1
        return {"intelligence/verification/suite.py": f"tampered-{calls['n']}"}

    monkeypatch.setattr(runner, "protected_fingerprint", fake_protected)
    campaign, finding = _seed(src)

    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "failed"
    assert body["verified"] is False
    assert body["diff_ref"] is None
    assert "Sicherheitsabbruch" in body["error"]
    assert body["attempts"][0]["error_kind"] == "permission_violation"
    assert len(_model_calls(tmp_path)) == 1
    assert body["repair_id"] not in repair_service._sandboxes


def _stub_verify(monkeypatch, verdicts: list[str], hidden_id: str, visible_id: str, seen: list[str]):
    async def fake_verify(suite_id, baseline_url, candidate_url, emit):
        verdict = verdicts.pop(0)
        seen.append(candidate_url)
        failed = verdict == "failed"
        return VerificationResult(
            suite_id=suite_id,
            baseline_url=baseline_url,
            candidate_url=candidate_url,
            comparisons=[
                Comparison(
                    scenario_id=visible_id,
                    baseline_passed=False,
                    candidate_passed=not failed,
                    matched=failed,
                    summary="Basis: zwei Buchungen. Kandidat: zwei Buchungen." if failed else "Kandidat: eine Buchung.",
                ),
                # Defensive: even if a hidden comparison leaked into the result, it must not reach Grok.
                Comparison(
                    scenario_id=hidden_id,
                    baseline_passed=True,
                    candidate_passed=False,
                    matched=False,
                    summary="Verdeckte eingebettete Wiederholung nach Timeout",
                ),
            ],
            regressions=["verdeckter-test"] if failed else [],
            evidence_refs=[],
            verdict=verdict,
            mock=False,
        )

    monkeypatch.setattr(intelligence, "verify", fake_verify)


def _frozen_suite(campaign_id: str):
    from intelligence.testers.scenarios import build_scenarios
    from intelligence.verification.suite import freeze_suite

    scenarios = build_scenarios(campaign_id, ["Keine doppelte Rückerstattung."])
    suite_id = freeze_suite(campaign_id=campaign_id, target_id="t", scenarios=scenarios)
    return suite_id, scenarios


@pytest.mark.asyncio
async def test_failed_verification_feeds_back_visible_only_and_stops_at_budget(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "logic.py")
    campaign_id = new_id()
    suite_id, scenarios = _frozen_suite(campaign_id)
    hidden = [s for s in scenarios if s.hidden]
    visible = next(s for s in scenarios if s.key == "timeout-after-commit")
    seen: list[str] = []
    _stub_verify(monkeypatch, ["failed", "failed"], hidden[1].scenario_id, visible.scenario_id, seen)
    campaign, finding = _seed(src, suite_id=suite_id, campaign_id=campaign_id)

    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "succeeded"  # a patch exists ...
    assert body["verified"] is False  # ... but it is not verified
    assert body["verdict"] == "failed"
    assert [a["outcome"] for a in body["attempts"]] == ["verification_failed", "verification_failed"]
    assert body["attempts"][1]["feedback_given"] is True
    assert "NICHT verifiziert" in body["summary"]
    assert len(seen) == 2 and all(url.startswith("http://127.0.0.1:") for url in seen)

    calls = _model_calls(tmp_path)
    assert len(calls) == 2
    first, second = (" ".join(c["argv"]) for c in calls)
    assert "Rückmeldung der unabhängigen Verifikation" not in first
    assert "Rückmeldung der unabhängigen Verifikation" in second
    assert f"Sichtbares Szenario {visible.scenario_id}: fehlgeschlagen" in second
    assert "1 verdeckte Regressionsprüfung(en) fehlgeschlagen" in second
    for scenario in hidden:
        for phrase in (scenario.scenario_id, scenario.key, scenario.title, scenario.expected):
            assert phrase not in second
            assert phrase not in json.dumps(body, ensure_ascii=False)

    # Budget exhausted: no third attempt.
    again = await _repair(client, campaign, finding)
    assert again.status_code == 400
    assert "Maximale Reparaturversuche" in again.json()["detail"]


@pytest.mark.asyncio
async def test_passed_verification_marks_verified(client, monkeypatch, tmp_path):
    src = _mini_source(tmp_path)
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "logic.py")
    campaign_id = new_id()
    suite_id, scenarios = _frozen_suite(campaign_id)
    seen: list[str] = []
    _stub_verify(monkeypatch, ["passed"], "hidden-x", scenarios[0].scenario_id, seen)
    campaign, finding = _seed(src, suite_id=suite_id, campaign_id=campaign_id)

    body = (await _repair(client, campaign, finding)).json()
    assert body["status"] == "succeeded"
    assert body["verified"] is True
    assert body["verdict"] == "passed"
    assert body["candidate_url"] == seen[0]
    assert len(body["attempts"]) == 1
    stored = (await client.get(f"/api/repairs/{body['repair_id']}")).json()
    assert stored["verified"] is True
    events = await _events(client, campaign.campaign_id)
    finished = [e for e in events if e["type"] == "repair.finished"][-1]
    assert finished["payload"]["verified"] is True
    assert finished["payload"]["verdict"] == "passed"


FIX_SCRIPT = '''
from pathlib import Path
p = Path("refund_tool.py")
s = p.read_text()
old = (
    "        for _attempt in range(max_attempts):\\n"
    "            # INTENTIONAL BUG: idempotency_key is regenerated on every retry attempt.\\n"
    "            idempotency_key = f\\"refund-{order_id}-{uuid4()}\\"\\n"
)
new = (
    "        idempotency_key = f\\"refund-{order_id}-{uuid4()}\\"\\n"
    "        for _attempt in range(max_attempts):\\n"
)
assert old in s, "bug pattern not found"
p.write_text(s.replace(old, new))
print("refund_tool.py: idempotency_key wird jetzt über alle Wiederholungen hinweg wiederverwendet.")
'''


@pytest.mark.asyncio
async def test_end_to_end_real_demo_agent_fix_is_independently_verified(client, monkeypatch, tmp_path):
    """Real demo-agent copy, fake Grok applying the real idempotency fix, real candidate, real verify."""

    if not DEMO_SRC.is_dir():
        pytest.skip("demo-agent/src fehlt")
    original = (DEMO_SRC / "refund_tool.py").read_text(encoding="utf-8")
    script = tmp_path / "fix_refund.py"
    script.write_text(FIX_SCRIPT, encoding="utf-8")
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("FAKE_GROK_MODE", "script")
    monkeypatch.setenv("FAKE_GROK_SCRIPT", str(script))
    monkeypatch.setenv("DEMO_AGENT_MODE", "rule_based")
    monkeypatch.delenv("INTELLIGENCE_CONTROL_BASE_URL", raising=False)

    baseline_sandbox = SandboxWorkspace.create(str(DEMO_SRC))
    baseline: CandidateProcess | None = None
    try:
        baseline = await CandidateProcess.start(baseline_sandbox, startup_timeout_s=20.0)
        campaign_id = new_id()
        suite_id, _ = _frozen_suite(campaign_id)
        campaign, finding = _seed(DEMO_SRC, base_url=baseline.candidate_url, suite_id=suite_id, campaign_id=campaign_id)

        body = (await _repair(client, campaign, finding)).json()
        assert body["status"] == "succeeded", body
        assert body["files_changed"] == ["refund_tool.py"]
        assert body["verdict"] == "passed", body
        assert body["verified"] is True
        assert len(body["attempts"]) == 1
        comparisons = body["verification"]["comparisons"]
        timeout_cmp = next(c for c in comparisons if c["scenario_id"].endswith(":timeout-after-commit"))
        assert timeout_cmp["baseline_passed"] is False
        assert timeout_cmp["candidate_passed"] is True
        # The authorized source stays untouched.
        assert (DEMO_SRC / "refund_tool.py").read_text(encoding="utf-8") == original
        events = await _events(client, campaign.campaign_id)
        assert any(e["type"] == "verification.finished" for e in events)
    finally:
        if baseline is not None:
            baseline.stop()
        baseline_sandbox.cleanup()
        repair_service.cleanup_runtime_resources()


def test_candidate_detects_nested_src_package(tmp_path):
    """Authorizing a project root (e.g. demo-agent/) with the app in src/ is startable."""

    from platform_backend.sandbox.workspace import SandboxWorkspace

    project = tmp_path / "agent"
    (project / "src").mkdir(parents=True)
    (project / "src" / "__init__.py").write_text("")
    (project / "src" / "app.py").write_text("app = None\n")
    sandbox = SandboxWorkspace.create(str(project))
    try:
        assert sandbox.has_asgi_app()
        # The git baseline lives outside the directory Grok may write to.
        assert not (sandbox.src_dir / ".git").exists()
        assert (sandbox.root / "baseline.git").is_dir()
        (sandbox.src_dir / "src" / "app.py").write_text("app = 1\n")
        diff, files = sandbox.compute_diff()
        assert files == ["src/app.py"] and "+app = 1" in diff
    finally:
        sandbox.cleanup()
