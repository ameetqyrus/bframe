"""
Manages a persistent Playwright Chromium browser instance with CDP access.

The browser is launched once and stays alive. Callers interact with it through
high-level helpers (open URL, switch tab, run JS, etc.) while the underlying
CDP WebSocket endpoint remains available for direct low-level access.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import socket
from dataclasses import dataclass
from typing import Any

import httpx
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

logger = logging.getLogger(__name__)


@dataclass
class TabInfo:
    """Lightweight snapshot of a browser tab."""

    tab_id: int
    url: str
    title: str
    is_active: bool


class BrowserManager:
    """Singleton-style manager for a long-lived Chromium browser."""

    def __init__(self) -> None:
        self._playwright: Any | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._active_page_index: int = 0
        self._pages: list[Page] = []
        self._cdp_url: str | None = None
        self._cdp_port: int | None = None
        self._lock = asyncio.Lock()
        self._headless: bool = True
        self._extra_args: list[str] = []

    @property
    def is_running(self) -> bool:
        return self._browser is not None and self._browser.is_connected()

    @property
    def cdp_url(self) -> str | None:
        return self._cdp_url

    @staticmethod
    def _free_port() -> int:
        """Find a free TCP port for the CDP remote-debugging endpoint."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    async def launch(
        self,
        headless: bool = True,
        extra_args: list[str] | None = None,
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> str:
        """Launch the browser and return the CDP WebSocket URL."""
        async with self._lock:
            if self.is_running:
                assert self._cdp_url is not None
                return self._cdp_url

            self._headless = headless
            self._extra_args = extra_args or []
            self._cdp_port = self._free_port()
            self._playwright = await async_playwright().start()

            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
                f"--remote-debugging-port={self._cdp_port}",
                *self._extra_args,
            ]

            self._browser = await self._playwright.chromium.launch(
                headless=headless,
                args=launch_args,
            )

            self._context = await self._browser.new_context(
                viewport={"width": viewport_width, "height": viewport_height},
                java_script_enabled=True,
            )

            page = await self._context.new_page()
            self._pages = [page]
            self._active_page_index = 0

            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"http://127.0.0.1:{self._cdp_port}/json/version"
                )
                self._cdp_url = resp.json()["webSocketDebuggerUrl"]

            logger.info("Browser launched – CDP URL: %s", self._cdp_url)
            return self._cdp_url

    async def close(self) -> None:
        """Shut down the browser and clean up resources."""
        async with self._lock:
            if self._context:
                await self._context.close()
                self._context = None
            if self._browser:
                await self._browser.close()
                self._browser = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
            self._pages = []
            self._active_page_index = 0
            self._cdp_url = None
            self._cdp_port = None
            logger.info("Browser closed.")

    def _ensure_running(self) -> None:
        if not self.is_running:
            raise RuntimeError("Browser is not running. Call launch() first.")

    @property
    def active_page(self) -> Page:
        self._ensure_running()
        return self._pages[self._active_page_index]

    async def _sync_pages(self) -> None:
        """Re-sync internal page list with the browser context."""
        if self._context is None:
            return
        self._pages = self._context.pages
        if self._active_page_index >= len(self._pages):
            self._active_page_index = max(0, len(self._pages) - 1)

    # ---- High-level actions ---------------------------------------------------

    async def open_url(self, url: str, timeout_ms: int = 30_000) -> dict[str, str]:
        """Navigate the active tab to *url*."""
        self._ensure_running()
        page = self.active_page
        response = await page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
        status = str(response.status) if response else "unknown"
        return {"url": page.url, "title": await page.title(), "status": status}

    async def new_tab(self, url: str | None = None) -> TabInfo:
        """Open a new tab (optionally navigating to *url*) and switch to it."""
        self._ensure_running()
        assert self._context is not None
        page = await self._context.new_page()
        if url:
            await page.goto(url, wait_until="domcontentloaded")
        await self._sync_pages()
        self._active_page_index = self._pages.index(page)
        return TabInfo(
            tab_id=self._active_page_index,
            url=page.url,
            title=await page.title(),
            is_active=True,
        )

    async def close_tab(self, tab_id: int | None = None) -> str:
        """Close a tab by index (defaults to active tab)."""
        self._ensure_running()
        idx = tab_id if tab_id is not None else self._active_page_index
        if idx < 0 or idx >= len(self._pages):
            raise IndexError(f"Tab index {idx} out of range (0-{len(self._pages) - 1})")
        page = self._pages[idx]
        url = page.url
        await page.close()
        await self._sync_pages()
        if not self._pages:
            assert self._context is not None
            new_page = await self._context.new_page()
            self._pages = [new_page]
            self._active_page_index = 0
        return f"Closed tab {idx} ({url})"

    async def switch_tab(self, tab_id: int) -> TabInfo:
        """Switch the active tab by index."""
        self._ensure_running()
        await self._sync_pages()
        if tab_id < 0 or tab_id >= len(self._pages):
            raise IndexError(f"Tab index {tab_id} out of range (0-{len(self._pages) - 1})")
        self._active_page_index = tab_id
        page = self._pages[tab_id]
        await page.bring_to_front()
        return TabInfo(
            tab_id=tab_id,
            url=page.url,
            title=await page.title(),
            is_active=True,
        )

    async def list_tabs(self) -> list[TabInfo]:
        """Return info about every open tab."""
        self._ensure_running()
        await self._sync_pages()
        tabs: list[TabInfo] = []
        for i, page in enumerate(self._pages):
            tabs.append(
                TabInfo(
                    tab_id=i,
                    url=page.url,
                    title=await page.title(),
                    is_active=(i == self._active_page_index),
                )
            )
        return tabs

    async def execute_javascript(self, script: str) -> Any:
        """Run arbitrary JavaScript in the active tab and return the result."""
        self._ensure_running()
        page = self.active_page
        return await page.evaluate(script)

    async def get_page_content(self) -> dict[str, str]:
        """Return the HTML content, URL and title of the active tab."""
        self._ensure_running()
        page = self.active_page
        content = await page.content()
        return {
            "url": page.url,
            "title": await page.title(),
            "html": content,
        }

    async def get_page_text(self) -> dict[str, str]:
        """Return the visible text content of the active tab."""
        self._ensure_running()
        page = self.active_page
        text = await page.inner_text("body")
        return {
            "url": page.url,
            "title": await page.title(),
            "text": text,
        }

    async def screenshot(self, full_page: bool = False) -> str:
        """Take a PNG screenshot and return it as a base64-encoded string."""
        self._ensure_running()
        page = self.active_page
        raw = await page.screenshot(full_page=full_page, type="png")
        return base64.b64encode(raw).decode("ascii")

    async def click(self, selector: str) -> str:
        """Click the first element matching *selector*."""
        self._ensure_running()
        page = self.active_page
        await page.click(selector)
        return f"Clicked '{selector}'"

    async def type_text(self, selector: str, text: str, delay_ms: int = 50) -> str:
        """Type *text* into the element matching *selector*."""
        self._ensure_running()
        page = self.active_page
        await page.fill(selector, text)
        return f"Typed into '{selector}'"

    async def press_key(self, key: str) -> str:
        """Press a keyboard key (e.g. 'Enter', 'Escape', 'Tab')."""
        self._ensure_running()
        page = self.active_page
        await page.keyboard.press(key)
        return f"Pressed '{key}'"

    async def scroll(self, direction: str = "down", amount: int = 500) -> str:
        """Scroll the active page up or down by *amount* pixels."""
        self._ensure_running()
        page = self.active_page
        delta = amount if direction == "down" else -amount
        await page.evaluate(f"window.scrollBy(0, {delta})")
        return f"Scrolled {direction} by {amount}px"

    async def wait_for_selector(self, selector: str, timeout_ms: int = 10_000) -> str:
        """Wait for an element matching *selector* to appear."""
        self._ensure_running()
        page = self.active_page
        await page.wait_for_selector(selector, timeout=timeout_ms)
        return f"Element '{selector}' found"

    async def get_cdp_endpoint(self) -> dict[str, Any]:
        """Return the CDP WebSocket endpoint and browser status."""
        return {
            "is_running": self.is_running,
            "cdp_url": self._cdp_url,
            "tab_count": len(self._pages) if self._pages else 0,
        }
