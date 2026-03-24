"""
Async utilities
"""

import asyncio
import functools
from typing import Callable, Any, Optional, TypeVar
from concurrent.futures import ThreadPoolExecutor

T = TypeVar("T")


def run_in_executor(func: Callable[..., T]) -> Callable[..., asyncio.Future]:
    """Decorator to run sync function in executor"""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        loop = asyncio.get_event_loop()
        executor = ThreadPoolExecutor(max_workers=4)
        return await loop.run_in_executor(
            executor, functools.partial(func, *args, **kwargs)
        )

    return wrapper


async def run_with_timeout(coro: Callable, timeout: float, default: Any = None) -> Any:
    """Run coroutine with timeout"""
    try:
        return await asyncio.wait_for(coro(), timeout=timeout)
    except asyncio.TimeoutError:
        return default


async def gather_with_limit(tasks: list, limit: int = 10) -> list:
    """Gather tasks with concurrency limit"""
    semaphore = asyncio.Semaphore(limit)

    async def bounded_task(task):
        async with semaphore:
            return await task

    return await asyncio.gather(*[bounded_task(t) for t in tasks])


def create_task_group(tasks: list) -> list:
    """Create async tasks"""
    return [asyncio.create_task(t) for t in tasks]


async def wait_first(tasks: list, timeout: Optional[float] = None):
    """Wait for first task to complete"""
    done, pending = await asyncio.wait(
        tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
    )
    for task in pending:
        task.cancel()
    return done.pop().result() if done else None
