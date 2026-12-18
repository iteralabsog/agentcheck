"""Repair API routes. Returns HTTP 501 when REPAIR_MODE=disabled."""

from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from platform_backend.api.schemas import RepairDiffView, VerifyRequest
from platform_backend.repair.models import RepairOutcomeDetail
from platform_backend.repair.service import (
    execute_repair,
    get_repair_detail,
    get_repair_diff,
    prepare_repair_task,
    verify_repair_candidate,
)
from platform_backend.settings import get_settings
from shared.schemas.models import RepairTask, VerificationResult

router = APIRouter(tags=["repairs"])


def _not_implemented(action: str) -> JSONResponse:
    settings = get_settings()
    return JSONResponse(
        status_code=501,
        content={
            "status": "not_implemented",
            "repair_mode": settings.repair_mode,
            "detail": (
                f"{action} ist nicht implementiert. "
                "Die Basis führt keine Reparatur aus und liefert keinen Diff."
            ),
            "mock_success": False,
        },
    )


@router.post(
    "/api/repairs/prepare/{finding_id}",
    response_model=RepairTask,
    summary="Bereinigten RepairTask vorbereiten",
    description="Erzeugt einen bereinigten RepairTask ohne Geheimnisse für einen bestätigten Befund.",
)
async def prepare_repair(finding_id: str) -> RepairTask:
    return prepare_repair_task(finding_id)


@router.post(
    "/api/repairs",
    response_model=RepairOutcomeDetail,
    summary="Reparatur ausführen oder reservieren",
    description=(
        "Bei REPAIR_MODE=disabled antwortet die Route mit HTTP 501. "
        "Bei REPAIR_MODE=enabled erzeugt Grok Build den Patch isoliert in einer Sandbox-Kopie; "
        "danach wird der Kandidat unabhängig verifiziert. status=succeeded bedeutet nur 'Patch erzeugt', "
        "verified=true nur Verifikationsurteil 'passed'."
    ),
)
async def create_repair(
    body: RepairTask,
    campaign_id: str | None = Query(default=None, description="Optionale Kampagnen-ID für Ereignisprotokollierung."),
) -> RepairOutcomeDetail | JSONResponse:
    if get_settings().repair_mode != "enabled":
        return _not_implemented("POST /api/repairs")
    return await execute_repair(body, campaign_id=campaign_id)


@router.get(
    "/api/repairs/{repair_id}",
    response_model=RepairOutcomeDetail,
    summary="Reparaturstatus abrufen",
)
async def get_repair(repair_id: str) -> RepairOutcomeDetail | JSONResponse:
    if get_settings().repair_mode != "enabled":
        return _not_implemented("GET /api/repairs/{id}")
    return get_repair_detail(repair_id)


@router.get(
    "/api/repairs/{repair_id}/diff",
    response_model=RepairDiffView,
    summary="Unified Diff der Reparatur abrufen",
)
async def get_repair_diff_route(repair_id: str) -> RepairDiffView | JSONResponse:
    if get_settings().repair_mode != "enabled":
        return _not_implemented("GET /api/repairs/{id}/diff")
    return get_repair_diff(repair_id)


@router.post(
    "/api/repairs/{repair_id}/verify",
    response_model=VerificationResult,
    summary="Kandidaten gegen Baseline verifizieren",
    description="Ruft intelligence.verify auf und speichert das Urteil unverändert.",
)
async def verify_repair(repair_id: str, body: VerifyRequest) -> VerificationResult | JSONResponse:
    if get_settings().repair_mode != "enabled":
        return _not_implemented("POST /api/repairs/{id}/verify")
    return await verify_repair_candidate(repair_id, body)
