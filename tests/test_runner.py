from unittest.mock import AsyncMock

import pytest
from pydantic import HttpUrl

from app import runner
from app.config import Settings
from app.models import Job
from app.scoring import matches_profile, score
from app.store import load_jobs

KEYWORDS = Settings(KEYWORDS=Settings.model_fields["KEYWORDS"].default).keywords


def make_job(title, content="", ref=1, source="hellowork"):
    return Job(
        title=title,
        content=content,
        source=source,
        url=HttpUrl(f"https://www.hellowork.com/fr-fr/emplois/{ref}.html"),
    )


@pytest.mark.parametrize(
    "title,content",
    [
        ("Développeur Python confirmé", ""),
        ("Software Engineer", "Créer des API avec Django et FastAPI"),
        ("Ingénieur IA générative", ""),
        ("Senior AI Engineer", ""),
        ("Développeur full-stack", "Construire des agents LLM avec LangGraph"),
        ("Développeuse Python / Vue.js", ""),
    ],
)
def test_matches_python_and_ai(title, content):
    assert matches_profile(make_job(title, content), KEYWORDS)


@pytest.mark.parametrize(
    "title,content",
    [
        ("Développeur Java / Kotlin", "Nous explorons aussi l’IA et Python"),
        ("Développeur Backend", "paiement et gestion financière"),
        ("Ingénieur QA - automatisation des tests IA", "Python"),
        ("Product Owner IA", "FastAPI"),
        ("Data Analyst Python", "LLM"),
        ("Stage Développeur Python", ""),
        ("Développeur junior Python", ""),
        ("Ingénieur commercial", "solutions IA"),
    ],
)
def test_avoids_mismatches(title, content):
    assert not matches_profile(make_job(title, content), KEYWORDS)


def test_ties_favor_senior_backend_stack_and_applied_ai():
    strong = make_job(
        "Développeur Python Senior", "FastAPI, React, déploiement d'agents IA"
    )
    assert score(strong, KEYWORDS) > score(make_job("Développeur Python"), KEYWORDS)


@pytest.fixture
def notifications(tmp_path, monkeypatch):
    cfg = Settings(
        KEYWORDS=",".join(KEYWORDS),
        STATE_PATH=str(tmp_path / "jobs.json"),
        MAIL_TO="test",
        MAIL_SMTP_HOST="test",
        MAIL_SMTP_USER="test",
        MAIL_SMTP_PASS="test",
    )
    monkeypatch.setattr(runner, "S", cfg)
    email, telegram = AsyncMock(), AsyncMock()
    monkeypatch.setattr(runner, "send_email", email)
    monkeypatch.setattr(runner, "send_tg", telegram)
    return email, telegram


@pytest.mark.asyncio
async def test_batch_survives_blocked_source_merges_and_notifies_once(
    monkeypatch, notifications
):
    email, telegram = notifications
    direct = make_job("Software Engineer")
    detailed = make_job("Software Engineer", "Django, FastAPI et React")
    apec = make_job("Développeur Python Senior IA", ref=2, source="apec")
    wttj = make_job("Ingénieur IA", ref=3, source="wttj")
    monkeypatch.setattr(
        runner.apec, "scrape", AsyncMock(side_effect=RuntimeError("403"))
    )
    monkeypatch.setattr(runner.hellowork, "scrape", AsyncMock(return_value=[direct]))
    monkeypatch.setattr(
        runner.france_travail, "scrape", AsyncMock(return_value=[detailed, apec])
    )
    monkeypatch.setattr(runner.wttj, "scrape", AsyncMock(return_value=[wttj]))
    monkeypatch.setattr(runner.freework, "scrape", AsyncMock(return_value=[]))
    preview = await runner.collect_matches()
    assert preview == [apec, detailed, wttj]
    email.assert_not_awaited()
    assert not load_jobs(runner.S.STATE_PATH)
    assert await runner.run_once() == preview
    assert await runner.run_once() == []
    email.assert_awaited_once_with(preview)
    telegram.assert_awaited_once_with(preview)
    assert len(load_jobs(runner.S.STATE_PATH)) == 3


@pytest.mark.asyncio
async def test_mail_failure_and_overflow_do_not_lose_jobs(monkeypatch, notifications):
    email, telegram = notifications
    jobs = [make_job("Développeur Python", ref=i) for i in range(41)]
    monkeypatch.setattr(runner, "collect_matches", AsyncMock(return_value=jobs))
    email.side_effect = RuntimeError("SMTP error")
    with pytest.raises(RuntimeError, match="SMTP error"):
        await runner.run_once()
    assert not load_jobs(runner.S.STATE_PATH)
    telegram.assert_not_awaited()
    email.side_effect = None
    assert await runner.run_once() == jobs[:40]
    telegram.assert_awaited_once_with(jobs[:20])
    assert await runner.run_once() == jobs[40:]
    assert await runner.run_once() == []


def test_preview_only_shows_escaped_content_and_skills():
    from app.notify_email import render_html

    html = render_html(
        [make_job("Développeur <Python>", "FastAPI et RAG")], preview=True
    )
    assert "Aperçu" in html
    assert "Développeur &lt;Python&gt;" in html
    assert "Python · FastAPI · RAG" in html


@pytest.mark.asyncio
async def test_preview_source_selection_includes_partner_without_other_boards(
    monkeypatch,
):
    apec = make_job("Développeur Python", source="apec")
    monkeypatch.setattr(runner.apec, "scrape", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        runner.france_travail,
        "scrape",
        AsyncMock(return_value=[apec, make_job("AI Engineer", ref=2)]),
    )
    for module in (runner.hellowork, runner.wttj, runner.freework):
        monkeypatch.setattr(module, "scrape", AsyncMock(return_value=[]))
    assert await runner.collect_matches(["apec"]) == [apec]
    for module in (runner.hellowork, runner.wttj, runner.freework):
        module.scrape.assert_not_awaited()
