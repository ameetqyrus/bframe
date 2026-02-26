"""Integration test for MCP stdio transport against this server."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from urllib.parse import quote

import anyio
from mcp import ClientSession, StdioServerParameters, stdio_client


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _result_payload(call_result: object) -> dict:
    structured = getattr(call_result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    for block in getattr(call_result, "content", []):
        block_type = getattr(block, "type", None)
        if block_type != "text":
            continue
        text = getattr(block, "text", "")
        if not isinstance(text, str):
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload

    raise AssertionError("Expected structured JSON payload in tool result.")


async def _exercise_server_over_stdio() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    server_params = StdioServerParameters(
        command="python3",
        args=["-m", "browser_cdp_mcp"],
        cwd=str(repo_root),
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            listed = await session.list_tools()
            names = {tool.name for tool in listed.tools}
            expected_tools = {
                "browser_status",
                "launch_browser",
                "connect_browser",
                "create_tab",
                "open_url",
                "list_tabs",
                "switch_tab",
                "execute_javascript",
                "close_tab",
                "close_browser",
            }
            assert expected_tools.issubset(names)

            cdp_port = _pick_free_port()
            launch = await session.call_tool(
                "launch_browser",
                {"headless": True, "cdp_port": cdp_port},
            )
            launch_payload = _result_payload(launch)
            assert launch_payload["ok"] is True
            assert launch_payload["browser_running"] is True
            assert launch_payload["cdp_http_url"] == f"http://127.0.0.1:{cdp_port}"

            url_one = "data:text/html," + quote("<title>MCP A</title><h1 id='greet'>Hello</h1>")
            first_nav = await session.call_tool("open_url", {"url": url_one, "new_tab": True})
            first_payload = _result_payload(first_nav)
            assert first_payload["ok"] is True
            first_tab_id = first_payload["tab"]["tab_id"]

            js_one = await session.call_tool(
                "execute_javascript",
                {"tab_id": first_tab_id, "script": "() => ({title: document.title, h1: document.querySelector('#greet')?.textContent})"},
            )
            js_payload = _result_payload(js_one)
            assert js_payload["ok"] is True
            assert js_payload["result"]["title"] == "MCP A"
            assert js_payload["result"]["h1"] == "Hello"

            url_two = "data:text/html," + quote("<title>MCP B</title><p>Second tab</p>")
            second_tab = await session.call_tool("create_tab", {"url": url_two})
            second_payload = _result_payload(second_tab)
            assert second_payload["ok"] is True
            second_tab_id = second_payload["tab"]["tab_id"]

            listed_tabs = await session.call_tool("list_tabs")
            list_payload = _result_payload(listed_tabs)
            assert list_payload["ok"] is True
            assert list_payload["tab_count"] >= 2

            switched = await session.call_tool("switch_tab", {"tab_id": first_tab_id})
            switched_payload = _result_payload(switched)
            assert switched_payload["ok"] is True
            assert switched_payload["active_tab_id"] == first_tab_id

            closed_tab = await session.call_tool("close_tab", {"tab_id": second_tab_id})
            closed_payload = _result_payload(closed_tab)
            assert closed_payload["ok"] is True
            assert closed_payload["closed_tab_id"] == second_tab_id

            closed_browser = await session.call_tool("close_browser")
            close_payload = _result_payload(closed_browser)
            assert close_payload["ok"] is True
            assert close_payload["browser_running"] is False


def test_mcp_stdio_roundtrip_tooling() -> None:
    """Spawn server over stdio and verify MCP browser tools end-to-end."""
    anyio.run(_exercise_server_over_stdio)
