# Phase 3 — fondation du dataset sportif

## Objectif de cette première PR

Créer une couche de normalisation prudente entre les réponses PMU brutes et les futurs moteurs CPK5. Cette étape ne produit volontairement aucune probabilité, aucun classement E/F et aucune recommandation de pari.

## Ce qui est ajouté

- `app/sporting_dataset.py` : normalisation versionnée du contexte de course et des participants PMU.
- Conservation de chaque objet source dans `source_raw`, sans perte des champs qui ne sont pas encore interprétés.
- Normalisation du champ PMU `driver` en rôle `driver` pour le trot attelé et `jockey` pour le monté et le galop, uniquement pour les spécialités reconnues.
- Séparation stricte des statistiques source : `nombrePlaces` reste non interprété et n'est pas transformé en top 5.
- Les champs non disponibles restent absents/None et sont accompagnés de drapeaux qualité. Aucun remplacement neutre par 50.
- Le chrono est explicitement marqué `CHRONO_MANQUANT` tant qu'une source PMU vérifiée ne l'expose pas.
- Les cotes directes/référence restent des données brutes de marché et ne participent pas à cette normalisation sportive.

## Ce que cette PR ne prétend pas faire

- Le décodeur conserve le code et la discipline de chaque sortie. Il ne reconstitue ni les dates exactes ni les rangs au-delà des informations fournies.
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
- Valider les notations sur davantage de courses de chaque discipline avant toute pondération.
- Réconcilier chaque partant avec une arrivée définitive ou un incident officiel.
- Gérer les non-partants, ex æquo, disqualifications, chutes, annulations et changements tardifs.
- Éviter toute fuite temporelle : une variable utilisée pour une prédiction doit être connue à l'instant de cette prédiction.
- Évaluer sur des courses postérieures à la période d'entraînement, avec séparation temporelle.
- Mesurer les résultats sur tous les partants et comparer la calibration du modèle à une référence de marché distincte.

## Stockage PMU — état observé au 26/12/2026

Le workflow d'audit du commit de Phase 2 a retourné `archive.status=PASS`, avec 11 snapshots stockés, 0 doublon et 0 erreur. Ce résultat confirme l'écriture, mais ne prouve pas à lui seul la lecture. La présente PR ajoute une vérification GET authentifiée, strictement en lecture seule, qui compare les empreintes `payload_sha256` des snapshots attendus aux lignes renvoyées par D1. Le statut de lecture n'est considéré `PASS` que si toutes les empreintes attendues sont retrouvées.

## Tests

La suite `tests/test_sporting_dataset.py` vérifie les rôles driver/jockey, la conservation du payload brut, les valeurs manquantes, l'absence d'assimilation de `nombrePlaces` au top 5 et le contexte de course.

## Lecture de la musique, schéma cpk5-sporting-v2

Le champ `music_parse_status` remplace les anciens statuts RAW_ONLY et MUSIC_MISSING par PARSED, DEBUT, MISSING, INVALID ou CONFLICT. Le statut DEBUT exige un indicateur PMU explicite, zéro course, aucune musique et aucun compteur positif de victoire ou de place. Une absence inexpliquée reste signalée. Les non-partants restent dans la source et sortent des compteurs sportifs et des contrôles de cotes.

Le champ `music_history` conserve les codes dans l’ordre PMU et les repères annuels à deux chiffres. Un code inconnu invalide la chaîne entière. Les nombres de Top 5 et de disqualifications portent uniquement sur les sorties visibles, toutes disciplines confondues. Le code 0 ne donne pas un rang précis. Aucune estimation P5 ne découle de ces compteurs seuls.

### Relecture du rapport GitHub Actions #68

Depuis la racine, après extraction de l’artefact du [run 52020956305](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/52020956305), lancer `python -m scripts.replay_history pmu_live_audit.json`. Le script compare les empreintes du contenu JSON aux métadonnées et refuse le double comptage d’une course. Il ne modifie aucune archive.

| Date | Course | Musiques décodées des partants | Inédits partants | Non-partants |
|---|---|---:|---:|---:|
| 26/12/2026 | R1C1 | 12 | 0 | 0 |
| 26/12/2026 | R1C2 | 11 | 0 | 1 |
| 26/12/2026 | R2C1 | 3 | 1 | 2 |
| 26/12/2026 | R6C1 | 10 | 0 | 1 |
| 25/12/2026 | R1C1 | 13 | 0 | 0 |
| 25/12/2026 | R1C2 | 9 | 4 | 1 |
| 25/12/2026 | R2C1 | 6 | 0 | 0 |

Le 26 en R2C1, INNOZENZ (1, partant) et ISFANDIYAR (2, non-partant) étaient tous deux déclarés inédits. Les deux alertes initiales sont expliquées. La relecture couvre sept fiches de course parmi onze snapshots. Ces données rétrospectives ne prouvent ni la disponibilité avant départ ni la précision prédictive.
