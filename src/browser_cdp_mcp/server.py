"""MCP server exposing persistent Playwright browser actions."""

from __future__ import annotations

import atexit
import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import os
from typing import Any

from .manager import BrowserManager, DEFAULT_CDP_PORT

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # pragma: no cover - compatibility path
    from fastmcp import FastMCP  # type: ignore[no-redef]


mcp = FastMCP("browser-cdp-framework")


class BrowserRuntime:
    """Run sync Playwright manager calls on one dedicated thread."""

    def __init__(self) -> None:
        self._manager = BrowserManager()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser-cdp-mcp")
        self._shutdown = False

    async def invoke(self, method_name: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        if self._shutdown:
            raise RuntimeError("Browser runtime is shut down.")

        method = getattr(self._manager, method_name)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, partial(method, *args, **kwargs))

    def shutdown(self) -> None:
        if self._shutdown:
            return
        self._shutdown = True
        try:
            future = self._executor.submit(self._manager.close_browser)
            future.result(timeout=10)
        except Exception:
            pass
        self._executor.shutdown(wait=True, cancel_futures=False)


browser_runtime = BrowserRuntime()


def _success(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **payload}


def _failure(exc: Exception) -> dict[str, Any]:
    return {
        "ok": False,
        "error": str(exc),
        "error_type": exc.__class__.__name__,
    }


async def _invoke(method_name: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return _success(await browser_runtime.invoke(method_name, *args, **kwargs))
    except Exception as exc:  # pragma: no cover - runtime safety for MCP tooling
        return _failure(exc)


@mcp.tool()
async def browser_status() -> dict[str, Any]:
    """Get browser, CDP, and tab status."""
    return await _invoke("status")


@mcp.tool()
async def launch_browser(
    headless: bool = True,
    cdp_port: int = DEFAULT_CDP_PORT,
    channel: str | None = None,
    slow_mo_ms: int = 0,
) -> dict[str, Any]:
    """Launch Chromium and keep it alive in this server process."""
    return await _invoke(
        "launch_browser",
        headless=headless,
        cdp_port=cdp_port,
        channel=channel,
        slow_mo_ms=slow_mo_ms,
    )


@mcp.tool()
async def connect_browser(cdp_url: str) -> dict[str, Any]:
    """Connect to an existing Chromium instance via CDP HTTP URL."""
    return await _invoke("connect_browser", cdp_url)


@mcp.tool()
async def create_tab(url: str = "about:blank") -> dict[str, Any]:
    """Create a new tab and optionally navigate to a URL."""
    return await _invoke("create_tab", url)


@mcp.tool()
async def open_url(
    url: str,
    tab_id: str | None = None,
    new_tab: bool = False,
    wait_until: str = "load",
    timeout_ms: int = 30_000,
) -> dict[str, Any]:
    """Open a URL in the active tab, specific tab, or a new tab."""
    return await _invoke(
        "open_url",
        url,
        tab_id=tab_id,
        new_tab=new_tab,
        wait_until=wait_until,
        timeout_ms=timeout_ms,
    )


@mcp.tool()
async def list_tabs() -> dict[str, Any]:
    """List all tabs for the connected browser."""
    return await _invoke("list_tabs")


@mcp.tool()
async def switch_tab(tab_id: str) -> dict[str, Any]:
    """Switch active tab by tab_id."""
    return await _invoke("switch_tab", tab_id)


@mcp.tool()
async def execute_javascript(
    script: str,
    tab_id: str | None = None,
    arg: Any = None,
) -> dict[str, Any]:
    """Execute JavaScript in a tab and return the result."""
    return await _invoke("execute_javascript", script, tab_id=tab_id, arg=arg)


@mcp.tool()
async def capture_screenshot(
    output_path: str,
    tab_id: str | None = None,
    full_page: bool = True,
    image_type: str = "png",
    quality: int | None = None,
    omit_background: bool = False,
) -> dict[str, Any]:
    """Capture a screenshot for a tab and save it to disk."""
    return await _invoke(
        "capture_screenshot",
        output_path,
        tab_id=tab_id,
        full_page=full_page,
        image_type=image_type,
        quality=quality,
        omit_background=omit_background,
    )


@mcp.tool()
async def close_tab(tab_id: str | None = None) -> dict[str, Any]:
    """Close one tab by id or the active tab."""
    return await _invoke("close_tab", tab_id)


@mcp.tool()
async def close_browser() -> dict[str, Any]:
    """Close browser and release Playwright resources."""
    return await _invoke("close_browser")


def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    try:
        mcp.run(transport=transport)
    except TypeError:  # pragma: no cover - older FastMCP interface fallback
        mcp.run()


@atexit.register
def _cleanup() -> None:
    browser_runtime.shutdown()


if __name__ == "__main__":
    main()
