# Archive PMU CPK5 — Cloudflare D1 (option gratuite)

Ce composant fournit un stockage durable pour les snapshots PMU bruts et leur provenance. Il est séparé de l'application FastAPI : aucun déploiement ni compte Cloudflare n'est créé automatiquement par ce dépôt.

## Périmètre

- Données PMU uniquement.
- Snapshots de programme, participants et résultats officiels.
- Conservation de l'URL source, horodatage, statut HTTP, type de contenu et SHA-256.
- Déduplication par URL + instant de collecte + empreinte brute.
- API protégée par un secret Bearer.
- Aucun endpoint de pari ni aucune écriture vers PMU.

## Limites gratuites officielles vérifiées le 26/12/2026

La page officielle Cloudflare indique, sur Workers Free :
- D1 : 5 Go de stockage total, 5 millions de lignes lues par jour et 100 000 lignes écrites par jour.
- Workers : 100 000 requêtes par jour.
- D1 est disponible sur Workers Free et Workers Paid.

Sources : https://developers.cloudflare.com/workers/platform/pricing/ et https://developers.cloudflare.com/d1/platform/limits/

Le projet doit rester sur Workers Free. Ne pas activer Workers Paid, un plan payant, ni un service nécessitant un moyen de paiement. Les limites gratuites sont susceptibles d'évoluer.

## Mise en place (à faire dans le compte Cloudflare du propriétaire)

1. Créer un compte Cloudflare et ouvrir **Workers & Pages**.
2. Créer une base D1 nommée `cpk5-pmu-archive`.
3. L'identifiant de la base `cpk5-pmu-archive` est maintenant renseigné dans `wrangler.toml`.
4. Depuis un terminal avec Wrangler installé, se placer dans `cloudflare/d1/`, puis exécuter :
   `npx wrangler d1 migrations apply cpk5-pmu-archive --remote`
5. Toujours depuis `cloudflare/d1/`, déployer le Worker :
   `npx wrangler deploy`
6. Définir un secret fort :
   `npx wrangler secret put INGEST_TOKEN`
7. Copier l'URL `workers.dev` du Worker et configurer dans GitHub → Settings → Secrets and variables → Actions :
   - `CPK5_ARCHIVE_URL` = URL Worker, sans slash final ;
   - `CPK5_ARCHIVE_TOKEN` = même secret que `INGEST_TOKEN`.

Ne jamais écrire le token dans le dépôt, le code, les issues ou les journaux.

## API

- `GET /health` : état du Worker et test D1.
- `POST /v1/snapshots` : insère un snapshot PMU validé.
- `GET /v1/snapshots?date=YYYY-MM-DD&type=participants&include_payload=1` : lecture authentifiée, limite de 100 lignes.

La route POST accepte uniquement les sources `online.turfinfo.api.pmu.fr`, les trois types `programme`, `participants`, `result`, une réponse HTTP 200 et des empreintes SHA-256 valides. Taille maximale du payload acceptée par le Worker : 1,9 Mo, sous la limite D1 officielle de 2 000 000 octets par ligne.

## État

La base D1 `cpk5-pmu-archive` a été créée par le propriétaire et son identifiant est renseigné dans `wrangler.toml`. La collecte PMU a confirmé l'écriture D1 et un contrôle GET authentifié en lecture seule a ensuite retrouvé les 11 snapshots attendus sur les dates contrôlées (`2026-12-25` et `2026-12-26`), avec 11/11 empreintes `payload_sha256` vérifiées. La lecture est donc validée pour cet échantillon et ce run ; cela ne constitue pas encore un test de charge, une garantie de disponibilité permanente ni une validation de toutes les périodes historiques. Le workflow d'audit conserve aussi un rapport temporaire GitHub Actions pendant 14 jours.

### Contrôle après écriture

Le client utilise les filtres GET `payload_sha256` et `fetched_at` avant la limite de 100 lignes. Chaque collecte nécessite une requête de lecture par snapshot. Le contrôle compare les métadonnées, sans recalculer le contenu stocké. Une insertion répétée renvoie HTTP 200 et l’identifiant existant. Le premier enregistrement renvoie HTTP 201.

Mettre à jour le Worker avant de compter sur ces filtres pour les journées chargées. Aucune migration supplémentaire. Tester hors ligne depuis la racine avec Node 24 via `node scripts/check_archive_sqlite.mjs`.

### Pagination pour l'archivage

`GET /v1/snapshots?date=YYYY-MM-DD&type=participants&order=id&limit=100`
propose un ordre stable par identifiant, avec `pagination: snapshot_id_asc_v1`
et `next_after_id`. Réutiliser ce dernier dans `after_id` jusqu'à null.
Le mode est réservé aux métadonnées datées, sans payload ni filtre exact.
Les lectures historiques habituelles gardent leur ordre initial. La
pagination ne gèle pas les insertions concurrentes : réinventorier la date.
