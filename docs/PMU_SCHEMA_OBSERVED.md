# Schéma PMU observé — Phase 2

## Portée et méthode

Observation en direct des réponses JSON PMU Turfinfo le 25/12/2026. Les appels ont été effectués en lecture seule :

- Programme : `/rest/client/61/programme/25122026?specialisation=INTERNET`
- Trot attelé : réunion 1, course 5 — Prix du Gard.
- Galop obstacle : réunion 2, course 1 — Prix Loïc Audon.

Ces observations décrivent les champs effectivement reçus à cette date. Elles ne constituent pas un contrat d'API garanti par PMU. Les réponses brutes doivent donc être conservées avant toute normalisation.

## 1. Programme et courses

La réponse racine contient `programme.reunions[]`. Les réunions exposent notamment :

| Champ | Sens observé | Traitement CPK5 |
|---|---|---|
| `numOfficiel` | Numéro de réunion | Clé de réunion |
| `hippodrome.code` | Code court de l'hippodrome | Identifiant de piste |
| `hippodrome.libelleLong` | Nom de l'hippodrome | Libellé |
| `pays.code` | Code pays | Filtrage géographique éventuel |

Chaque réunion contient `courses[]` :

| Champ | Sens observé | Traitement CPK5 |
|---|---|---|
| `numOrdre` | Numéro de course | Clé de course |
| `libelle` | Nom de la course | Libellé |
| `heureDepart` | Horodatage Unix en millisecondes | Convertir en UTC puis fuseau de réunion |
| `discipline` | Ex. `ATTELE`, `MONTE`, `STEEPLECHASE`, `HAIE` | Sélection du modèle |
| `specialite` | Ex. `TROT_ATTELE`, `TROT_MONTE`, `OBSTACLE` | Sous-discipline |
| `distance` | Distance | Stocker en mètres |
| `corde` | Sens de corde | Contexte de course |
| `parcours` | Type de piste/parcours | Contexte de course |
| `nombreDeclaresPartants` | Nombre déclaré | Contrôle de complétude |
| `statut` | État de la course | Suivi de statut |
| `conditions` | Texte des conditions | Conserver brut |
| `montantPrix` | Montant de l'allocation | Unité à confirmer avant conversion |

## 2. Participants — champs communs observés

La réponse participants possède une liste `participants[]`. Les champs communs relevés en trot et galop :

- Identité : `idCheval`, `nom`, `numPmu`, `age`, `sexe`, `race`, `pays`.
- Statut et entourage : `statut`, `proprietaire`, `entraineur`, `driver`, `driverChange`.
- Historique synthétique : `musique`, `nombreCourses`, `nombreVictoires`, `nombrePlaces`, `nombrePlacesSecond`, `nombrePlacesTroisieme`.
- Gains : `gainsParticipant`.
- Marché : `dernierRapportDirect`, `dernierRapportReference`.
- Autres : `oeilleres`, `robe`, `indicateurInedit`, `engagement`, `supplement`, `urlCasaque`, `eleveur`.

Attention : `driver` est le nom de la propriété PMU observée dans les deux disciplines. CPK5 devra la normaliser en **driver** pour le trot et **jockey** pour le galop, selon la discipline de la course.

## 3. Champs spécifiques observés en trot

Sur l'exemple attelé R1C5 :

- `placeCorde`
- `deferre`
- `handicapDistance`
- `allure`

Ces champs sont utiles pour départ autostart/voltée, position, ferrure et contexte de départ. Leur signification exacte doit être validée pour chaque spécialité avant d'alimenter les variables du modèle.

## 4. Champs spécifiques observés en galop obstacle

Sur l'exemple R2C1 :

- `handicapValeur`
- `handicapPoids`
- `poidsConditionMonte`
- `poidsConditionMonteChange`
- `paysEntrainement`
- `nomPereMere`

L'exemple observé est une course d'obstacle. Il ne suffit pas à valider toutes les variantes du plat et de l'obstacle. Une observation supplémentaire sur une course de plat sera nécessaire avant de figer le schéma galop complet.

## 5. Cotes et historique

Les deux objets de rapport observés comportent notamment :

- `rapport`
- `typeRapport` (`DIRECT` ou `REFERENCE`)
- `dateRapport`
- `nombreIndicateurTendance`
- `favoris`
- `numPmu1`

Ne pas confondre ces rapports PMU avec une probabilité P5. Ils peuvent alimenter une estimation de marché distincte. Il faut historiser les instantanés horodatés pour mesurer l'évolution des cotes.

La propriété `musique` est une chaîne compacte de résultats récents. Il faut conserver la valeur brute et développer un parseur versionné par discipline : les suffixes de trot et de galop ne sont pas interchangeables.

## 6. Règles d'ingestion retenues

1. Enregistrer d'abord le JSON brut, la date de collecte, l'URL logique, la réunion, la course, l'horodatage et un hash de contenu.
2. Rendre l'ingestion idempotente : même source, même course, même instantané/hash ne doit pas créer de doublon.
3. Ne jamais supprimer un participant simplement parce que son statut change : historiser les changements de statut et les non-partants.
4. Comparer `nombreDeclaresPartants` au nombre de participants retournés et signaler les écarts.
5. Ne pas convertir les gains, rapports ou allocations sans confirmer leurs unités.
6. Ne pas traiter `nombrePlaces` comme un top 5 sans définition officielle confirmée.
7. Garder séparés les modèles trot et galop, ainsi que les variables spécifiques à l'attelé, au monté, au plat et à l'obstacle.
8. Ne pas entraîner ni calibrer le modèle avant d'avoir des historiques complets, des arrivées fiables et des règles de parsing vérifiées.

## 7. Limites actuelles

- Les endpoints Turfinfo sont accessibles publiquement, mais ne constituent pas une API développeur avec garantie de stabilité.
- Le programme du 25/12/2026 fournit un exemple trot et un exemple obstacle, mais aucun exemple de plat dans les réunions observées.
- La disponibilité historique complète des performances et des arrivées reste à vérifier.
- Aucune base durable, planification automatique ou collecte en production n'est activée à ce stade.
