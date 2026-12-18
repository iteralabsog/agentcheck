"""Campaign and target routes. Repair stays in platform_backend.repair."""

from __future__ import annotations

import os

import asyncio
import re
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from platform_backend.api.harness_routes import grok_detection_summary
from platform_backend.repair.models import RepairOutcomeDetail
from platform_backend.api.schemas import (
    CampaignCreate,
    CampaignView,
    Health,
    RepairDetail,
    TargetCreate,
    TargetView,
)
from platform_backend.campaigns.runner import run_campaign_task
from platform_backend.campaigns.store import CampaignRecord, TargetRecord, store
from platform_backend.events.sse import encode_sse
from platform_backend.repair.providers import detect_provider
from platform_backend.repair.service import repair_to_detail
from platform_backend.settings import get_settings
from shared.schemas.models import CampaignEvent, Finding, TargetConfig

router = APIRouter()

_SAFE_CASE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _view_target(target: TargetRecord) -> TargetView:
    available_modes = ["blind", "spec"]
    if target.authorized_source_path:
        available_modes.append("whitebox")
    return TargetView(
        target_id=target.target_id,
        name=target.name,
        description=target.description,
        base_url=target.base_url,
        control_url=target.control_url,
        requirements=target.requirements,
        modes=target.modes,
        authorized_source_path=target.authorized_source_path,
        mock=target.mock,
        available_modes=available_modes,
        repair_eligible=bool(target.authorized_source_path) and not target.mock,
    )


def _view_campaign(record: CampaignRecord) -> CampaignView:
    target = store.get_target(record.target_id)
    return CampaignView(
        campaign_id=record.campaign_id,
        target_id=record.target_id,
        status=record.status,  # type: ignore[arg-type]
        mock=record.mock,
        intelligence_mode=record.intelligence_mode,
        target_mode=record.target_mode,
        repair_mode=record.repair_mode,
        base_url=record.base_url,
        control_url=target.control_url if target is not None else None,
        authorized_source_path=record.config.authorized_source_path,
        time_budget_s=record.time_budget_s,
        max_parallel=record.max_parallel,
        result=record.result,
        error=record.error,
    )


def _require_campaign(campaign_id: str) -> CampaignRecord:
    record = store.get_campaign(campaign_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Kampagne nicht gefunden.")
    return record


def resolve_base_url(requested: str | None) -> str:
    settings = get_settings()
    if settings.target_mode == "mock":
        return requested or settings.target_base_url
    if settings.target_mode == "real":
        if not requested:
            raise HTTPException(
                status_code=400,
                detail="TARGET_MODE=real verlangt eine explizite base_url. Es gibt keinen Mock-Rückfall.",
            )
        return requested
    raise HTTPException(
        status_code=400,
        detail=f"TARGET_MODE={settings.target_mode!r} ist unbekannt. Es gibt keinen Mock-Rückfall.",
    )


@router.get("/health", response_model=Health, tags=["health"])
async def health() -> Health:
    settings = get_settings()
    ai_execution_mode, grok_state = await grok_detection_summary()
    provider = detect_provider(
        preferred=settings.repair_provider,
        cli_command=settings.repair_cli_command,
        ollama_model=settings.ollama_model,
    )
    return Health(
        status="ok",
        service="platform_backend",
        mock=settings.intelligence_mode == "mock",
        intelligence_mode=settings.intelligence_mode,
        target_mode=settings.target_mode,
        repair_mode=settings.repair_mode,
        max_parallel_tests=settings.max_parallel_tests,
        max_repair_attempts=settings.max_repair_attempts,
        repair_provider=provider.provider,
        repair_provider_available=provider.available,
        database_mode="memory" if settings.db_path == ":memory:" else "sqlite",
        ai_execution_mode=ai_execution_mode,
        grok_state=grok_state,
        demo_target_url=os.environ.get("DEMO_TARGET_URL") or None,
        demo_source_path=os.environ.get("DEMO_SOURCE_PATH") or None,
    )


@router.post("/api/targets", response_model=TargetView, status_code=201, tags=["targets"])
async def create_target(body: TargetCreate) -> TargetView:
    settings = get_settings()
    target_id = body.target_id or str(uuid4())
    if store.get_target(target_id) is not None:
        raise HTTPException(status_code=409, detail="Ziel existiert bereits.")
    target = TargetRecord(
        target_id=target_id,
        name=body.name,
        description=body.description,
        base_url=resolve_base_url(body.base_url),
        control_url=body.control_url,
        requirements=list(body.requirements),
        modes=list(body.modes),
        authorized_source_path=body.authorized_source_path,
        mock=settings.target_mode == "mock",
    )
    store.add_target(target)
    return _view_target(target)


@router.get("/api/targets", response_model=list[TargetView], tags=["targets"])
async def list_targets() -> list[TargetView]:
    return [_view_target(target) for target in store.list_targets()]


@router.get("/api/targets/{target_id}/ledger/{case_id}", tags=["targets"])
async def get_target_ledger(target_id: str, case_id: str) -> JSONResponse:
    if not _SAFE_CASE_ID.match(case_id) or ".." in case_id:
        raise HTTPException(status_code=400, detail="Ungültige case_id.")
    target = store.get_target(target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")
    upstream_base = (target.control_url or target.base_url).rstrip("/")
    url = f"{upstream_base}/ledger/{case_id}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Ledger-Endpunkt nicht erreichbar: {exc}") from exc

    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Ledger-Fall nicht gefunden.")
    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Ledger-Endpunkt antwortete mit HTTP {resp.status_code}.")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Ledger-Endpunkt lieferte kein gültiges JSON.") from exc
    return JSONResponse(content=payload, status_code=200)


@router.post("/api/campaigns", response_model=CampaignView, status_code=202, tags=["campaigns"])
async def create_campaign(body: CampaignCreate) -> CampaignView:
    settings = get_settings()
    if body.target_id:
        target = store.get_target(body.target_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")
    else:
        target = TargetRecord(
            target_id=str(uuid4()),
            name="foundation-mock",
            base_url=resolve_base_url(None),
            requirements=list(body.requirements or ["Beispielanforderung für den Mock-Lauf."]),
            modes=list(body.modes or ["blind"]),
            authorized_source_path=body.authorized_source_path,
            mock=settings.target_mode == "mock",
        )
        store.add_target(target)

    requested = body.max_parallel if body.max_parallel is not None else settings.max_parallel_tests
    max_parallel = min(requested, settings.max_parallel_tests)
    campaign_id = str(uuid4())
    config = TargetConfig(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=target.base_url,
        requirements=list(body.requirements) if body.requirements is not None else list(target.requirements),
        modes=list(body.modes) if body.modes is not None else list(target.modes),
        time_budget_s=body.time_budget_s,
        max_parallel=max_parallel,
        authorized_source_path=(
            body.authorized_source_path
            if body.authorized_source_path is not None
            else target.authorized_source_path
        ),
    )
    record = CampaignRecord(
        campaign_id=campaign_id,
        target_id=target.target_id,
        base_url=target.base_url,
        status="running",
        mock=settings.intelligence_mode == "mock",
        intelligence_mode=settings.intelligence_mode,
        target_mode=settings.target_mode,
        repair_mode=settings.repair_mode,
        time_budget_s=config.time_budget_s,
        max_parallel=config.max_parallel,
        config=config,
    )
    store.add_campaign(record)
    task = asyncio.create_task(run_campaign_task(campaign_id))
    store.track(task)
    return _view_campaign(record)


@router.get("/api/campaigns/{campaign_id}", response_model=CampaignView, tags=["campaigns"])
async def get_campaign(campaign_id: str) -> CampaignView:
    return _view_campaign(_require_campaign(campaign_id))


@router.get("/api/campaigns/{campaign_id}/findings", response_model=list[Finding], tags=["findings"])
async def list_findings(campaign_id: str) -> list[Finding]:
    _require_campaign(campaign_id)
    return store.findings_for(campaign_id)


@router.get("/api/campaigns/{campaign_id}/repairs", response_model=list[RepairOutcomeDetail], tags=["repairs"])
async def list_campaign_repairs(campaign_id: str) -> list[RepairOutcomeDetail]:
    _require_campaign(campaign_id)
    return [repair_to_detail(item) for item in store.repairs_for_campaign(campaign_id)]


@router.get("/api/findings/{finding_id}", response_model=Finding, tags=["findings"])
async def get_finding(finding_id: str) -> Finding:
    finding = store.get_finding(finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Befund nicht gefunden.")
    return finding


@router.post("/api/campaigns/{campaign_id}/cancel", response_model=CampaignView, tags=["campaigns"])
async def cancel_campaign(campaign_id: str) -> CampaignView:
    record = _require_campaign(campaign_id)
    if record.status in {"finished", "cancelled", "error"}:
        raise HTTPException(status_code=409, detail=f"Kampagne ist bereits {record.status}.")
    await store.request_cancel(campaign_id)
    try:
        await store.wait_terminal(campaign_id, timeout=5)
    except TimeoutError:
        record = _require_campaign(campaign_id)
        return _view_campaign(record)
    return _view_campaign(_require_campaign(campaign_id))


@router.get(
    "/api/campaigns/{campaign_id}/events",
    tags=["campaigns"],
    response_model=list[CampaignEvent],
    summary="Ereignisse als SSE oder JSON",
    description=(
        "Standard ist ein SSE-Strom (text/event-stream) aller Ereignisse ab dem Anfang, "
        "damit auch später verbundene Clients die ersten Ereignisse sehen. "
        "view=json liefert die gespeicherte Liste. "
        "Der Header Last-Event-ID setzt den Strom nach diesem Ereignis fort."
    ),
)
async def get_events(
    campaign_id: str,
    request: Request,
    view: Literal["stream", "json"] = Query(
        default="stream",
        description="stream sendet text/event-stream. json sendet die gespeicherte Liste.",
    ),
) -> StreamingResponse | JSONResponse:
    _require_campaign(campaign_id)
    if view == "json":
        payload = [event.model_dump(mode="json") for event in store.events_from(campaign_id)]
        return JSONResponse(payload)
    last_id = request.headers.get("last-event-id")
    start = store.index_after(campaign_id, last_id) if last_id else 0

    async def generate():
        index = start
        while True:
            if await request.is_disconnected():
                return
            batch, terminal = await store.wait_batch(campaign_id, index, timeout=15)
            if batch is None:
                if terminal:
                    return
                yield ": keep-alive\n\n"
                continue
            for event in batch:
                yield encode_sse(event)
                index += 1
            if terminal:
                return

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
