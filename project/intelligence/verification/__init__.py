"""Independent verification.

``verify`` compares two targets with the scenario runner.
``freeze_suite`` and ``load_suite`` keep one suite, including hidden scenarios,
in this process.
"""

from intelligence.verification.service import verify
from intelligence.verification.suite import freeze_suite, load_suite

__all__ = ["verify", "freeze_suite", "load_suite"]
