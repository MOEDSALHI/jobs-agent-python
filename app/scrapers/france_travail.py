"""Public APEC and HelloWork listings syndicated on France Travail."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import structlog
from bs4 import BeautifulSoup
from pydantic import HttpUrl

from ..models import Job
from ..scoring import development_role
from .base import job_url

log = structlog.get_logger()
BASE = "https://candidat.francetravail.fr"
SEARCHES = ("python", "fastapi", "django", "llm", "intelligence artificielle")
PAGE_SIZE = 100
MAX_PAGES = 3
MAX_DETAILS = 35
PARIS = ZoneInfo("Europe/Paris")


def _posted_at(label: str) -> datetime | None:
    label = label.lower().replace("’", "'")
    if "aujourd'hui" in label:
        days = 0
    elif "hier" in label:
        days = 1
    elif match := re.search(r"il y a (\d+) jours?", label):
        days = int(match[1])
    else:
        return None
    return datetime.now(PARIS).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(days=days)


def parse_list(html: str) -> tuple[dict[str, Job], int, int | None]:
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("li.result[data-id-offre]")
    heading = soup.select_one("h1.title")
    label = heading.get_text(" ", strip=True) if heading else ""
    match = re.match(r"([\d\s]+)\s+offre", label)
    total = int("".join(match[1].split())) if match else None
    if not cards and "aucune offre" not in label.lower():
        log.warning(
            "partner_no_cards",
            title=soup.title.get_text(strip=True) if soup.title else "",
        )
    jobs: dict[str, Job] = {}
    for card in cards:
        logo = card.select_one("img[alt]")
        title_el = card.select_one(".media-heading-title")
        contract_el = card.select_one(".contrat")
        reference = str(card["data-id-offre"])
        if not (logo and title_el and contract_el and reference.isalnum()):
            continue
        source = str(logo["alt"]).split(":")[-1].strip().lower()
        if source not in ("apec", "hellowork"):
            continue
        title = title_el.get_text(" ", strip=True)
        contract = next(contract_el.stripped_strings, "").split("\n")[0].strip()
        if contract not in (
            "CDI",
            "Profession libérale",
            "Travail indépendant",
            "Freelance",
        ):
            continue
        if not development_role(title):
            continue
        sub = card.select_one(".subtext")
        company = sub.get_text(strip=True) if sub else ""
        city = card.select_one(".subtext span")
        location = city.get_text(strip=True) if city else ""
        company = company.removesuffix(location).rstrip().removesuffix("-").strip()
        snippet = card.select_one(".description")
        date = card.select_one(".date")
        jobs[reference] = Job(
            title=title,
            url=HttpUrl(f"{BASE}/offres/recherche/detail/{reference}"),
            source=source,
            company=company or None,
            location=" · ".join(filter(None, (location, contract))),
            posted_at=_posted_at(date.get_text(strip=True)) if date else None,
            content=snippet.get_text(" ", strip=True) if snippet else None,
        )
    return jobs, len(cards), total


def partner_url(payload: dict, source: str) -> str | None:
    for zone, html in payload.get("_tapestry", {}).get("content", []):
        if zone != "contactZone":
            continue
        for anchor in BeautifulSoup(html, "html.parser").select("a[href]"):
            if link := job_url(str(anchor["href"]), source):
                return link
    return None


async def _enrich(client: httpx.AsyncClient, reference: str, job: Job) -> None:
    # The public listing loads the description and the outgoing link separately.
    try:
        detail = await client.get(f"/api-descriptifoffre/offre/{reference}")
        detail.raise_for_status()
        description = detail.json().get("descriptif")
        if isinstance(description, str) and description:
            job.content = description.replace("\\n", " ")
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.warning("partner_description_error", reference=reference, err=str(exc))

    try:
        response = await client.get(
            "/offres/recherche/detail.detailstandalone.postuler.contact:chargercontact",
            params={"t:ac": reference},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        response.raise_for_status()
        link = partner_url(response.json(), job.source)
        if link:
            job.url = HttpUrl(link)
        else:
            log.warning("partner_link_missing", reference=reference, source=job.source)
    except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
        # The public France Travail detail page remains usable on its own.
        log.warning("partner_link_error", reference=reference, err=str(exc))


async def scrape() -> list[Job]:
    jobs: dict[str, Job] = {}
    async with httpx.AsyncClient(
        base_url=BASE, timeout=12, follow_redirects=True
    ) as client:
        for query in SEARCHES:
            total = None
            for page in range(MAX_PAGES):
                start = page * PAGE_SIZE
                end = start + PAGE_SIZE - 1
                if total is not None:
                    if start >= total:
                        break
                    end = min(end, total - 1)
                params = {
                    "motsCles": query,
                    "lieux": "11R",
                    "tri": "1",
                    "emission": "3",
                    "offresPartenaires": "true",
                    "range": f"{start}-{end}",
                }
                try:
                    response = await client.get("/offres/recherche", params=params)
                    response.raise_for_status()
                    batch, count, total = parse_list(response.text)
                except httpx.HTTPError as exc:
                    log.warning(
                        "partner_list_error", query=query, page=page, err=str(exc)
                    )
                    break
                jobs.update(batch)
                if count < PAGE_SIZE:
                    break
                await asyncio.sleep(0.5)

        # Bound traffic even if the board returns many loosely related results.
        for reference, job in list(jobs.items())[:MAX_DETAILS]:
            await _enrich(client, reference, job)
            await asyncio.sleep(0.25)

    log.info("partner_jobs", count=len(jobs))
    return list(jobs.values())
