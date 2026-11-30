"""Finite provider I/O budgets, shared across adapters."""
import math
import os


def request_budget():
    timeout=float(os.getenv("LLM_TIMEOUT_SECONDS","30"))
    retries=int(os.getenv("LLM_MAX_RETRIES","1"))
    if not math.isfinite(timeout) or timeout<=0 or retries<0:
        raise ValueError("LLM_TIMEOUT_SECONDS must be finite and positive; LLM_MAX_RETRIES must be nonnegative")
    return timeout,retries
