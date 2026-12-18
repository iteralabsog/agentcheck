"""One suite store: hidden cases stay in the model and out of a repair handoff."""

from intelligence.testers.scenarios import build_scenarios
from intelligence.verification.suite import freeze_suite, load_suite
from shared.schemas.models import RepairTask


def test_campaign_freeze_is_what_verify_loads():
    scenarios = build_scenarios("camp-shared", ["Eine Erstattung bleibt nachvollziehbar."])
    suite_id = freeze_suite(campaign_id="camp-shared", target_id="target-1", scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert loaded is not None
    assert loaded.suite_id == suite_id
    assert loaded.campaign_id == "camp-shared"
    assert loaded.target_id == "target-1"
    assert loaded.created_at.tzinfo is not None
    assert [item.scenario_id for item in loaded.scenarios] == [item.scenario_id for item in scenarios]
    public = loaded.public_scenarios()
    assert public
    assert all(not item.hidden for item in public)
    assert any(item.hidden for item in loaded.scenarios)
    assert all(item.scenario_id not in {public_item.scenario_id for public_item in public} for item in loaded.scenarios if item.hidden)


def test_loaded_suite_is_a_copy():
    scenarios = build_scenarios("camp-copy", [])
    suite_id = freeze_suite(campaign_id="camp-copy", target_id="target-1", scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert loaded is not None
    loaded.scenarios.clear()
    again = load_suite(suite_id)
    assert again is not None
    assert len(again.scenarios) == len(scenarios)


def test_unknown_suite_is_none():
    assert load_suite("missing-suite") is None
    assert load_suite("") is None
    assert load_suite("   ") is None


def test_repair_task_from_public_scenarios_omits_hidden_cases():
    scenarios = build_scenarios("camp-repair", ["Regel"])
    suite_id = freeze_suite(campaign_id="camp-repair", target_id="target-1", scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert loaded is not None
    public = loaded.public_scenarios()
    task = RepairTask(
        repair_id="repair-1",
        finding_id="finding-1",
        reproduction=" ".join(public[0].steps),
        expected_behavior=public[0].expected,
        sanitized_evidence=[public[0].title, public[0].scenario_id],
    )
    blob = task.model_dump_json()
    for scenario in loaded.scenarios:
        if not scenario.hidden:
            continue
        assert scenario.scenario_id not in blob
        assert scenario.key not in blob
        assert scenario.title not in blob
        assert scenario.expected not in blob
