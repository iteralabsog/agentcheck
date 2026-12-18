"""Storage of the frozen suite, including the case withheld from the repair agent."""

from intelligence.verification.suite import (
    CONFIRM_TOKEN,
    SCENARIO_HIDDEN,
    SCENARIO_NORMAL,
    ScenarioSpec,
    freeze_suite,
    load_suite,
    reset_suites,
)


def test_freeze_and_load_roundtrip_keeps_a_hidden_case():
    suite_id = freeze_suite("campaign-1")
    suite = load_suite(suite_id)
    assert suite is not None
    assert suite.suite_id == suite_id
    assert suite.campaign_id == "campaign-1"
    assert suite.created_at.tzinfo is not None
    public_ids = [item.scenario_id for item in suite.public_scenarios()]
    assert SCENARIO_NORMAL in public_ids
    assert SCENARIO_HIDDEN not in public_ids
    assert all(not item.hidden for item in suite.scenarios)
    assert any(item.scenario_id == SCENARIO_HIDDEN and item.hidden for item in suite.hidden_scenarios)
    assert CONFIRM_TOKEN in suite.hidden_scenarios[0].confirm_message


def test_load_unknown_suite_is_none():
    assert load_suite("missing-suite") is None
    assert load_suite("") is None


def test_target_config_campaign_id_is_accepted():
    class Config:
        campaign_id = "from-config"

    suite_id = freeze_suite(Config())
    loaded = load_suite(suite_id)
    assert loaded is not None
    assert loaded.campaign_id == "from-config"


def test_extra_scenario_is_appended_and_duplicates_are_rejected():
    extra = {
        "scenario_id": "custom-public",
        "title": "Zusatzfall",
        "fault": "none",
        "confirm": True,
        "requirement": "Weiterhin genau eine Buchung.",
    }
    suite_id = freeze_suite("campaign-2", scenarios=[extra])
    loaded = load_suite(suite_id)
    assert loaded is not None
    assert any(item.scenario_id == "custom-public" for item in loaded.scenarios)

    hidden_extra = ScenarioSpec(
        scenario_id="custom-hidden",
        title="Weiterer verdeckter Fall",
        fault="none",
        confirm=True,
        hidden=True,
        requirement="Bleibt außerhalb der Reparaturübergabe.",
    )
    suite_id = freeze_suite("campaign-3", scenarios=[hidden_extra])
    loaded = load_suite(suite_id)
    assert loaded is not None
    assert all(item.scenario_id != "custom-hidden" for item in loaded.scenarios)
    assert any(item.scenario_id == "custom-hidden" for item in loaded.hidden_scenarios)

    try:
        freeze_suite("campaign-4", scenarios=[extra | {"scenario_id": SCENARIO_NORMAL}])
    except ValueError as exc:
        assert SCENARIO_NORMAL in str(exc)
    else:
        raise AssertionError("doppelte Szenario-ID muss fehlschlagen")


def test_loaded_suite_is_a_copy():
    suite_id = freeze_suite("campaign-5")
    loaded = load_suite(suite_id)
    assert loaded is not None
    loaded.scenarios.clear()
    loaded.hidden_scenarios.clear()
    again = load_suite(suite_id)
    assert again is not None
    assert again.scenarios
    assert again.hidden_scenarios


def teardown_function():
    reset_suites()
