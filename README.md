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

Un Worker Cloudflare + D1 est préparé dans `cloudflare/d1/` pour conserver les snapshots bruts PMU et leurs empreintes. L'audit GitHub Actions sait envoyer les snapshots lorsque les secrets `CPK5_ARCHIVE_URL` et `CPK5_ARCHIVE_TOKEN` sont configurés. Sans ces secrets, l'archivage reste désactivé et seul l'artefact temporaire de 14 jours est conservé. Voir [le guide D1](cloudflare/d1/README.md).

## Déploiement Render
1. Envoyer les fichiers de cette archive à la racine du dépôt GitHub.
2. Dans Render, choisir **New > Blueprint** et sélectionner le dépôt.
3. Vérifier le service `cpk5-intelligence` puis appliquer le Blueprint.
4. Tester `/api/health`.

Le Blueprint utilise le plan gratuit et SQLite dans `/tmp` : l’historique est donc éphémère et peut disparaître lors d’un redémarrage ou redéploiement. Pour une historisation durable, ajouter PostgreSQL ou un disque persistant sur un plan compatible.

## Schéma des notes
Chaque note est un score entre 0 et 100 : `class_fit`, `form`, `consistency`, `distance_fit`, `jockey_top5`, `trainer_top5`, `reliability`, `group1`. Les champs omis valent 50 (neutre) : ne pas confondre cette valeur par défaut avec une donnée mesurée.

## Limites importantes
- La collecte PMU est exposée en lecture seule; l'ingestion planifiée et la persistance PMU restent à réaliser.
- La P5 marché issue des seules cotes gagnantes est un proxy statistique, pas une probabilité de placé officielle.
- Le moteur n'est pas encore calibré hors échantillon sur un historique réel; les poids sont provisoires.
- Le modèle ne gère pas encore explicitement les règles spécifiques de trot (disqualification, départ volté/autostart, ferrure) ou les particularités détaillées du galop.
- Pas de conseil de mise automatique.
