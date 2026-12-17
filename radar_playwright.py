#!/usr/bin/env python3
"""
Egypt Opportunity Radar v6.0 — Async Playwright Headless Collector
Supports:
  - Direct import inside .venv (`fetch_rendered_batch(portals)`)
  - CLI subprocess bridge (`python radar_playwright.py --batch -`) for system Python callers
Uses a single headless Chromium context with up to 2 concurrent pages, per-portal
`wait_for` selector and `scroll` support, and structured error classification.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

WAF_MARKERS = (
    "just a moment...",
    "checking your browser before accessing",
    "cf-browser-verification",
    "access denied",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
)


def is_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def classify_playwright_error(exc: Exception | str, status: int | None = None, body: str = "") -> str:
    msg = str(exc or "").strip()
    low = msg.lower()
    if status == 403 or any(m in body.lower()[:4000] for m in WAF_MARKERS):
        return f"waf_blocked (HTTP {status or 403})"
    if "timeout" in low or "timed out" in low:
        return f"timeout: {msg[:100]}"
    if "err_name_not_resolved" in low or "name or service not known" in low:
        return f"dns: {msg[:100]}"
    if "err_cert" in low or "ssl" in low or "certificate" in low:
        return f"ssl: {msg[:100]}"
    if "err_connection_reset" in low or "err_connection_refused" in low:
        return f"network: {msg[:100]}"
    return msg[:140] or "playwright_failed"


async def _render_one(
    context: Any,
    sem: asyncio.Semaphore,
    portal: dict[str, Any],
    default_timeout_ms: int,
) -> tuple[str, tuple[str | None, str | None]]:
    url = str(portal.get("url", "")).strip()
    if not url:
        return "", (None, "missing_url")

    timeout_ms = int(portal.get("timeout_ms") or default_timeout_ms)
    wait_for = str(portal.get("wait_for") or "").strip()
    scroll_cfg = portal.get("scroll", False)
    scroll_steps = int(scroll_cfg) if isinstance(scroll_cfg, int) and not isinstance(scroll_cfg, bool) else (3 if scroll_cfg else 0)

    async with sem:
        page = await context.new_page()
        try:
            await page.route(
                "**/*.{png,jpg,jpeg,gif,webp,svg,woff,woff2,ttf,mp4,webm}",
                lambda route: route.abort(),
            )
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            status = resp.status if resp is not None else None
            if wait_for:
                try:
                    await page.wait_for_selector(wait_for, timeout=min(7000, timeout_ms))
                except Exception:
                    pass
            else:
                try:
                    await page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    await page.wait_for_timeout(1500)

            for _ in range(max(0, min(scroll_steps, 6))):
                await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
                await page.wait_for_timeout(700)

            html_text = await page.content()
            if status == 403 or (len(html_text) < 25000 and any(m in html_text.lower() for m in WAF_MARKERS)):
                return url, (None, classify_playwright_error("waf_blocked", status=status, body=html_text))
            return url, (html_text, None)
        except Exception as exc:
            return url, (None, classify_playwright_error(exc))
        finally:
            try:
                await page.close()
            except Exception:
                pass


async def _fetch_rendered_batch_async(
    portals: list[dict[str, Any]],
    timeout_ms: int = 20000,
    max_concurrency: int = 2,
) -> dict[str, tuple[str | None, str | None]]:
    from playwright.async_api import async_playwright  # type: ignore

    results: dict[str, tuple[str | None, str | None]] = {}
    sem = asyncio.Semaphore(max(1, max_concurrency))

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        valid_portals = [p for p in portals if str(p.get("url", "")).strip()]
        secure_portals = [p for p in valid_portals if not bool(p.get("insecure_tls"))]
        insecure_portals = [p for p in valid_portals if bool(p.get("insecure_tls"))]

        secure_ctx = None
        insecure_ctx = None
        try:
            tasks = []
            if secure_portals:
                secure_ctx = await browser.new_context(
                    user_agent=USER_AGENT,
                    locale="en-US",
                    viewport={"width": 1280, "height": 900},
                    ignore_https_errors=False,
                )
                tasks.extend(_render_one(secure_ctx, sem, p, timeout_ms) for p in secure_portals)
            if insecure_portals:
                insecure_ctx = await browser.new_context(
                    user_agent=USER_AGENT,
                    locale="en-US",
                    viewport={"width": 1280, "height": 900},
                    ignore_https_errors=True,
                )
                tasks.extend(_render_one(insecure_ctx, sem, p, timeout_ms) for p in insecure_portals)

            for url, res in await asyncio.gather(*tasks):
                if url:
                    results[url] = res
        finally:
            if secure_ctx is not None:
                await secure_ctx.close()
            if insecure_ctx is not None:
                await insecure_ctx.close()
            await browser.close()

    return results


def fetch_rendered_batch(
    portals: list[dict[str, Any]],
    timeout_ms: int = 20000,
    max_concurrency: int = 2,
) -> dict[str, tuple[str | None, str | None]]:
    """
    Render a list of JS-heavy / WAF-protected portal URLs using a single headless Chromium
    context with up to 2 concurrent pages.
    Returns mapping: url -> (html_text_or_None, error_or_None).
    """
    results: dict[str, tuple[str | None, str | None]] = {}
    if not portals:
        return results
    if not is_available():
        for p in portals:
            results[str(p.get("url", ""))] = (None, "playwright_not_installed")
        return results

    try:
        return asyncio.run(
            _fetch_rendered_batch_async(
                portals,
                timeout_ms=timeout_ms,
                max_concurrency=max_concurrency,
            )
        )
    except Exception as exc:
        for p in portals:
            u = str(p.get("url", ""))
            if u not in results:
                results[u] = (None, f"playwright_launch_error: {str(exc)[:120]}")
        return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Egypt Opportunity Radar v6.0 Playwright Runner")
    parser.add_argument("--batch", help="JSON file of portal dicts or '-' for stdin")
    parser.add_argument("--timeout-ms", type=int, default=20000)
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()

    if not args.batch:
        print(json.dumps({"available": is_available()}))
        return 0

    raw = sys.stdin.read() if args.batch == "-" else open(args.batch, encoding="utf-8").read()
    portals = json.loads(raw)
    if not isinstance(portals, list):
        print("{}", file=sys.stdout)
        return 1

    rendered = fetch_rendered_batch(
        portals,
        timeout_ms=args.timeout_ms,
        max_concurrency=args.concurrency,
    )
    serializable = {u: [html_txt, err] for u, (html_txt, err) in rendered.items()}
    print(json.dumps(serializable, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
