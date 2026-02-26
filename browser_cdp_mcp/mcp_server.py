"""
MCP server that exposes browser automation actions as tools.

Run with:
    python -m browser_cdp_mcp            # stdio transport (default)
    python -m browser_cdp_mcp --sse      # SSE transport on port 8000
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastmcp import FastMCP

from .browser_manager import BrowserManager, TabInfo

logger = logging.getLogger(__name__)

manager = BrowserManager()

mcp = FastMCP(
    name="BrowserCDP",
    instructions=(
        "A persistent Chromium browser you can control. "
        "Launch it once, then open URLs, switch tabs, run JavaScript, "
        "take screenshots, and more. The browser stays alive between calls."
    ),
)


def _tab_to_dict(tab: TabInfo) -> dict[str, Any]:
    return {
        "tab_id": tab.tab_id,
        "url": tab.url,
        "title": tab.title,
        "is_active": tab.is_active,
    }


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool
async def launch_browser(
    headless: Annotated[bool, "Run without a visible window (default True)"] = True,
    viewport_width: Annotated[int, "Browser viewport width in pixels"] = 1280,
    viewport_height: Annotated[int, "Browser viewport height in pixels"] = 720,
) -> str:
    """Launch a persistent Chromium browser and return the CDP WebSocket URL.

    The browser stays alive until you call close_browser.  If it is already
    running the existing CDP URL is returned.
    """
    cdp_url = await manager.launch(
        headless=headless,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
    )
    return json.dumps({"cdp_url": cdp_url, "status": "running"})


@mcp.tool
async def close_browser() -> str:
    """Shut down the browser and release all resources."""
    await manager.close()
    return json.dumps({"status": "closed"})


@mcp.tool
async def get_browser_status() -> str:
    """Return whether the browser is running and its CDP WebSocket URL."""
    info = await manager.get_cdp_endpoint()
    return json.dumps(info)


@mcp.tool
async def open_url(
    url: Annotated[str, "The URL to navigate to"],
    timeout_ms: Annotated[int, "Navigation timeout in milliseconds"] = 30_000,
) -> str:
    """Navigate the active tab to a URL."""
    result = await manager.open_url(url, timeout_ms=timeout_ms)
    return json.dumps(result)


@mcp.tool
async def new_tab(
    url: Annotated[str | None, "Optional URL to open in the new tab"] = None,
) -> str:
    """Open a new browser tab and switch to it."""
    tab = await manager.new_tab(url)
    return json.dumps(_tab_to_dict(tab))


@mcp.tool
async def close_tab(
    tab_id: Annotated[int | None, "Index of the tab to close (defaults to active)"] = None,
) -> str:
    """Close a browser tab."""
    msg = await manager.close_tab(tab_id)
    return json.dumps({"message": msg})


@mcp.tool
async def switch_tab(
    tab_id: Annotated[int, "Index of the tab to switch to"],
) -> str:
    """Switch the active tab by its index."""
    tab = await manager.switch_tab(tab_id)
    return json.dumps(_tab_to_dict(tab))


@mcp.tool
async def list_tabs() -> str:
    """List all open browser tabs with their index, URL, and title."""
    tabs = await manager.list_tabs()
    return json.dumps([_tab_to_dict(t) for t in tabs])


@mcp.tool
async def execute_javascript(
    script: Annotated[str, "JavaScript code to evaluate in the active tab"],
) -> str:
    """Execute JavaScript in the active tab and return the result.

    The script runs via page.evaluate(), so the return value of the last
    expression is captured.  For example: ``document.title`` returns the
    page title.
    """
    result = await manager.execute_javascript(script)
    return json.dumps({"result": result}, default=str)


@mcp.tool
async def get_page_content() -> str:
    """Return the full HTML source of the active tab."""
    result = await manager.get_page_content()
    return json.dumps(result)


@mcp.tool
async def get_page_text() -> str:
    """Return the visible text content of the active tab (no HTML tags)."""
    result = await manager.get_page_text()
    return json.dumps(result)


@mcp.tool
async def screenshot(
    full_page: Annotated[bool, "Capture the entire scrollable page"] = False,
) -> str:
    """Take a screenshot of the active tab and return it as base64 PNG."""
    b64 = await manager.screenshot(full_page=full_page)
    return json.dumps({"base64_png": b64})


@mcp.tool
async def click(
    selector: Annotated[str, "CSS selector of the element to click"],
) -> str:
    """Click the first element matching a CSS selector in the active tab."""
    msg = await manager.click(selector)
    return json.dumps({"message": msg})


@mcp.tool
async def type_text(
    selector: Annotated[str, "CSS selector of the input element"],
    text: Annotated[str, "Text to type into the element"],
) -> str:
    """Clear and type text into an input element."""
    msg = await manager.type_text(selector, text)
    return json.dumps({"message": msg})


@mcp.tool
async def press_key(
    key: Annotated[str, "Key to press (e.g. 'Enter', 'Escape', 'Tab', 'ArrowDown')"],
) -> str:
    """Press a keyboard key in the active tab."""
    msg = await manager.press_key(key)
    return json.dumps({"message": msg})


@mcp.tool
async def scroll(
    direction: Annotated[str, "'up' or 'down'"] = "down",
    amount: Annotated[int, "Pixels to scroll"] = 500,
) -> str:
    """Scroll the active page up or down."""
    msg = await manager.scroll(direction, amount)
    return json.dumps({"message": msg})


@mcp.tool
async def wait_for_selector(
    selector: Annotated[str, "CSS selector to wait for"],
    timeout_ms: Annotated[int, "Maximum wait time in milliseconds"] = 10_000,
) -> str:
    """Wait for an element matching a CSS selector to appear on the page."""
    msg = await manager.wait_for_selector(selector, timeout_ms=timeout_ms)
    return json.dumps({"message": msg})
