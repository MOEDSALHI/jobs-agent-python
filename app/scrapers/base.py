from contextlib import asynccontextmanager
import re
from urllib.parse import unquote, urlsplit

import structlog
from playwright.async_api import Page, TimeoutError as PwTimeout, async_playwright

log = structlog.get_logger()

JOB_PATTERNS = {
    "hellowork": re.compile(r"/fr-fr/emplois?/\d+\.html"),
    "apec": re.compile(
        r"/candidat/recherche-emploi\.html/emploi/detail-offre/[\dA-Za-z]+"
    ),
    "wttj": re.compile(r"/fr/companies/[^/]+/jobs/[^/]+"),
}
HOSTS = {
    "apec": "www.apec.fr",
    "hellowork": "www.hellowork.com",
    "wttj": "www.welcometothejungle.com",
}


def job_url(href: str, source: str) -> str | None:
    """Only keep links to the expected board. Tracking parameters vary between feeds."""
    try:
        parts = urlsplit(href)
    except ValueError:
        return None
    host = HOSTS[source]
    path = parts.path.rstrip("/")
    if parts.scheme not in ("http", "https") or parts.hostname not in (host, host[4:]):
        return None
    if not JOB_PATTERNS[source].fullmatch(path):
        return None
    return f"https://{host}{path}"


def slug_to_title(href: str) -> str:
    segment = urlsplit(href).path.rstrip("/").split("/")[-1].removesuffix(".html")
    return re.sub(r"[-_]+", " ", unquote(segment)).strip()


@asynccontextmanager
async def browser_page():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            yield await browser.new_page(
                locale="fr-FR", viewport={"width": 1366, "height": 900}
            )
        finally:
            await browser.close()


async def prepare(url: str, page: Page, selector: str) -> bool:
    """Wait for actual results, without interacting with cookie or challenge pages."""
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        if response is None or not response.ok:
            log.warning(
                "search_http_error",
                url=url,
                status=response.status if response else None,
            )
            return False
        await page.wait_for_selector(selector, state="attached", timeout=10000)
        return True
    except PwTimeout:
        log.warning("search_timeout", url=url)
        return False
