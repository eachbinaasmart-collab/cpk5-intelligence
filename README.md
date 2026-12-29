# CPK5 Intelligence V1

Application web FastAPI pour estimer les probabilités P5, comparer un proxy de marché et calculer CPK5.

## Fonctionnalités incluses
- Interface web mobile-friendly conservant le flux d'import JSON.
- API `POST /api/analyze`.
- Score sportif pondéré distinct des cotes.
- Simulation Monte-Carlo Plackett–Luce pour estimer les P5.
- P5 marché séparée, dérivée des cotes gagnantes implicites si toutes les cotes sont présentes.
- Historisation SQLite locale et endpoint `GET /api/history`.
- Health check `GET /api/health`.
- Blueprint Render (`render.yaml`).
- Routes PMU Turfinfo en lecture seule : programme, participants et résultats officiels par course, avec variantes de provenance SHA-256.

## Lancer localement
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Ouvrir http://127.0.0.1:8000 ; documentation API : http://127.0.0.1:8000/docs.

## Collecte PMU — Phase 2 initiale

La branche de validation ajoute des routes PMU en lecture seule :

- `GET /api/pmu/programme/YYYY-MM-DD`
- `GET /api/pmu/participants/YYYY-MM-DD/R1/C1` (partants, musique, rapports)
- `GET /api/pmu/result/YYYY-MM-DD/R1/C1` (arrivée officielle, incidents et statut définitif)
- `GET /api/pmu/snapshot/programme/YYYY-MM-DD`
- `GET /api/pmu/snapshot/participants/YYYY-MM-DD/R1/C1`
- `GET /api/pmu/snapshot/result/YYYY-MM-DD/R1/C1`

Les routes `snapshot` renvoient le payload PMU accompagné de sa provenance calculée à la réception : URL source, horodatage UTC, statut HTTP, type de contenu, taille et SHA-256 des octets exacts, ainsi que SHA-256 du JSON canonisé. Les routes historiques restent compatibles et renvoient le payload brut. Cette provenance est calculée à la volée : les snapshots ne sont pas encore archivés durablement, aucune collecte planifiée n'est active et aucun historique complet n'est revendiqué. Elle utilise des endpoints exposés par le site PMU, susceptibles d'évoluer et non garantis comme API publique stable. Prévoir contrôle des conditions d'utilisation, limitation de fréquence, surveillance des changements de schéma et validation de complétude avant entraînement du modèle.

**Périmètre source : PMU uniquement** pour le trot et le galop. SOREC est exclu.

## Archivage PMU durable (option gratuite, activation manuelle)

Un push ne déclenche aucune écriture D1 dans le workflow PMU. La tâche quotidienne sur main et un lancement manuel sur main avec la case archive cochée exigent les deux secrets décrits dans [le guide D1](cloudflare/d1/README.md). En local, ajouter explicitement `--archive` pour écrire. Un échec d’archivage demandé rend le contrôle rouge. Le fichier JSON conserve les statuts PMU et D1 séparés.

## Déploiement Render
1. Envoyer les fichiers de cette archive à la racine du dépôt GitHub.
2. Dans Render, choisir **New > Blueprint** et sélectionner le dépôt.
3. Vérifier le service `cpk5-intelligence` puis appliquer le Blueprint.
4. Tester `/api/health`.

Le Blueprint utilise le plan gratuit et SQLite dans `/tmp` : l’historique est donc éphémère et peut disparaître lors d’un redémarrage ou redéploiement. Pour une historisation durable, ajouter PostgreSQL ou un disque persistant sur un plan compatible.

## Schéma des notes
Chaque note est un score entre 0 et 100 : `class_fit`, `form`, `consistency`, `distance_fit`, `jockey_top5`, `trainer_top5`, `reliability`, `group1`. Les notes omises sont signalées et imputées à 50 pour la simulation indicative. Une seule note absente suspend les ratios CPK5 de la course. Le paramètre seed vaut 42 par défaut. La simulation utilise le même tirage initial pour comparer sport et marché. Les poids identiques reçoivent des P5 égales.

## Limites importantes
- La collecte PMU est exposée en lecture seule; l’archivage D1 reste à contrôler en conditions réelles après mise à jour du Worker.
- La P5 marché issue des seules cotes gagnantes est un proxy statistique, pas une probabilité de placé officielle.
- Le moteur n'est pas encore calibré hors échantillon sur un historique réel; les poids sont provisoires.
- Le modèle ne gère pas encore explicitement les règles spécifiques de trot (disqualification, départ volté/autostart, ferrure) ou les particularités détaillées du galop.
- Pas de conseil de mise automatique.

### Moteur sportif V2 (expérimental)

La route indépendante `POST /api/v2/sporting/analyze` propose une P5 exacte,
une sélection sportive libre et une sélection E3+F2 contrainte, sans cotes.
Elle signale les données nécessaires manquantes et ne remplace pas V1.
Voir [hypothèses, contrat et validation](docs/SPORTING_V2_EXPERIMENTAL.md).

### Pilote de données et apprentissage continu

Le pilote CLI fournit une collecte PMU bornée, une lecture D1 exacte, un
journal prospectif SQLite, un rapprochement strict avec l'arrivée officielle
et des rapports de qualité/calibration. Aucun déploiement automatique.
Voir [protocole et commandes](docs/SPORTING_PIPELINE_PILOT.md).

### Architecture de stockage hybride (Drive / D1)

Google Drive est le coffre d'archives et de sauvegardes choisi pour CPK5.
Cloudflare D1 demeure le stockage opérationnel de snapshots. Une outbox ZIP
content-addressed, des reçus D1 conservés, une sauvegarde SQLite cohérente et
une restauration sans écrasement sont disponibles en CLI. La connexion OAuth
au compte propriétaire et le pilote réel restent à autoriser. Aucun accès
Google ou déploiement implicite. [Architecture et procédure d'installation](docs/STORAGE_ARCHITECTURE.md).

### CPK5-RIC (prototype expérimental)

Simulation de course avec scénarios corrélés, réseau de confrontations et
risque d'incident distinct. Le moteur compare la sélection des meilleures P5
au groupe exact le plus probable, ainsi que leurs variantes E3 + F2.
Les paramètres ne sont pas encore calibrés sur des courses réelles.
Le journal prospectif accepte une revue RIC facultative et conserve toutes
les fréquences de groupes avant départ ; évaluation conjointe après course
sans nouvelle simulation, en parallèle de V2. Le graphe apprend le risque
historique aussi sur les arrivées réconciliées avec moins de cinq classés.
Voir [l'architecture et les contrôles RIC](docs/CPK5_RIC_EXPERIMENTAL.md).

### CPK5-RIC 3.1 — risque historique (expérimental)

La route indépendante `POST /api/v3/ric/simulate-31` ajoute une correction
logistique contextuelle, une loi exacte du nombre de non-classés, et une
comparaison entre décalage moyen et mélange de scénarios historiques.
Le pilote Pau 2014–2025 utilise des résultats publics agrégés en recherche,
sans cotes et distincts de la collecte PMU opérationnelle. Le contrôle
chronologique préliminaire privilégie le décalage moyen comme référence;
aucun gain de classement n'est encore démontré. Le journal prospectif 3.1 dédié distingue les arrivées courtes des
Top 5 complets et accepte les disciplines documentées; le pilote PMU réel reste
à faire.
Voir [le protocole RIC 3.1](docs/CPK5_RIC_3_1.md).

Voir [le journal prospectif indépendant 3.1](docs/CPK5_RIC_3_1_JOURNAL.md) pour la procédure freeze/settle/report.

### Historique indépendant des captures pré-course
La CLI `audit-postrace` exploite les résultats définitifs PMU déjà acquis
avec la liste **finale** des participants, en vérifiant les rangs et
incidents, les timestamps et la couverture. `fit-postrace` sépare les
disciplines et bloque les résultats arrivés au cutoff. Aucune écriture ni
modification du journal prospectif. Le pilote réel de l'artefact #68 conserve
3 courses (32 départs), exclut 4 paires incomplètes. Le benchmark Turfin
CC BY 4.0 est descriptif seulement, sans cotes ni injection automatique Q.
Voir [sources alternatives et protocole](docs/HISTORICAL_SOURCE_FALLBACK.md).

### RIC 3.1 : validation hors période (risque agrégé)

`python -m scripts.ric_pipeline risk-holdout --history data/research/vincennes_risk_2014_2026.json`
compare les trois lois de risque sur une cohorte chronologique fixe
(2014–2020 apprentissage, 2021–2026 test) : 26 courses, 454 départs,
12 courses testées. Pas de calibration P5 ou de promotion automatique.
Voir [protocole](docs/RIC31_HOLDOUT_PROTOCOL.md) et
[rapport](docs/RIC31_HOLDOUT_RESULTS.md).

Extension indépendante **Auteuil** (haies et steeple) :
`python -m scripts.ric_pipeline risk-holdout --history data/research/auteuil_risk_2014_2026.json`.
25 éditions réconciliées sur 26, 324 départs et 91 non-classés; 12 courses
hors période. La binomiale de référence reste devant le mélange RIC.
Voir [protocole](docs/RIC31_AUTEUIL_PROTOCOL.md) et
[rapport](docs/RIC31_AUTEUIL_RESULTS.md). Le journal 3.1 ajoute une référence
individuelle uniforme de même masse prévisionnelle pour Q et P5
(rapport uniquement, sans migration ni nouvelles simulations).

Extension **handicaps** (Deauville plat, Auteuil steeple) : 26 éditions,
444 départs, 75 non-classés; 12 courses testées. Cumul des trois cohortes :
77 éditions, 1 222 départs et 36 courses hors période. Le léger gain
agrégé du décalage moyen n'est pas une validation sportive.
La commande `label-holdout` vérifie les 444 labels individuels
et calcule une référence Q/P5 échangeable sans covariables; elle ne
valide pas encore la discrimination individuelle ni E3+F2.
Voir [protocole](docs/RIC31_HANDICAP_PROTOCOL.md) et
[rapport](docs/RIC31_HANDICAP_RESULTS.md).

**Réconciliation France Galop :** le cas réel Suisse Normande
(Deauville, 18/12/2025) teste six rangs absents du bulletin confirmés 11e–16e
par Geny. La CLI `reconcile-reviewed-result` distingue résultat chiffré,
arrivée sans rang, inconnu, incident explicite et non-partant; elle bloque
les conflits et sépare admissibilité Q et classement complet.
Voir [contrat et étude de tracking](docs/FRANCE_GALOP_RECONCILIATION.md).

**Automatisation France Galop (plat français, expérimental)** :
`python -m scripts.fg_reconcile --date YYYY-MM-DD --output artifacts/fg.json`
détecte les courses, bulletins et résultats PMU, extrait les rangs PDF
(Poppler), vérifie les noms et cordes, et met les cas ambigus en quarantaine.
`python -m scripts.fg_reconcile_queue --db /volume/persistant/fg.sqlite`
est un point d'entrée planifiable, qui inscrit les journées de lui-même et
reprend automatiquement les échecs. Aucun ordonnanceur de production
activé, aucun apprentissage automatique depuis les résultats non validés.
Voir [procédure et limites](docs/FRANCE_GALOP_AUTOMATION.md).
