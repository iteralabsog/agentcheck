"""Reserved repair API. Every route returns HTTP 501."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from platform_backend.api.schemas import VerifyRequest
from platform_backend.settings import get_settings
from shared.schemas.models import RepairTask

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
    "/api/repairs",
    status_code=501,
    summary="Reparatur reservieren",
    description="Nimmt einen RepairTask an und antwortet mit 501. Es entsteht kein Patch.",
)
def create_repair(body: RepairTask) -> JSONResponse:
    del body
    return _not_implemented("POST /api/repairs")


@router.get(
    "/api/repairs/{repair_id}",
    status_code=501,
    summary="Reparaturstatus reservieren",
)
def get_repair(repair_id: str) -> JSONResponse:
    del repair_id
    return _not_implemented("GET /api/repairs/{id}")


@router.get(
    "/api/repairs/{repair_id}/diff",
    status_code=501,
    summary="Diff reservieren",
)
def get_repair_diff(repair_id: str) -> JSONResponse:
    del repair_id
    return _not_implemented("GET /api/repairs/{id}/diff")


@router.post(
    "/api/repairs/{repair_id}/verify",
    status_code=501,
    summary="Verifikation reservieren",
    description="Dokumentiert den späteren Aufruf von intelligence.verify und antwortet mit 501.",
)
def verify_repair(repair_id: str, body: VerifyRequest) -> JSONResponse:
    del repair_id, body
    return _not_implemented("POST /api/repairs/{id}/verify")
