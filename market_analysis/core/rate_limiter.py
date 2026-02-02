import asyncio
import time


class AsyncRateLimiter:
    """Per-exchange async rate limiter using token bucket."""

    def __init__(self, rate: float):
        """
        Args:
            rate: Maximum requests per second.
        """
        self._rate = rate
        self._min_interval = 1.0 / rate
        self._last_request: float = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a request slot is available."""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request
            if elapsed < self._min_interval:
                wait_time = self._min_interval - elapsed
                await asyncio.sleep(wait_time)
            self._last_request = time.monotonic()
