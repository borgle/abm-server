from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic


class KeyedLockPool:
    def __init__(self) -> None:
        self._guard = asyncio.Lock()
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._refs: dict[str, int] = defaultdict(int)

    @asynccontextmanager
    async def hold(self, key: str) -> AsyncIterator[None]:
        async with self._guard:
            lock = self._locks[key]
            self._refs[key] += 1
        try:
            async with lock:
                yield
        finally:
            async with self._guard:
                self._refs[key] -= 1
                if self._refs[key] <= 0:
                    self._refs.pop(key, None)
                    if not lock.locked():
                        self._locks.pop(key, None)


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._guard = asyncio.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> int:
        """Record a hit and return retry-after seconds, or zero when allowed."""
        now = monotonic()
        cutoff = now - window_seconds
        async with self._guard:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return max(1, int(window_seconds - (now - bucket[0])) + 1)
            bucket.append(now)
            if len(self._hits) > 256:
                stale = [
                    name for name, hits in self._hits.items() if not hits or hits[-1] <= cutoff
                ]
                for name in stale:
                    self._hits.pop(name, None)
            return 0
