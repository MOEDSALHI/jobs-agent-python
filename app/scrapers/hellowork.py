from __future__ import annotations

from urllib.parse import urlencode

import structlog
from playwright.async_api import Page
from pydantic import HttpUrl

from ..models import Job
from .base import browser_page, job_url, prepare

log = structlog.get_logger()

URL = "https://www.hellowork.com/fr-fr/emploi/recherche.html"
SELECTOR = 'a[data-cy="offerTitle"], a[href*="/fr-fr/emplois/"]:has(h3)'


async def _extract_cards(page: Page) -> list[dict]:
    return await page.eval_on_selector_all(
        SELECTOR,
        """els => els.map(a => {
            const card = a.closest('li, article') || a;
            const text = sel => card.querySelector(sel)?.textContent.trim() || '';
            const field = name => card.querySelector('input[name="'+name+'"]')?.value.trim();
            return {
                href: a.href,
                title: field('title') || text("h3 > span:first-child, h3 > p:first-child")
                                      || text('h3') || a.getAttribute('title') || '',
                company: field('company') || text('h3 .typo-s, [data-cy="companyName"]'),
                location: text('[data-cy="localisationCard"]'),
                contract: text('[data-cy="contractCard"]'),
                remote: text('[data-cy="contractTag"]'),
            };
        })""",
    )


async def scrape() -> list[Job]:
    jobs: dict[str, Job] = {}
    async with browser_page() as page:
        for query in ("Développeur Python", "Développeur IA"):
            for number in (1, 2):
                params = urlencode(
                    {
                        "k": query,
                        "l": "Île-de-France",
                        "d": "3j",
                        "c": ["CDI", "Independant"],
                        "p": number,
                    },
                    doseq=True,
                )
                if not await prepare(f"{URL}?{params}", page, SELECTOR):
                    return list(jobs.values())
                for item in await _extract_cards(page):
                    url = job_url(item["href"], "hellowork")
                    if not url or not item["title"]:
                        continue
                    location = " · ".join(
                        filter(
                            None,
                            (
                                item["location"],
                                item["contract"],
                                item["remote"],
                            ),
                        )
                    )
                    jobs[url] = Job(
                        title=item["title"],
                        url=HttpUrl(url),
                        source="hellowork",
                        company=item["company"] or None,
                        location=location or None,
                    )
                if not await page.locator('a[rel="next"], a[href*="p=2"]').count():
                    break
    log.info("hellowork_direct_jobs", count=len(jobs))
    return list(jobs.values())
