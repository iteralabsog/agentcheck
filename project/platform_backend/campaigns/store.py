"""Campaign, target, finding, event, and repair store backed by SQLite."""

from __future__ import annotations

import asyncio
import inspect
import json
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from platform_backend.campaigns.errors import CampaignCancelled
from platform_backend.database import connect_db
from platform_backend.settings import get_settings
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    EventType,
    Finding,
    RepairTask,
    TargetConfig,
    VerificationResult,
    new_id,
    utc_now,
)

TERMINAL = {"finished", "cancelled", "error"}

ShutdownHook = Callable[[], Awaitable[None] | None]


@dataclass
class TargetRecord:
    target_id: str
    name: str
    base_url: str
    requirements: list[str]
    modes: list[str]
    authorized_source_path: str | None
    mock: bool
    description: str = ""
    control_url: str | None = None
    created_at: str = field(default_factory=lambda: utc_now().isoformat())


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
    created_at: str = field(default_factory=lambda: utc_now().isoformat())


@dataclass
class RepairRecord:
    repair_id: str
    finding_id: str
    campaign_id: str | None
    status: str
    provider: str
    attempt: int
    max_attempts: int
    diff_text: str | None = None
    files_changed: list[str] = field(default_factory=list)
    summary: str = ""
    error: str | None = None
    baseline_url: str | None = None
    candidate_url: str | None = None
    task: RepairTask | None = None
    verification: VerificationResult | None = None
    created_at: str = field(default_factory=lambda: utc_now().isoformat())
    # Patch produced (status=succeeded) is not the same as independently verified.
    verified: bool = False
    verdict: str | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)


class MemoryStore:
    def __init__(self) -> None:
        self._condition: asyncio.Condition | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._conn_obj: sqlite3.Connection | None = None
        self._db_path: str | None = None
        self._shutdown_hooks: list[ShutdownHook] = []
        self.targets: dict[str, TargetRecord] = {}
        self.campaigns: dict[str, CampaignRecord] = {}
        self.events: dict[str, list[CampaignEvent]] = {}
        self._event_ids: dict[str, set[str]] = {}
        self.findings: dict[str, Finding] = {}
        self._finding_campaign: dict[str, str] = {}
        self.repairs: dict[str, RepairRecord] = {}
        self.cancel_requested: set[str] = set()

    def register_shutdown_hook(self, hook: ShutdownHook) -> None:
        if hook not in self._shutdown_hooks:
            self._shutdown_hooks.append(hook)

    def _cond(self) -> asyncio.Condition:
        if self._condition is None:
            self._condition = asyncio.Condition()
        return self._condition

    def _ensure_db(self) -> sqlite3.Connection:
        desired = get_settings().db_path
        if self._conn_obj is not None and self._db_path == desired:
            return self._conn_obj
        if self._conn_obj is not None:
            try:
                self._conn_obj.close()
            except Exception:
                pass
            self._conn_obj = None
        self._reset_memory_only()
        self._db_path = desired
        self._conn_obj = connect_db(desired)
        if desired != ":memory:":
            self._hydrate_from_db(self._conn_obj)
        return self._conn_obj

    def _reset_memory_only(self) -> None:
        self.targets.clear()
        self.campaigns.clear()
        self.events.clear()
        self._event_ids.clear()
        self.findings.clear()
        self._finding_campaign.clear()
        self.repairs.clear()
        self.cancel_requested.clear()

    def _hydrate_from_db(self, conn: sqlite3.Connection) -> None:
        for row in conn.execute("SELECT * FROM targets ORDER BY created_at ASC").fetchall():
            target = TargetRecord(
                target_id=row["target_id"],
                name=row["name"],
                description=row["description"] or "",
                base_url=row["base_url"],
                control_url=row["control_url"],
                requirements=json.loads(row["requirements_json"]),
                modes=json.loads(row["modes_json"]),
                authorized_source_path=row["authorized_source_path"],
                mock=bool(row["mock"]),
                created_at=row["created_at"],
            )
            self.targets[target.target_id] = target

        for row in conn.execute("SELECT * FROM campaigns ORDER BY created_at ASC").fetchall():
            config = TargetConfig.model_validate_json(row["config_json"])
            result = CampaignResult.model_validate_json(row["result_json"]) if row["result_json"] else None
            record = CampaignRecord(
                campaign_id=row["campaign_id"],
                target_id=row["target_id"],
                base_url=row["base_url"] or config.base_url,
                status=row["status"],
                mock=bool(row["mock"]),
                intelligence_mode=row["intelligence_mode"],
                target_mode=row["target_mode"],
                repair_mode=row["repair_mode"],
                time_budget_s=row["time_budget_s"] or config.time_budget_s,
                max_parallel=row["max_parallel"] or config.max_parallel,
                config=config,
                result=result,
                error=row["error"],
                created_at=row["created_at"],
            )
            self.campaigns[record.campaign_id] = record
            self.events.setdefault(record.campaign_id, [])
            self._event_ids.setdefault(record.campaign_id, set())

        for row in conn.execute("SELECT * FROM events ORDER BY rowid ASC").fetchall():
            event = CampaignEvent(
                event_id=row["event_id"],
                campaign_id=row["campaign_id"],
                timestamp=row["timestamp"],
                type=EventType(row["type"]),
                source=row["source"],
                test_id=row["test_id"],
                summary=row["summary"],
                evidence_refs=json.loads(row["evidence_refs_json"]),
                payload=json.loads(row["payload_json"]) if row["payload_json"] is not None else None,
            )
            self.events.setdefault(event.campaign_id, []).append(event)
            self._event_ids.setdefault(event.campaign_id, set()).add(event.event_id)

        for row in conn.execute("SELECT * FROM findings ORDER BY rowid ASC").fetchall():
            finding = Finding.model_validate_json(row["body_json"])
            campaign_id = row["campaign_id"]
            self.findings[finding.id] = finding
            self._finding_campaign[finding.id] = campaign_id
            if campaign_id in self.campaigns and finding.id not in self.campaigns[campaign_id].findings:
                self.campaigns[campaign_id].findings.append(finding.id)

        for row in conn.execute("SELECT * FROM repairs ORDER BY created_at ASC").fetchall():
            task = RepairTask.model_validate_json(row["task_json"]) if row["task_json"] else None
            verification = (
                VerificationResult.model_validate_json(row["verification_json"])
                if row["verification_json"]
                else None
            )
            repair = RepairRecord(
                repair_id=row["repair_id"],
                finding_id=row["finding_id"],
                campaign_id=row["campaign_id"],
                status=row["status"],
                provider=row["provider"],
                attempt=row["attempt"],
                max_attempts=row["max_attempts"],
                diff_text=row["diff_text"],
                files_changed=json.loads(row["files_changed_json"]),
                summary=row["summary"],
                error=row["error"],
                baseline_url=row["baseline_url"],
                candidate_url=row["candidate_url"],
                task=task,
                verification=verification,
                created_at=row["created_at"],
            )
            self.repairs[repair.repair_id] = repair

        for row in conn.execute("SELECT * FROM repair_outcomes").fetchall():
            repair = self.repairs.get(row["repair_id"])
            if repair is None:
                continue
            repair.verified = bool(row["verified"])
            repair.verdict = row["verdict"]
            repair.attempts = json.loads(row["attempts_json"] or "[]")

    def _clear(self) -> None:
        self._condition = None
        self._tasks.clear()
        if self._conn_obj is not None:
            try:
                self._conn_obj.close()
            except Exception:
                pass
            self._conn_obj = None
        self._db_path = None
        self._reset_memory_only()

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for hook in list(self._shutdown_hooks):
            try:
                maybe = hook()
                if inspect.isawaitable(maybe):
                    await maybe
            except Exception:
                pass
        self._clear()

    def track(self, task: asyncio.Task[None]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def add_target(self, target: TargetRecord) -> None:
        conn = self._ensure_db()
        self.targets[target.target_id] = target
        conn.execute(
            """
            INSERT OR REPLACE INTO targets (
              target_id, name, description, base_url, control_url,
              requirements_json, modes_json, authorized_source_path, mock, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target.target_id,
                target.name,
                target.description,
                target.base_url,
                target.control_url,
                json.dumps(target.requirements),
                json.dumps(target.modes),
                target.authorized_source_path,
                int(target.mock),
                target.created_at,
            ),
        )
        conn.commit()

    def get_target(self, target_id: str) -> TargetRecord | None:
        self._ensure_db()
        return self.targets.get(target_id)

    def list_targets(self) -> list[TargetRecord]:
        self._ensure_db()
        return list(self.targets.values())

    def _persist_campaign(self, conn: sqlite3.Connection, record: CampaignRecord) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO campaigns (
              campaign_id, target_id, status, intelligence_mode, target_mode,
              repair_mode, mock, base_url, time_budget_s, max_parallel,
              config_json, result_json, error, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.campaign_id,
                record.target_id,
                record.status,
                record.intelligence_mode,
                record.target_mode,
                record.repair_mode,
                int(record.mock),
                record.base_url,
                record.time_budget_s,
                record.max_parallel,
                record.config.model_dump_json(),
                record.result.model_dump_json() if record.result is not None else None,
                record.error,
                record.created_at,
            ),
        )
        conn.commit()

    def add_campaign(self, record: CampaignRecord) -> None:
        conn = self._ensure_db()
        self.campaigns[record.campaign_id] = record
        self.events.setdefault(record.campaign_id, [])
        self._event_ids.setdefault(record.campaign_id, set())
        self._persist_campaign(conn, record)

    def get_campaign(self, campaign_id: str) -> CampaignRecord | None:
        self._ensure_db()
        return self.campaigns.get(campaign_id)

    def is_cancel_requested(self, campaign_id: str) -> bool:
        return campaign_id in self.cancel_requested

    def get_finding(self, finding_id: str) -> Finding | None:
        self._ensure_db()
        return self.findings.get(finding_id)

    def campaign_id_for_finding(self, finding_id: str) -> str | None:
        self._ensure_db()
        return self._finding_campaign.get(finding_id)

    def _remember(self, campaign_id: str, finding: Finding) -> None:
        conn = self._ensure_db()
        self.findings[finding.id] = finding
        self._finding_campaign[finding.id] = campaign_id
        record = self.campaigns.get(campaign_id)
        if record is not None and finding.id not in record.findings:
            record.findings.append(finding.id)
        conn.execute(
            """
            INSERT OR REPLACE INTO findings (
              finding_id, campaign_id, status, severity, body_json
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                finding.id,
                campaign_id,
                finding.status,
                finding.severity,
                finding.model_dump_json(),
            ),
        )
        conn.commit()

    def _append(self, event: CampaignEvent) -> bool:
        conn = self._ensure_db()
        seen = self._event_ids.setdefault(event.campaign_id, set())
        if event.event_id in seen:
            return False
        seen.add(event.event_id)
        self.events.setdefault(event.campaign_id, []).append(event)
        conn.execute(
            """
            INSERT OR IGNORE INTO events (
              event_id, campaign_id, timestamp, type, source,
              test_id, summary, evidence_refs_json, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                event.campaign_id,
                event.timestamp.isoformat(),
                event.type.value,
                event.source,
                event.test_id,
                event.summary,
                json.dumps(event.evidence_refs),
                json.dumps(event.payload) if event.payload is not None else None,
            ),
        )
        conn.commit()
        raw = (event.payload or {}).get("finding")
        if event.type in {EventType.FINDING_SUSPECTED, EventType.FINDING_CONFIRMED} and isinstance(raw, dict):
            self._remember(event.campaign_id, Finding.model_validate(raw))
        return True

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
            if self._append(event):
                condition.notify_all()

    async def append_campaign_event_unchecked(self, event: CampaignEvent) -> None:
        """Append a platform-generated event (e.g. repair/verification) even after campaign completion."""
        condition = self._cond()
        async with condition:
            if self._append(event):
                condition.notify_all()

    async def request_cancel(self, campaign_id: str) -> None:
        condition = self._cond()
        async with condition:
            self.cancel_requested.add(campaign_id)
            condition.notify_all()

    async def mark_cancelled(self, campaign_id: str) -> None:
        condition = self._cond()
        async with condition:
            conn = self._ensure_db()
            record = self.campaigns[campaign_id]
            if record.status in TERMINAL:
                return
            record.status = "cancelled"
            self._persist_campaign(conn, record)
            summary = "[MOCK] Kampagne abgebrochen." if record.mock else "Kampagne abgebrochen."
            self._append(self._platform_event(campaign_id, EventType.CAMPAIGN_CANCELLED, summary, record.mock))
            condition.notify_all()

    async def mark_error(self, campaign_id: str, message: str) -> None:
        condition = self._cond()
        async with condition:
            conn = self._ensure_db()
            record = self.campaigns[campaign_id]
            if record.status in TERMINAL:
                return
            record.status = "error"
            record.error = message
            self._persist_campaign(conn, record)
            self._append(self._platform_event(campaign_id, EventType.CAMPAIGN_ERROR, message, record.mock))
            condition.notify_all()

    async def mark_finished(self, campaign_id: str, result: CampaignResult) -> None:
        condition = self._cond()
        async with condition:
            conn = self._ensure_db()
            if campaign_id in self.cancel_requested:
                record = self.campaigns[campaign_id]
                if record.status not in TERMINAL:
                    record.status = "cancelled"
                    self._persist_campaign(conn, record)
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
            self._persist_campaign(conn, record)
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
        self._ensure_db()
        return list(self.events.get(campaign_id, [])[index:])

    def index_after(self, campaign_id: str, event_id: str) -> int:
        self._ensure_db()
        for index, event in enumerate(self.events.get(campaign_id, [])):
            if event.event_id == event_id:
                return index + 1
        return 0

    def findings_for(self, campaign_id: str) -> list[Finding]:
        self._ensure_db()
        record = self.campaigns[campaign_id]
        return [self.findings[finding_id] for finding_id in record.findings if finding_id in self.findings]

    def save_repair(self, record: RepairRecord) -> None:
        conn = self._ensure_db()
        self.repairs[record.repair_id] = record
        conn.execute(
            """
            INSERT OR REPLACE INTO repairs (
              repair_id, finding_id, campaign_id, status, provider, attempt,
              max_attempts, diff_text, files_changed_json, summary, error,
              baseline_url, candidate_url, task_json, verification_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.repair_id,
                record.finding_id,
                record.campaign_id,
                record.status,
                record.provider,
                record.attempt,
                record.max_attempts,
                record.diff_text,
                json.dumps(record.files_changed),
                record.summary,
                record.error,
                record.baseline_url,
                record.candidate_url,
                record.task.model_dump_json() if record.task is not None else "{}",
                record.verification.model_dump_json() if record.verification is not None else None,
                record.created_at,
            ),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO repair_outcomes (repair_id, verified, verdict, attempts_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                record.repair_id,
                1 if record.verified else 0,
                record.verdict,
                json.dumps(record.attempts, ensure_ascii=False, default=str),
            ),
        )
        conn.commit()

    def get_repair(self, repair_id: str) -> RepairRecord | None:
        self._ensure_db()
        return self.repairs.get(repair_id)

    def repairs_for_campaign(self, campaign_id: str) -> list[RepairRecord]:
        self._ensure_db()
        return [item for item in self.repairs.values() if item.campaign_id == campaign_id]

    def repairs_for_finding(self, finding_id: str) -> list[RepairRecord]:
        self._ensure_db()
        return [item for item in self.repairs.values() if item.finding_id == finding_id]


store = MemoryStore()
