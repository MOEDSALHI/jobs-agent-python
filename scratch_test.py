"""Preview agent matches without saving state or sending notifications."""

import argparse
import asyncio
from pathlib import Path

from app.notify_email import render_html
from app.runner import collect_matches

SOURCES = ("apec", "hellowork", "wttj", "freework")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", nargs="+", choices=SOURCES, default=SOURCES)
    parser.add_argument(
        "--html", type=Path, help="Fichier HTML à créer pour consulter les offres"
    )
    args = parser.parse_args()
    if args.html and args.html.suffix.lower() != ".html":
        parser.error("Le nom du fichier doit se terminer par .html")
    jobs = await collect_matches(args.sources)
    for source in args.sources:
        group = [job for job in jobs if job.source == source]
        print(f"\n{source.upper()} — {len(group)} offre(s)")
        for job in group:
            print(
                f"  {job.score:4.1f}  {job.title} | {job.company or '—'} | {job.location or '—'}"
            )
            print(f"        {job.url}")
    if args.html:
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(render_html(jobs, preview=True), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
