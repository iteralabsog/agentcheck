"""Real intelligence entrypoints.

``run_campaign`` drives discovery, scenarios, and findings.
``verify`` stays the separate comparison entrypoint.
"""

from intelligence.orchestration.campaign import run_campaign
from intelligence.verification.service import verify

__all__ = ["run_campaign", "verify"]
