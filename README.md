# jobs-agent-python

Veille automatisée pour les postes de développement Python et d’IA appliquée en Île-de-France, en CDI ou en freelance.

L’application récupère des offres depuis plusieurs job boards français, applique un filtrage métier, conserve uniquement les nouvelles annonces pertinentes, puis déclenche des notifications.

---

## Objectif du projet

Le projet répond à un besoin simple :

automatiser la recherche d’offres Python de manière fiable, reproductible et exploitable.

L’objectif technique est double :

* construire une base robuste de scraping et de traitement,
* préparer une évolution progressive vers des mécanismes de sélection plus intelligents.

Aujourd’hui, le projet fonctionne sur des règles explicites.

À terme, il pourra intégrer :

* classification intelligente des offres,
* scoring enrichi par IA,
* résumé automatique des missions,
* aide à la décision via LLM.

---

## Fonctionnalités actuelles

* Collecte par HTTP et Playwright
* Filtrage des titres, des liens et des descriptions disponibles
* Classement selon les compétences, la séniorité et le télétravail
* Déduplication des liens dans `state/jobs.json`
* Notification email
* Notification Telegram (optionnelle)
* API FastAPI
* Exécution batch locale
* Automatisation GitHub Actions

---

## Sources actuellement utilisées

* Sur **APEC et HelloWork**, l’agent complète les recherches directes avec les offres que France Travail attribue explicitement à ces deux partenaires. Il récupère le descriptif et le lien d’origine quand ils sont disponibles. Si le lien manque, il conserve la fiche France Travail. Lorsque les sites bloquent les recherches directes, la couverture dépend des annonces rediffusées.
* Sur **Welcome to the Jungle**, l’agent lit les données publiques des pages Développeur Python, Ingénieur IA et Machine Learning Engineer. Aucun compte WTTJ n’est nécessaire.
* Sur **Free-Work**, l’agent conserve les offres Python avec une fiche accessible sur ce site.

Les recherches ciblent les trois derniers jours. La collecte est bornée à trois pages de 100 résultats par recherche France Travail, 35 descriptifs partenaires et deux pages par métier sur Welcome to the Jungle. Les résultats peuvent donc être partiels.

Le classement favorise les profils seniors Python, Django, FastAPI et les applications IA (LLM, RAG, agents). React, Vue.js, Celery et PostgreSQL apportent des points supplémentaires. Les stages, l’alternance et les postes juniors sont écartés. La variable `KEYWORDS` remplace la liste par défaut. Si un ancien fichier `.env` contient seulement `python,fastapi,django,backend`, supprimer cette ligne ou reprendre la liste de `.env.example` pour inclure les métiers IA.

---

## Lancement rapide en local

### Installation des dépendances

```bash
poetry install
```

### Installation du navigateur Chromium

```bash
poetry run playwright install --with-deps chromium
```

### Aperçu local

```bash
poetry run python scratch_test.py
poetry run python scratch_test.py --sources apec hellowork wttj --html state/offres-python-ia.html
```

L’aperçu affiche aussi les offres déjà vues. Il fonctionne sans identifiants SMTP, ne modifie pas l’historique et n’envoie aucune notification. La seconde commande crée un fichier HTML avec les annonces des trois sites sélectionnés et les compétences repérées.

Les tests hors ligne se lancent avec `poetry run python -m pytest -q`.

### Exécution complète locale

Configurer les variables `MAIL_SMTP_HOST`, `MAIL_SMTP_USER`, `MAIL_SMTP_PASS` et `MAIL_TO` dans `.env` avant de lancer le batch. Chaque envoi contient jusqu’à 40 nouvelles annonces. Les offres au-delà de cette limite restent éligibles au prochain passage si elles sont encore présentes. La notification Telegram facultative reprend les 20 premières.

```bash
poetry run python -m app.batch
```

### Lancement de l’API locale

```bash
poetry run uvicorn app.main:app --reload
```

---

## Méthode de travail : local et production

Le principe du projet est volontairement simple :

ce qui fonctionne localement doit être exactement ce qui fonctionne en production.

### Développement local

En local :

* scratch_test.py permet de tester rapidement les scrapers
* app.batch exécute tout le flux métier
* FastAPI permet d’exposer localement les résultats

### Production

En production, GitHub Actions exécute exactement :

```bash
poetry run python -m app.batch
```

Cela garantit :

* un seul flux métier,
* pas de divergence local / production,
* validation simple avant déploiement.

---

## Docker

### Lancement

```bash
docker compose up --build
```

### Services disponibles

* API : http://localhost:8000
* SQLite Web : http://localhost:8080

---

## Documentation du projet

* [Architecture](docs/architecture.md)
* [Mode développement local](docs/developpement-local.md)
* [Mode production GitHub Actions](docs/production-github-actions.md)
* [Debug](docs/debug-et-bonnes-pratiques.md)
* [Roadmap](docs/roadmap.md)

---

## Structure principale

```text
app/
├── runner.py
├── batch.py
├── main.py
├── config.py
├── store.py
├── scoring.py
├── notify_email.py
├── notify_telegram.py
└── scrapers/
```

---

## Principe important

`runner.py` reste le point central de la logique métier.

Toute évolution fonctionnelle doit converger vers ce point unique afin de conserver :

* simplicité,
* testabilité,
* cohérence local / production.

---

## Vision d’évolution

Le projet n’a pas vocation à rester un simple scraper.

L’évolution naturelle consiste à construire progressivement un assistant capable :

* d’identifier les offres réellement pertinentes,
* de comprendre leur contenu réel,
* de prioriser automatiquement les opportunités.

Les futures briques IA / LLM seront ajoutées progressivement sans casser la base existante.
