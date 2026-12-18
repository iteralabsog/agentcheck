"""AgentCheck platform. Intelligence is imported in-process. Repair stays unimplemented."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from platform_backend.api.agent_routes import router as agent_router
from platform_backend.api.harness_routes import router as harness_router
from platform_backend.api.routes import router as api_router
from platform_backend.repair.routes import router as repair_router

app = FastAPI(
    title="AgentCheck Platform",
    version="0.1.0",
    description=(
        "Gemeinsame Basis. INTELLIGENCE_MODE=mock startet die gekennzeichnete Simulation. "
        "INTELLIGENCE_MODE=real ruft die noch nicht implementierte Intelligence auf und "
        "fällt nicht auf den Mock zurück. Reparaturrouten antworten mit HTTP 501."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(harness_router)
app.include_router(agent_router)
app.include_router(repair_router)
