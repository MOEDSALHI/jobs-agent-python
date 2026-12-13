"""Free-Work parsing, on a minimal page shaped like the real Nuxt payload
(a flat JSON array where object/array values are indices into the array)."""
import json
import os

for _k in ("MAIL_SMTP_HOST", "MAIL_SMTP_USER", "MAIL_SMTP_PASS", "MAIL_TO"):
    os.environ.setdefault(_k, "test")

from app.scrapers.freework import build_job, extract_postings  # noqa: E402


def _page(*postings: dict) -> str:
    """Flatten postings into a Nuxt-style payload wrapped in a page."""
    payload: list = [["ShallowReactive", 1], {"data": 2}, []]

    def add(value) -> int:
        idx = len(payload)
        if isinstance(value, dict):
            payload.append({})
            payload[idx].update({k: add(v) for k, v in value.items()})
        elif isinstance(value, list):
            payload.append([])
            payload[idx].extend(add(v) for v in value)
        else:
            payload.append(value)
        return idx

    for p in postings:
        payload[2].append(add(p))
    return (
        '<html><script type="application/json" data-nuxt-data="nuxt-app" '
        f'id="__NUXT_DATA__">{json.dumps(payload)}</script></html>'
    )


def posting(**overrides) -> dict:
    base = {
        "id": 695588,
        "slug": "software-engineer-python-fastapi",
        "title": "Software engineer Python & FastAPI",
        "description": "<p>Backend en <strong>Python</strong> avec FastAPI.</p>",
        "publishedAt": "2026-12-09T18:34:28+01:00",
        "annualSalary": None,
        "dailySalary": "550 €",
        "contracts": ["contractor"],
        "external": False,
        "skills": [{"name": "FastAPI"}, {"name": "Python"}],
        "location": {"label": "Île-de-France, France"},
        "company": {"name": "MITEM"},
        "job": {"slug": "developpeur-python"},
    }
    return {**base, **overrides}


def test_extract_and_build():
    postings = extract_postings(_page(posting()))
    assert len(postings) == 1
    job = build_job(postings[0])
    assert job is not None
    assert job.title == "Software engineer Python & FastAPI"
    assert str(job.url) == (
        "https://www.free-work.com/fr/tech-it/job-mission/"
        "developpeur-python/software-engineer-python-fastapi"
    )
    assert job.company == "MITEM"
    assert job.location == "Île-de-France · Freelance · 550 €/jour"
    assert job.posted_at is not None and job.posted_at.isoformat() == "2026-12-09T17:34:28+00:00"
    assert "Backend en Python avec FastAPI." in (job.content or "")


def test_cdi_with_annual_salary():
    job = build_job(posting(contracts=["permanent"], annualSalary="60k-100k €", dailySalary=None,
                            location={"label": "Paris, Île-de-France, France"}))
    assert job is not None
    assert job.location == "Paris, Île-de-France · CDI · 60k-100k €"


def test_skips_external_and_unwanted_contracts():
    assert build_job(posting(external=True)) is None
    assert build_job(posting(contracts=["internship"])) is None


def test_page_without_payload():
    assert extract_postings("<html>blocked</html>") == []
