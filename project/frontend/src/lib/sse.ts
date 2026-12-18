import type { CampaignEvent, EventType } from "../types/contracts";
import { EVENT_TYPES } from "../types/contracts";

export const TERMINAL_EVENTS = new Set<EventType>([
  "campaign.finished",
  "campaign.cancelled",
  "campaign.error",
]);

export function openCampaignStream(
  campaignId: string,
  onEvent: (event: CampaignEvent) => void,
  onError: () => void,
): EventSource {
  const source = new EventSource(`/api/campaigns/${campaignId}/events`);
  const seen = new Set<string>();
  let closed = false;

  const handle = (message: MessageEvent) => {
    if (seen.has(message.lastEventId)) {
      return;
    }
    if (message.lastEventId) {
      seen.add(message.lastEventId);
    }
    const event = JSON.parse(message.data) as CampaignEvent;
    onEvent(event);
    if (TERMINAL_EVENTS.has(event.type)) {
      closed = true;
      source.close();
    }
  };

  for (const eventType of EVENT_TYPES) {
    source.addEventListener(eventType, handle);
  }

  source.onerror = () => {
    if (closed) {
      source.close();
      return;
    }
    onError();
  };

  return source;
}
