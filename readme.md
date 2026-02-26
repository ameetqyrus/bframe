## Browser CDP MCP Framework (Python + Playwright)

This project gives you a **persistent browser control framework** that can be used by an agent over MCP.

You can:

- launch Chromium with a CDP endpoint
- connect to an existing browser via CDP URL
- keep the browser running across multiple tool calls
- open URLs, create/switch/close tabs
- execute JavaScript on the active or selected tab

---

## Why this design

- **Persistent process**: browser state lives inside the MCP server process.
- **CDP support**: every launched browser exposes CDP (`http://127.0.0.1:<port>`).
- **Agent-friendly API**: each action is an MCP tool with JSON responses.

---

## Project structure

```text
src/browser_cdp_mcp/
  __init__.py
  __main__.py
  manager.py     # Playwright session + tab/state lifecycle
  server.py      # MCP tool definitions
pyproject.toml
```

---

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
playwright install chromium
```

---

## Run the MCP server

Default transport is `stdio` (ideal for local MCP clients):

```bash
browser-cdp-mcp
```

Or:

```bash
python3 -m browser_cdp_mcp
```

You can override transport using:

```bash
MCP_TRANSPORT=stdio browser-cdp-mcp
```

---

## MCP tools exposed

1. `browser_status`
   - Returns browser/CDP/tab status.

2. `launch_browser(headless=True, cdp_port=9222, channel=None, slow_mo_ms=0)`
   - Launches Chromium and returns CDP URL + status.

3. `connect_browser(cdp_url)`
   - Connects this server to an already-running browser.

4. `create_tab(url="about:blank")`
   - Creates a new tab and optionally navigates.

5. `open_url(url, tab_id=None, new_tab=False, wait_until="load", timeout_ms=30000)`
   - Opens URL in a selected tab, active tab, or new tab.

6. `list_tabs`
   - Lists tabs with stable `tab_id` values.

7. `switch_tab(tab_id)`
   - Makes the selected tab active.

8. `execute_javascript(script, tab_id=None, arg=None)`
   - Runs JS in the selected tab and returns result.

9. `capture_screenshot(output_path, tab_id=None, full_page=True, image_type="png", quality=None, omit_background=False)`
   - Captures a screenshot for evidence/debugging.

10. `close_tab(tab_id=None)`
   - Closes one tab (active if omitted).

11. `close_browser`
    - Closes browser and Playwright resources.

---

## Typical agent workflow

1. `launch_browser`
2. `open_url("https://example.com", new_tab=True)`
3. `list_tabs`
4. `switch_tab("<tab_id>")`
5. `execute_javascript("() => document.title")`
6. Keep working...
7. `close_browser` when done

As long as the MCP server process is alive, the browser remains available.

---

## Example MCP client configuration

Use this shape in your MCP client config (adjust paths for your machine):

```json
{
  "mcpServers": {
    "browser-cdp": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "browser_cdp_mcp"],
      "cwd": "/absolute/path/to/repo"
    }
  }
}
```

Then your agent can call the browser tools directly.

---

## OrangeHRM test harness app (evidence generator)

This repo includes a harness app that drives this MCP server as a client and writes evidence artifacts:

```bash
python3 scripts/orangehrm_mcp_harness.py
```

Outputs:

- `artifacts/orangehrm-harness/<run-id>/report.json`
- `artifacts/orangehrm-harness/<run-id>/report.md`
- screenshots captured via MCP tools

The harness validates:

- browser launch and CDP endpoint
- OrangeHRM login page load and controls present
- login submission + dashboard load
- second-tab navigation to OrangeHRM open-source page
- tab listing/switching and clean browser shutdown
