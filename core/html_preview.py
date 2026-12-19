"""Prévia em um navegador descartável, sem perfil pessoal, arquivos locais ou rede."""
import asyncio
import os
from pathlib import Path


async def preview(attachment):
    from playwright.async_api import async_playwright
    async with asyncio.timeout(20), async_playwright() as pw:
        browser = None
        for channel in ("msedge", "chrome", None):
            try:
                browser = await pw.chromium.launch(channel=channel, headless=True, chromium_sandbox=True,
                    env={k:v for k,v in os.environ.items() if k.upper() in
                         {"PATH","TEMP","TMP","SYSTEMROOT","WINDIR","LOCALAPPDATA","PROGRAMFILES","USERPROFILE"}},
                    args=["--disable-background-networking", "--disable-extensions",
                          "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                          "--host-resolver-rules=MAP * ~NOTFOUND"])
                break
            except Exception:
                if channel is None:
                    raise
        try:
            context = await browser.new_context(viewport={"width":1280,"height":840},
                offline=True, accept_downloads=False, service_workers="block", reduced_motion="reduce")
            page = await context.new_page()
            url = "https://preview.invalid/index"
            mime = "image/svg+xml" if Path(attachment.name).suffix.lower() == ".svg" else "text/html"
            policy = ("sandbox allow-scripts; default-src 'none'; img-src data: blob:; font-src data:; "
                      "style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src data: blob:; "
                      "base-uri 'none'; form-action 'none'; connect-src 'none'")
            async def serve(route):
                if route.request.url == url and route.request.is_navigation_request():
                    await route.fulfill(body=attachment.data, content_type=mime+"; charset=utf-8",
                                        headers={"Content-Security-Policy":policy})
                else:
                    await route.abort()
            await context.route("**/*", serve)
            await page.goto(url, timeout=6500)
            await page.wait_for_timeout(650)
            height = min(10080, max(840, await page.evaluate("document.documentElement.scrollHeight")))
            return [await page.screenshot(type="jpeg", quality=91, animations="disabled",
                        clip={"x":0,"y":y,"width":1280,"height":min(1680,height-y)}, full_page=True,
                        timeout=4000) for y in range(0,height,1680)]
        finally:
            await browser.close()
