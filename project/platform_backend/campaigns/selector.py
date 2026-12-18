"""Pick an intelligence implementation. Unknown modes do not fall back to mock."""

from types import ModuleType


def resolve_intelligence(mode: str) -> ModuleType:
    if mode == "mock":
        import mocks.intelligence as module

        return module
    if mode == "real":
        import intelligence as module

        return module
    raise RuntimeError(
        f"INTELLIGENCE_MODE={mode!r} ist unbekannt. Es gibt keinen Mock-Rückfall."
    )
