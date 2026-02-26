# Browser CDP MCP Framework

A persistent Chromium browser you can control through **MCP (Model Context Protocol) tools** -- built with **Playwright** and **Python**.

Launch the browser once, connect to it via CDP, and let any MCP-compatible agent open URLs, switch tabs, execute JavaScript, take screenshots, and more.

## Features

| Tool | Description |
|---|---|
| `launch_browser` | Start a persistent Chromium instance (headless or headed) |
| `close_browser` | Shut down the browser and free resources |
| `get_browser_status` | Check if the browser is running and get the CDP URL |
| `open_url` | Navigate the active tab to a URL |
| `new_tab` | Open a new tab (optionally with a URL) |
| `close_tab` | Close a tab by index |
| `switch_tab` | Switch the active tab |
| `list_tabs` | List all open tabs |
| `execute_javascript` | Run arbitrary JS in the active tab |
| `get_page_content` | Get the full HTML of the active tab |
| `get_page_text` | Get the visible text of the active tab |
| `screenshot` | Take a PNG screenshot (base64) |
| `click` | Click an element by CSS selector |
| `type_text` | Type text into an input element |
| `press_key` | Press a keyboard key |
| `scroll` | Scroll the page up or down |
| `wait_for_selector` | Wait for an element to appear |

## Quick Start

### 1. Install

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Run (stdio transport -- for Claude Desktop, Cursor, etc.)

```bash
python -m browser_cdp_mcp
```

### 3. Run (SSE transport -- for network agents)

```bash
python -m browser_cdp_mcp --transport sse --port 8000
```

## Claude Desktop Configuration

Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "browser": {
      "command": "python",
      "args": ["-m", "browser_cdp_mcp"]
    }
  }
}
```

## Cursor Configuration

Add to your `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "browser": {
      "command": "python",
      "args": ["-m", "browser_cdp_mcp"]
    }
  }
}
```

## Architecture

```
browser_cdp_mcp/
├── __init__.py          # Package metadata
├── __main__.py          # CLI entry point
├── browser_manager.py   # Core Playwright/CDP browser lifecycle
└── mcp_server.py        # MCP tool definitions (FastMCP)
```

- **`BrowserManager`** -- singleton that owns the Chromium process. It launches the browser, keeps it alive, and exposes high-level async helpers (open URL, run JS, screenshot, ...).
- **`mcp_server.py`** -- thin layer that registers each `BrowserManager` action as a FastMCP `@mcp.tool`, handles JSON serialization, and starts the server.

### CDP Access

After calling `launch_browser`, the response includes a `cdp_url` (WebSocket endpoint). You can connect any CDP client to this URL for low-level protocol access while the MCP tools continue to work on the same browser instance.

## Example Session

```
Agent: launch_browser(headless=true)
→ {"cdp_url": "ws://127.0.0.1:43211/...", "status": "running"}

Agent: open_url(url="https://example.com")
→ {"url": "https://example.com/", "title": "Example Domain", "status": "200"}

Agent: execute_javascript(script="document.title")
→ {"result": "Example Domain"}

Agent: new_tab(url="https://github.com")
→ {"tab_id": 1, "url": "https://github.com/", "title": "GitHub", "is_active": true}

Agent: list_tabs()
→ [{"tab_id": 0, ...}, {"tab_id": 1, ..., "is_active": true}]

Agent: screenshot(full_page=false)
→ {"base64_png": "iVBOR..."}

Agent: close_browser()
→ {"status": "closed"}
```

## Requirements

- Python >= 3.10
- Playwright (with Chromium browser installed)
- FastMCP >= 2.0

## License

MIT
