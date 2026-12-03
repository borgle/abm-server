from __future__ import annotations

import asyncio

from abm_server.creation.render_pool import ChromiumRenderPool


class FakeElement:
    async def screenshot(self, **kwargs):
        return b"png"


class FakeLocator:
    async def count(self) -> int:
        return 1

    def nth(self, index: int) -> FakeElement:
        return FakeElement()


class FakePage:
    def __init__(self) -> None:
        self.closed = False
        self.html = ""

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True

    async def set_viewport_size(self, size) -> None:
        self.size = size

    async def set_content(self, html: str, **kwargs) -> None:
        self.html = html

    async def wait_for_function(self, script: str, **kwargs) -> None:
        return None

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator()


class FakeBrowser:
    def __init__(self) -> None:
        self.pages: list[FakePage] = []

    async def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page


def test_pool_reuses_and_recycles_pages() -> None:
    pool = ChromiumRenderPool(concurrency=1, max_renders_per_page=2)
    browser = FakeBrowser()

    async def fake_ensure() -> FakeBrowser:
        return browser

    pool._ensure_browser = fake_ensure  # type: ignore[method-assign]

    async def run() -> None:
        for _ in range(3):
            assert await pool.render("<html></html>", width=100, height=100) == [b"png"]
        assert pool.page_count == 1
        assert len(browser.pages) == 2  # recycled after two renders

    asyncio.run(run())


def test_pool_closed_rejects_render() -> None:
    pool = ChromiumRenderPool(concurrency=1)

    async def run() -> None:
        await pool.aclose()
        try:
            await pool.render("<html></html>", width=100, height=100)
        except Exception as exc:  # ApiError
            assert getattr(exc, "status_code", None) == 503
        else:  # pragma: no cover
            raise AssertionError("expected failure")

    asyncio.run(run())


class TrackingPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.active = 0
        self.max_active = 0

    async def set_content(self, html: str, **kwargs) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.01)
        self.html = html
        self.active -= 1


class TrackingBrowser(FakeBrowser):
    async def new_page(self) -> TrackingPage:
        page = TrackingPage()
        self.pages.append(page)
        return page


def test_pool_never_hands_out_the_same_page_concurrently() -> None:
    pool = ChromiumRenderPool(concurrency=2, max_renders_per_page=10)
    browser = TrackingBrowser()

    async def fake_ensure() -> TrackingBrowser:
        return browser

    pool._ensure_browser = fake_ensure  # type: ignore[method-assign]

    async def run() -> list[bytes]:
        return await asyncio.gather(
            pool.render("<html>a</html>", width=100, height=100),
            pool.render("<html>b</html>", width=100, height=100),
            pool.render("<html>c</html>", width=100, height=100),
        )

    asyncio.run(run())
    assert len(browser.pages) == 2
    assert all(page.max_active <= 1 for page in browser.pages)
    assert pool.page_count == 2


def test_pool_recycles_at_max_renders_under_concurrency() -> None:
    pool = ChromiumRenderPool(concurrency=2, max_renders_per_page=1)
    browser = TrackingBrowser()

    async def fake_ensure() -> TrackingBrowser:
        return browser

    pool._ensure_browser = fake_ensure  # type: ignore[method-assign]

    async def run() -> None:
        await asyncio.gather(
            pool.render("<html>a</html>", width=100, height=100),
            pool.render("<html>b</html>", width=100, height=100),
        )

    asyncio.run(run())
    assert len(browser.pages) == 2
    assert all(page.closed for page in browser.pages)
    assert pool.page_count == 0
