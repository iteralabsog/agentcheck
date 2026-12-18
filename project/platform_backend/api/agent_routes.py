"""Upload, analyse and target arbitrary agents.

POST /api/agents/upload            raw ZIP (application/zip|octet-stream, X-Filename) or JSON folder
POST /api/agents/{id}/analyze      AgentProfile (Grok Build, heuristic fallback)
GET  /api/agents/{id}              {"agent": upload info, "profile": AgentProfile|null}
GET  /api/agents                   list of {"agent", "profile"}
POST /api/agents/{id}/target       TargetView (base_url agentcheck-agent://<id>)

Env values given for a target stay in process memory only; they are never
persisted, returned or logged.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from intelligence.generic import registry
from intelligence.generic.analyze import analyze_agent, heuristic_profile
from platform_backend.agents.upload import MAX_BODY, UploadError, extract_folder, extract_zip
from platform_backend.api.routes import create_target
from platform_backend.api.schemas import TargetCreate, TargetView

router = APIRouter(prefix="/api/agents", tags=["agents"])

_PUBLIC_KEYS = ("agent_id", "name", "file_count", "total_bytes", "source_path", "warnings")


class AgentTargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    requirements: list[str] = Field(default_factory=list)
    modes: list[str] = Field(default_factory=list)


def _public(meta: dict[str, Any]) -> dict[str, Any]:
    return {key: meta[key] for key in _PUBLIC_KEYS if key in meta}


def _require(agent_id: str) -> dict[str, Any]:
    if not registry.valid_agent_id(agent_id):
        raise HTTPException(status_code=400, detail="Ungültige agent_id.")
    meta = registry.load_meta(agent_id)
    if meta is None or not registry.source_dir(agent_id).is_dir():
        raise HTTPException(status_code=404, detail="Agent nicht gefunden.")
    return meta


def _profile_json(agent_id: str) -> dict[str, Any] | None:
    profile = registry.load_profile(agent_id)
    return profile.model_dump(mode="json") if profile is not None else None


@router.post("/upload", status_code=201)
async def upload_agent(request: Request) -> JSONResponse:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY:
        raise HTTPException(status_code=413, detail="Upload größer als 100 MB.")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status_code=413, detail="Upload größer als 100 MB.")
    ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    try:
        if ctype == "application/json":
            try:
                data = json.loads(body or b"{}")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Ungültiges JSON.") from exc
            if not isinstance(data, dict):
                raise HTTPException(status_code=400, detail="JSON-Objekt mit 'name' und 'files' erwartet.")
            meta = await asyncio.to_thread(extract_folder, data.get("name"), data.get("files"))
        elif ctype in ("application/zip", "application/octet-stream", "application/x-zip-compressed", ""):
            meta = await asyncio.to_thread(extract_zip, body, request.headers.get("x-filename"))
        else:
            raise HTTPException(
                status_code=415,
                detail="Erwartet application/zip (mit X-Filename) oder application/json mit Dateiliste.",
            )
    except UploadError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return JSONResponse(_public(meta), status_code=201)


@router.get("")
async def list_agents() -> list[dict[str, Any]]:
    return [{"agent": _public(meta), "profile": _profile_json(meta["agent_id"])} for meta in registry.list_meta()]


@router.get("/{agent_id}")
async def get_agent(agent_id: str) -> dict[str, Any]:
    meta = _require(agent_id)
    return {"agent": _public(meta), "profile": _profile_json(agent_id)}


@router.post("/{agent_id}/analyze")
async def analyze(agent_id: str) -> dict[str, Any]:
    meta = _require(agent_id)
    profile = await analyze_agent(agent_id, str(meta.get("name") or agent_id), registry.source_dir(agent_id))
    registry.save_profile(profile)
    return profile.model_dump(mode="json")


@router.post("/{agent_id}/target", response_model=TargetView, status_code=201)
async def create_agent_target(agent_id: str, body: AgentTargetCreate) -> TargetView:
    meta = _require(agent_id)
    profile = registry.load_profile(agent_id)
    if profile is None:
        profile = await asyncio.to_thread(
            heuristic_profile, agent_id, str(meta.get("name") or agent_id), registry.source_dir(agent_id)
        )
        registry.save_profile(profile)
    modes = list(body.modes) or (["blind", "spec", "whitebox"] if body.requirements else ["blind", "whitebox"])
    view = await create_target(
        TargetCreate(
            name=body.name or profile.name,
            description=profile.summary[:500],
            base_url=f"{registry.AGENT_SCHEME}{agent_id}",
            requirements=list(body.requirements),
            modes=modes,
            authorized_source_path=str(registry.source_dir(agent_id)),
        )
    )
    env = {str(k): str(v) for k, v in body.env.items() if str(k).strip() and v is not None and str(v) != ""}
    registry.set_env(view.target_id, env)
    return view
