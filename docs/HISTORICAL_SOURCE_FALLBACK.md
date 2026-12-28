# CPK5 — Historique multisource et contournement non intrusif (28/12/2026)

## Décision
Priorité gratuite : exploiter les archives PMU **déjà acquises** et les agrégats
explicitement ouverts; pas d'extraction massive d'une base dont les droits ne
sont pas clarifiés. Ce chantier ne modifie pas les conditions du gel prospectif,
les coefficients RIC 3.1, le moteur E/F, ni le périmètre opérationnel PMU.

| Source | Statut | Usage autorisé dans ce chantier |
|---|---|---|
| Archives de capture PMU déjà détenues par CPK5 | Qualité vérifiée localement, 11/11 empreintes | Import de résultats historiques réconciliés seulement, aucun faux snapshot pré-course |
| [Turfin Data / Hugging Face](https://huggingface.co/datasets/Warzi/pmu-horse-racing-aggregates) | CC BY 4.0 sur les agrégats; CSV ouvert | Diagnostic des disqualifications au trot, sans cotes ni pronostic |
| [IFCE](https://www.data.gouv.fr/datasets/fichier-des-equides) | Licence Ouverte; identité d'équidés, pas les classements | Candidat au rapprochement d'identité, pas encore intégré |
| [annaelmoussa/horse-racing-france](https://huggingface.co/datasets/annaelmoussa/horse-racing-france) | Fichiers Parquet présents, licence `other`, droits non suffisamment documentés | Inspection du catalogue uniquement; pas d'import massif ni d'apprentissage |
| [Huggy](https://huggingface.co/datasets/huggy-engine/horse-racing-database-fr) | Archive complète payante; README annonce un échantillon 1999 mais le listing courant du 28/12/2026 ne contient plus les CSV | Rejet de l'offre payante, pas de contournement des clés ou d'accès ancien |
| TURF FR | Demande gratuite ticket 327, réponse non vérifiée | En attente, ne bloque pas les autres travaux |

La base annaelmoussa annonce 157 142 courses et 1 957 901 lignes de partants du
01/01/2014 au 05/05/2026 (93,5 Mo pour les quatre tables Parquet relevées,
hors archives brutes); 27 courses définitives sans arrivée, 4 423 rapports
attendus mais absents d'après son propre rapport. Ce ne sont pas nos propres
mesures de couverture. Le droit de réutilisation ne se déduit ni du prix ni
de la visibilité publique. Si une autorisation gratuite claire devient
disponible, commencer par un échantillon chronologiquement stratifié de 200
courses, vérifier identités, discipline, rangs complets, non-partants, et
motifs d'incident sur les sources officielles, conserver toutes les
divergences. Aucune cote, aucun classement issu d'un pronostic de tiers.

## Nouvelle voie historique : capture finale participants + résultat
Le registre historique post-course accepte une paire **finale** et
réconciliée, sans exiger une troisième capture réellement pré-course. C'est
utile pour apprendre les confrontations, pas pour calculer un score prospectif
a posteriori. Sources et empreintes locales relues, identité date/R/C, discipline,
distance en mètres, hippodrome et effectif, rangs et motifs réconciliés dans
les deux endpoints, horodatages post-départ, absence de doublons, distinction
non-partants / incidents. Une paire absente ou ambiguë est écartée.
Le cutoff d'apprentissage est strictement postérieur à la **capture** du
résultat, pas au départ supposé de la course. Les disciplines sont séparées.

Cette voie ne prétend pas authentifier D1 en direct, ne crée pas de reçu D1,
ne fige aucune prévision et n'insère rien dans le journal prospectif. Les deux
endpoints PMU sont des contrôles de cohérence internes, pas des producteurs
indépendants. L'ancien chemin prospectif garde ses protections intégrales.

```bash
python -m scripts.ric_pipeline audit-postrace --capture pmu_live_audit.json
python -m scripts.ric_pipeline fit-postrace --capture pmu_live_audit.json \
    --discipline ATTELE --as-of 2026-12-28T00:00:00+00:00 \
    --distance 2850 --target-race-id 2026-12-28/R1/C1
python -m scripts.ric_pipeline risk-benchmark
```

## Pilote réel sur l'artefact PMU #68 (52020956305)

Capture du 26/12/2026; SHA-256 du JSON local :
`d71b0fe303efe8f3b275881d268c0d211b598e58839bc43c258993df8a2b87a9`.
Les fichiers bruts ne sont pas redistribués dans le dépôt public.

| Discipline | Courses réconciliées | Départs | Non-partants | Classés | Non-classés |
|---|---:|---:|---:|---:|---:|
| Attelé | 1 | 13 | 0 | 8 | 5 |
| Monté | 1 | 13 | 1 | 8 | 5 |
| Steeple | 1 | 6 | 0 | 5 | 1 |
| Total | 3 | 32 | 1 | 21 | 11 |

Quatre autres courses ont une liste de participants mais pas de snapshot
résultat : écartées, sans inventer d'arrivée. Une première optimisation du
graphe attelé a convergé (13 chevaux, 28 paires entre les 8 classés, une
composante parmi les classés). Ce petit pilote établit la faisabilité
technique, pas une couverture suffisante pour prédire le Quinté+.

## Agrégat ouvert Turfin
Le CSV du 07/10/2026 a été importé depuis le lecteur Hugging Face, dans sa
représentation texte locale UTF-8/LF, avec métadonnées et SHA-256 locaux.
Le programme vérifie les effectifs, taux arrondis, dates, attribution,
absence de doublons, sous-totaux et total national. Sur 69 369 départs de
trot, 14 956 disqualifications (21,56 %), 23 hippodromes affichés; le total
national englobe aussi les pistes sous le seuil d'affichage. Le taux est
**descriptif**, mélange attelé et monté, et ne mesure pas tous les motifs de
non-classement. Pas d'assimilation au Q individuel, pas d'extrapolation à
l'obstacle, pas d'injection automatique dans RIC 3.1. Le CSV est attribué :
« D'après les données PMU, analyse Turfin, https://turfin.fr/turfin-data »,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Suite
- Accumuler des captures finales existantes et autorisées, puis vérifier
  distinctement les historiques de chaque discipline et la couverture
  des chevaux cibles; pas de mélange des disciplines.
- Vérifier les schémas réels plat, haies et cross avant extension.
- Conserver la double validation prospectif/historique et les critères
  d'abstention, sans calibrer les poids sur 3 courses.
- Priorité suivante : captures prospectives réelles et stockage OAuth Drive,
  contrôles gratuits sans engagement financier et sans déploiement automatique.
