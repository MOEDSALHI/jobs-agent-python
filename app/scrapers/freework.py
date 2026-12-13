"""Free-Work (free-work.com) scraper.

The search page is server-side rendered by Nuxt: every job card's data is
embedded in the page as a JSON payload (<script id="__NUXT_DATA__">), so we
read that with a plain HTTP request instead of driving a browser.

Results are sorted by date; we walk pages until offers get older than
MAX_AGE, which is usually one to three requests per run.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, List

import httpx
import structlog

from ..models import Job

log = structlog.get_logger()

BASE = "https://www.free-work.com"
SEARCH_URL = f"{BASE}/fr/tech-it/jobs"
SEARCH_PARAMS = {
    "query": "python",
    "locations": "fr~ile-de-france~~",
    "sort": "date",
}
MAX_AGE = timedelta(days=3)   # same window as the HelloWork search (d=3j)
MAX_PAGES = 10                # safety cap; 16 offers per page
PAGE_DELAY_S = 1.5            # be gentle with the site between pages

# Contract types to keep (Free-Work ids) and their display labels.
CONTRACTS = {
    "permanent": "CDI",
    "contractor": "Freelance",
}
OTHER_CONTRACT_LABELS = {
    "fixed-term": "CDD",
    "internship": "Stage",
    "apprenticeship": "Alternance",
}

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

NUXT_DATA = re.compile(
    r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S
)
JOB_KEYS = {"slug", "title", "publishedAt", "contracts", "location", "company", "job"}
# Nuxt wraps reactive values as ["Reactive", ref] etc.; unwrap them.
WRAPPERS = {"Reactive", "ShallowReactive", "Ref", "ShallowRef", "EmptyRef", "EmptyShallowRef"}


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _html_to_text(html: str) -> str:
    p = _TextOnly()
    p.feed(html or "")
    return re.sub(r"\s+", " ", " ".join(p.parts)).strip()


def _resolve(payload: list, value: Any, depth: int = 0) -> Any:
    """Resolve one value of Nuxt's flattened payload (refs are list indices)."""
    if depth > 8:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return value
    if not 0 <= value < len(payload):
        return None  # negative ints encode undefined/NaN/etc.
    node = payload[value]
    if isinstance(node, dict):
        return {k: _resolve(payload, v, depth + 1) for k, v in node.items()}
    if isinstance(node, list):
        if len(node) == 2 and isinstance(node[0], str) and node[0] in WRAPPERS:
            return _resolve(payload, node[1], depth)
        return [_resolve(payload, v, depth + 1) for v in node]
    return node


def extract_postings(html: str) -> list[dict]:
    """All job postings embedded in a Free-Work search page."""
    m = NUXT_DATA.search(html)
    if not m:
        return []
    payload = json.loads(m.group(1))
    return [
        {k: _resolve(payload, v) for k, v in node.items()}
        for node in payload
        if isinstance(node, dict) and JOB_KEYS <= node.keys()
    ]


def _parse_date(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def build_job(p: dict) -> Job | None:
    job_slug = (p.get("job") or {}).get("slug")
    slug = p.get("slug")
    title = (p.get("title") or "").strip()
    if not job_slug or not slug or len(title) < 3:
        return None
    # "External" offers are aggregated from other boards: they have no page
    # on Free-Work (the URL redirects to a search with ?expire=1) and the
    # payload carries no link to the original, so they are not actionable.
    if p.get("external"):
        return None

    contracts = p.get("contracts") or []
    if not any(c in CONTRACTS for c in contracts):
        return None
    labels = [CONTRACTS.get(c) or OTHER_CONTRACT_LABELS.get(c, c) for c in contracts]

    pay = p.get("annualSalary") or (
        f"{p['dailySalary']}/jour" if p.get("dailySalary") else None
    )
    city = ((p.get("location") or {}).get("label") or "").replace(", France", "")
    location = " · ".join(x for x in (city, " / ".join(labels), pay) if x) or None

    skills = [s.get("name", "") for s in (p.get("skills") or []) if isinstance(s, dict)]
    content = " ".join([_html_to_text(p.get("description") or ""), *skills]).strip()

    return Job(
        title=title,
        url=f"{BASE}/fr/tech-it/job-mission/{job_slug}/{slug}",  # type: ignore[arg-type]
        source="freework",
        company=((p.get("company") or {}).get("name") or None),
        location=location,
        posted_at=_parse_date(p.get("publishedAt")),
        content=content or None,
    )


async def scrape() -> List[Job]:
    cutoff = datetime.now(timezone.utc) - MAX_AGE
    out: list[Job] = []
    seen: set[str] = set()

    headers = {"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"}
    async with httpx.AsyncClient(headers=headers, timeout=30, follow_redirects=True) as client:
        for page in range(1, MAX_PAGES + 1):
            if page > 1:
                await asyncio.sleep(PAGE_DELAY_S)
            resp = await client.get(SEARCH_URL, params={**SEARCH_PARAMS, "page": page})
            if resp.status_code != 200:
                log.warning("freework_http_error", page=page, status=resp.status_code)
                break

            postings = extract_postings(resp.text)
            if not postings:
                log.warning("freework_no_postings", page=page)
                break

            reached_old = False
            for p in postings:
                posted = _parse_date(p.get("publishedAt"))
                if posted and posted < cutoff:
                    reached_old = True
                    continue
                job = build_job(p)
                if job and str(job.url) not in seen:
                    seen.add(str(job.url))
                    out.append(job)
            if reached_old:
                break

    log.info("freework_jobs", count=len(out), pages=page)
    return out
