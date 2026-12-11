"""Gateway reliability policy — THIS is the file you edit (Parts B and C).

The frozen gateway (vlab/gateway.py) imports this module and calls the hooks
below on every request. The starter version runs, but it is naive on purpose:
no retry, no circuit breaker, no per-tenant limit, no load shedding. Measure
it first (`make baseline`, `make chaos`), then improve one hook at a time and
measure again. Keep every change you can justify with a number.

Rules: standard library only; do not import from vlab/; keep hook signatures.
"""
from __future__ import annotations

import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",  # degrade instead of failing
    "max_attempts": 2,               # total tries per model: 1 call + 1 retry
    "request_timeout_s": 10.0,       # per provider call
    "max_inflight": 12,              # 6 slots busy + ~6 queued ≈ 0.45 s wait: stays under 800 ms TTFT (C)
    "tenant_rate_per_s": 10.0,       # per tenant: covers a normal 8 req/s tenant + Poisson headroom,
                                     # caps one tenant at ~2/3 of capacity 6/W ≈ 13.5 req/s (C)
    "tenant_burst": 10,              # one second of refill: absorbs arrival clumps (C)
    "breaker_failure_threshold": 5,  # consecutive failures that open the breaker (B)
    "breaker_reset_s": 2.0,          # how long the breaker stays open (B)
}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
BACKOFF_BASE_S = 0.05   # first retry waits U(0, 50 ms)
BACKOFF_CAP_S = 0.25    # no 5xx backoff ever exceeds 250 ms


def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Seconds to wait before retry number `attempt` (1 = first retry).

    `retry_after_s` is the provider's `retry-after` header when it sent a 429,
    else None.

    Full jitter: U(0, min(cap, base * 2**(attempt-1))), drawn from the gateway's
    rng. The cap keeps a 5xx retry well inside the 800 ms TTFT budget. When the
    provider sent retry-after we never come back earlier than it asked. (With
    429 out of RETRYABLE_STATUSES that branch is a guard, not the normal path.)
    """
    ceiling = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** max(0, attempt - 1)))
    delay = rng.uniform(0.0, ceiling)
    if retry_after_s is not None:
        delay = max(delay, float(retry_after_s))
    return delay


# Transient failures only: timeout and upstream 5xx that a second try can
# plausibly clear. Other 4xx (400 bad body, 401/403 auth, 404 model, 422) fail
# identically every time, so retrying them only multiplies load and latency.
# 429 is deliberately NOT retried: the provider's retry-after is >= 1 s, longer
# than the whole 800 ms TTFT budget, so a "rescued" request still misses the SLO
# (measured in REPORT.md B3: results/b-step5-fallback vs results/b-step6-no-retry-429).
RETRYABLE_STATUSES = frozenset({408, 500, 502, 503, 504})


def is_retryable(status: int) -> bool:
    """Which provider statuses are worth retrying? Transient ones only."""
    return status in RETRYABLE_STATUSES


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    """closed -> open after N consecutive failures -> half-open after `reset_s`
    (exactly one probe goes through) -> closed on success / open on failure.

    Gateway contract (vlab/gateway.py): a request calls allow() once when it
    enters a model, then record() after *each* provider call, all on the same
    handler thread. So the probe is identified by the thread that was granted
    it, and while half-open only that thread's record() may close or re-open
    the breaker. Results arriving from requests admitted earlier, or from a
    probe that already decided, never override the probe in flight.

    No timeout hands out a second probe: elapsed time does not prove the first
    probe is over. The only way a new probe is granted while half-open is if the
    probe's thread has exited without reporting (it can no longer call record).
    Every transition happens under one lock.
    """

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_s = float(reset_s)
        self.state = "closed"
        self.failures = 0           # consecutive failures while closed
        self.opened_at = 0.0
        self.probe = None           # threading.Thread holding the half-open probe
        self.lock = threading.Lock()

    def _open(self) -> None:
        self.state = "open"
        self.opened_at = now()
        self.failures = 0
        self.probe = None

    def _grant_probe(self) -> bool:
        self.state = "half-open"
        self.probe = threading.current_thread()
        return True

    def allow(self) -> bool:
        with self.lock:
            if self.state == "closed":
                return True
            if self.state == "open":
                if now() - self.opened_at < self.reset_s:
                    return False
                return self._grant_probe()      # the single probe
            # half-open: a probe is in flight; everyone else is refused.
            if self.probe is not None and not self.probe.is_alive():
                return self._grant_probe()      # probe thread died silently
            return False

    def record(self, success: bool) -> None:
        with self.lock:
            if self.state == "closed":
                if success:
                    self.failures = 0
                else:
                    self.failures += 1
                    if self.failures >= self.failure_threshold:
                        self._open()
                return
            if self.state == "half-open" and threading.current_thread() is self.probe:
                if success:
                    self.state = "closed"   # model answers again
                    self.failures = 0
                    self.probe = None
                else:
                    self._open()            # probe failed: restart the open timer
                return
            # open, or half-open but not the active probe: a late result from a
            # request admitted earlier (or a retry of a probe that already
            # decided). Ignore it; only the current probe decides.


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """Requests-per-second limit for one tenant (the gateway keeps one per tenant).

    Starts full, refills `rate_per_s` tokens per second of monotonic time up to
    `burst`, and takes one token per admitted request. Refill, check and take
    happen under one lock, so concurrent handler threads cannot both spend the
    last token.
    """

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = float(rate_per_s)
        self.burst = float(burst)
        self.tokens = self.burst
        self.ts = time.monotonic()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            t = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (t - self.ts) * self.rate_per_s)
            self.ts = t
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True
            return False


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
SHED_P95_MS = 800.0      # TTFT SLO target: above it the queue is already too long
SHED_FLOOR_INFLIGHT = 6  # main-large decode slots: always admit while a slot is free


def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Called before a request is admitted. Return True to answer 503 now
    (fast failure) instead of queueing a request that will miss the SLO anyway.
    `inflight` = requests currently inside the gateway; `recent_p95_ttft_ms` =
    p95 TTFT of the last ~50 completed requests (None until enough data).

    Hard cap: shed once `max_inflight` requests are already inside, because a
    request queued behind them waits longer than the TTFT budget.
    Latency guard: while recent p95 is over the SLO, tighten the cap to the slot
    count so the queue drains. The floor never drops to zero: requests below it
    are always admitted, finish quickly and refresh the p95 window, so the
    gateway recovers once load falls (recent p95 only updates on completions).
    """
    if inflight >= int(CONFIG["max_inflight"]):
        return True
    if recent_p95_ttft_ms is not None and recent_p95_ttft_ms > SHED_P95_MS:
        return inflight >= SHED_FLOOR_INFLIGHT
    return False


def now() -> float:
    return time.monotonic()
