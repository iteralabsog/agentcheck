import pytest

from mocks.target.app import reset_state
from platform_backend.campaigns.store import store


@pytest.fixture(autouse=True)
async def clean_foundation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MOCK_STEP_DELAY_S", "0.01")
    # Contract tests never invoke a real Grok CLI.
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    monkeypatch.setenv("INTELLIGENCE_MODE", "mock")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    monkeypatch.setenv("MAX_PARALLEL_TESTS", "3")
    monkeypatch.setenv("TARGET_BASE_URL", "http://127.0.0.1:8001")
    await store.shutdown()
    reset_state()
    yield
    await store.shutdown()
    reset_state()
