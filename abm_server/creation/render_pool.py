"""Resident Chromium pool for card rendering.

Launching Chromium per export is the dominant cost once several users render
at once. The pool keeps a bounded number of pages alive, recycles them after a
configurable number of renders, and degrades to a clear 503 when Playwright is
not installed.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from typing import Any

from ..errors import ApiError

DEFAULT_CONCURRENCY = 4
DEFAULT_MAX_RENDERS = 100


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


class ChromiumRenderPool:
    def __init__(
        self,
        *,
        concurrency: int | None = None,
        max_renders_per_page: int = DEFAULT_MAX_RENDERS,
        no_sandbox: bool = False,
    ) -> None:
        self.concurrency = max(
            1, int(concurrency or _env_int("ABM_RENDER_CONCURRENCY", DEFAULT_CONCURRENCY))
        )
        self.max_renders_per_page = max(1, int(max_renders_per_page))
        self.no_sandbox = no_sandbox
        self._slots = asyncio.Semaphore(self.concurrency)
        self._playwright: Any = None
        self._browser: Any = None
        self._pages: list[Any] = []
        self._renders = 0
        self._lock = asyncio.Lock()
        self._closed = False
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    @property
    def renders(self) -> int:
        return self._renders

    @property
    def page_count(self) -> int:
        return len(self._pages)

    def _ensure_loop(self) -> None:
        """Rebind primitives when the pool is reused across event loops."""

        loop = asyncio.get_running_loop()
        if self._loop is loop:
            return
        # Semaphores and locks bind to the loop that first awaits them. Dropping
        # the old pages is safe here: their loop is already gone, so closing
        # them would raise. A fresh pool state avoids "bound to a different
        # event loop" failures in tests and dev reloads.
        self._loop = loop
        self._slots = asyncio.Semaphore(self.concurrency)
        self._lock = asyncio.Lock()
        self._pages = []
        self._renders = 0
        self._browser = None
        self._playwright = None
        self._closed = False

    async def _ensure_browser(self) -> Any:
        if self._browser is not None:
            return self._browser
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ApiError(
                503,
                "ABM_CREATION_RENDER_UNAVAILABLE",
                "Card rendering needs the optional render extras (playwright).",
                retryable=False,
                action="contact_admin",
            ) from exc
        self._playwright = await async_playwright().start()
        args = ["--no-sandbox"] if self.no_sandbox else []
        self._browser = await self._playwright.chromium.launch(headless=True, args=args)
        return self._browser

    async def _acquire_page(self) -> Any:
        async with self._lock:
            if self._closed:
                raise ApiError(
                    503,
                    "ABM_CREATION_RENDER_UNAVAILABLE",
                    "The render pool is closed.",
                    retryable=True,
                )
            browser = await self._ensure_browser()
            while self._pages:
                page, uses = self._pages.pop()
                if page.is_closed() or uses >= self.max_renders_per_page:
                    with contextlib.suppress(Exception):
                        await page.close()
                    continue
                self._pages.append((page, uses))
                return page
            return await browser.new_page()

    async def _release_page(self, page: Any, *, failed: bool = False) -> None:
        async with self._lock:
            if self._closed or failed or page.is_closed():
                with contextlib.suppress(Exception):
                    await page.close()
                return
            uses = 0
            for existing, count in self._pages:
                if existing is page:
                    uses = count
                    break
            uses += 1
            if uses >= self.max_renders_per_page:
                with contextlib.suppress(Exception):
                    await page.close()
                return
            self._pages = [(item, count) for item, count in self._pages if item is not page]
            self._pages.append((page, uses))

    async def render(
        self,
        html: str,
        *,
        width: int = 1080,
        height: int = 1440,
    ) -> list[bytes]:
        self._ensure_loop()
        async with self._slots:
            page = await self._acquire_page()
            failed = False
            try:
                await page.set_viewport_size({"width": int(width), "height": int(height)})
                await page.set_content(html, wait_until="load")
                await page.wait_for_function(
                    "window.__ABM_CARDS_READY__ === true", timeout=15000
                )
                count = await page.locator(".card").count()
                shots: list[bytes] = []
                for index in range(count):
                    element = page.locator(".card").nth(index)
                    shots.append(await element.screenshot(type="png"))
                self._renders += 1
                return shots
            except ApiError:
                failed = True
                raise
            except Exception as exc:  # noqa: BLE001
                failed = True
                raise ApiError(
                    503,
                    "ABM_CREATION_RENDER_UNAVAILABLE",
                    f"Card rendering failed: {exc}",
                    retryable=True,
                    action="retry",
                ) from exc
            finally:
                await self._release_page(page, failed=failed)

    async def aclose(self) -> None:
        async with self._lock:
            self._closed = True
            pages, self._pages = self._pages, []
        for page, _ in pages:
            with contextlib.suppress(Exception):
                await page.close()
        if self._browser is not None:
            with contextlib.suppress(Exception):
                await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            with contextlib.suppress(Exception):
                await self._playwright.stop()
            self._playwright = None


_POOLS: dict[tuple[int, bool, int], ChromiumRenderPool] = {}


def get_render_pool(
    *,
    no_sandbox: bool = False,
    concurrency: int | None = None,
) -> ChromiumRenderPool:
    loop = asyncio.get_running_loop()
    size = max(1, int(concurrency or _env_int("ABM_RENDER_CONCURRENCY", DEFAULT_CONCURRENCY)))
    key = (id(loop), bool(no_sandbox), size)
    pool = _POOLS.get(key)
    if pool is None:
        pool = ChromiumRenderPool(concurrency=size, no_sandbox=no_sandbox)
        _POOLS[key] = pool
    return pool


async def close_render_pools() -> None:
    for pool in list(_POOLS.values()):
        await pool.aclose()
    _POOLS.clear()


async def close_render_pool() -> None:
    """Lifespan-friendly alias kept for a single default pool."""

    await close_render_pools()


__all__ = [
    "ChromiumRenderPool",
    "DEFAULT_CONCURRENCY",
    "DEFAULT_MAX_RENDERS",
    "close_render_pool",
    "close_render_pools",
    "get_render_pool",
]
