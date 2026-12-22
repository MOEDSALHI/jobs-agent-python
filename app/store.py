import json
import hashlib
from pathlib import Path
from typing import Iterable, List
from datetime import datetime, timezone

from .models import Job


def _h(url: str) -> str:
    return hashlib.sha1(str(url).encode()).hexdigest()


def load_jobs(state_path: str) -> list[dict]:
    path = Path(state_path)

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"jobs": []}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return []

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("jobs", [])
    except Exception:
        return []


def save_jobs(state_path: str, jobs: list[dict], max_jobs: int = 1000) -> None:
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    trimmed_jobs = jobs[-max_jobs:]

    payload = {"jobs": trimmed_jobs}
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _unseen(existing_jobs: list[dict], jobs: Iterable[Job]) -> list[Job]:
    existing_hashes = {job["url_hash"] for job in existing_jobs}
    new: List[Job] = []
    for job in jobs:
        url_hash = _h(str(job.url))
        if url_hash in existing_hashes:
            continue
        existing_hashes.add(url_hash)
        new.append(job)
    return new


def unseen_jobs(state_path: str, jobs: Iterable[Job]) -> list[Job]:
    return _unseen(load_jobs(state_path), jobs)


def save_new(state_path: str, jobs: Iterable[Job], max_jobs: int = 1000) -> list[Job]:
    existing_jobs = load_jobs(state_path)
    new = _unseen(existing_jobs, jobs)
    for job in new:
        job_dict = {
            "url_hash": _h(str(job.url)),
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "url": str(job.url),
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
            "source": job.source,
            "score": job.score,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        existing_jobs.append(job_dict)

    save_jobs(state_path, existing_jobs, max_jobs)
    return new
