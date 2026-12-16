"""Fixed-window rate limiter kept in memory.

On Vercel each warm function instance keeps its own counts, so this is a best-effort guard
against bursts from one visitor, not a global quota. The model provider's own quota is the
real ceiling for the chat.
"""

import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request, status


@dataclass(frozen=True)
class Rule:
    limit: int
    window_seconds: float


class RateLimiter:
    def __init__(self, rules: list[Rule], now: Callable[[], float] = time.monotonic, max_keys: int = 5000):
        self.rules = rules
        self.now = now
        self.max_keys = max_keys  # oldest keys are dropped, so memory stays bounded
        self.hits: OrderedDict[str, list[list[float]]] = OrderedDict()

    def check(self, key: str) -> int | None:
        """Counts a request. Returns None when allowed, else seconds until it would be."""
        now = self.now()
        windows = self.hits.get(key) or [[now, 0] for _ in self.rules]
        for window, rule in zip(windows, self.rules, strict=True):
            if now - window[0] >= rule.window_seconds:
                window[0], window[1] = now, 0

        blocked = [
            window[0] + rule.window_seconds - now
            for window, rule in zip(windows, self.rules, strict=True)
            if window[1] >= rule.limit
        ]
        if blocked:
            return max(1, math.ceil(max(blocked)))

        for window in windows:
            window[1] += 1
        self.hits.pop(key, None)
        self.hits[key] = windows
        if len(self.hits) > self.max_keys:
            self.hits.popitem(last=False)
        return None

    def enforce(
        self, key: str, message: str = "You're going a bit fast. Please wait a moment and try again."
    ):
        retry_after = self.check(key)
        if retry_after is not None:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, message, headers={"Retry-After": str(retry_after)}
            )


def client_key(request: Request) -> str:
    """The visitor's IP. Vercel sets x-forwarded-for itself, so its first entry is trusted."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")
