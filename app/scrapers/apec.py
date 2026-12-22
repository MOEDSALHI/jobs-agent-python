from __future__ import annotations

from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import structlog
from playwright.async_api import Page
from pydantic import HttpUrl

from ..models import Job
from .base import browser_page, job_url, prepare

log = structlog.get_logger()

URL = "https://www.apec.fr/candidat/recherche-emploi.html/emploi"
SELECTOR = 'a[href*="detail-offre"]'


def _parse_date(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%d/%m/%Y").replace(
            tzinfo=ZoneInfo("Europe/Paris")
        )
    except ValueError:
        return None


async def _extract_cards(page: Page) -> list[dict]:
    return await page.eval_on_selector_all(
        SELECTOR,
        """els => els.map(a => {
            const details = Array.from(a.querySelectorAll(".details-offer li"))
                                 .map(li => li.textContent.trim()).filter(Boolean);
            return {
                href: a.href,
                title: a.querySelector(".card-title, h2, h3")?.textContent.trim() || "",
                company: a.querySelector(".card-offer__company")?.textContent.trim() || "",
                contract: details[0] || "",
                location: details[1] || "",
                date: details[2] || ""
            };
        })""",
    )


async def scrape() -> list[Job]:
    jobs: dict[str, Job] = {}
    async with browser_page() as page:
        for query in ("développeur python", "développeur IA"):
            params = urlencode(
                {"motsCles": query, "anciennetePublication": 101850, "lieux": 711}
            )
            if not await prepare(f"{URL}?{params}", page, SELECTOR):
                break
            for item in await _extract_cards(page):
                url = job_url(item["href"], "apec")
                contract = item["contract"]
                if not url or not item["title"]:
                    continue
                if contract and not contract.lower().startswith(
                    ("cdi", "freelance", "indépendant")
                ):
                    continue
                jobs[url] = Job(
                    title=item["title"],
                    url=HttpUrl(url),
                    source="apec",
                    company=item["company"] or None,
                    location=" · ".join(filter(None, (item["location"], contract)))
                    or None,
                    posted_at=_parse_date(item["date"]),
                )
    log.info("apec_direct_jobs", count=len(jobs))
    return list(jobs.values())
