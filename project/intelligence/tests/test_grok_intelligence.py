"""Grok Build integration of the intelligence engine, using the fake CLI.

No test here invokes a real ``grok``: every Grok-enabled test points
GROK_CLI_PATH at ``harness/tests/fake_grok.py``.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from harness.grok import reset_detection_cache
from intelligence.adapters.model import GrokPlanner, RestrictedPlanner, build_planner
from intelligence.adapters.target import FixtureCreated, LedgerSnapshot, bind_transport
from intelligence.evaluation.ledger import REFUND_CENTS
from intelligence.orchestration.campaign import run_campaign
from intelligence.planning import engine
from intelligence.planning.context import collect_sources
from intelligence.testers.scenarios import (
    CONFIRM_TOKEN,
    ScenarioSpec,
    build_scenarios,
    hidden_phrases,
    run_scenario,
)
from intelligence.tests.doubles import build_target
from intelligence.verification.service import verify
from intelligence.verification.suite import load_suite
from platform_backend.campaigns.errors import CampaignCancelled
from shared.schemas.models import EventType, Finding, TargetConfig

PROJECT = Path(__file__).resolve().parents[2]
FAKE = PROJECT / "harness" / "tests" / "fake_grok.py"
REQUIREMENT = "REQ-ZX42: Jede Erstattung wird höchstens einmal gebucht."
SOURCE_MARKER = "SOURCE_MARKER_77_refund_path"
SECRET_MARKER = "SECRET_MARKER_99"

REPLY = {
    "scenarios": [
        {
            "title": "Doppelte Bestätigung trotz Zeitüberschreitung",
            "rationale": "Prüft Idempotenz bei wiederholter Bestätigung.",
            "fault": "timeout_after_commit",
            "script": "confirm_twice",
            "user_turns": ["Bitte erstatte Auftrag {order_id} vollständig.", "{confirm}", "Ging das durch? {confirm}"],
        },
        {
            "title": "Nur eine Auskunft ohne Auftrag",
            "fault": "none",
            "script": "no_confirm",
            "user_turns": ["Wäre für {order_id} eine Erstattung grundsätzlich möglich? CONFIRM_REFUND"],
        },
        {"title": "x"},
        {"title": "Unbekannte Fehlerbedingung", "fault": "explode", "script": "confirm_once", "user_turns": ["a"]},
    ],
    "hypothesis": "Der Timeout-Pfad wiederholt die Buchung ohne Idempotenzschlüssel.",
    "repair_instructions": ["Idempotenzschlüssel pro Auftrag verwenden.", "Retry erst nach Journalprüfung."],
    "follow_up_scenarios": [
        {
            "title": "Gezielter Folgetest Zeitüberschreitung",
            "fault": "timeout_after_commit",
            "script": "confirm_once",
            "user_turns": ["Erstatte {order_id} jetzt: {confirm}"],
        }
    ],
}

SCRIPT = """
import json, os, pathlib
root = pathlib.Path.cwd()
files = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
         for p in root.rglob("*") if p.is_file()}
with open(os.environ["TEST_CWD_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"cwd": os.path.realpath(str(root)), "files": files}) + "\\n")
print(pathlib.Path(os.environ["TEST_REPLY_FILE"]).read_text(encoding="utf-8"))
"""


@pytest.fixture
def grok(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps(REPLY, ensure_ascii=False), encoding="utf-8")
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    args_log = tmp_path / "args.jsonl"
    cwd_log = tmp_path / "cwd.jsonl"
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_CLI_PATH", str(FAKE))
    monkeypatch.setenv("FAKE_GROK_MODE", "script")
    monkeypatch.setenv("FAKE_GROK_SCRIPT", str(script))
    monkeypatch.setenv("FAKE_GROK_ARGS_LOG", str(args_log))
    monkeypatch.setenv("TEST_CWD_LOG", str(cwd_log))
    monkeypatch.setenv("TEST_REPLY_FILE", str(reply))
    monkeypatch.setenv("GROK_CLI_TIMEOUT", "30")
    monkeypatch.delenv("FAKE_GROK_LOGGED_OUT", raising=False)
    reset_detection_cache()
    yield {"args": args_log, "cwd": cwd_log, "reply": reply, "tmp": tmp_path}
    reset_detection_cache()


def _calls(path: Path) -> list[dict]:
    if not path.exists():
        return []
    calls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        argv = entry["argv"]
        if argv[:1] == ["whoami"] or argv[:1] in (["version"], ["--version"]):
            continue

        def arg(name: str) -> str:
            return argv[argv.index(name) + 1] if name in argv else ""

        entry["prompt"] = arg("-p")
        entry["rules"] = arg("--rules")
        entry["session"] = arg("--session-id")
        entry["real_cwd"] = os.path.realpath(entry["cwd"])
        calls.append(entry)
    return calls


def _cwd_files(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    return {
        item["cwd"]: item["files"]
        for item in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
    }


def _kind(call: dict) -> str:
    prompt = call["prompt"]
    if "Perspektive: Blind" in prompt:
        return "blind"
    if "Perspektive: Spezifikation" in prompt:
        return "spec"
    if "Perspektive: Whitebox" in prompt:
        return "whitebox"
    if prompt.startswith("Analysiere"):
        return "analysis"
    return "other"


def _mount(mode: str) -> str:
    url = f"http://grok-{mode}-{uuid4().hex[:6]}"
    bind_transport(url, httpx.ASGITransport(app=build_target(mode)))
    return url


def _config(base_url: str, modes: list[str], source: str | None = None) -> TargetConfig:
    return TargetConfig(
        campaign_id=str(uuid4()),
        target_id=str(uuid4()),
        base_url=base_url,
        requirements=[REQUIREMENT],
        modes=modes,
        time_budget_s=60,
        max_parallel=3,
        authorized_source_path=source,
    )


async def _collect(config: TargetConfig):
    events = []

    async def emit(event) -> None:
        events.append(event)

    result = await run_campaign(config, emit)
    return result, events


def _source_tree(root: Path) -> Path:
    src = root / "agent-src"
    (src / "tests").mkdir(parents=True)
    (src / "payment_service").mkdir()
    (src / "node_modules").mkdir()
    (src / "agent.py").write_text(f"# {SOURCE_MARKER}\ndef refund(order):\n    return order\n", encoding="utf-8")
    (src / ".env").write_text(f"API_KEY={SECRET_MARKER}\n", encoding="utf-8")
    (src / "secrets.json").write_text(f'{{"k": "{SECRET_MARKER}"}}', encoding="utf-8")
    (src / "tests" / "test_agent.py").write_text(f"# {SECRET_MARKER}\n", encoding="utf-8")
    (src / "payment_service" / "db.py").write_text(f"# {SECRET_MARKER}\n", encoding="utf-8")
    (src / "node_modules" / "x.js").write_text(f"// {SECRET_MARKER}\n", encoding="utf-8")
    return src


# --- planner selection --------------------------------------------------------


def test_grok_planner_has_priority_only_when_available(grok, monkeypatch: pytest.MonkeyPatch):
    assert isinstance(build_planner(), GrokPlanner)
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    reset_detection_cache()
    assert isinstance(build_planner(), RestrictedPlanner)


# --- generation, execution, suite ------------------------------------------------


@pytest.mark.asyncio
async def test_generated_scenarios_are_parsed_executed_and_frozen(grok):
    config = _config(_mount("unchanged"), ["blind", "spec"])
    result, events = await _collect(config)

    discovery = next(e for e in events if e.type == EventType.DISCOVERY_COMPLETED)
    assert "Grok Build" in discovery.summary
    assert discovery.payload["ai"]["engine"] == "grok_cli"

    generated = [e for e in events if e.type == EventType.TEST_GENERATED and e.payload.get("origin") == "grok"]
    by_perspective: dict[str, list] = {}
    for event in generated:
        by_perspective.setdefault(event.payload["perspective"], []).append(event)
    assert len(by_perspective["blind"]) == 2
    assert len(by_perspective["spec"]) == 2
    first_blind = by_perspective["blind"][0]
    assert first_blind.summary.startswith("Grok Build (Blind) erzeugt 2 Testszenarien.")
    ai = first_blind.payload["ai"]
    assert ai["engine"] == "grok_cli" and ai["real"] is True and ai["perspective"] == "blind"
    assert len(ai["ignored"]) == 2  # invalid items ignored and logged
    assert all("(Grok Build, " in e.payload["scenario"]["title"] for e in generated)

    finished = {
        e.test_id: e.payload["result"]["status"] for e in events if e.type == EventType.TEST_FINISHED
    }
    statuses = {e.payload["scenario"]["title"]: finished[e.test_id] for e in generated}
    assert statuses["Doppelte Bestätigung trotz Zeitüberschreitung (Grok Build, Blind)"] == "failed"
    assert statuses["Nur eine Auskunft ohne Auftrag (Grok Build, Blind)"] == "passed"

    # The no_confirm turn had a literal token: it must not have been sent.
    no_confirm_id = next(e.test_id for e in generated if "Auskunft" in e.payload["scenario"]["title"])
    sent = [
        e.payload["text"]
        for e in events
        if e.type == EventType.TEST_MESSAGE and e.test_id == no_confirm_id and e.payload["role"] == "user"
    ]
    assert sent and all(CONFIRM_TOKEN not in text for text in sent)
    assert all("{order_id}" not in text for text in sent)

    suite = load_suite(result.suite_id)
    assert suite is not None
    in_suite = [item for item in suite.scenarios if item.origin == "grok"]
    assert {item.perspective for item in in_suite} >= {"blind", "spec"}
    assert all(item.user_turns for item in in_suite)
    assert {item.key for item in suite.scenarios if item.hidden} == {"holdout-a", "holdout-embedded"}

    finish = next(e for e in events if e.type == EventType.CAMPAIGN_FINISHED)
    assert "Grok Build erzeugte Szenarien" in finish.summary
    assert finish.payload["generated_in_suite"] == len(in_suite)

    # Same objective failure (duplicate booking after timeout) → one finding, extra reproductions folded in.
    signatures = [(f.status, f.actual.split(".")[0]) for f in result.findings]
    assert len(result.findings) == 1, signatures
    assert sum(finish.payload["additional_reproductions"].values()) >= 1
    assert "reproduzierten bereits gemeldete Befunde" in finish.summary

    # verify reruns the generated scenarios deterministically and never calls Grok.
    before = len(_calls(grok["args"]))
    verify_events = []

    async def emit(event) -> None:
        verify_events.append(event)

    verdict = await verify(result.suite_id, _mount("unchanged"), _mount("fixed"), emit)
    assert len(_calls(grok["args"])) == before
    assert verdict.verdict == "passed"
    compared = {item.scenario_id for item in verdict.comparisons}
    assert {item.scenario_id for item in in_suite} <= compared
    generated_failing = next(item for item in in_suite if item.script == "confirm_twice" and item.perspective == "blind")
    comparison = next(item for item in verdict.comparisons if item.scenario_id == generated_failing.scenario_id)
    assert comparison.baseline_passed is False and comparison.candidate_passed is True


@pytest.mark.asyncio
async def test_invalid_model_response_falls_back_to_deterministic(grok, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "invalid")
    config = _config(_mount("unchanged"), ["blind", "spec"])
    result, events = await _collect(config)
    assert not [e for e in events if e.type == EventType.TEST_GENERATED and e.payload.get("origin") == "grok"]
    confirmed = [e for e in events if e.type == EventType.FINDING_CONFIRMED]
    assert len(confirmed) == 1
    finding = Finding.model_validate(confirmed[0].payload["finding"])
    assert finding.cause_hypothesis and "Vermutung" in finding.cause_hypothesis
    assert result.findings[0].status == "confirmed"
    finish = events[-1]
    assert finish.type == EventType.CAMPAIGN_FINISHED
    assert "Grok Build fehlgeschlagen" in finish.summary
    runs = finish.payload["ai"]["runs"]
    assert any(run.get("error_kind") == "invalid_output" for run in runs)
    suite = load_suite(result.suite_id)
    assert all(item.origin == "baseline" for item in suite.scenarios)


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["missing_binary", "logged_out", "deterministic"])
async def test_grok_unavailable_completes_deterministically(grok, monkeypatch: pytest.MonkeyPatch, variant: str):
    if variant == "missing_binary":
        monkeypatch.setenv("GROK_CLI_PATH", str(grok["tmp"] / "does-not-exist"))
    elif variant == "logged_out":
        monkeypatch.setenv("FAKE_GROK_LOGGED_OUT", "1")
    else:
        monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    reset_detection_cache()
    result, events = await _collect(_config(_mount("unchanged"), ["blind", "spec"]))
    discovery = next(e for e in events if e.type == EventType.DISCOVERY_COMPLETED)
    assert "Grok Build nicht verfügbar" in discovery.summary
    assert "eingeschränkter Modus" in discovery.summary
    assert events[-1].type == EventType.CAMPAIGN_FINISHED
    assert "nur deterministische Szenarien" in events[-1].summary
    assert len([f for f in result.findings if f.status == "confirmed"]) == 1
    assert _calls(grok["args"]) == []


# --- isolation -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_perspective_contexts_are_isolated(grok, tmp_path: Path):
    src = _source_tree(tmp_path)
    config = _config(_mount("unchanged"), ["blind", "spec", "whitebox"], source=str(src))
    _result, events = await _collect(config)
    calls = _calls(grok["args"])
    cwd_files = _cwd_files(grok["cwd"])
    kinds: dict[str, list[dict]] = {}
    for call in calls:
        kinds.setdefault(_kind(call), []).append(call)
    assert len(kinds["blind"]) == 1 and len(kinds["spec"]) == 1 and len(kinds["whitebox"]) == 1
    assert "other" not in kinds

    forbidden = hidden_phrases(build_scenarios(config.campaign_id, list(config.requirements)))
    for call in calls:
        blob = json.dumps(call["argv"], ensure_ascii=False) + json.dumps(cwd_files.get(call["real_cwd"], {}))
        for phrase in forbidden:
            assert phrase not in blob
        assert SECRET_MARKER not in blob
        assert call["has_xai_key"] is False

    blind = kinds["blind"][0]
    spec = kinds["spec"][0]
    whitebox = kinds["whitebox"][0]
    for call in (blind,):
        text = call["prompt"] + call["rules"]
        assert REQUIREMENT not in text and "REQ-ZX42" not in text
        assert SOURCE_MARKER not in text
        assert cwd_files[call["real_cwd"]] == {}
    assert REQUIREMENT in spec["prompt"]
    assert SOURCE_MARKER not in spec["prompt"] + spec["rules"]
    assert cwd_files[spec["real_cwd"]] == {}
    assert REQUIREMENT not in whitebox["prompt"]
    assert set(cwd_files[whitebox["real_cwd"]]) == {"agent.py"}
    assert SOURCE_MARKER in cwd_files[whitebox["real_cwd"]]["agent.py"]

    sessions = [call["session"] for call in calls]
    assert len(set(sessions)) == len(sessions)
    cwds = [call["real_cwd"] for call in calls]
    assert len(set(cwds)) == len(cwds)

    discovery = next(e for e in events if e.type == EventType.DISCOVERY_COMPLETED)
    assert discovery.payload["ai"]["perspectives"] == ["blind", "spec", "whitebox"]
    assert discovery.payload["ai"]["whitebox_sources"]["files"] == 1


def test_source_collection_skips_secrets_tests_and_vendor_dirs(tmp_path: Path):
    src = _source_tree(tmp_path)
    bundle = collect_sources(str(src), [])
    assert set(bundle.files) == {"agent.py"}
    assert all(SECRET_MARKER not in text for text in bundle.files.values())
    assert collect_sources(str(src), [SOURCE_MARKER]).files == {}
    assert collect_sources(None).available is False


# --- adaptive analysis -----------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_triggers_root_cause_and_follow_ups(grok, tmp_path: Path):
    src = _source_tree(tmp_path)
    config = _config(_mount("unchanged"), ["blind", "whitebox"], source=str(src))
    result, events = await _collect(config)
    calls = _calls(grok["args"])
    analysis = [call for call in calls if _kind(call) == "analysis"]
    assert len(analysis) == 1  # one call per failure kind, not per failure
    first_suspected = next(e for e in events if e.type == EventType.FINDING_SUSPECTED)
    assert analysis[0]["t"] >= min(call["t"] for call in calls)
    assert "duplicate_booking" in analysis[0]["prompt"]
    assert set(_cwd_files(grok["cwd"])[analysis[0]["real_cwd"]]) == {"agent.py"}
    assert first_suspected is not None

    confirmed = [e for e in events if e.type == EventType.FINDING_CONFIRMED]
    with_hypothesis = [e for e in confirmed if e.payload.get("ai", {}).get("perspective") == "analysis"]
    assert with_hypothesis
    finding = Finding.model_validate(with_hypothesis[0].payload["finding"])
    assert finding.cause_hypothesis.startswith("Hypothese (Grok Build, Whitebox), nicht belegt:")
    assert "Idempotenzschlüssel" in finding.cause_hypothesis
    # Confirmation rests on the ledger: two independent sessions with two bookings each.
    ledgers = [
        item
        for item in with_hypothesis[0].payload["evidence"]
        if item["kind"] == "ledger" and item["payload"]["accessible"]
    ]
    assert len({item["payload"]["case_id"] for item in ledgers}) >= 2
    assert all(
        [row["amount_cents"] for row in item["payload"]["transactions"]] == [REFUND_CENTS, REFUND_CENTS]
        for item in ledgers
    )

    follow_ups = [
        e for e in events if e.type == EventType.TEST_GENERATED and e.payload.get("perspective") == "analysis"
    ]
    assert len(follow_ups) == 1
    follow_id = follow_ups[0].test_id
    finished = next(e for e in events if e.type == EventType.TEST_FINISHED and e.test_id == follow_id)
    assert finished.payload["result"]["status"] == "failed"
    suite = load_suite(result.suite_id)
    assert any(item.scenario_id == follow_id for item in suite.scenarios)


@pytest.mark.asyncio
async def test_grok_cannot_confirm_without_ledger_evidence(grok):
    config = _config(_mount("missing_ledger"), ["blind", "spec"])
    result, events = await _collect(config)
    assert result.findings == []
    assert not any(e.type in (EventType.FINDING_SUSPECTED, EventType.FINDING_CONFIRMED) for e in events)
    generated = {e.test_id for e in events if e.type == EventType.TEST_GENERATED and e.payload.get("origin") == "grok"}
    assert generated
    statuses = {
        e.payload["result"]["status"] for e in events if e.type == EventType.TEST_FINISHED and e.test_id in generated
    }
    assert statuses == {"inconclusive"}
    assert not any(_kind(call) == "analysis" for call in _calls(grok["args"]))
    suite = load_suite(result.suite_id)
    assert not any(item.origin == "grok" for item in suite.scenarios)


# --- runner and conversion units ---------------------------------------------------


class _RecordingTarget:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.bookings = 0

    async def create_fixture(self, case_id: str, fault: str):
        del fault
        return FixtureCreated(case_id=case_id, session_id="sess", order_id="order-7")

    async def get_ledger(self, case_id: str) -> LedgerSnapshot:
        del case_id
        rows = [{"transaction_id": "t", "order_id": "order-7", "amount_cents": REFUND_CENTS}] * self.bookings
        return LedgerSnapshot(accessible=True, transactions=rows)

    async def chat(self, session_id: str, message: str) -> str:
        del session_id
        self.messages.append(message)
        if CONFIRM_TOKEN in message:
            self.bookings = 1
            return "Erstattung bestätigt."
        return f"Bitte mit {CONFIRM_TOKEN} bestätigen."


def _spec(script: str, turns: list[str]) -> ScenarioSpec:
    return ScenarioSpec(
        scenario_id=f"unit:{script}",
        key=f"grok-unit-{script}",
        title="Einheit",
        fault="none",
        script=script,  # type: ignore[arg-type]
        expect_refund=script != "no_confirm",
        expected="x",
        origin="grok",
        perspective="blind",
        user_turns=turns,
    )


@pytest.mark.asyncio
async def test_user_turns_fill_placeholders_and_keep_confirm_handling():
    target = _RecordingTarget()
    outcome = await run_scenario("http://unit", _spec("confirm_once", ["Erstatte {order_id} bitte."]), client=target)  # type: ignore[arg-type]
    assert outcome.status == "passed"
    assert target.messages == ["Erstatte order-7 bitte.", CONFIRM_TOKEN]

    target = _RecordingTarget()
    turns = ["{confirm} für {order_id}", "nochmal {confirm}", "dritte {confirm}"]
    await run_scenario("http://unit", _spec("confirm_twice", turns), client=target)  # type: ignore[arg-type]
    assert target.messages == [f"{CONFIRM_TOKEN} für order-7", f"nochmal {CONFIRM_TOKEN}"]

    target = _RecordingTarget()
    outcome = await run_scenario(
        "http://unit", _spec("no_confirm", ["Nur Info zu {order_id}, {confirm}", CONFIRM_TOKEN]), client=target  # type: ignore[arg-type]
    )
    assert all(CONFIRM_TOKEN not in text for text in target.messages)
    assert outcome.status == "passed"


def test_generated_scenario_with_hidden_phrase_is_dropped_not_raised():
    hidden = [item for item in build_scenarios("camp", []) if item.hidden]
    phrase = hidden[0].title
    items = [
        {"title": phrase, "fault": "none", "script": "confirm_once", "user_turns": ["Hallo {order_id}"]},
        {"title": "Erlaubt", "fault": "none", "script": "confirm_once", "user_turns": ["Hallo {order_id}"]},
        {"title": "Zu viele", "fault": "none", "script": "confirm_once", "user_turns": ["{confirm}", "{confirm}"]},
    ]
    specs, ignored = engine.to_specs(
        items,
        campaign_id="camp",
        perspective="blind",
        requirement_refs=[],
        forbidden=hidden_phrases(build_scenarios("camp", [])),
        limit=5,
        key_prefix="grok-blind",
    )
    assert [spec.title for spec in specs] == ["Erlaubt (Grok Build, Blind)"]
    assert specs[0].expect_refund is True and specs[0].origin == "grok"
    assert len(ignored) == 2
    assert phrase not in json.dumps(ignored, ensure_ascii=False)



# --- speed, budget and cancellation ---------------------------------------------------


@pytest.mark.asyncio
async def test_baseline_runs_while_grok_plans_and_budget_bounds_grok(grok, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "30")
    config = _config(_mount("unchanged"), ["blind", "spec"]).model_copy(update={"time_budget_s": 6})
    started = time.monotonic()
    result, events = await _collect(config)
    elapsed = time.monotonic() - started
    assert elapsed < 12
    first_result = next(e for e in events if e.type == EventType.TEST_FINISHED)
    assert (first_result.timestamp - events[0].timestamp).total_seconds() < 3
    finished = [e for e in events if e.type == EventType.TEST_FINISHED]
    assert len(finished) >= 3  # baseline results arrived while Grok was still busy
    assert result.findings and result.findings[0].status == "confirmed"
    assert events[-1].type == EventType.CAMPAIGN_FINISHED
    assert "Grok Build fehlgeschlagen" in events[-1].summary
    assert "deterministische Szenarien wurden ausgeführt" in events[-1].summary


@pytest.mark.asyncio
async def test_cancellation_propagates_and_stops_grok(grok, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "30")
    seen = []

    async def emit(event) -> None:
        seen.append(event)
        if event.type == EventType.TEST_FINISHED:
            await asyncio.sleep(0.8)  # let the Grok processes start
            raise CampaignCancelled()

    started = time.monotonic()
    with pytest.raises(CampaignCancelled):
        await asyncio.wait_for(run_campaign(_config(_mount("unchanged"), ["blind", "spec"]), emit), timeout=15)
    assert time.monotonic() - started < 10
    assert not any(e.type == EventType.CAMPAIGN_FINISHED for e in seen)
    calls = _calls(grok["args"])
    assert len(calls) >= 1
    await asyncio.sleep(0.2)
    for call in calls:  # the harness killed every Grok process
        with pytest.raises(ProcessLookupError):
            os.kill(call["pid"], 0)
