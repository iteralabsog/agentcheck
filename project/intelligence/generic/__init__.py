"""Generic testing of arbitrary uploaded agents (``agentcheck-agent://<agent_id>``)."""

from intelligence.generic.registry import AGENT_SCHEME


def is_agent_url(base_url: str) -> bool:
    return base_url.startswith(AGENT_SCHEME)


__all__ = ["AGENT_SCHEME", "is_agent_url"]
