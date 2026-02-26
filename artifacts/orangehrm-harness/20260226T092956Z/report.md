# OrangeHRM MCP Harness Report

- Run ID: `20260226T092956Z`
- Success: `True`
- Started: `2026-02-26T09:29:56.394198+00:00`
- Finished: `2026-02-26T09:30:13.762696+00:00`
- Server command: `python3`
- Server args: `['-m', 'browser_cdp_mcp']`

## Key Assertions

- **tool_count**: `11`
- **has_capture_screenshot_tool**: `True`
- **browser_launch_ok**: `True`
- **cdp_http_url**: `http://127.0.0.1:34125`
- **login_form_detected**: `True`
- **login_page_title**: `OrangeHRM`
- **login_submit_dispatched**: `True`
- **dashboard_loaded**: `True`
- **dashboard_url**: `https://opensource-demo.orangehrmlive.com/web/index.php/dashboard/index`
- **dashboard_breadcrumb**: `Dashboard`
- **open_source_url**: `https://www.orangehrm.com/open-source`
- **open_source_title**: `Open Source | OrangeHRM`
- **tab_count_after_open_source**: `2`
- **active_tab_after_switch**: `0183a68b`

## Screenshot Artifacts

- `/workspace/artifacts/orangehrm-harness/20260226T092956Z/01_login_page.png`
- `/workspace/artifacts/orangehrm-harness/20260226T092956Z/02_dashboard.png`
- `/workspace/artifacts/orangehrm-harness/20260226T092956Z/03_open_source_page.png`

## Step Timeline

| Step | OK | Duration (ms) | Error |
|---|---:|---:|---|
| `initialize` | `True` | `364` |  |
| `list_tools` | `True` | `2` |  |
| `launch_browser` | `True` | `338` |  |
| `open_url` | `True` | `1278` |  |
| `execute_javascript` | `True` | `6` |  |
| `execute_javascript` | `True` | `6` |  |
| `execute_javascript` | `True` | `7` |  |
| `execute_javascript` | `True` | `5` |  |
| `capture_screenshot` | `True` | `388` |  |
| `execute_javascript` | `True` | `5` |  |
| `execute_javascript` | `False` | `5389` | Page.evaluate: Execution context was destroyed, most likely because of a navigation |
| `execute_javascript` | `True` | `10` |  |
| `execute_javascript` | `True` | `6` |  |
| `execute_javascript` | `True` | `6` |  |
| `capture_screenshot` | `True` | `168` |  |
| `create_tab` | `True` | `1145` |  |
| `execute_javascript` | `True` | `9` |  |
| `capture_screenshot` | `True` | `76` |  |
| `list_tabs` | `True` | `6` |  |
| `switch_tab` | `True` | `4` |  |
| `close_browser` | `True` | `48` |  |