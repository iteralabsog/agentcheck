from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from shared.schemas.examples import FIXTURES, sample_campaign_result, sample_event
from shared.schemas.generate_ts import render_fixture
from shared.schemas.models import CampaignEvent, CampaignResult


def _fixture_text(name: str) -> str:
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "shared" / "fixtures" / name
    return path.read_text(encoding="utf-8")


def test_examples_roundtrip_and_match_fixture_files():
    for name, model in FIXTURES.items():
        dumped = model.model_dump(mode="json")
        again = type(model).model_validate(dumped)
        assert again.model_dump(mode="json") == dumped
        assert render_fixture(name) == _fixture_text(name)


def test_timestamp_requires_timezone():
    payload = sample_event().model_dump(mode="json")
    payload["timestamp"] = "2026-12-18T12:00:00"
    with pytest.raises(ValidationError):
        CampaignEvent.model_validate(payload)
    aware = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    payload["timestamp"] = aware.isoformat()
    event = CampaignEvent.model_validate(payload)
    assert event.timestamp.tzinfo is not None


def test_missing_suite_is_representable():
    result = CampaignResult(campaign_id="cmp", suite_id=None, findings=[])
    assert result.suite_id is None
    assert sample_campaign_result().suite_id


def test_extra_fields_are_rejected():
    payload = sample_event().model_dump(mode="json")
    payload["unexpected"] = True
    with pytest.raises(ValidationError):
        CampaignEvent.model_validate(payload)
