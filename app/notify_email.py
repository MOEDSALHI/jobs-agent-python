from __future__ import annotations

import asyncio
from collections import defaultdict
from email.message import EmailMessage
from datetime import datetime
from typing import List

import structlog
from aiosmtplib import SMTP
from aiosmtplib.errors import SMTPException
from jinja2 import Template

from .config import S, TZINFO
from .models import Job
from .scoring import matched_skills

log = structlog.get_logger()


def _format_date(job: Job) -> str:
    if not job.posted_at:
        return "Date non disponible"
    return job.posted_at.astimezone(TZINFO).strftime("%d/%m/%Y")


def _format_company(job: Job) -> str:
    return job.company.strip() if job.company else "Entreprise non disponible"


def _format_location(job: Job) -> str:
    return job.location.strip() if job.location else "Localisation non disponible"


def _group_jobs_by_source(jobs: List[Job]) -> dict[str, List[Job]]:
    grouped: dict[str, List[Job]] = defaultdict(list)
    for job in jobs:
        grouped[job.source].append(job)

    # Tri interne par score décroissant
    for source in grouped:
        grouped[source] = sorted(grouped[source], key=lambda j: -j.score)

    return dict(sorted(grouped.items(), key=lambda item: item[0]))


TPL = Template(
    """
    <!DOCTYPE html>
    <html lang="fr">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Offres Python et IA du {{ date }}</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #222; line-height: 1.5; max-width: 1100px; margin: 24px auto; padding: 0 16px;">
      <h2 style="margin-bottom: 8px;">Offres Python et IA du {{ date }} ({{ total }})</h2>
      <p style="margin-top: 0; color: #666;">
        {{ "Aperçu incluant les offres déjà vues" if preview else "Nouvelles offres" }}
        · Île-de-France · CDI et freelance<br>
        Le score favorise Python, l’IA appliquée, les frameworks web et les postes seniors.
        Les compétences repérées figurent sous chaque titre.
      </p>

      {% for source, jobs in grouped_jobs.items() %}
        <h3 style="margin-top: 24px; margin-bottom: 8px; color: #0f172a;">
          {{ names.get(source, source) }} ({{ jobs|length }})
        </h3>

        <table cellpadding="8" cellspacing="0" border="0" width="100%" style="border-collapse: collapse; margin-bottom: 16px;">
          <thead>
            <tr style="background-color: #f3f4f6; text-align: left;">
              <th>Titre</th>
              <th>Entreprise</th>
              <th>Lieu et contrat</th>
              <th>Date</th>
              <th>Score</th>
            </tr>
          </thead>
          <tbody>
            {% for j in jobs %}
              <tr style="border-bottom: 1px solid #e5e7eb;">
                <td>
                  <a href="{{ j.url }}" style="color: #2563eb; text-decoration: none;">
                    {{ j.title }}
                  </a>
                  <div style="font-size: 13px; color: #475569;">{{ matched_skills(j) }}</div>
                </td>
                <td>{{ company(j) }}</td>
                <td>{{ location(j) }}</td>
                <td>{{ posted(j) }}</td>
                <td>{{ "%.1f"|format(j.score) }}</td>
              </tr>
            {% endfor %}
          </tbody>
        </table>
      {% endfor %}
    </body>
    </html>
    """,
    autoescape=True,
)


def render_html(jobs: list[Job], *, preview: bool = False) -> str:
    return TPL.render(
        grouped_jobs=_group_jobs_by_source(jobs),
        names={
            "apec": "APEC",
            "hellowork": "HelloWork",
            "wttj": "Welcome to the Jungle",
            "freework": "Free-Work",
        },
        date=datetime.now(TZINFO).strftime("%d/%m/%Y"),
        preview=preview,
        total=len(jobs),
        posted=_format_date,
        company=_format_company,
        location=_format_location,
        matched_skills=matched_skills,
    )


async def send_email(jobs: List[Job]) -> None:
    if not jobs:
        log.info("email_skip_empty")
        return

    email_msg = EmailMessage()
    email_msg["From"] = S.MAIL_SMTP_USER
    email_msg["To"] = S.MAIL_TO
    email_msg["Subject"] = f"Offres Python et IA du jour ({len(jobs)})"
    email_msg["Reply-To"] = S.MAIL_SMTP_USER

    html = render_html(jobs)
    email_msg.set_content("Votre client mail ne supporte pas la version HTML.")
    email_msg.add_alternative(html, subtype="html")

    host = S.MAIL_SMTP_HOST
    port = S.MAIL_SMTP_PORT

    use_tls = port == 465
    use_starttls = port == 587

    log.info(
        "email_connect_start",
        host=host,
        port=port,
        use_tls=use_tls,
        use_starttls=use_starttls,
        count=len(jobs),
        to=S.MAIL_TO,
    )

    try:
        async with SMTP(hostname=host, port=port, use_tls=use_tls, timeout=20) as s:
            log.info("email_connected")

            if use_starttls:
                try:
                    await asyncio.wait_for(s.starttls(), timeout=20)
                    log.info("email_starttls_ok")
                except SMTPException as e:
                    if "already using tls" in str(e).lower():
                        log.info("email_starttls_skip_already_tls")
                    else:
                        raise

            await asyncio.wait_for(
                s.login(S.MAIL_SMTP_USER, S.MAIL_SMTP_PASS),
                timeout=20,
            )
            log.info("email_login_ok")

            await asyncio.wait_for(s.send_message(email_msg), timeout=20)
            log.info("email_sent_ok")

    except Exception as e:
        log.error("email_send_failed", err=repr(e))
        raise
