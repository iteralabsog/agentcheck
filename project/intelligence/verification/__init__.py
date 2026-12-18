"""Independent verification.

``verify`` compares two targets. ``freeze_suite`` and ``load_suite`` keep the
scenario definitions for that comparison, including hidden scenarios.
"""

from intelligence.verification.service import verify
from intelligence.verification.suite import freeze_suite, load_suite

__all__ = ["verify", "freeze_suite", "load_suite"]
