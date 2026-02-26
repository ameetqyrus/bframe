"""Stateful Playwright browser manager with CDP support."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

DEFAULT_CDP_PORT = 9222
CDP_READY_TIMEOUT_SECONDS = 8.0


def _json_safe(value: Any) -> Any:
    """Convert values into MCP/JSON-serializable objects."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return repr(value)


class BrowserManager:
    """Manage one persistent browser session and tab registry."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._tabs: dict[str, Page] = {}
        self._active_tab_id: str | None = None
        self._cdp_http_url: str | None = None
        self._cdp_metadata: dict[str, Any] = {}
        self._browser_origin: str | None = None  # "launched" or "connected"

    def launch_browser(
        self,
        *,
        headless: bool = True,
        cdp_port: int = DEFAULT_CDP_PORT,
        channel: str | None = None,
        slow_mo_ms: int = 0,
        extra_args: list[str] | None = None,
    ) -> dict[str, Any]:
        """Launch a new Chromium browser and expose CDP on localhost."""
        with self._lock:
            if self._browser and self._browser.is_connected():
                return {
                    "message": "Browser is already running. Reusing current session.",
                    **self.status(),
                }

            self._ensure_playwright_locked()
            args = list(extra_args or [])
            if not any(arg.startswith("--remote-debugging-port=") for arg in args):
                args.append(f"--remote-debugging-port={cdp_port}")
            if not any(arg.startswith("--remote-debugging-address=") for arg in args):
                args.append("--remote-debugging-address=127.0.0.1")

            self._browser = self._playwright.chromium.launch(
                headless=headless,
                channel=channel,
                slow_mo=slow_mo_ms,
                args=args,
            )
            self._browser_origin = "launched"
            self._cdp_http_url = f"http://127.0.0.1:{cdp_port}"
            self._cdp_metadata = self._wait_for_cdp_metadata_locked(
                self._cdp_http_url,
                timeout_seconds=CDP_READY_TIMEOUT_SECONDS,
            )
            self._sync_tabs_locked()

            return {
                "message": "Browser launched successfully.",
                **self.status(),
            }

    def connect_browser(self, cdp_url: str) -> dict[str, Any]:
        """Connect to an already-running Chromium instance over CDP."""
        normalized = cdp_url.rstrip("/")
        with self._lock:
            if self._browser and self._browser.is_connected():
                return {
                    "message": "Browser is already running. Reusing current session.",
                    **self.status(),
                }

            self._ensure_playwright_locked()
            self._browser = self._playwright.chromium.connect_over_cdp(normalized)
            self._browser_origin = "connected"
            self._cdp_http_url = normalized
            self._cdp_metadata = self._read_cdp_metadata(normalized) or {}
            self._sync_tabs_locked()

            return {
                "message": "Connected to browser over CDP.",
                **self.status(),
            }

    def status(self) -> dict[str, Any]:
        """Return current browser and tab state."""
        with self._lock:
            browser_running = bool(self._browser and self._browser.is_connected())
            if browser_running:
                self._sync_tabs_locked()

            ws_url = self._cdp_metadata.get("webSocketDebuggerUrl")
            browser_version = self._cdp_metadata.get("Browser")

            return {
                "browser_running": browser_running,
                "browser_origin": self._browser_origin,
                "cdp_http_url": self._cdp_http_url,
                "cdp_ws_url": ws_url,
                "browser_version": browser_version,
                "active_tab_id": self._active_tab_id,
                "tab_count": len(self._tabs),
            }

    def list_tabs(self) -> dict[str, Any]:
        """List all known tabs and identify the active one."""
        with self._lock:
            self._require_browser_locked()
            self._sync_tabs_locked()
            tabs = [self._tab_snapshot_locked(tab_id) for tab_id in self._tabs]
            return {
                **self.status(),
                "tabs": tabs,
            }

    def create_tab(self, url: str = "about:blank") -> dict[str, Any]:
        """Create a new tab in the default context and optionally navigate."""
        with self._lock:
            self._require_browser_locked()
            context = self._default_context_locked()
            page = context.new_page()
            if url:
                page.goto(url)

            self._sync_tabs_locked()
            tab_id = self._tab_id_for_page_locked(page)
            self._active_tab_id = tab_id
            return {
                "message": "Tab created.",
                "tab": self._tab_snapshot_locked(tab_id),
                **self.status(),
            }

    def open_url(
        self,
        url: str,
        *,
        tab_id: str | None = None,
        new_tab: bool = False,
        wait_until: str = "load",
        timeout_ms: int = 30_000,
    ) -> dict[str, Any]:
        """Navigate either the active tab, a given tab, or a fresh tab."""
        with self._lock:
            self._require_browser_locked()
            if tab_id and new_tab:
                raise ValueError("Pass either tab_id or new_tab=True, not both.")

            self._sync_tabs_locked()
            page: Page
            if tab_id:
                page = self._tab_for_id_locked(tab_id)
            elif new_tab or not self._active_tab_id:
                context = self._default_context_locked()
                page = context.new_page()
            else:
                page = self._tab_for_id_locked(self._active_tab_id)

            response = page.goto(url, wait_until=wait_until, timeout=timeout_ms)
            self._sync_tabs_locked()
            active_id = self._tab_id_for_page_locked(page)
            self._active_tab_id = active_id

            return {
                "message": "Navigation complete.",
                "tab": self._tab_snapshot_locked(active_id),
                "http_status": response.status if response else None,
                **self.status(),
            }

    def switch_tab(self, tab_id: str) -> dict[str, Any]:
        """Bring a tab to front and mark it as active."""
        with self._lock:
            self._require_browser_locked()
            self._sync_tabs_locked()
            page = self._tab_for_id_locked(tab_id)
            page.bring_to_front()
            self._active_tab_id = tab_id
            return {
                "message": f"Switched to tab {tab_id}.",
                "tab": self._tab_snapshot_locked(tab_id),
                **self.status(),
            }

    def execute_javascript(
        self,
        script: str,
        *,
        tab_id: str | None = None,
        arg: Any = None,
    ) -> dict[str, Any]:
        """Run JS in the selected tab and return the evaluated result."""
        with self._lock:
            self._require_browser_locked()
            self._sync_tabs_locked()
            page, resolved_tab_id = self._resolve_target_page_locked(tab_id)
            self._active_tab_id = resolved_tab_id

            if arg is None:
                result = page.evaluate(script)
            else:
                result = page.evaluate(script, arg)

            return {
                "tab_id": resolved_tab_id,
                "result": _json_safe(result),
                **self.status(),
            }

    def capture_screenshot(
        self,
        output_path: str,
        *,
        tab_id: str | None = None,
        full_page: bool = True,
        image_type: str = "png",
        quality: int | None = None,
        omit_background: bool = False,
    ) -> dict[str, Any]:
        """Capture a screenshot for a tab and save it to disk."""
        with self._lock:
            self._require_browser_locked()
            self._sync_tabs_locked()
            page, resolved_tab_id = self._resolve_target_page_locked(tab_id)
            self._active_tab_id = resolved_tab_id

            normalized_type = image_type.lower()
            if normalized_type not in {"png", "jpeg"}:
                raise ValueError("image_type must be one of: png, jpeg")

            target_path = Path(output_path).expanduser()
            if not target_path.is_absolute():
                target_path = Path.cwd() / target_path
            target_path.parent.mkdir(parents=True, exist_ok=True)

            screenshot_kwargs: dict[str, Any] = {
                "path": str(target_path),
                "full_page": full_page,
                "type": normalized_type,
                "omit_background": omit_background,
            }
            if normalized_type == "jpeg":
                jpeg_quality = 90 if quality is None else int(quality)
                if not 0 <= jpeg_quality <= 100:
                    raise ValueError("quality must be between 0 and 100 for jpeg screenshots")
                screenshot_kwargs["quality"] = jpeg_quality

            page.screenshot(**screenshot_kwargs)

            size_bytes = target_path.stat().st_size if target_path.exists() else 0
            return {
                "message": "Screenshot captured.",
                "tab_id": resolved_tab_id,
                "output_path": str(target_path),
                "file_size_bytes": size_bytes,
                **self.status(),
            }

    def close_tab(self, tab_id: str | None = None) -> dict[str, Any]:
        """Close a tab by id (or close the active tab if omitted)."""
        with self._lock:
            self._require_browser_locked()
            self._sync_tabs_locked()
            target_id = tab_id or self._active_tab_id
            if not target_id:
                raise RuntimeError("There is no tab to close.")

            page = self._tab_for_id_locked(target_id)
            page.close()
            self._sync_tabs_locked()

            return {
                "message": f"Closed tab {target_id}.",
                "closed_tab_id": target_id,
                "active_tab_id": self._active_tab_id,
                "tab_count": len(self._tabs),
            }

    def close_browser(self) -> dict[str, Any]:
        """Close browser/playwright resources for this server process."""
        with self._lock:
            was_running = bool(self._browser and self._browser.is_connected())
            self._shutdown_locked()
            return {
                "message": "Browser closed." if was_running else "Browser was not running.",
                "browser_running": False,
                "tab_count": 0,
            }

    def _ensure_playwright_locked(self) -> None:
        if self._playwright is None:
            self._playwright = sync_playwright().start()

    def _require_browser_locked(self) -> None:
        if self._browser is None or not self._browser.is_connected():
            raise RuntimeError("Browser is not running. Launch or connect first.")

    def _shutdown_locked(self) -> None:
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass

        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass

        self._playwright = None
        self._browser = None
        self._tabs.clear()
        self._active_tab_id = None
        self._cdp_http_url = None
        self._cdp_metadata = {}
        self._browser_origin = None

    def _sync_tabs_locked(self) -> None:
        if self._browser is None or not self._browser.is_connected():
            self._tabs.clear()
            self._active_tab_id = None
            return

        live_pages: list[Page] = []
        for context in self._browser.contexts:
            for page in context.pages:
                if not page.is_closed():
                    live_pages.append(page)

        live_ids = {id(page) for page in live_pages}
        for tab_id, page in list(self._tabs.items()):
            if page.is_closed() or id(page) not in live_ids:
                self._tabs.pop(tab_id, None)

        known_page_ids = {id(page): tab_id for tab_id, page in self._tabs.items()}
        for page in live_pages:
            if id(page) in known_page_ids:
                continue
            tab_id = self._next_tab_id_locked()
            self._tabs[tab_id] = page

        if self._active_tab_id not in self._tabs:
            self._active_tab_id = next(iter(self._tabs), None)

    def _next_tab_id_locked(self) -> str:
        while True:
            tab_id = uuid.uuid4().hex[:8]
            if tab_id not in self._tabs:
                return tab_id

    def _default_context_locked(self) -> BrowserContext:
        self._require_browser_locked()
        if self._browser.contexts:
            return self._browser.contexts[0]
        return self._browser.new_context()

    def _tab_for_id_locked(self, tab_id: str) -> Page:
        page = self._tabs.get(tab_id)
        if page is None or page.is_closed():
            raise KeyError(f"Unknown or closed tab_id: {tab_id}")
        return page

    def _tab_id_for_page_locked(self, page: Page) -> str:
        for tab_id, tab_page in self._tabs.items():
            if tab_page == page:
                return tab_id
        tab_id = self._next_tab_id_locked()
        self._tabs[tab_id] = page
        return tab_id

    def _resolve_target_page_locked(self, tab_id: str | None) -> tuple[Page, str]:
        if tab_id:
            return self._tab_for_id_locked(tab_id), tab_id
        if self._active_tab_id:
            return self._tab_for_id_locked(self._active_tab_id), self._active_tab_id
        raise RuntimeError("No active tab. Open a URL or create a tab first.")

    def _tab_snapshot_locked(self, tab_id: str) -> dict[str, Any]:
        page = self._tab_for_id_locked(tab_id)
        context_index, page_index = self._page_position_locked(page)
        try:
            title = page.title()
        except Exception:
            title = ""

        return {
            "tab_id": tab_id,
            "url": page.url,
            "title": title,
            "active": tab_id == self._active_tab_id,
            "context_index": context_index,
            "page_index": page_index,
        }

    def _page_position_locked(self, page: Page) -> tuple[int, int]:
        if self._browser is None:
            return -1, -1
        for context_index, context in enumerate(self._browser.contexts):
            for page_index, candidate in enumerate(context.pages):
                if candidate == page:
                    return context_index, page_index
        return -1, -1

    def _wait_for_cdp_metadata_locked(
        self,
        cdp_http_url: str,
        *,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                payload = self._read_cdp_metadata(cdp_http_url)
                if payload:
                    return payload
            except Exception as exc:  # pragma: no cover - defensive in polling loop
                last_error = exc
            time.sleep(0.15)

        if last_error is not None:
            raise RuntimeError(f"CDP endpoint not ready at {cdp_http_url}: {last_error}") from last_error
        raise RuntimeError(f"CDP endpoint not ready at {cdp_http_url}.")

    @staticmethod
    def _read_cdp_metadata(cdp_http_url: str) -> dict[str, Any] | None:
        endpoint = f"{cdp_http_url.rstrip('/')}/json/version"
        req = Request(endpoint, headers={"Accept": "application/json"})
        try:
            with urlopen(req, timeout=2.0) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (TimeoutError, URLError, json.JSONDecodeError):
            return None

        if not isinstance(payload, dict):
            return None
        return payload
