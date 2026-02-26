"""
Integration tests that call every MCP tool through the FastMCP call_tool()
interface -- the same path an agent uses at runtime.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import pytest_asyncio
from browser_cdp_mcp.mcp_server import mcp, manager


@pytest_asyncio.fixture(autouse=True)
async def _cleanup():
    """Ensure the browser is shut down after every test."""
    yield
    if manager.is_running:
        await manager.close()


def _parse(result) -> dict | list | str:
    """Extract the text payload from a FastMCP CallToolResult and parse JSON."""
    if isinstance(result, str):
        return json.loads(result)
    # FastMCP v3 returns a CallToolResult with .content list of TextContent
    if hasattr(result, "content"):
        text = result.content[0].text
        return json.loads(text)
    if isinstance(result, list):
        text = result[0].text
        return json.loads(text)
    return json.loads(str(result))


# ---------------------------------------------------------------------------
# Lifecycle tools
# ---------------------------------------------------------------------------

async def test_launch_browser():
    result = await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(result)
    assert data["status"] == "running"
    assert data["cdp_url"].startswith("ws://")


async def test_launch_browser_idempotent():
    r1 = _parse(await mcp.call_tool("launch_browser", {"headless": True}))
    r2 = _parse(await mcp.call_tool("launch_browser", {"headless": True}))
    assert r1["cdp_url"] == r2["cdp_url"]


async def test_get_browser_status_before_launch():
    data = _parse(await mcp.call_tool("get_browser_status", {}))
    assert data["is_running"] is False
    assert data["cdp_url"] is None


async def test_get_browser_status_after_launch():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool("get_browser_status", {}))
    assert data["is_running"] is True
    assert data["cdp_url"] is not None
    assert data["tab_count"] >= 1


async def test_close_browser():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool("close_browser", {}))
    assert data["status"] == "closed"
    status = _parse(await mcp.call_tool("get_browser_status", {}))
    assert status["is_running"] is False


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------

async def test_open_url():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool("open_url", {"url": "https://example.com"}))
    assert "example.com" in data["url"]
    assert data["title"]
    assert data["status"] == "200"


async def test_open_url_with_timeout():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool(
        "open_url", {"url": "https://example.com", "timeout_ms": 15000}
    ))
    assert data["status"] == "200"


# ---------------------------------------------------------------------------
# Tab management
# ---------------------------------------------------------------------------

async def test_new_tab_blank():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool("new_tab", {}))
    assert data["is_active"] is True
    assert data["tab_id"] >= 1


async def test_new_tab_with_url():
    await mcp.call_tool("launch_browser", {"headless": True})
    data = _parse(await mcp.call_tool("new_tab", {"url": "https://example.org"}))
    assert "example.org" in data["url"]
    assert data["is_active"] is True


async def test_list_tabs():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    await mcp.call_tool("new_tab", {"url": "https://example.org"})
    tabs = _parse(await mcp.call_tool("list_tabs", {}))
    assert isinstance(tabs, list)
    assert len(tabs) >= 2
    urls = [t["url"] for t in tabs]
    assert any("example.com" in u for u in urls)
    assert any("example.org" in u for u in urls)
    active = [t for t in tabs if t["is_active"]]
    assert len(active) == 1


async def test_switch_tab():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    await mcp.call_tool("new_tab", {"url": "https://example.org"})
    data = _parse(await mcp.call_tool("switch_tab", {"tab_id": 0}))
    assert data["tab_id"] == 0
    assert data["is_active"] is True
    assert "example.com" in data["url"]


async def test_close_tab_by_id():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("new_tab", {"url": "https://example.com"})
    tabs_before = _parse(await mcp.call_tool("list_tabs", {}))
    data = _parse(await mcp.call_tool("close_tab", {"tab_id": 0}))
    assert "Closed" in data["message"]
    tabs_after = _parse(await mcp.call_tool("list_tabs", {}))
    assert len(tabs_after) < len(tabs_before)


async def test_close_active_tab():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("new_tab", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("close_tab", {}))
    assert "Closed" in data["message"]


# ---------------------------------------------------------------------------
# JavaScript execution
# ---------------------------------------------------------------------------

async def test_execute_javascript_simple():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("execute_javascript", {"script": "1 + 2"}))
    assert data["result"] == 3


async def test_execute_javascript_dom():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool(
        "execute_javascript", {"script": "document.title"}
    ))
    assert "Example" in data["result"]


async def test_execute_javascript_complex():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool(
        "execute_javascript",
        {"script": "Array.from(document.querySelectorAll('h1')).map(e => e.textContent)"},
    ))
    assert isinstance(data["result"], list)
    assert len(data["result"]) >= 1


# ---------------------------------------------------------------------------
# Page content
# ---------------------------------------------------------------------------

async def test_get_page_content():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("get_page_content", {}))
    assert "<html" in data["html"].lower()
    assert "example.com" in data["url"]


async def test_get_page_text():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("get_page_text", {}))
    assert "Example Domain" in data["text"]


# ---------------------------------------------------------------------------
# Screenshot
# ---------------------------------------------------------------------------

async def test_screenshot_default():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("screenshot", {}))
    assert "base64_png" in data
    assert len(data["base64_png"]) > 100


async def test_screenshot_full_page():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("screenshot", {"full_page": True}))
    assert len(data["base64_png"]) > 100


# ---------------------------------------------------------------------------
# Interaction tools
# ---------------------------------------------------------------------------

async def test_click():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("click", {"selector": "a"}))
    assert "Clicked" in data["message"]


async def test_type_text():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://www.google.com"})
    data = _parse(await mcp.call_tool(
        "type_text", {"selector": "textarea[name='q'], input[name='q']", "text": "playwright"}
    ))
    assert "Typed" in data["message"]


async def test_press_key():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("press_key", {"key": "Tab"}))
    assert "Pressed" in data["message"]


async def test_scroll_down():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("scroll", {"direction": "down", "amount": 300}))
    assert "down" in data["message"]


async def test_scroll_up():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool("scroll", {"direction": "up", "amount": 200}))
    assert "up" in data["message"]


async def test_wait_for_selector():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    data = _parse(await mcp.call_tool(
        "wait_for_selector", {"selector": "h1", "timeout_ms": 5000}
    ))
    assert "found" in data["message"]


async def test_wait_for_selector_timeout():
    await mcp.call_tool("launch_browser", {"headless": True})
    await mcp.call_tool("open_url", {"url": "https://example.com"})
    with pytest.raises(Exception):
        await mcp.call_tool(
            "wait_for_selector", {"selector": "#nonexistent-xyz", "timeout_ms": 1000}
        )


# ---------------------------------------------------------------------------
# End-to-end agent workflow simulation
# ---------------------------------------------------------------------------

async def test_full_agent_workflow():
    """Simulate a realistic agent session: launch -> navigate -> interact -> close."""
    # Launch
    launch = _parse(await mcp.call_tool("launch_browser", {"headless": True}))
    assert launch["status"] == "running"
    cdp_url = launch["cdp_url"]
    assert cdp_url.startswith("ws://")

    # Navigate
    nav = _parse(await mcp.call_tool("open_url", {"url": "https://example.com"}))
    assert nav["status"] == "200"

    # Read title via JS
    js = _parse(await mcp.call_tool("execute_javascript", {"script": "document.title"}))
    assert "Example" in js["result"]

    # Get visible text
    text = _parse(await mcp.call_tool("get_page_text", {}))
    assert "Example Domain" in text["text"]

    # Open a second tab
    tab2 = _parse(await mcp.call_tool("new_tab", {"url": "https://example.org"}))
    assert tab2["is_active"] is True

    # List tabs -- should have 2
    tabs = _parse(await mcp.call_tool("list_tabs", {}))
    assert len(tabs) == 2

    # Switch back to first tab
    switched = _parse(await mcp.call_tool("switch_tab", {"tab_id": 0}))
    assert "example.com" in switched["url"]

    # Take a screenshot
    ss = _parse(await mcp.call_tool("screenshot", {}))
    assert len(ss["base64_png"]) > 100

    # Get full HTML
    html = _parse(await mcp.call_tool("get_page_content", {}))
    assert "<h1>" in html["html"].lower()

    # Scroll
    scroll_result = _parse(await mcp.call_tool("scroll", {"direction": "down", "amount": 100}))
    assert "down" in scroll_result["message"]

    # Click the link on example.com
    click_result = _parse(await mcp.call_tool("click", {"selector": "a"}))
    assert "Clicked" in click_result["message"]

    # Close second tab
    close_tab_result = _parse(await mcp.call_tool("close_tab", {"tab_id": 1}))
    assert "Closed" in close_tab_result["message"]

    # Verify only 1 tab left
    tabs = _parse(await mcp.call_tool("list_tabs", {}))
    assert len(tabs) == 1

    # Status should still be running
    status = _parse(await mcp.call_tool("get_browser_status", {}))
    assert status["is_running"] is True

    # Close browser
    closed = _parse(await mcp.call_tool("close_browser", {}))
    assert closed["status"] == "closed"

    # Verify stopped
    status = _parse(await mcp.call_tool("get_browser_status", {}))
    assert status["is_running"] is False


# ---------------------------------------------------------------------------
# CDP URL connectivity test
# ---------------------------------------------------------------------------

async def test_cdp_url_is_connectable():
    """Verify the returned CDP WebSocket URL actually accepts connections."""
    import websockets

    launch = _parse(await mcp.call_tool("launch_browser", {"headless": True}))
    cdp_url = launch["cdp_url"]

    async with websockets.connect(cdp_url) as ws:
        # Send a CDP command directly over the WebSocket
        import json as _json
        await ws.send(_json.dumps({
            "id": 1,
            "method": "Browser.getVersion",
            "params": {},
        }))
        response = _json.loads(await ws.recv())
        assert response["id"] == 1
        assert "result" in response
        assert "Chrome" in response["result"]["product"]
