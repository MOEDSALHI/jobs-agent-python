"""Read the public job lists embedded in Welcome to the Jungle's métier pages."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import structlog
from pydantic import HttpUrl

from ..models import Job
from ..scoring import normalize
from .base import job_url

log = structlog.get_logger()

WTTJ_BASE = "https://www.welcometothejungle.com"
PAGES = ("developpeur-python", "ingenieur-ia", "machine-learning-engineer")
MAX_PAGES = 2
CONTRACTS = {"full_time": "CDI", "freelance": "Freelance"}
REMOTE = {
    "partial": "Télétravail partiel",
    "full": "Full remote",
    "punctual": "Télétravail ponctuel",
}
INITIAL_DATA = re.compile(r"window\.__INITIAL_DATA__\s*=\s*")


def extract_postings(html: str) -> tuple[list[dict], int]:
    marker = INITIAL_DATA.search(html)
    if not marker:
        raise ValueError("window.__INITIAL_DATA__ absent")
    # The server serializes React Query data twice. Never execute inline scripts.
    data, _ = json.JSONDecoder().raw_decode(html, marker.end())
    if isinstance(data, str):
        data = json.loads(data)
    for query in data.get("queries", []):
        state = query.get("state", {}).get("data")
        if not isinstance(state, dict):
            continue
        for result in state.get("results") or []:
            # Other results on the same page contain companies and articles.
            jobs = [
                h
                for h in result.get("hits", [])
                if isinstance(h, dict) and "contract_type" in h and "organization" in h
            ]
            if jobs:
                return jobs, result.get("nbPages") or 1
    return [], 0


def _in_region(office: dict) -> bool:
    region = normalize(office.get("local_state") or office.get("state") or "")
    if region:
        return region == "ile-de-france"
    # Some imported jobs only have a city.
    return normalize(office.get("city") or "") in {
        "paris",
        "boulogne-billancourt",
        "courbevoie",
        "puteaux",
        "nanterre",
        "la defense",
        "levallois-perret",
        "issy-les-moulineaux",
        "rueil-malmaison",
    }


def _build_job(raw: dict) -> Job | None:
    org = raw.get("organization") or {}
    org_slug = (org.get("website_organization") or {}).get("slug") or org.get("slug")
    slug = raw.get("slug")
    title = (raw.get("name") or "").strip()
    contract = CONTRACTS.get(raw.get("contract_type") or "")
    if not (org_slug and slug and title and contract):
        return None
    url = job_url(f"{WTTJ_BASE}/fr/companies/{org_slug}/jobs/{slug}", "wttj")
    if not url:
        return None

    offices = raw.get("offices") or [raw.get("office") or {}]
    office = next((o for o in offices if _in_region(o)), None)
    if not office:
        return None
    city = office.get("local_city") or office.get("city") or "Île-de-France"
    location = " · ".join(
        filter(None, (city, contract, REMOTE.get(raw.get("remote") or "")))
    )
    try:
        posted = datetime.fromisoformat(raw.get("published_at") or "")
    except ValueError:
        return None
    if not posted.tzinfo:
        posted = posted.replace(tzinfo=timezone.utc)

    parts = [raw.get("summary"), *(raw.get("key_missions") or [])]
    return Job(
        title=title,
        url=HttpUrl(url),
        source="wttj",
        company=org.get("name"),
        location=location,
        posted_at=posted.astimezone(timezone.utc),
        content=" ".join(p for p in parts if isinstance(p, str)) or None,
    )


async def scrape() -> list[Job]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    jobs: dict[str, Job] = {}
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        for category in PAGES:
            url = f"{WTTJ_BASE}/fr/pages/emploi-{category}"
            for page in range(1, MAX_PAGES + 1):
                try:
                    response = await client.get(
                        url, params={"page": page} if page > 1 else None
                    )
                    response.raise_for_status()
                    hits, pages = extract_postings(response.text)
                except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
                    log.warning(
                        "wttj_page_error", category=category, page=page, err=str(exc)
                    )
                    break
                if not hits:
                    log.warning("wttj_no_postings", category=category, page=page)
                    break
                for hit in hits:
                    try:
                        job = _build_job(hit)
                    except (ValueError, AttributeError, TypeError) as exc:
                        log.warning("wttj_invalid_card", err=str(exc))
                        continue
                    if job and job.posted_at and job.posted_at >= cutoff:
                        jobs[str(job.url)] = job
                if page >= pages:
                    break
                await asyncio.sleep(0.5)

    log.info("wttj_jobs", count=len(jobs))
    return list(jobs.values())
