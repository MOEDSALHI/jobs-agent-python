"""Match development roles before ranking skills, seniority and working conditions."""

import re
import unicodedata

from .models import Job
from .scrapers.base import slug_to_title

PYTHON = re.compile(r"\b(?:python[23]?|django|fastapi|flask)\b")
AI = re.compile(
    r"\b(?:ia|ai|genai|llms?|rag|langchain|langgraph|intelligence artificielle|"
    r"machine learning|agentique)\b"
)
SOFTWARE = re.compile(
    r"\b(?:dev|developpeur\w*|developpeuse\w*|developers?|software|logiciel\w*|"
    r"back[ -]?end|full[ -]?stack|tech lead|lead tech|programmeur|microservices?)\b"
)
ENGINEERING = re.compile(
    r"\b(?:ingenieur\w*|engineers?|architecte?|expert|lead|developpement)\b"
)
UNSUITABLE = re.compile(
    r"\b(?:stage|stagiaire|alternan\w*|apprenti\w*|internship|intern|junior|debutant|"
    r"cdd|product owner|product manager|chef de projet|commercial\w*|recruteur|"
    r"data analyst|business analyst|data scientist|formateur|consultant fonctionnel|"
    r"qa|automatisation des tests|test lead|embarque|cybersecurite)\b"
)
OTHER_STACK = re.compile(
    r"\b(?:java|kotlin|php|drupal|cobol|angular|front[ -]?end|node\.?js|"
    r"databricks|devops|cloud|production|infrastructure|data|ibm|dotnet|net)\b|c[#+]"
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


def development_role(title: str) -> bool:
    """Cheap shortlist before fetching a full description from a partner."""
    title = normalize(title)
    if UNSUITABLE.search(title):
        return False
    if PYTHON.search(title) or AI.search(title):
        return bool(SOFTWARE.search(title) or ENGINEERING.search(title))
    return bool(SOFTWARE.search(title) and not OTHER_STACK.search(title))


def _signals(job: Job) -> tuple[str, str]:
    title = normalize(f"{job.title} {slug_to_title(str(job.url))}")
    return title, normalize(job.content or "")


def _keyword_count(text: str, keywords: list[str]) -> int:
    return sum(
        bool(re.search(rf"\b{re.escape(normalize(k))}\b", text)) for k in keywords
    )


def matches_profile(job: Job, keywords: list[str]) -> bool:
    if not development_role(job.title):
        return False
    title, content = _signals(job)
    text = f"{title} {content}"
    if not _keyword_count(text, keywords):
        return False
    # A passing mention of "IA" in the employer's pitch isn't a development skill.
    return bool(
        PYTHON.search(text)
        or AI.search(title)
        or re.search(
            r"\b(?:llms?|langchain|langgraph|rag|genai|ia generative)\b", content
        )
    )


def score(job: Job, keywords: list[str]) -> float:
    title, content = _signals(job)
    text = f"{title} {content}"
    points = 4 if PYTHON.search(title) else 2 if PYTHON.search(content) else 0
    points += 3 if AI.search(title) else 1 if AI.search(content) else 0
    points += (
        2 if re.search(r"\b(senior|lead|confirme|experimente|expert)\b", title) else 0
    )
    points += 2 if re.search(r"\b(fastapi|django)\b", text) else 0
    points += (
        1 if re.search(r"\b(react(?:js)?|vue(?:js)?|celery|postgresql)\b", text) else 0
    )
    points += 2 if SOFTWARE.search(title) else 0
    points += (
        1 if re.search(r"remote|teletravail", normalize(job.location or "")) else 0
    )
    if PYTHON.search(text) and AI.search(text):
        points += 2
    return points + min(_keyword_count(title, keywords), 3) * 0.5


def matched_skills(job: Job) -> str:
    """Show explicit evidence for the recommendation rather than inferred skills."""
    text = " ".join(_signals(job))
    terms = (
        "Python",
        "FastAPI",
        "Django",
        "Flask",
        "React",
        "Vue",
        "PostgreSQL",
        "Celery",
        "IA",
        "AI",
        "GenAI",
        "LLM",
        "RAG",
        "LangChain",
        "LangGraph",
        "Machine Learning",
    )
    found = [term for term in terms if re.search(rf"\b{term}\b", text, re.I)]
    if "AI" in found and "IA" in found:
        found.remove("AI")
    return " · ".join(found)
