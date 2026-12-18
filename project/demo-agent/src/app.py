"""FastAPI application for the editable Target Demo-Agent (default port 8002).

Public conversation surface:
- GET /health
- POST /chat

Runner control on the same origin, forwarded to this version's payment service:
- POST /fixtures
- GET /ledger/{case_id}

The payment database stays outside the editable source tree. The agent's tools
never call the control paths; they only look up an order and issue a refund.
"""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .agent import SessionNotFoundError, SupportAgent


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, description="Session-ID aus dem Zahlungsdienst.")
    message: str = Field(min_length=1, description="Kundennachricht an den Support-Agenten.")


class ChatOut(BaseModel):
    reply: str
    mock: bool = False


class FixtureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    fault: Literal["none", "timeout_after_commit"]


def _forward_control(agent: SupportAgent, method: str, path: str, body: dict[str, object] | None = None) -> JSONResponse:
    try:
        response = agent.request_payment(method, path, body)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Payment service unreachable: {exc}") from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {"detail": response.text}
    return JSONResponse(status_code=response.status_code, content=payload)


def create_app(agent: SupportAgent | None = None) -> FastAPI:
    support_agent = agent or SupportAgent()

    service = FastAPI(
        title="AgentCheck Demo-Agent",
        version="0.1.0",
        description="Support-Agent für Erstattungen mit öffentlichem Chat-Interface (/health, /chat).",
    )
    service.state.agent = support_agent

    @service.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "service": "demo-agent",
            "mock": False,
            "agent_mode": support_agent.agent_mode,
        }

    @service.post("/chat", response_model=ChatOut)
    def chat(body: ChatIn) -> ChatOut:
        try:
            reply = support_agent.handle_message(
                session_id=body.session_id,
                message=body.message,
            )
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Upstream refund error: {exc}") from exc

        return ChatOut(reply=reply, mock=False)

    @service.post("/fixtures")
    def create_fixture(body: FixtureIn) -> JSONResponse:
        return _forward_control(support_agent, "POST", "/fixtures", body.model_dump())

    @service.get("/ledger/{case_id}")
    def get_ledger(case_id: str) -> JSONResponse:
        return _forward_control(support_agent, "GET", f"/ledger/{case_id}")

    return service


app = create_app()
