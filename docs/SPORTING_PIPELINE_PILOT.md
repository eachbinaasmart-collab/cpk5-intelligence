# Pilote d'apprentissage continu CPK5 — priorité P0/P1

27/12/2026. Extension de la PR V2 expérimentale, **pas de production**.

## Priorités et statut

| Priorité | Livré dans le code | Condition avant usage réel |
|---|---|---|
| P0 | Lecture D1 authentifiée exacte, URL et identité de course, SHA-256 recalculé sur le contenu, dates de collecte et d'insertion | Vérifier en GET sur D1 réel; nouveaux snapshots canoniques après déploiement Worker approuvé |
| P0 | Jointure programme + participants pré-départ, participants finaux + arrivée définitive | Vérifier le schéma sur des captures réellement pré-course, horaires et cas PMU supplémentaires |
| P0 | Journal SQLite local prospectif, immutable par les interfaces, transactions, calcul avant résultat, refus des backfills | Hébergement persistant, sauvegarde et attestation externe des prévisions avant départ; pas un stockage inviolable |
| P1 | Adaptateur V2 avec revue sourcée et référence musicale indépendante automatique | Collecter classe, aptitude, ferrure, préparation, disponibilité et valider les rubriques sportives |
| P1 | Mesures Brier, hits/5, bins de calibration, abstentions, couverture, comparaisons appariées; variante gamma adaptative | Collecter un échantillon chronologique; aucune performance établie |
| P1 | Collecte de toutes les courses d'une catégorie avec budget borné, pré et résultats séparés | Pilote manuel, contrôles quotas et droits, puis planification explicitement approuvée |
| P2 | Extension monté/plat/obstacle non entraînée | Développer critères spécifiques et scores par spécialité après P0/P1 |
| P2 | Validation sur une période intouchée et mise en service | Ne pas faire de tuning sur cette fenêtre, taille d'échantillon suffisante |

## 1. Données réelles observées : contrôle d'un artefact GitHub

Artefact `pmu-live-audit-52020956305`, ID 17940756377, [run #68](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/52020956305), expirant le 09/01/2027. SHA-256 du ZIP vérifié contre le digest GitHub : `873f4e834d00c2dd3dce1e462d5155669caacc0020839e036678a45013ad85e1`. Collecté le 26/12/2026 à 22:53 UTC. Résultats du contrôle **sur cet artefact seulement** :

- 11/11 payloads ont retrouvé l'empreinte issue de la collecte Python.
- 7 snapshots participants, tous collectés **après** l'heure de départ déclarée; 0/7 admissibles pour une prédiction pré-course. L'artefact ne contient pas d'horodatage d'insertion D1 par ligne.
- Dans les deux échantillons attelés, `handicapDistance` est la distance absolue engagée (2175 m et 2850 m); cohérent avec `distance` du programme/de la course. Deux exemples montés (2175, 2200) sont aussi cohérents. Aucun exemple avec un recul effectif de 25/50 m n'est présent dans ces quatre courses : ne pas généraliser à toutes les courses. Pour V2, la revue doit donc préciser explicitement `ABSOLUTE_DISTANCE_M` ou `RELATIVE_M`.
- Les résultats PMU des trois courses historiques portent `statut=ARRIVEE_DEFINITIVE_COMPLETE`, `arriveeDefinitive=true`, `isArriveeDefinitive=true`, `heureDepart`, groupes d'`ordreArrivee` et incidents. Aucun horaire réel de départ distinct n'a été identifié dans ces trois réponses. Les champs participants post-course observés comprennent classement, temps obtenu, réduction kilométrique, commentaires et incidents. Le moteur refuse ceux qui apparaissent dans un candidat pré-course.

On ne met **aucun** de ces chevaux/arrivées dans l'apprentissage ni le journal prospectif. Les données brutes téléchargées ne sont pas republiées. Il faut prospecter des captures réellement effectuées et archivées avant les prochaines courses.

## 2. Intégrité de l'archive

Le nouveau lecteur lit en GET une ligne D1 par date, type, R/C, instant de capture, hash, puis exige l'identifiant exact du snapshot. Il recalcule le hash canonique Python sur le JSON relu (y compris représentation numérique) et vérifie les champs source. Les lignes D1 anciennes peuvent être illisibles pour le hash si JavaScript a transformé `2.0` en `2` : exclusion explicite, jamais contournement du contrôle. Le writer transmet désormais la chaîne canonique et le Worker vérifie son empreinte et son contenu avant de la stocker. Aucune migration SQL requise, mais le Worker doit être revu et déployé volontairement; le Worker historique peut ignorer le nouveau champ. L'empreinte des octets HTTP originaux n'est pas recalculable à partir du seul JSON D1.

Le contrôle suppose l'intégrité de l'archive D1, des secrets et de l'horloge du serveur. Une ligne insérée après le départ est refusée même si la date déclarée de capture est antérieure. Un hash n'authentifie ni PMU ni les notes qualitatives à lui seul. Un jeton facultatif Worker `READ_TOKEN` est GET-only, distinct d'`INGEST_TOKEN`. Le CLI utilise `CPK5_ARCHIVE_READ_TOKEN` en priorité et, pour compatibilité avec l'ancien Worker, peut utiliser le jeton d'archivage existant. Ne jamais passer les secrets en argument ni publier le journal/les exports.

## 3. Pilotage manuel sans déploiement

Lancer depuis la racine. Le CLI utilise Python 3.12 et les dépendances existantes. La collecte seule ne contacte que les endpoints PMU publics et conserve un rapport local; **pas d'écriture D1 par défaut**.

```sh
python -m scripts.pmu_capture_day --date YYYY-MM-DD --mode pre --category trot_attele --max-races 30 --output artifacts/pre.json
python -m scripts.pmu_capture_day --date YYYY-MM-DD --mode results --category trot_attele --max-races 30 --output artifacts/post.json
```

La collecte cible toutes les candidates de la catégorie, ordonnées par départ, dans le budget demandé. Le rapport distingue trop tard, pas encore parti, budget dépassé, échec et capture. Il ne garantit pas une disponibilité exhaustive ni un intervalle adapté entre les appels à PMU; surveiller les quotas/conditions et définir un budget opérationnel. `--archive` est une option explicite, verrouillée par `GITHUB_REF=refs/heads/main` et les secrets existants. Ne pas contourner ce verrou. Aucun workflow planifié ajouté ou déclenché dans cette PR; la collecte automatique actuelle sur main reste inchangée.

### Manifestes et journal

Après un pilote d'archivage autorisé, consulter les références :

```sh
python -m scripts.sporting_pipeline list YYYY-MM-DD programme
python -m scripts.sporting_pipeline list YYYY-MM-DD participants --meeting 1 --race 4
python -m scripts.sporting_pipeline list YYYY-MM-DD result --meeting 1 --race 4
```

Le retour signale un possible tronquage à 100 lignes. Chaque référence inclut exactement `snapshot_id, race_date, snapshot_type, meeting, race, fetched_at, payload_sha256`. Construire un JSON avec `programme` (programme pré-course), `pre` (participants pré-course), puis, à l'arrivée, ajouter `after` (participants post-course) et `result` (course officielle). Ne jamais remplacer les références pré-course. Pour le moteur complet, le manifeste peut contenir `review`: `handicap_encoding`, `handicap_evidence` et un objet `runners` indexé par numéro contenant les notes et preuves de `RunnerReview`. Exemple de preuve : `{"reference":"d1:<snapshot_id>","observed_at":"<fetched_at exact>"}`. Une note inclut en plus `score` (0..100), `explanation`. Pour chaque preuve, la référence et le timestamp doivent correspondre à l'une des deux lignes D1 relues; les notes restent des évaluations humaines, pas des statistiques PMU. Aucun renseignement de marché n'entre dans le calcul.

```sh
# Avant le départ, une seule fois par course, plus de 60 s avant l'heure annoncée :
python -m scripts.sporting_pipeline freeze --db pilot.sqlite3 --manifest pre_manifest.json
# Après la course :
python -m scripts.sporting_pipeline settle --db pilot.sqlite3 --manifest result_manifest.json
python -m scripts.sporting_pipeline report --db pilot.sqlite3
python -m scripts.sporting_pipeline report --db pilot.sqlite3 --start 2027-01-01T00:00:00Z --end 2027-02-01T00:00:00Z
# Replay historique sans écrire ni modifier l'état prospectif :
python -m scripts.sporting_pipeline replay --manifest manifests_historiques.json
```

Le cutoff utilise l'horloge UTC du runtime et l'heure annoncée (marge 60 s). Le résultat vérifie aussi l'heure finale rapportée si présente. L'heure réelle indépendante n'est pas encore certifiée; une absence d'heure finale rapportée suspend la mise à jour gamma. Les seules courses calibrantes sont celles avec prévision prospective V2 complète, résultat définitif et roster stable. La DB append-only via triggers est locale et peut être altérée par son administrateur : avant production, archive indépendante/horodatage fiable requis. En cas de réconciliation refusée, conserver l'échec et autoriser une tentative ultérieure avec arrivée définitive. Une arrivée traitée ne peut pas être écrasée; corrections officielles ultérieures exigent une procédure de revue/versionnement à construire.

## 4. Protocole statistique provisoire

Le journal sauvegarde les prévisions **avant** chaque départ pour trois méthodes distinctes :
1. `cpk5-music-baseline-v1` : score 60% forme, 25% Top5 musique, 15% fiabilité, température 18, pas de handicap ni E/F. Ce n'est pas V2 et ne remplace aucune note absente. Cette référence mathématique permet une première mesure de couverture.
2. V2 complet gamma fixé : mêmes hypothèses qu'avant.
3. V2 complet adaptatif : mixture sur la grille Bayes, si l'état est antérieur au snapshot.

Après arrivée : Brier macro par course, uniforme 5/n, coups trouvés, couverture et abstentions, bins de calibration avec effectifs, comparaisons appariées sur les mêmes courses; intervalle bootstrap exploratoire par course pour les deltas Brier à partir de 30 courses (1000 réplications, graine fixe). Cet intervalle ne tient pas compte de la dépendance entre réunions/jours et ne constitue pas une preuve d'avantage. Les tickets 3E+2F avec minimum 0, 1, 2 ou 3 chevaux du premier échelon sont sauvés avant résultat sur les courses à handicap pour comparaison; la règle 2 reste active par défaut. Ne pas sélectionner l'alternative après une seule course.

La mise à jour gamma s'effectue ensuite sur les scores sans recul figés, en ordre chronologique des captures de résultat. Un résultat déjà traité est rejeté. Si plusieurs prévisions ont été figées avant une arrivée, elles sont évaluées sur leurs P5 d'origine même quand le posterior courant a changé. Les métriques des courses sans revue complète ne servent pas à apprendre gamma. Le reporting par fenêtre UTC est **préquentiel** (état évoluant au fur et à mesure des résultats), pas un test final où les paramètres restent gelés. La commande de replay historique est limitée à la référence musique, avec contrôle strict des snapshots et sans calibration; aucun résultat d'une carte rétrospective ne devient automatiquement un test hors échantillon.

Avant tout choix de pondérations, préparer un protocole daté, séparer périodes d'entraînement/validation/test gelé, définir la couverture et le risque de non-partants, et éviter les biais de sélection des seules courses complètes. Mesurer aussi le nombre de courses rejetées et les incertitudes. Étendre les modèles aux autres disciplines ensuite.


## Extension stockage

Adoption de Google Drive pour les archives volumineuses et les sauvegardes
du journal : [architecture de stockage et runbook](STORAGE_ARCHITECTURE.md).
Le fonctionnement prospectif D1/SQLite reste inchangé. Le rejeu local d'un
export D1 restauré est séparé et ne peut pas alimenter le posterior.
