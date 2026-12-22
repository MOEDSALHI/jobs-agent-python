from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Collection

import structlog

from .config import S
from .models import Job
from .notify_email import send_email
from .notify_telegram import send_tg
from .scoring import matches_profile, score
from .scrapers import apec, france_travail, freework, hellowork, wttj
from .store import save_new, unseen_jobs

log = structlog.get_logger()
_delivery_lock = asyncio.Lock()


def match_keywords(job: Job) -> bool:
    return matches_profile(job, S.keywords)


async def collect_matches(sources: Collection[str] | None = None) -> list[Job]:
    """Collect and rank jobs without touching the state or notification channels."""
    scrapers = {
        "apec": apec.scrape,
        "hellowork": hellowork.scrape,
        "france_travail": france_travail.scrape,
        "wttj": wttj.scrape,
        "freework": freework.scrape,
    }
    if sources is not None:
        selected = set(sources)
        if selected.intersection({"apec", "hellowork"}):
            selected.add("france_travail")
        scrapers = {name: fn for name, fn in scrapers.items() if name in selected}
    batches = await asyncio.gather(
        *(scrape() for scrape in scrapers.values()), return_exceptions=True
    )
    jobs: dict[str, Job] = {}
    for name, batch in zip(scrapers, batches, strict=True):
        if isinstance(batch, BaseException):
            log.warning("scrape_err", source=name, err=str(batch))
            continue
        for job in batch:
            if sources is not None and job.source not in sources:
                continue
            key = str(job.url)
            # Direct and syndicated offers share a canonical URL. Prefer the
            # detailed version so the profile can match terms absent from the title.
            if key not in jobs or len(job.content or "") > len(jobs[key].content or ""):
                jobs[key] = job

    matches = [job for job in jobs.values() if match_keywords(job)]
    for job in matches:
        job.score = score(job, S.keywords)
    log.info(
        "filter_stats",
        raw=dict(Counter(j.source for j in jobs.values())),
        kept=dict(Counter(j.source for j in matches)),
    )
    return sorted(matches, key=lambda job: -job.score)


async def run_once() -> list[Job]:
    log.info("run_start")
    if not all((S.MAIL_SMTP_HOST, S.MAIL_SMTP_USER, S.MAIL_SMTP_PASS, S.MAIL_TO)):
        raise ValueError(
            "Configuration SMTP incomplète. Utiliser scratch_test.py pour un aperçu."
        )
    filtered = await collect_matches()
    # An API request and the scheduler may finish collecting at the same time.
    async with _delivery_lock:
        # Do not mark overflow or failed email deliveries as already notified.
        new = unseen_jobs(S.STATE_PATH, filtered)[:40]
        if new:
            await send_email(new)
            save_new(S.STATE_PATH, new, max_jobs=S.MAX_STORED_JOBS)
            await send_tg(new[:20])

    log.info("run_end", new=len(new), total=len(filtered))
    return new
