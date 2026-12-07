"""Descarga de páginas: primero HTTP simple, y navegador real (Playwright) cuando hace falta."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import requests

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "es-AR,es;q=0.9",
}


class Fetcher:
    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self._pw = None
        self._browser = None
        self._cache: dict[str, str] = {}

    def get(self, url: str) -> str:
        if url not in self._cache:
            r = self.session.get(url, timeout=self.timeout)
            r.raise_for_status()
            self._cache[url] = r.text
        return self._cache[url]

    def get_html(self, url: str, browser_fallback: bool = True) -> str:
        try:
            return self.get(url)
        except requests.RequestException as e:
            if not browser_fallback:
                raise
            log.info("HTTP falló (%s); reintento con navegador: %s", e, url)
            return self.browser_text(url, html=True)

    def browser_text(self, url: str, html: bool = False, wait_ms: int = 8000) -> str:
        """Abre la página en Chromium headless y devuelve el texto visible (o el HTML)."""
        cache_key = f"browser:{html}:{url}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self._browser is None:
            from playwright.sync_api import sync_playwright  # import diferido: es opcional

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
        page = self._browser.new_page(user_agent=HEADERS["User-Agent"], locale="es-AR")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
            page.wait_for_timeout(wait_ms)  # los buscadores cargan precios por JS
            content = page.content() if html else page.inner_text("body")
            debug_dir = os.getenv("DEBUG_DIR")
            if debug_dir:
                Path(debug_dir).mkdir(parents=True, exist_ok=True)
                safe = "".join(c if c.isalnum() else "_" for c in url)[-80:]
                page.screenshot(path=f"{debug_dir}/{safe}.png", full_page=True)
                Path(f"{debug_dir}/{safe}.txt").write_text(content, encoding="utf-8")
            self._cache[cache_key] = content
            return content
        finally:
            page.close()

    def close(self) -> None:
        if self._browser:
            self._browser.close()
            self._pw.stop()
