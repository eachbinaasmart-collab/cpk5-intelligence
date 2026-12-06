# Connecteurs à implémenter

## SOREC
- Vérifier les conditions d'utilisation et obtenir un accord/accès si nécessaire.
- Cartographier les pages publiques : calendrier, partants, performances cheval/jockey, résultats.
- Construire un adaptateur qui transforme les réponses en schéma CPK5 commun.
- Ne pas contourner authentification, CAPTCHA, restrictions ou limites d'accès.

## PMU France
- Distinguer programmes/partants/cotes temps réel des résultats historiques.
- Source communautaire Open PMU repérée : https://open-pmu-api.vercel.app/ (arrivées historiques; non officielle).
- Avant production, confirmer la licence, la fraîcheur, les champs disponibles et les conditions d'usage.

Les connecteurs doivent produire un objet `RaceRequest` identique, quel que soit le fournisseur.
