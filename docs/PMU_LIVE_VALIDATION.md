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

Le contrôle récupère également le programme de la veille et, pour une course échantillon par discipline présente, interroge deux ressources PMU distinctes : `/R{n}/C{n}/participants` pour identifier les partants et `/R{n}/C{n}` pour l'arrivée officielle et les incidents. Les partants doivent être couverts par l'arrivée ou par un incident officiel (disqualification, chute, etc.). Les non-partants sont exclus de ce décompte. Une course n'est éligible au backtest que si l'arrivée est définitive et si tous les partants sont réconciliés sans doublon ni numéro inconnu.

## Interprétation

- `PASS` : les courses détectées et contrôlées ont passé les contrôles qualité.
- `WARN` : au moins une discipline n'était pas proposée ce jour-là, ou une donnée non bloquante est manquante.
- `FAIL` : programme illisible/indisponible, aucune course contrôlable ou anomalie bloquante sur les participants.

Le rapport conserve l'URL, le statut HTTP, le type de contenu, l'horodatage UTC, la taille et les empreintes SHA-256 des réponses.

## Limites non résolues

1. Un échantillon par discipline et par jour ne constitue pas une preuve exhaustive.
2. Les endpoints PMU Turfinfo sont non documentés contractuellement et peuvent changer.
3. L'artefact de 14 jours ne remplace pas une base persistante. Le stockage durable doit être choisi et testé sur une offre gratuite sans carte bancaire avant activation.
4. Le contrôle des arrivées est un échantillonnage d'une course par discipline et par jour. Il vérifie la cohérence structurelle entre partants, arrivée officielle et incidents, mais ne constitue pas encore un backtest ni une validation de la justesse sportive de chaque donnée.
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

## Contrôle historique corrigé — 25/12/2026

Le premier contrôle lisait `ordreArrivee` dans la réponse `/participants`, ce qui ne suffit pas : les non-classés et les incidents sont décrits dans la ressource officielle de la course `/R{n}/C{n}`. Le contrôle a donc été corrigé pour croiser les deux flux PMU.

| Discipline | Partants | Classés à l'arrivée | Incidents couvrant les autres partants | Réconciliation |
|---|---:|---:|---:|---|
| Trot attelé — R1C1 | 13 | 8 | 5 disqualifiés | Complète |
| Trot monté — R1C2 | 13 | 8 | 5 disqualifiés | Complète |
| Obstacle — R2C1 | 6 | 5 | 1 tombé | Complète |

Pour le trot monté, un non-partant supplémentaire est présent dans les fiches et dans les incidents, mais il est exclu du décompte des partants. Les trois réponses officielles portent le statut `ARRIVEE_DEFINITIVE_COMPLETE` et `arriveeDefinitive=true`. Le galop plat n'était pas présent dans l'échantillon historique sélectionné.

Cette correction explique les anciennes alertes : elles provenaient d'une lecture incomplète de la seule ressource participants, et non de cinq ou d'un résultat manquant dans les courses concernées. Le nouveau contrôle conserve les incidents par type et signale séparément les partants non couverts, les numéros inconnus et les doublons.
