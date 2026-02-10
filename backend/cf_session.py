"""Cloudflare bypass session manager.

Manages a browser-based Cloudflare verification flow:
1. Launches a standalone Chrome/Edge with --remote-debugging-port
2. User manually passes the Cloudflare Turnstile challenge
3. Extracts cf_clearance cookie + User-Agent via CDP (raw HTTP/WebSocket)
4. Subsequent HTTP requests reuse these credentials until expiry

No Playwright dependency — uses httpx + websockets to talk CDP directly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

_BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
]

_CDP_PORT = 9222
_USER_DATA_DIR = os.path.join(tempfile.gettempdir(), "autopaper_cf_chrome")


@dataclass
class CfCredentials:
    """Cloudflare bypass credentials extracted from browser session."""

    cookies: Dict[str, str] = field(default_factory=dict)
    user_agent: str = ""
    expires_at: float = 0.0

    @property
    def is_valid(self) -> bool:
        if not self.cookies or not self.user_agent:
            return False
        return time.time() < (self.expires_at - 300)

    @property
    def cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())


class CfSessionManager:
    """Manage Cloudflare verification sessions using raw CDP."""

    def __init__(self) -> None:
        self._credentials: Dict[str, CfCredentials] = {}
        self._browser_proc: Optional[subprocess.Popen] = None
        self._lock = asyncio.Lock()
        self.status: str = "idle"
        self.message: str = ""

    def get_cached_credentials(self, domain: str) -> Optional[CfCredentials]:
        creds = self._credentials.get(domain)
        if creds and creds.is_valid:
            return creds
        return None

    async def get_credentials(self, target_url: str) -> Optional[CfCredentials]:
        from urllib.parse import urlparse
        domain = urlparse(target_url).netloc

        cached = self.get_cached_credentials(domain)
        if cached:
            return cached

        async with self._lock:
            cached = self.get_cached_credentials(domain)
            if cached:
                return cached
            return await self._do_verification(target_url, domain)

    async def _do_verification(self, target_url: str, domain: str) -> Optional[CfCredentials]:
        """Launch browser and wait for user to pass CF challenge."""
        browser_exe = _find_browser()
        if not browser_exe:
            self.status = "error"
            self.message = "未找到 Chrome 或 Edge 浏览器"
            logger.error("No Chrome/Edge browser found")
            return None

        self.status = "waiting"
        self.message = "请在弹出的浏览器中完成人机验证..."
        logger.info("Launching browser for CF verification: %s", target_url)

        if not self._launch_browser(browser_exe, target_url):
            return None

        # Wait for browser to start, then poll CDP
        creds = None
        for attempt in range(3):
            wait_time = 3 + attempt * 2
            logger.info("Waiting %ds for browser CDP (attempt %d)...", wait_time, attempt + 1)
            await asyncio.sleep(wait_time)

            if self._browser_proc and self._browser_proc.poll() is not None:
                logger.error("Browser process exited unexpectedly")
                self.status = "error"
                self.message = "浏览器意外退出，请重试"
                return None

            creds = await self._try_extract_via_cdp(domain)
            if creds is not None:
                break

        if creds:
            self._credentials[domain] = creds
            self.status = "ready"
            self.message = "验证成功！可以开始下载论文了"
            logger.info("CF credentials obtained for %s", domain)
        else:
            self.status = "error"
            self.message = "验证超时或失败，请重试"

        self._kill_browser()
        return creds

    def _launch_browser(self, browser_exe: str, target_url: str) -> bool:
        """Launch Chrome/Edge with remote debugging."""
        self._kill_browser()
        os.makedirs(_USER_DATA_DIR, exist_ok=True)

        try:
            self._browser_proc = subprocess.Popen([
                browser_exe,
                f"--remote-debugging-port={_CDP_PORT}",
                f"--user-data-dir={_USER_DATA_DIR}",
                "--no-first-run",
                "--no-default-browser-check",
                target_url,
            ])
            return True
        except Exception as exc:
            self.status = "error"
            self.message = f"启动浏览器失败: {exc}"
            logger.error("Failed to launch browser: %s", exc)
            return False

    async def _cdp_get(self, path: str) -> Optional[Any]:
        """HTTP GET to CDP endpoint."""
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(f"http://localhost:{_CDP_PORT}{path}")
                r.raise_for_status()
                return r.json()
        except Exception as exc:
            logger.debug("CDP HTTP request failed (%s): %s", path, exc)
            return None

    async def _cdp_send(self, ws_url: str, method: str, params: Optional[Dict] = None) -> Optional[Dict]:
        """Send a single CDP command over WebSocket and return the result."""
        try:
            import websockets
        except ImportError:
            logger.error("websockets package not installed")
            return None

        try:
            async with websockets.connect(ws_url, close_timeout=5, open_timeout=5) as ws:
                msg = {"id": 1, "method": method, "params": params or {}}
                await ws.send(json.dumps(msg))
                # Read responses until we get our id back
                deadline = time.time() + 10
                while time.time() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5)
                    data = json.loads(raw)
                    if data.get("id") == 1:
                        return data.get("result", {})
        except Exception as exc:
            logger.debug("CDP WebSocket command %s failed: %s", method, exc)
        return None

    async def _try_extract_via_cdp(self, domain: str) -> Optional[CfCredentials]:
        """Connect to Chrome CDP, wait for CF challenge, extract cookies."""
        # Get list of pages
        pages = await self._cdp_get("/json")
        if not pages:
            logger.warning("CDP not reachable yet")
            return None

        # Find the first real page
        target = None
        for p in pages:
            if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
                target = p
                break

        if not target:
            logger.warning("No debuggable page found via CDP")
            return None

        ws_url = target["webSocketDebuggerUrl"]
        logger.info("Connected to CDP page: %s", target.get("title", "")[:60])

        # Poll for up to 120s waiting for CF challenge to pass
        for i in range(60):
            await asyncio.sleep(2)

            if self._browser_proc and self._browser_proc.poll() is not None:
                logger.info("Browser was closed by user")
                return None

            # Check page title/content type
            pages_now = await self._cdp_get("/json")
            if pages_now:
                for p in pages_now:
                    if p.get("type") == "page":
                        title = p.get("title", "")
                        if "just a moment" in title.lower() or "请稍候" in title:
                            if i % 5 == 0:
                                logger.info("Still waiting for CF challenge... (%ds)", i * 2)
                            break
                        elif i > 2:
                            # Title changed, might have passed
                            logger.info("Page title: %s", title[:60])
                            # Give it a moment to settle
                            await asyncio.sleep(2)
                            return await self._extract_cookies_and_ua(ws_url, domain)
        else:
            logger.warning("CF verification timed out after 120s")
            return None

        return None

    async def _extract_cookies_and_ua(self, ws_url: str, domain: str) -> Optional[CfCredentials]:
        """Extract cookies and user-agent from the browser via CDP commands."""
        # Get all cookies
        cookie_result = await self._cdp_send(ws_url, "Network.getAllCookies")
        if not cookie_result:
            # Try alternative: Storage.getCookies
            cookie_result = await self._cdp_send(ws_url, "Network.getCookies", {"urls": [f"https://{domain}"]})

        if not cookie_result:
            logger.warning("Failed to get cookies via CDP")
            return None

        all_cookies: List[Dict] = cookie_result.get("cookies", [])
        # Filter to target domain
        domain_cookies = {}
        cf_expires = time.time() + 3600
        for c in all_cookies:
            c_domain = c.get("domain", "")
            if domain in c_domain or c_domain.lstrip(".") in domain:
                domain_cookies[c["name"]] = c["value"]
                if c["name"] == "cf_clearance":
                    cf_expires = c.get("expires", cf_expires)

        if not domain_cookies:
            logger.warning("No cookies found for domain %s", domain)
            return None

        # Get user agent
        ua_result = await self._cdp_send(ws_url, "Runtime.evaluate", {
            "expression": "navigator.userAgent",
            "returnByValue": True,
        })
        user_agent = ""
        if ua_result and "result" in ua_result:
            user_agent = ua_result["result"].get("value", "")

        if not user_agent:
            user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

        logger.info("Extracted %d cookies, UA=%s...", len(domain_cookies), user_agent[:40])

        return CfCredentials(
            cookies=domain_cookies,
            user_agent=user_agent,
            expires_at=cf_expires,
        )

    def _kill_browser(self) -> None:
        """Terminate the browser process if running."""
        if self._browser_proc:
            try:
                self._browser_proc.terminate()
                self._browser_proc.wait(timeout=5)
            except Exception:
                try:
                    self._browser_proc.kill()
                except Exception:
                    pass
            self._browser_proc = None


def _find_browser() -> Optional[str]:
    for path in _BROWSER_CANDIDATES:
        if os.path.exists(path):
            return path
    return None
