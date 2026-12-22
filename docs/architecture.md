# Architecture du projet

## Vue d’ensemble

L’application repose sur une idée simple : récupérer des offres d’emploi Python depuis plusieurs job boards, filtrer uniquement les offres utiles, puis envoyer seulement les nouvelles offres.

## Flux principal

1. Les collecteurs interrogent APEC, HelloWork, Welcome to the Jungle et Free-Work. Un collecteur partagé consulte les rediffusions APEC et HelloWork sur France Travail.
2. `collect_matches()` regroupe les résultats par URL et conserve la version la plus détaillée.
3. Le filtre vérifie le métier et les compétences Python ou IA. Le score classe les offres retenues.
4. `scratch_test.py` affiche le classement sans envoi et sans écriture dans l’historique.
5. `run_once()` envoie par email jusqu’à 40 offres inédites. Après succès, il enregistre les liens dans `state/jobs.json` et transmet les 20 premières sur Telegram si ce canal est configuré.

## Fichiers centraux

- `app/runner.py` → moteur principal  
- `app/batch.py` → exécution batch  
- `app/main.py` → API FastAPI  
- `app/store.py` → gestion du state JSON  
- `state/jobs.json` → historique des offres  
- `app/scrapers/` → extraction des offres  

## Règle importante

`runner.py` doit rester la source unique de la logique métier.
