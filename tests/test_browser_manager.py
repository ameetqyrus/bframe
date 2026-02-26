"""Smoke tests for BrowserManager."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import pytest_asyncio
from browser_cdp_mcp.browser_manager import BrowserManager


@pytest_asyncio.fixture
async def browser():
    mgr = BrowserManager()
    yield mgr
    if mgr.is_running:
        await mgr.close()


async def test_launch_and_close(browser: BrowserManager):
    cdp_url = await browser.launch(headless=True)
    assert cdp_url.startswith("ws://")
    assert browser.is_running
    await browser.close()
    assert not browser.is_running


async def test_launch_idempotent(browser: BrowserManager):
    url1 = await browser.launch(headless=True)
    url2 = await browser.launch(headless=True)
    assert url1 == url2


async def test_open_url(browser: BrowserManager):
    await browser.launch(headless=True)
    result = await browser.open_url("https://example.com")
    assert "example.com" in result["url"]
    assert result["title"] != ""


async def test_execute_javascript(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    title = await browser.execute_javascript("document.title")
    assert "Example" in title


async def test_new_tab_and_list(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    tab = await browser.new_tab("https://example.org")
    assert tab.is_active
    tabs = await browser.list_tabs()
    assert len(tabs) >= 2


async def test_switch_tab(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    await browser.new_tab("https://example.org")
    tab = await browser.switch_tab(0)
    assert tab.tab_id == 0
    assert tab.is_active


async def test_close_tab(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.new_tab("https://example.com")
    tabs_before = await browser.list_tabs()
    await browser.close_tab(0)
    tabs_after = await browser.list_tabs()
    assert len(tabs_after) < len(tabs_before)


async def test_screenshot(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    b64 = await browser.screenshot()
    assert len(b64) > 100


async def test_get_page_content(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    content = await browser.get_page_content()
    assert "<html" in content["html"].lower()


async def test_get_page_text(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    text_info = await browser.get_page_text()
    assert "Example" in text_info["text"]


async def test_scroll(browser: BrowserManager):
    await browser.launch(headless=True)
    await browser.open_url("https://example.com")
    result = await browser.scroll("down", 300)
    assert "down" in result


async def test_get_cdp_endpoint(browser: BrowserManager):
    info = await browser.get_cdp_endpoint()
    assert info["is_running"] is False

    await browser.launch(headless=True)
    info = await browser.get_cdp_endpoint()
    assert info["is_running"] is True
    assert info["cdp_url"] is not None
