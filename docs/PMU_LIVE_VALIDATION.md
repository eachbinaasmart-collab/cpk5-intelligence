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

Le contrôle récupère également le programme de la veille et vérifie, pour une course échantillon par discipline présente, la complétude du champ `ordreArrivee`. Une course avec un ordre d'arrivée absent pour certains partants reste exclue du backtest et est marquée `WARN`.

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
6. Le contrôle `ordreArrivee` sur la veille est un premier filtre de complétude, pas encore une validation indépendante des résultats définitifs ni un backtest statistique.

## Premier échantillon en direct — 26/12/2026

Le runner GitHub Actions a bien reçu le programme du jour et les fiches participants des quatre catégories :

| Catégorie | Course échantillonnée | Fiches reçues |
|---|---:|---:|
| Trot monté | R1C1 | 12 |
| Trot attelé | R1C2 | 12 |
| Galop plat | R2C1 | 6 |
| Galop obstacle | R6C1 | 11 |

Les comptes reçus sont cohérents avec les déclarations du programme sur cet échantillon. Aucun doublon de numéro ou d'identifiant n'a été signalé. Les rapports directs étaient absents sur les fiches de cet instant de collecte : ils restent donc indisponibles pour le calcul P5 marché à cette heure. Deux fiches de la course de plat ne comportaient pas de musique.

La musique absente ne doit pas faire échouer l'identification ou l'ingestion d'un partant : ce champ est désormais un avertissement de complétude historique, pas un champ d'identité obligatoire. Les rapports absents restent eux aussi des avertissements, sans valeur de cote inventée.

Cet échantillon valide l'accès réseau et la lecture des quatre familles de course à la date indiquée. Il ne valide ni la complétude des historiques, ni les arrivées, ni la calibration du modèle.

## Premier contrôle historique — 25/12/2026

Sur l'échantillon de la veille, les réponses PMU contenaient un champ `ordreArrivee` pour une partie seulement des partants :

| Discipline | Fiches | Partants | Avec ordre d'arrivée | Sans ordre |
|---|---:|---:|---:|---:|
| Trot attelé | 13 | 13 | 8 | 5 |
| Trot monté | 14 | 13 | 8 | 5 |
| Obstacle | 6 | 6 | 5 | 1 |

Le plat n'était pas présent dans l'échantillon historique sélectionné. Les courses avec des ordres manquants sont classées `WARN` et exclues du backtest. Il faut encore vérifier le statut des chevaux sans ordre (arrêt, chute, disqualification ou résultat incomplet) et croiser les arrivées avec un flux officiel de résultats avant d'utiliser ces courses pour entraîner ou calibrer le P5.
