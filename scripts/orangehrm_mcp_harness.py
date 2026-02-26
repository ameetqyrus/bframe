"""Run an end-to-end OrangeHRM flow using the browser MCP server."""

from __future__ import annotations

import argparse
import json
import os
import socket
from dataclasses import dataclass, asdict
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Callable

import anyio
from mcp import ClientSession, StdioServerParameters, stdio_client

DEFAULT_LOGIN_URL = "https://opensource-demo.orangehrmlive.com/web/index.php/auth/login"
DEFAULT_OPEN_SOURCE_URL = "https://www.orangehrm.com/open-source"

LOGIN_PAGE_STATE_SCRIPT = """
() => {
  const username = document.querySelector('input[name="username"]');
  const password = document.querySelector('input[name="password"]');
  const submit = document.querySelector('button[type="submit"]');
  return {
    url: location.href,
    title: document.title,
    readyState: document.readyState,
    hasUsernameInput: !!username,
    hasPasswordInput: !!password,
    hasSubmitButton: !!submit,
    hasDemoCredentialsText: (document.body?.innerText || '').includes('Admin')
  };
}
""".strip()

DASHBOARD_STATE_SCRIPT = """
() => {
  const breadcrumb = document.querySelector('.oxd-topbar-header-breadcrumb .oxd-text');
  const userMenu = document.querySelector('.oxd-userdropdown-name');
  return {
    url: location.href,
    title: document.title,
    readyState: document.readyState,
    isDashboardUrl: location.href.includes('/dashboard'),
    breadcrumbText: breadcrumb ? breadcrumb.textContent?.trim() : null,
    hasUserMenu: !!userMenu
  };
}
""".strip()

OPEN_SOURCE_STATE_SCRIPT = """
() => {
  const heading = document.querySelector('h1, h2');
  return {
    url: location.href,
    title: document.title,
    heading: heading ? heading.textContent?.trim() : null
  };
}
""".strip()

LOGIN_SUBMIT_SCRIPT = """
() => {
  const username = document.querySelector('input[name="username"]');
  const password = document.querySelector('input[name="password"]');
  const submit = document.querySelector('button[type="submit"]');
  if (!username || !password || !submit) {
    return { submitted: false, reason: 'Missing login controls' };
  }
  username.focus();
  username.value = 'Admin';
  username.dispatchEvent(new Event('input', { bubbles: true }));
  password.focus();
  password.value = 'admin123';
  password.dispatchEvent(new Event('input', { bubbles: true }));
  setTimeout(() => submit.click(), 0);
  return { submitted: true };
}
""".strip()


@dataclass
class StepRecord:
    step: str
    started_at: str
    ended_at: str
    duration_ms: int
    ok: bool
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    error: str | None = None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _payload_from_tool_result(call_result: Any) -> dict[str, Any]:
    structured = getattr(call_result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    for block in getattr(call_result, "content", []):
        if getattr(block, "type", None) != "text":
            continue
        text = getattr(block, "text", "")
        if not isinstance(text, str):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    payload: dict[str, Any] = {"ok": not bool(getattr(call_result, "isError", False))}
    if getattr(call_result, "isError", False):
        payload["error"] = "MCP call returned isError=true."
    return payload


async def _call_tool(
    session: ClientSession,
    records: list[StepRecord],
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    fatal: bool = True,
) -> dict[str, Any]:
    step_input = arguments or {}
    started = _utc_now()
    start_clock = monotonic()
    payload: dict[str, Any] | None = None
    error_message: str | None = None
    ok = False

    try:
        result = await session.call_tool(name, step_input)
        payload = _payload_from_tool_result(result)
        ok = bool(payload.get("ok", not bool(getattr(result, "isError", False))))
        if not ok:
            error_message = payload.get("error") or f"Tool {name} returned ok=false."
    except Exception as exc:
        error_message = str(exc)
        payload = {"ok": False, "error": error_message, "error_type": exc.__class__.__name__}

    duration_ms = int((monotonic() - start_clock) * 1000)
    records.append(
        StepRecord(
            step=name,
            started_at=started,
            ended_at=_utc_now(),
            duration_ms=duration_ms,
            ok=ok,
            input=step_input,
            output=payload,
            error=error_message,
        )
    )

    if fatal and not ok:
        raise RuntimeError(f"{name} failed: {error_message}")
    return payload or {"ok": False}


async def _record_session_step(
    records: list[StepRecord],
    step: str,
    action: Callable[[], Any],
) -> Any:
    started = _utc_now()
    start_clock = monotonic()
    error_message: str | None = None
    output: dict[str, Any] | None = None
    ok = False

    try:
        result = await action()
        ok = True
        if hasattr(result, "model_dump"):
            output = result.model_dump()
        elif isinstance(result, dict):
            output = result
        else:
            output = {"value": repr(result)}
    except Exception as exc:
        error_message = str(exc)
        output = {"ok": False, "error": error_message, "error_type": exc.__class__.__name__}
        result = None

    duration_ms = int((monotonic() - start_clock) * 1000)
    records.append(
        StepRecord(
            step=step,
            started_at=started,
            ended_at=_utc_now(),
            duration_ms=duration_ms,
            ok=ok,
            input=None,
            output=output,
            error=error_message,
        )
    )

    if not ok:
        raise RuntimeError(f"{step} failed: {error_message}")
    return result


async def _wait_for_condition(
    session: ClientSession,
    records: list[StepRecord],
    *,
    name: str,
    tab_id: str,
    script: str,
    predicate: Callable[[dict[str, Any]], bool],
    timeout_seconds: float,
    poll_interval_seconds: float = 1.0,
) -> dict[str, Any]:
    deadline = monotonic() + timeout_seconds
    last_payload: dict[str, Any] = {"ok": False, "error": f"{name} did not run"}
    while monotonic() < deadline:
        payload = await _call_tool(
            session,
            records,
            "execute_javascript",
            {"tab_id": tab_id, "script": script},
            fatal=False,
        )
        last_payload = payload
        result = payload.get("result")
        if payload.get("ok") and isinstance(result, dict) and predicate(result):
            return payload
        await anyio.sleep(poll_interval_seconds)

    raise RuntimeError(f"{name} timed out after {timeout_seconds}s. Last payload: {last_payload}")


def _write_markdown_report(report: dict[str, Any], report_path: Path) -> None:
    steps: list[dict[str, Any]] = report["steps"]
    key_assertions: dict[str, Any] = report.get("key_assertions", {})
    screenshots: list[str] = report.get("screenshots", [])

    lines = [
        "# OrangeHRM MCP Harness Report",
        "",
        f"- Run ID: `{report['run_id']}`",
        f"- Success: `{report['success']}`",
        f"- Started: `{report['started_at']}`",
        f"- Finished: `{report['finished_at']}`",
        f"- Server command: `{report['server_command']}`",
        f"- Server args: `{report['server_args']}`",
        "",
        "## Key Assertions",
        "",
    ]
    for key, value in key_assertions.items():
        lines.append(f"- **{key}**: `{value}`")

    if report.get("failure"):
        lines.extend(
            [
                "",
                "## Failure",
                "",
                f"```json\n{json.dumps(report['failure'], indent=2)}\n```",
            ]
        )

    lines.extend(["", "## Screenshot Artifacts", ""])
    if screenshots:
        for path in screenshots:
            lines.append(f"- `{path}`")
    else:
        lines.append("- None")

    lines.extend(
        [
            "",
            "## Step Timeline",
            "",
            "| Step | OK | Duration (ms) | Error |",
            "|---|---:|---:|---|",
        ]
    )
    for step in steps:
        lines.append(
            f"| `{step['step']}` | `{step['ok']}` | `{step['duration_ms']}` | {step['error'] or ''} |"
        )

    report_path.write_text("\n".join(lines), encoding="utf-8")


async def _run_harness(args: argparse.Namespace, evidence_dir: Path) -> dict[str, Any]:
    records: list[StepRecord] = []
    screenshots: list[str] = []
    key_assertions: dict[str, Any] = {}
    failure: dict[str, Any] | None = None
    success = False

    repo_root = Path(__file__).resolve().parents[1]
    cdp_port = args.cdp_port if args.cdp_port > 0 else _pick_free_port()
    headless = not args.headed
    server_env = dict(os.environ)
    src_path = str(repo_root / "src")
    existing_pythonpath = server_env.get("PYTHONPATH")
    server_env["PYTHONPATH"] = f"{src_path}:{existing_pythonpath}" if existing_pythonpath else src_path
    server_params = StdioServerParameters(
        command=args.server_command,
        args=args.server_args,
        cwd=str(repo_root),
        env=server_env,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            try:
                await _record_session_step(records, "initialize", session.initialize)
                tools_result = await _record_session_step(records, "list_tools", session.list_tools)
                tool_names = sorted(tool.name for tool in tools_result.tools)
                key_assertions["tool_count"] = len(tool_names)
                key_assertions["has_capture_screenshot_tool"] = "capture_screenshot" in tool_names

                launch = await _call_tool(
                    session,
                    records,
                    "launch_browser",
                    {"headless": headless, "cdp_port": cdp_port},
                )
                key_assertions["browser_launch_ok"] = launch.get("browser_running") is True
                key_assertions["cdp_http_url"] = launch.get("cdp_http_url")

                login_open = await _call_tool(
                    session,
                    records,
                    "open_url",
                    {
                        "url": args.orangehrm_login_url,
                        "new_tab": True,
                        "wait_until": "domcontentloaded",
                        "timeout_ms": 60_000,
                    },
                )
                login_tab_id = login_open["tab"]["tab_id"]

                login_state = await _wait_for_condition(
                    session,
                    records,
                    name="wait_for_login_page",
                    tab_id=login_tab_id,
                    script=LOGIN_PAGE_STATE_SCRIPT,
                    predicate=lambda result: (
                        result.get("hasUsernameInput")
                        and result.get("hasPasswordInput")
                        and result.get("hasSubmitButton")
                    ),
                    timeout_seconds=30,
                )
                key_assertions["login_form_detected"] = True
                key_assertions["login_page_title"] = login_state.get("result", {}).get("title")

                login_screenshot = evidence_dir / "01_login_page.png"
                shot_login = await _call_tool(
                    session,
                    records,
                    "capture_screenshot",
                    {"tab_id": login_tab_id, "output_path": str(login_screenshot), "full_page": True},
                )
                screenshots.append(shot_login["output_path"])

                login_submit = await _call_tool(
                    session,
                    records,
                    "execute_javascript",
                    {"tab_id": login_tab_id, "script": LOGIN_SUBMIT_SCRIPT},
                )
                key_assertions["login_submit_dispatched"] = bool(
                    login_submit.get("result", {}).get("submitted")
                )

                dashboard_state = await _wait_for_condition(
                    session,
                    records,
                    name="wait_for_dashboard",
                    tab_id=login_tab_id,
                    script=DASHBOARD_STATE_SCRIPT,
                    predicate=lambda result: bool(
                        result.get("isDashboardUrl") and result.get("hasUserMenu")
                    ),
                    timeout_seconds=45,
                )
                key_assertions["dashboard_loaded"] = True
                key_assertions["dashboard_url"] = dashboard_state.get("result", {}).get("url")
                key_assertions["dashboard_breadcrumb"] = dashboard_state.get("result", {}).get(
                    "breadcrumbText"
                )

                dashboard_screenshot = evidence_dir / "02_dashboard.png"
                shot_dashboard = await _call_tool(
                    session,
                    records,
                    "capture_screenshot",
                    {
                        "tab_id": login_tab_id,
                        "output_path": str(dashboard_screenshot),
                        "full_page": True,
                    },
                )
                screenshots.append(shot_dashboard["output_path"])

                open_source_tab = await _call_tool(
                    session,
                    records,
                    "create_tab",
                    {"url": args.orangehrm_open_source_url},
                )
                open_source_tab_id = open_source_tab["tab"]["tab_id"]
                await anyio.sleep(2.0)
                open_source_state = await _call_tool(
                    session,
                    records,
                    "execute_javascript",
                    {"tab_id": open_source_tab_id, "script": OPEN_SOURCE_STATE_SCRIPT},
                )
                key_assertions["open_source_url"] = open_source_state.get("result", {}).get("url")
                key_assertions["open_source_title"] = open_source_state.get("result", {}).get("title")

                open_source_screenshot = evidence_dir / "03_open_source_page.png"
                shot_open_source = await _call_tool(
                    session,
                    records,
                    "capture_screenshot",
                    {
                        "tab_id": open_source_tab_id,
                        "output_path": str(open_source_screenshot),
                        "full_page": True,
                    },
                )
                screenshots.append(shot_open_source["output_path"])

                tabs = await _call_tool(session, records, "list_tabs")
                key_assertions["tab_count_after_open_source"] = tabs.get("tab_count")

                switched = await _call_tool(
                    session,
                    records,
                    "switch_tab",
                    {"tab_id": login_tab_id},
                )
                key_assertions["active_tab_after_switch"] = switched.get("active_tab_id")

                success = True
            except Exception as exc:
                failure = {"error_type": exc.__class__.__name__, "message": str(exc)}
            finally:
                await _call_tool(session, records, "close_browser", fatal=False)

    return {
        "run_id": args.run_id,
        "started_at": args.started_at,
        "finished_at": _utc_now(),
        "success": success,
        "failure": failure,
        "server_command": args.server_command,
        "server_args": args.server_args,
        "orangehrm_login_url": args.orangehrm_login_url,
        "orangehrm_open_source_url": args.orangehrm_open_source_url,
        "key_assertions": key_assertions,
        "screenshots": screenshots,
        "steps": [asdict(record) for record in records],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an OrangeHRM validation flow against browser_cdp_mcp over stdio."
    )
    parser.add_argument("--server-command", default="python3", help="Command used to run the MCP server.")
    parser.add_argument(
        "--server-args",
        nargs="+",
        default=["-m", "browser_cdp_mcp"],
        help="Arguments passed to the MCP server command.",
    )
    parser.add_argument(
        "--orangehrm-login-url",
        default=DEFAULT_LOGIN_URL,
        help="OrangeHRM login page URL to validate.",
    )
    parser.add_argument(
        "--orangehrm-open-source-url",
        default=DEFAULT_OPEN_SOURCE_URL,
        help="OrangeHRM open source information URL for second-tab validation.",
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts/orangehrm-harness",
        help="Directory where evidence reports and screenshots are written.",
    )
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode.")
    parser.add_argument(
        "--cdp-port",
        type=int,
        default=0,
        help="CDP port to use for launch_browser. Use 0 to auto-pick a free port.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.started_at = _utc_now()
    args.run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    output_base = Path(args.output_dir).expanduser()
    if not output_base.is_absolute():
        output_base = Path.cwd() / output_base
    evidence_dir = output_base / args.run_id
    evidence_dir.mkdir(parents=True, exist_ok=True)

    report = anyio.run(_run_harness, args, evidence_dir)

    report_json_path = evidence_dir / "report.json"
    report_md_path = evidence_dir / "report.md"
    report_json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _write_markdown_report(report, report_md_path)

    print(f"Run ID: {report['run_id']}")
    print(f"Success: {report['success']}")
    print(f"JSON report: {report_json_path}")
    print(f"Markdown report: {report_md_path}")
    if report["screenshots"]:
        print("Screenshots:")
        for shot in report["screenshots"]:
            print(f"  - {shot}")
    if report.get("failure"):
        print(f"Failure: {report['failure']}")
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
