from shared.schemas.examples import sample_event
from shared.schemas.models import EVENT_TYPES, CampaignEvent, EventType

REQUIRED = {
    "campaign.started",
    "discovery.started",
    "discovery.completed",
    "test.generated",
    "test.started",
    "test.message",
    "test.finished",
    "finding.suspected",
    "finding.confirmed",
    "repair.started",
    "repair.progress",
    "repair.finished",
    "verification.started",
    "verification.finished",
    "campaign.finished",
    "campaign.cancelled",
    "campaign.error",
}


def test_event_names_match_the_shared_contract():
    assert set(EVENT_TYPES) == REQUIRED
    assert len(EVENT_TYPES) == len(REQUIRED)


def test_event_json_uses_the_wire_type_and_timezone():
    event = sample_event()
    payload = event.model_dump(mode="json")
    assert payload["type"] == "campaign.started"
    assert payload["timestamp"].endswith("+01:00")
    assert payload["evidence_refs"] == []
    assert payload["payload"]["mock"] is True
    restored = CampaignEvent.model_validate(payload)
    assert restored.type is EventType.CAMPAIGN_STARTED


def test_repair_event_format_does_not_imply_success():
    event = sample_event().model_copy(
        update={
            "type": EventType.REPAIR_FINISHED,
            "summary": "Reparatur ist nicht implementiert.",
            "payload": {"mock": False, "status": "not_implemented"},
        }
    )
    payload = event.model_dump(mode="json")
    assert payload["type"] == "repair.finished"
    assert payload["payload"]["status"] == "not_implemented"
