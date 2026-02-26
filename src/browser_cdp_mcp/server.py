"""MCP server exposing persistent Playwright browser actions."""

from __future__ import annotations

import atexit
import os
from typing import Any

from .manager import BrowserManager, DEFAULT_CDP_PORT

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # pragma: no cover - compatibility path
    from fastmcp import FastMCP  # type: ignore[no-redef]


mcp = FastMCP("browser-cdp-framework")
browser_manager = BrowserManager()


def _success(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **payload}


def _failure(exc: Exception) -> dict[str, Any]:
    return {
        "ok": False,
        "error": str(exc),
        "error_type": exc.__class__.__name__,
    }


@mcp.tool()
def browser_status() -> dict[str, Any]:
    """Get browser, CDP, and tab status."""
    try:
        return _success(browser_manager.status())
    except Exception as exc:  # pragma: no cover - runtime safety for MCP tooling
        return _failure(exc)


@mcp.tool()
def launch_browser(
    headless: bool = True,
    cdp_port: int = DEFAULT_CDP_PORT,
    channel: str | None = None,
    slow_mo_ms: int = 0,
) -> dict[str, Any]:
    """Launch Chromium and keep it alive in this server process."""
    try:
        return _success(
            browser_manager.launch_browser(
                headless=headless,
                cdp_port=cdp_port,
                channel=channel,
                slow_mo_ms=slow_mo_ms,
            )
        )
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def connect_browser(cdp_url: str) -> dict[str, Any]:
    """Connect to an existing Chromium instance via CDP HTTP URL."""
    try:
        return _success(browser_manager.connect_browser(cdp_url))
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def create_tab(url: str = "about:blank") -> dict[str, Any]:
    """Create a new tab and optionally navigate to a URL."""
    try:
        return _success(browser_manager.create_tab(url))
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def open_url(
    url: str,
    tab_id: str | None = None,
    new_tab: bool = False,
    wait_until: str = "load",
    timeout_ms: int = 30_000,
) -> dict[str, Any]:
    """Open a URL in the active tab, specific tab, or a new tab."""
    try:
        return _success(
            browser_manager.open_url(
                url,
                tab_id=tab_id,
                new_tab=new_tab,
                wait_until=wait_until,
                timeout_ms=timeout_ms,
            )
        )
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def list_tabs() -> dict[str, Any]:
    """List all tabs for the connected browser."""
    try:
        return _success(browser_manager.list_tabs())
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def switch_tab(tab_id: str) -> dict[str, Any]:
    """Switch active tab by tab_id."""
    try:
        return _success(browser_manager.switch_tab(tab_id))
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def execute_javascript(
    script: str,
    tab_id: str | None = None,
    arg: Any = None,
) -> dict[str, Any]:
    """Execute JavaScript in a tab and return the result."""
    try:
        return _success(browser_manager.execute_javascript(script, tab_id=tab_id, arg=arg))
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def close_tab(tab_id: str | None = None) -> dict[str, Any]:
    """Close one tab by id or the active tab."""
    try:
        return _success(browser_manager.close_tab(tab_id))
    except Exception as exc:
        return _failure(exc)


@mcp.tool()
def close_browser() -> dict[str, Any]:
    """Close browser and release Playwright resources."""
    try:
        return _success(browser_manager.close_browser())
    except Exception as exc:
        return _failure(exc)


def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    try:
        mcp.run(transport=transport)
    except TypeError:  # pragma: no cover - older FastMCP interface fallback
        mcp.run()


@atexit.register
def _cleanup() -> None:
    try:
        browser_manager.close_browser()
    except Exception:
        pass


if __name__ == "__main__":
    main()
