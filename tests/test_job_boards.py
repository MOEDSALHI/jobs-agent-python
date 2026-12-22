import json
from datetime import datetime, timedelta, timezone
from functools import partial
from unittest.mock import AsyncMock

import httpx
import pytest

from app.scrapers import france_travail as ft, wttj
from app.scrapers.base import job_url


def partner_card(ref="1234", source="APEC", contract="CDI"):
    return f"""
    <li class="result" data-id-offre="{ref}">
      <img alt="Origine de l'offre : {source}">
      <h2><span class="media-heading-title">Développeur Backend Senior</span></h2>
      <p class="subtext">Acme &amp; Co
      &nbsp;-&nbsp;<span>92 - Courbevoie</span></p>
      <p class="description">Conception et développement...</p>
      <p class="contrat visible-xs">{contract}
      &nbsp;-&nbsp;Temps plein</p>
      <p class="date">Publié hier</p>
    </li>"""


def test_partner_source_contract_and_fields():
    html = '<h1 class="title">1 240 offres</h1>' + "".join(
        (
            partner_card(),
            partner_card("2000", "HELLOWORK", "Profession libérale"),
            partner_card("3000", "France Travail"),
            partner_card("4000", contract="CDD"),
            partner_card("5000", "JOBIJOBA"),
            partner_card("6000").replace("Senior", "Junior"),
        )
    )
    jobs, count, total = ft.parse_list(html)
    assert (count, total) == (6, 1240)
    assert [job.source for job in jobs.values()] == ["apec", "hellowork"]
    job = jobs["1234"]
    assert job.company == "Acme & Co"
    assert job.location == "92 - Courbevoie · CDI"
    assert job.posted_at.date() == (datetime.now(ft.PARIS) - timedelta(days=1)).date()


def test_link_must_belong_to_board():
    assert not job_url(
        "https://www.hellowork.com.fake.org/fr-fr/emplois/123.html", "hellowork"
    )
    assert not job_url(
        "https://www.hellowork.com/fr-fr/emploi/recherche.html", "hellowork"
    )
    assert not job_url("https://www.apec.fr/candidat/recherche-emploi.html", "apec")
    url = "https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/123456789W"
    assert job_url(url + "?xtor=AL-406#top", "apec") == url


@pytest.mark.asyncio
async def test_partner_pagination_and_resolution(monkeypatch):
    ranges = []

    def respond(request):
        if request.url.path == "/offres/recherche":
            assert request.url.params["emission"] == "3"
            assert request.url.params["lieux"] == "11R"
            ranges.append(request.url.params["range"])
            cards = (
                partner_card() + partner_card("7777", "JOBIJOBA")
                if len(ranges) == 1
                else (partner_card("4321", "HELLOWORK"))
            )
            return httpx.Response(200, text='<h1 class="title">3 offres</h1>' + cards)
        if request.url.path.startswith("/api-descriptifoffre/"):
            return httpx.Response(200, json={"descriptif": "Python, FastAPI et React"})
        assert request.method == "GET"
        assert request.headers["X-Requested-With"] == "XMLHttpRequest"
        if request.url.params["t:ac"] == "1234":
            return httpx.Response(503)
        html = """<a href="https://invalid.example/job"></a>
            <a href="https://www.hellowork.com/fr-fr/emplois/42.html?utm_source=ft"></a>"""
        return httpx.Response(
            200, json={"_tapestry": {"content": [["contactZone", html]]}}
        )

    monkeypatch.setattr(ft, "PAGE_SIZE", 2)
    monkeypatch.setattr(ft, "SEARCHES", ("python",))
    monkeypatch.setattr(ft.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)),
    )
    jobs = await ft.scrape()
    assert ranges == ["0-1", "2-2"]
    assert len(jobs) == 2
    assert str(jobs[0].url) == ft.BASE + "/offres/recherche/detail/1234"
    assert str(jobs[1].url) == "https://www.hellowork.com/fr-fr/emplois/42.html"
    assert all("FastAPI" in job.content for job in jobs)


def wttj_hit(**fields):
    return {
        "name": "Software Engineer",
        "organization": {"slug": "acme", "name": "Acme"},
        "slug": "software-engineer_paris",
        "contract_type": "full_time",
        "offices": [
            {"city": "Lyon", "state": "Auvergne-Rhone-Alpes"},
            {"city": "Courbevoie", "local_state": "Île-de-France"},
        ],
        "remote": "partial",
        "published_at": datetime.now(timezone.utc).isoformat(),
        "summary": "Développement Python",
        "key_missions": ["Concevoir des API FastAPI", "Déployer des agents IA"],
        **fields,
    }


def page_html(hits):
    data = {
        "queries": [
            {"state": {"data": None}},
            {
                "state": {
                    "data": {
                        "results": [
                            {"hits": [{"name": "Article"}]},
                            {"hits": hits, "nbPages": 2},
                        ]
                    }
                }
            },
        ]
    }
    return f"<script>window.__INITIAL_DATA__ = {json.dumps(json.dumps(data))};</script>"


def test_wttj_public_job_data():
    hits, pages = wttj.extract_postings(page_html([wttj_hit()]))
    assert len(hits) == 1 and pages == 2
    job = wttj._build_job(hits[0])
    assert job.company == "Acme"
    assert str(job.url).endswith("/fr/companies/acme/jobs/software-engineer_paris")
    assert job.location == "Courbevoie · CDI · Télétravail partiel"
    assert "FastAPI" in job.content
    assert wttj._build_job(wttj_hit(contract_type="apprenticeship")) is None
    assert wttj._build_job(wttj_hit(offices=[{"city": "Lyon"}])) is None


@pytest.mark.asyncio
async def test_wttj_blocked_category_old_jobs_and_repeated_pages(monkeypatch):
    def respond(request):
        if request.url.path.endswith("python"):
            return httpx.Response(403)
        if request.url.params.get("page") == "2":
            return httpx.Response(
                200, text=page_html([wttj_hit(), wttj_hit(slug="second")])
            )
        return httpx.Response(
            200,
            text=page_html(
                [
                    wttj_hit(),
                    wttj_hit(slug="expired", published_at="2020-01-01T10:00:00Z"),
                    wttj_hit(slug=None),
                    wttj_hit(slug="invalid", published_at="no-date"),
                ]
            ),
        )

    monkeypatch.setattr(wttj, "PAGES", ("developpeur-python", "ingenieur-ia"))
    monkeypatch.setattr(wttj.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)),
    )
    jobs = await wttj.scrape()
    assert [job.url.path.split("/")[-1] for job in jobs] == [
        "software-engineer_paris",
        "second",
    ]
