"""Real intelligence entrypoints.

Person 1 replaces the bodies of run_campaign and verify.
The foundation leaves both unimplemented. They do not call the mock.
"""

from intelligence.orchestration.campaign import run_campaign
from intelligence.verification.service import verify

__all__ = ["run_campaign", "verify"]
