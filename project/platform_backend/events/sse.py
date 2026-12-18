"""Encode a campaign event as one SSE record."""

from shared.schemas.models import CampaignEvent


def encode_sse(event: CampaignEvent) -> str:
    event_type = event.type.value
    data = event.model_dump_json()
    return f"id: {event.event_id}\nevent: {event_type}\ndata: {data}\n\n"
