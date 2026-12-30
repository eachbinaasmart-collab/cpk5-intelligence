# Phase 3 — fondation du dataset sportif

## Objectif de cette première PR

Créer une couche de normalisation prudente entre les réponses PMU brutes et les futurs moteurs CPK5. Cette étape ne produit volontairement aucune probabilité, aucun classement E/F et aucune recommandation de pari.

## Ce qui est ajouté

- `app/sporting_dataset.py` : normalisation versionnée du contexte de course et des participants PMU.
- Conservation de chaque objet source dans `source_raw`, sans perte des champs qui ne sont pas encore interprétés.
- Normalisation du champ PMU `driver` en rôle `driver` pour le trot et `jockey` pour le galop, uniquement pour les spécialités reconnues.
- Séparation stricte des statistiques source : `nombrePlaces` reste non interprété et n'est pas transformé en top 5.
- Les champs non disponibles restent absents/None et sont accompagnés de drapeaux qualité. Aucun remplacement neutre par 50.
- Le chrono est explicitement marqué `CHRONO_MANQUANT` tant qu'une source PMU vérifiée ne l'expose pas.
- Les cotes directes/référence restent des données brutes de marché et ne participent pas à cette normalisation sportive.

## Ce que cette PR ne prétend pas faire

- Elle ne parse pas encore la musique : les notations trot et galop doivent être traitées par des parseurs distincts, versionnés et testés sur des échantillons vérifiés.
- Elle ne calcule pas les statistiques driver/jockey ajustées à la discipline, à la distance, à l'hippodrome et à la taille d'échantillon.
- Elle ne calcule pas les chronos, la classe intrinsèque, les probabilités P5 ou le ratio CPK5.
- Elle ne choisit pas encore les trois profils E et les deux profils F.
- Elle n'entraîne pas de modèle et ne revendique aucune performance prédictive.

## Architecture cible

1. **Dataset sportif** : résultats historiques fiables, musique parsée par discipline, classe, aptitude distance/piste, fiabilité et statistiques driver/jockey.
2. **Moteur sportif indépendant** : estimation P5 sportive sans accès aux cotes ; constitution et sélection des blocs E et F ; choix final 3 E + 2 F.
3. **Moteur marché indépendant** : cotes PMU horodatées, mouvements et estimation de marché séparée.
4. **Calibration / contrôle** : rapprochement avec les arrivées définitives, calibration P5, Brier score, log loss, couverture du top 5 et stabilité temporelle.

## Conditions avant d'activer E/F ou d'entraîner

- Vérifier la disponibilité réelle des historiques PMU et des chronos, sans extrapoler depuis les seuls champs de synthèse.
- Construire des parseurs séparés pour trot attelé, trot monté, plat et obstacle.
- Réconcilier chaque partant avec une arrivée définitive ou un incident officiel.
- Gérer les non-partants, ex æquo, disqualifications, chutes, annulations et changements tardifs.
- Éviter toute fuite temporelle : une variable utilisée pour une prédiction doit être connue à l'instant de cette prédiction.
- Évaluer sur des courses postérieures à la période d'entraînement, avec séparation temporelle.
- Mesurer les résultats sur tous les partants et comparer la calibration du modèle à une référence de marché distincte.

## Stockage PMU — état observé au 26/12/2026

Le workflow d'audit du commit de Phase 2 a retourné `archive.status=PASS`, avec 11 snapshots stockés, 0 doublon et 0 erreur. Ce résultat confirme l'écriture, mais ne prouve pas à lui seul la lecture. La présente PR ajoute une vérification GET authentifiée, strictement en lecture seule, qui compare les empreintes `payload_sha256` des snapshots attendus aux lignes renvoyées par D1. Le statut de lecture n'est considéré `PASS` que si toutes les empreintes attendues sont retrouvées.

## Tests

La suite `tests/test_sporting_dataset.py` vérifie les rôles driver/jockey, la conservation du payload brut, les valeurs manquantes, l'absence d'assimilation de `nombrePlaces` au top 5 et le contexte de course.
