# Audit qualité et traçabilité PMU — 25/12/2026

## Périmètre contrôlé

- Source : PMU Turfinfo, réponses JSON en lecture seule.
- Programme : `/rest/client/61/programme/25122026?specialisation=INTERNET`.
- Course contrôlée : R1C5, Prix du Gard, Vincennes, attelé, 2 100 m.
- Participants : `/rest/client/61/programme/25122026/R1/C5/participants?specialisation=INTERNET`.
- Contrôle externe de transport : HTTP 200, type `application/json;charset=UTF-8`.

## Résultats de contrôle du programme

Le programme annonce 18 déclarés pour R1C5. Les métadonnées observées comprennent la réunion, l'hippodrome, le numéro de course, le libellé, la discipline, la spécialité, la distance, le nombre déclaré, le statut et l'heure de départ (horodatage millisecondes).

Le nombre annoncé (18) correspond au nombre de fiches participants retournées (18).

## Résultats de contrôle des participants

| Contrôle | Résultat |
|---|---:|
| Fiches reçues | 18 |
| Statut PARTANT | 17 |
| Statut NON_PARTANT | 1 |
| Numéros PMU dupliqués | 0 |
| Identifiants cheval dupliqués | 0 |
| Champ identité/nom/numéro/statut manquant | 0 |
| Historique musique manquant | 0 |
| Statistiques courses/victoires/places manquantes | 0 |
| Rapport gagnant direct manquant | 1 |

Le non-partant est le numéro 8, HOLLYWOOD BOND. Cela explique pourquoi une liste de 18 fiches peut coexister avec 17 partants effectifs. Le statut est présent dans les données PMU et doit être conservé comme événement/version, pas effacé.

Un participant ne possède pas de rapport direct au moment de la capture. Cette absence doit être un avertissement de donnée de marché manquante, pas une raison de supprimer le cheval ou d'inventer une cote.

## Conclusion qualité de cet échantillon

**Résultat structurel : satisfaisant sur cet échantillon unique.** Les comptes s'alignent, les identifiants sont uniques et les champs sportifs synthétiques principaux contrôlés sont présents. Il existe une donnée de marché manquante sur un participant.

Cela ne prouve pas la qualité globale de PMU, ni la stabilité du schéma, ni l'exhaustivité historique. Il faut répéter ces contrôles sur plusieurs jours, réunions, spécialités et statuts (annulation, non-partant tardif, course terminée).

## Traçabilité : état réel et lacune

À l'heure de cet audit, les réponses sont récupérées et renvoyées par l'API CPK5, mais elles ne sont pas archivées dans une base de données PMU. Les métadonnées de requête de l'outil de vérification (URL, statut HTTP, type de contenu et identifiant de capture) ont permis de documenter l'observation, mais elles ne constituent pas encore un journal persistant du produit.

La fonction `provenance_record` ajoutée dans `app/pmu_quality.py` prépare un enregistrement de provenance avec :
- source et URL ;
- horodatage de collecte UTC fourni par le collecteur ;
- statut HTTP et type de contenu ;
- taille et SHA-256 des octets JSON bruts reçus ;
- SHA-256 du payload JSON normalisé.

**Important :** cette fonction de provenance n'est pas encore branchée sur le client HTTP et aucun snapshot brut n'est encore stocké durablement. La traçabilité en production n'est donc pas encore validée.

## Contrôles automatisés ajoutés

`app/pmu_quality.py` vérifie la structure `participants[]`, les doublons de numéros et d'identifiants, les champs obligatoires, les statuts, les rapports directs absents et la cohérence avec le nombre déclaré. Les anomalies sont classées en erreurs ou avertissements.

Les tests dédiés couvrent les cas normaux, les doublons, le décalage de nombre, les champs manquants, les cotes absentes et l'empreinte SHA-256.

## Décisions avant collecte automatisée

1. Brancher la capture des octets bruts, l'horodatage UTC, les URL et les hashes dans le client PMU.
2. Persister les snapshots et leurs rapports d'audit dans PostgreSQL (pas dans `/tmp`).
3. Ajouter une clé idempotente et un journal de changements de statut/cotes.
4. Contrôler le programme et les participants ensemble à chaque collecte.
5. Échantillonner le plat, le trot monté, l'attelé, l'obstacle et plusieurs dates.
6. Ne rendre aucun dataset éligible à l'entraînement tant que les contrôles de complétude et d'historique ne passent pas.

## Limites

- L'endpoint Turfinfo est un endpoint du site PMU, pas une API développeur assortie d'une garantie de disponibilité ou de stabilité.
- Cet audit est une photographie d'une course et d'un jour.
- Les unités métier des gains et rapports, et la définition exacte des statistiques de places, restent à documenter avant exploitation statistique.
- Aucune automatisation planifiée ni base durable n'est activée.


## Addendum — 26/12/2026

L'audit historique complémentaire a confirmé que la ressource de course `/R{n}/C{n}` expose l'arrivée officielle et les incidents. Le contrôle a été étendu pour réconcilier les partants de `/participants` avec les chevaux classés et les incidents.

Sur l'échantillon historique du 25/12/2026 :
- R1C1 attelé : 13 partants couverts par 8 classés et 5 disqualifiés.
- R1C2 monté : 13 partants couverts par 8 classés et 5 disqualifiés ; 1 non-partant exclu.
- R2C1 obstacle : 6 partants couverts par 5 classés et 1 tombé.

Les trois résultats portent le statut PMU `ARRIVEE_DEFINITIVE_COMPLETE`. Les anciennes alertes de partants sans arrivée provenaient donc d'un contrôle incomplet de la seule ressource participants.

Le client FastAPI expose maintenant :
- `GET /api/pmu/result/YYYY-MM-DD/R1/C1`
- `GET /api/pmu/snapshot/result/YYYY-MM-DD/R1/C1`

Un archivage optionnel Cloudflare D1 est préparé dans `cloudflare/d1/`. Il n'est pas actif tant que le propriétaire n'a pas créé la base, déployé le Worker et configuré les secrets GitHub. Jusqu'à cette activation, aucun stockage durable des snapshots n'est revendiqué ; l'artefact de l'audit reste temporaire (14 jours).
