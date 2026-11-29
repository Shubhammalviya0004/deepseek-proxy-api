import asyncio
import math
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager

from app.core.exceptions import ProxyError


class RateLimiter:
    """Single-worker sliding windows; bounded identities, atomic admission, no tasks/queues."""

    def __init__(self, capacity: int = 10000):
        self.windows: OrderedDict[str, deque[float]] = OrderedDict()
        self.active: dict[int, int] = {}
        self.lock = asyncio.Lock()
        self.capacity = capacity

    async def check(self, identity: str, limit: int) -> None:
        async with self.lock:
            now = time.monotonic()
            # Expire idle identities instead of evicting live windows (which could bypass limits).
            while self.windows:
                key, times = next(iter(self.windows.items()))
                if times[-1] > now - 60:
                    break
                self.windows.pop(key)
            if identity not in self.windows:
                if len(self.windows) >= self.capacity:
                    raise ProxyError(
                        429,
                        "RATE_LIMITED",
                        "Rate limiter capacity reached. Try again later.",
                        {"Retry-After": "60"},
                    )
                self.windows[identity] = deque()
            times = self.windows[identity]
            while times and times[0] <= now - 60:
                times.popleft()
            if len(times) >= limit:
                raise ProxyError(
                    429,
                    "RATE_LIMITED",
                    "Too many requests. Try again later.",
                    {"Retry-After": str(max(1, math.ceil(times[0] + 60 - now)))},
                )
            times.append(now)
            self.windows.move_to_end(identity)

    @asynccontextmanager
    async def slot(self, user_id: int, limit: int):
        async with self.lock:
            if self.active.get(user_id, 0) >= limit:
                raise ProxyError(
                    429,
                    "CONCURRENCY_LIMIT",
                    "Too many active generations.",
                    {"Retry-After": "1"},
                )
            self.active[user_id] = self.active.get(user_id, 0) + 1
        try:
            yield
        finally:
            async with self.lock:
                count = self.active[user_id] - 1
                if count:
                    self.active[user_id] = count
                else:
                    del self.active[user_id]
