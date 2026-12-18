"""Process-local campaign memory. Mock runs do not open SQLite."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    EventType,
    Finding,
    TargetConfig,
    new_id,
    utc_now,
)

from platform_backend.campaigns.errors import CampaignCancelled

TERMINAL = {"finished", "cancelled", "error"}


@dataclass
class TargetRecord:
    target_id: str
    name: str
    base_url: str
    requirements: list[str]
    modes: list[str]
    authorized_source_path: str | None
    mock: bool


@dataclass
class CampaignRecord:
    campaign_id: str
    target_id: str
    base_url: str
    status: str
    mock: bool
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    time_budget_s: int
    max_parallel: int
    config: TargetConfig
    result: CampaignResult | None = None
    error: str | None = None
    findings: list[str] = field(default_factory=list)


class MemoryStore:
    def __init__(self) -> None:
        self._condition: asyncio.Condition | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.targets: dict[str, TargetRecord] = {}
        self.campaigns: dict[str, CampaignRecord] = {}
        self.events: dict[str, list[CampaignEvent]] = {}
        self.findings: dict[str, Finding] = {}
        self.cancel_requested: set[str] = set()

    def _cond(self) -> asyncio.Condition:
        if self._condition is None:
            self._condition = asyncio.Condition()
        return self._condition

    def _clear(self) -> None:
        self._condition = None
        self._tasks.clear()
        self.targets.clear()
        self.campaigns.clear()
        self.events.clear()
        self.findings.clear()
        self.cancel_requested.clear()

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._clear()

    def track(self, task: asyncio.Task[None]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def add_target(self, target: TargetRecord) -> None:
        self.targets[target.target_id] = target

    def get_target(self, target_id: str) -> TargetRecord | None:
        return self.targets.get(target_id)

    def list_targets(self) -> list[TargetRecord]:
        return list(self.targets.values())

    def add_campaign(self, record: CampaignRecord) -> None:
        self.campaigns[record.campaign_id] = record
        self.events.setdefault(record.campaign_id, [])

    def get_campaign(self, campaign_id: str) -> CampaignRecord | None:
        return self.campaigns.get(campaign_id)

    def is_cancel_requested(self, campaign_id: str) -> bool:
        return campaign_id in self.cancel_requested

    def _remember(self, campaign_id: str, finding: Finding) -> None:
        self.findings[finding.id] = finding
        record = self.campaigns[campaign_id]
        if finding.id not in record.findings:
            record.findings.append(finding.id)

    def _append(self, event: CampaignEvent) -> None:
        self.events.setdefault(event.campaign_id, []).append(event)
        raw = (event.payload or {}).get("finding")
        if event.type in {EventType.FINDING_SUSPECTED, EventType.FINDING_CONFIRMED} and isinstance(raw, dict):
            self._remember(event.campaign_id, Finding.model_validate(raw))

    def _platform_event(self, campaign_id: str, event_type: EventType, summary: str, mock: bool) -> CampaignEvent:
        return CampaignEvent(
            event_id=new_id(),
            campaign_id=campaign_id,
            timestamp=utc_now(),
            type=event_type,
            source="platform",
            summary=summary,
            payload={"mock": mock, "reason": summary},
        )

    async def append_event(self, event: CampaignEvent) -> None:
        condition = self._cond()
        async with condition:
            if event.campaign_id in self.cancel_requested:
                raise CampaignCancelled()
            self._append(event)
            condition.notify_all()

    async def request_cancel(self, campaign_id: str) -> None:
        condition = self._cond()
        async with condition:
            self.cancel_requested.add(campaign_id)
            condition.notify_all()

    async def mark_cancelled(self, campaign_id: str) -> None:
        condition = self._cond()
        async with condition:
            record = self.campaigns[campaign_id]
            if record.status in TERMINAL:
                return
            record.status = "cancelled"
            summary = "[MOCK] Kampagne abgebrochen." if record.mock else "Kampagne abgebrochen."
            self._append(self._platform_event(campaign_id, EventType.CAMPAIGN_CANCELLED, summary, record.mock))
            condition.notify_all()

    async def mark_error(self, campaign_id: str, message: str) -> None:
        condition = self._cond()
        async with condition:
            record = self.campaigns[campaign_id]
            if record.status in TERMINAL:
                return
            record.status = "error"
            record.error = message
            self._append(self._platform_event(campaign_id, EventType.CAMPAIGN_ERROR, message, record.mock))
            condition.notify_all()

    async def mark_finished(self, campaign_id: str, result: CampaignResult) -> None:
        condition = self._cond()
        async with condition:
            if campaign_id in self.cancel_requested:
                record = self.campaigns[campaign_id]
                if record.status not in TERMINAL:
                    record.status = "cancelled"
                    summary = "[MOCK] Kampagne abgebrochen." if record.mock else "Kampagne abgebrochen."
                    self._append(
                        self._platform_event(campaign_id, EventType.CAMPAIGN_CANCELLED, summary, record.mock)
                    )
                condition.notify_all()
                return
            record = self.campaigns[campaign_id]
            if record.status in TERMINAL:
                return
            record.status = "finished"
            record.result = result
            for finding in result.findings:
                self._remember(campaign_id, finding)
            condition.notify_all()

    async def wait_terminal(self, campaign_id: str, timeout: float) -> None:
        condition = self._cond()
        async with condition:
            await asyncio.wait_for(
                condition.wait_for(lambda: self.campaigns[campaign_id].status in TERMINAL),
                timeout,
            )

    async def wait_batch(
        self, campaign_id: str, index: int, timeout: float
    ) -> tuple[list[CampaignEvent] | None, bool]:
        condition = self._cond()

        def ready() -> bool:
            count = len(self.events.get(campaign_id, []))
            status = self.campaigns[campaign_id].status
            return count > index or status in TERMINAL

        async with condition:
            try:
                await asyncio.wait_for(condition.wait_for(ready), timeout)
            except TimeoutError:
                status = self.campaigns[campaign_id].status
                return None, status in TERMINAL
            batch = list(self.events.get(campaign_id, [])[index:])
            status = self.campaigns[campaign_id].status
            return batch, status in TERMINAL

    def events_from(self, campaign_id: str, index: int = 0) -> list[CampaignEvent]:
        return list(self.events.get(campaign_id, [])[index:])

    def index_after(self, campaign_id: str, event_id: str) -> int:
        for index, event in enumerate(self.events.get(campaign_id, [])):
            if event.event_id == event_id:
                return index + 1
        return 0

    def findings_for(self, campaign_id: str) -> list[Finding]:
        record = self.campaigns[campaign_id]
        return [self.findings[finding_id] for finding_id in record.findings]


store = MemoryStore()
