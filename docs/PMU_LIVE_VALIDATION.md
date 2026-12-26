# Validation PMU en direct — Phase 2

## Objectif

Ce contrôle quotidien est strictement en lecture seule. Il vérifie la disponibilité du programme PMU, détecte les disciplines présentes ce jour-là, puis récupère les participants d'une course représentative par discipline.

Disciplines suivies séparément :
- trot attelé ;
- trot monté ;
- galop plat ;
- galop obstacle.

Une discipline absente du programme du jour est marquée « absente aujourd'hui », jamais « validée ».

## Exécution locale

```bash
python scripts/pmu_live_audit.py --date 2026-12-26 --output artifacts/pmu_live_audit.json
```

Sans `--date`, le script utilise la date locale du runner.

## Exécution GitHub Actions

Le workflow `.github/workflows/pmu-live-audit.yml` se déclenche :
- chaque jour à 08:15 UTC ;
- à chaque push pertinent sur `main` ou `feat/**` ;
- manuellement via « Run workflow ».

Le rapport JSON est conservé comme artefact GitHub pendant 14 jours. Il s'agit d'une preuve temporaire, pas d'un stockage durable. Aucun service payant, aucune carte bancaire et aucun secret PMU ne sont requis.

## Interprétation

- `PASS` : les courses détectées et contrôlées ont passé les contrôles qualité.
- `WARN` : au moins une discipline n'était pas proposée ce jour-là, ou une donnée non bloquante est manquante.
- `FAIL` : programme illisible/indisponible, aucune course contrôlable ou anomalie bloquante sur les participants.

Le rapport conserve l'URL, le statut HTTP, le type de contenu, l'horodatage UTC, la taille et les empreintes SHA-256 des réponses.

## Limites non résolues

1. Un échantillon par discipline et par jour ne constitue pas une preuve exhaustive.
2. Les endpoints PMU Turfinfo sont non documentés contractuellement et peuvent changer.
3. L'artefact de 14 jours ne remplace pas une base persistante. Le stockage durable doit être choisi et testé sur une offre gratuite sans carte bancaire avant activation.
4. Les arrivées historiques et leur complétude ne sont pas validées par ce workflow. Aucun backtest ni calibrage P5 ne doit être déclaré fiable avant un audit distinct des résultats officiels.
5. La P5 marché calculée à partir des cotes gagnantes reste un proxy, pas une probabilité officielle de placé.
