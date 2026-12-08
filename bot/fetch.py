"""Descarga de páginas: HTTP simple para feeds y navegador real (Playwright) para buscadores."""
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

_ARIA_JS = """els => els.map(e => e.getAttribute('aria-label'))
  .filter(l => l && l.length > 40 && /\\d/.test(l))"""


class Fetcher:
    def __init__(self, timeout: int = 45):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self._pw = None
        self._browser = None
        self._cache: dict[str, object] = {}

    def get(self, url: str) -> str:
        if url not in self._cache:
            r = self.session.get(url, timeout=self.timeout)
            r.raise_for_status()
            self._cache[url] = r.text
        return self._cache[url]

    def browser_page(self, url: str, wait_ms: int = 10000, aria: bool = False) -> dict:
        """Abre la página en Chromium sin ventana. Devuelve {'text', 'aria'}."""
        key = f"page:{aria}:{url}"
        if key in self._cache:
            return self._cache[key]
        if self._browser is None:
            from playwright.sync_api import sync_playwright  # import diferido: no hace falta en Render

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
        ctx = self._browser.new_context(user_agent=HEADERS["User-Agent"], locale="es-AR",
                                        viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
            page.wait_for_timeout(wait_ms)  # los buscadores cargan los precios de a poco
            result = {
                "status": resp.status if resp else None,
                "text": page.inner_text("body"),
                "aria": page.eval_on_selector_all("[aria-label]", _ARIA_JS) if aria else [],
            }
            if os.getenv("DEBUG_LOG"):  # muestra en el registro qué vio el bot
                flat = " ".join(result["text"].split())
                log.info("PAGINA %s status=%s\n  texto: %s\n  aria: %s", url[:90], result["status"],
                         flat[:700], " || ".join(a[:200] for a in result["aria"][:4]))
            debug_dir = os.getenv("DEBUG_DIR")
            if debug_dir:
                Path(debug_dir).mkdir(parents=True, exist_ok=True)
                safe = "".join(c if c.isalnum() else "_" for c in url)[-80:]
                page.screenshot(path=f"{debug_dir}/{safe}.png")
            self._cache[key] = result
            return result
        finally:
            ctx.close()

    def close(self) -> None:
        if self._browser:
            self._browser.close()
            self._pw.stop()
