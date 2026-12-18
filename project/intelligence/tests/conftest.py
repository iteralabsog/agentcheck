"""Isolate suite storage and in-process transports between module tests."""

import pytest

from intelligence.verification.runner import clear_transports
from intelligence.verification.suite import reset_suites


@pytest.fixture(autouse=True)
def _fresh_verification_state():
    reset_suites()
    clear_transports()
    yield
    reset_suites()
    clear_transports()
