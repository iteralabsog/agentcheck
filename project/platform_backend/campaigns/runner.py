"""Run the selected intelligence module and record its events."""

import asyncio

from platform_backend.campaigns.errors import CampaignCancelled
from platform_backend.campaigns.selector import resolve_intelligence
from platform_backend.campaigns.store import store
from platform_backend.settings import get_settings
from shared.schemas.models import CampaignEvent


async def run_campaign_task(campaign_id: str) -> None:
    record = store.get_campaign(campaign_id)
    if record is None:
        return
    settings = get_settings()
    try:
        # Uploaded agents (agentcheck-agent://) can only be tested by the real
        # intelligence; the mock module would not touch them at all.
        mode = "real" if record.config.base_url.startswith("agentcheck-agent://") else settings.intelligence_mode
        module = resolve_intelligence(mode)
    except RuntimeError as exc:
        await store.mark_error(campaign_id, str(exc))
        return

    async def emit(event: CampaignEvent) -> None:
        if event.campaign_id != campaign_id:
            raise ValueError("event.campaign_id stimmt nicht mit dem Lauf überein.")
        await store.append_event(event)

    try:
        result = await module.run_campaign(record.config, emit)
    except asyncio.CancelledError:
        raise
    except CampaignCancelled:
        await store.mark_cancelled(campaign_id)
        return
    except NotImplementedError as exc:
        await store.mark_error(campaign_id, str(exc))
        return
    except Exception as exc:
        await store.mark_error(campaign_id, f"{type(exc).__name__}: {exc}")
        return

    await store.mark_finished(campaign_id, result)
