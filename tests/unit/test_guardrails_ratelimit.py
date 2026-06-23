import pytest

from sage.guardrails import ratelimit


@pytest.fixture(autouse=True)
def fresh_buckets():
    ratelimit.reset()
    yield
    ratelimit.reset()


def test_allows_within_burst():
    ratelimit.configure("test", rate_per_min=60, burst=5)
    for _ in range(5):
        allowed, _ = ratelimit.acquire("test")
        assert allowed


def test_blocks_after_burst_exhausted():
    ratelimit.configure("test", rate_per_min=60, burst=5)
    for _ in range(5):
        ratelimit.acquire("test")
    allowed, retry_after = ratelimit.acquire("test")
    assert not allowed
    assert retry_after > 0


def test_separate_scopes_independent():
    ratelimit.configure("scope-a", rate_per_min=60, burst=2)
    ratelimit.configure("scope-b", rate_per_min=60, burst=2)
    assert ratelimit.acquire("scope-a")[0]
    assert ratelimit.acquire("scope-a")[0]
    assert not ratelimit.acquire("scope-a")[0]
    # scope-b should still be full
    assert ratelimit.acquire("scope-b")[0]
    assert ratelimit.acquire("scope-b")[0]


def test_default_scope_uses_default_config():
    """No explicit configure() — first acquire creates with defaults (30/min, burst 10)."""
    for _ in range(10):
        allowed, _ = ratelimit.acquire()
        assert allowed
    allowed, retry_after = ratelimit.acquire()
    assert not allowed
    # 30/min = 0.5/s; deficit of 1 token → ~2s retry
    assert 1.0 <= retry_after <= 3.0
