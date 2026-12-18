"""Bounded parallelism for Grok Build processes (GROK_MAX_CONCURRENT)."""

from __future__ import annotations

import asyncio
import weakref

_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]]" = (
    weakref.WeakKeyDictionary()
)


def slot(limit: int) -> asyncio.Semaphore:
    """One process-wide semaphore per event loop, resized when the limit changes."""

    loop = asyncio.get_running_loop()
    current = _SEMAPHORES.get(loop)
    if current is None or current[0] != limit:
        current = (limit, asyncio.Semaphore(limit))
        _SEMAPHORES[loop] = current
    return current[1]


async def gather_bounded(coros, limit: int):
    """Run coroutines with at most ``limit`` in flight; results keep input order."""

    gate = asyncio.Semaphore(max(1, limit))

    async def one(coro):
        async with gate:
            return await coro

    return await asyncio.gather(*(one(c) for c in coros))
