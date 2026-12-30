# Moteur sportif CPK5 — sport-music-0.3

Prototype de recherche. Les seuils et poids ci-dessous sont des hypothèses. Ils ne sont ni appris ni calibrés. Aucun pronostic de production ne doit être déduit de la relecture d'une arrivée passée.

## Utilisation

Dans FastAPI, ouvrir /docs et choisir POST /api/sporting/analyze. Fournir la spécialité et le tableau complet participants de la réponse PMU. Exemple minimal fictif pour examiner un profil et le refus d'un ticket incomplet :

```json
{"discipline":"TROT_ATTELE","participants":[
  {"numPmu":1,"nom":"EXEMPLE","statut":"PARTANT","musique":"7a6a1a2a","nombreCourses":4}
]}
```

La route ne persiste rien. Le client doit fournir le champ complet et vérifier l'heure de collecte. L'API ne peut détecter un partant omis ou une musique mise à jour après le départ. Pour une course future, conserver séparément les données PMU et la prévision horodatées avant le départ. La route historique /api/analyze reste inchangée et indépendante.

## Calcul par partant

- La musique PMU est lue de la sortie la plus récente à la plus ancienne. Conserver au plus dix sorties correspondantes. Attelé a, monté m, plat p, haies h, steeple s, cross c. La catégorie générique obstacle regroupe h, s et c. Un repère annuel ne donne pas la durée d'une absence.
- Au moins trois sorties pertinentes sont nécessaires pour le score complet. Les inédits, incohérences et formats inconnus restent sans score. Les historiques courts sont signalés à part. Les non-partants restent visibles et exclus. Les doublons de numéro ou d'identifiant fourni et les statuts inconnus bloquent la requête.
- Pour une place de 1 à 9, les points valent (10 − place) / 9. Zéro et incidents donnent zéro point sans inventer le rang. Forme = moyenne pondérée des points avec les poids 1, 0,8, 0,64 et ainsi de suite.
- Régularité = proportion de Top 5 visibles. Fiabilité = proportion sans D, A, T ou J. Le taux de D est fourni séparément. Ces fréquences descriptives ne prédisent pas à elles seules un incident futur.
- Score sur 100 = 45 × forme + 35 × régularité + 20 × fiabilité. Les incidents influencent plusieurs composantes. Il faudra mesurer l'effet de cette pénalisation et la sensibilité aux petits échantillons.
- Si tous les partants ont un score complet et qu'ils sont au moins cinq, simulation Plackett-Luce sur les poids exp((score − meilleur score) / 18), 20 000 tirages et graine 42. Les P5 en pourcentage totalisent 500 avant arrondi. À cinq partants, elles valent toutes 100 par construction. La simulation suppose cinq places attribuées et ne simule pas les incidents séparément.

## Sélection 3E + 2F

1. Prendre les deux meilleurs scores F avec au moins 50 % de Top 5 et 75 % de sorties sans incident.
2. Parmi les autres, exiger pour E au moins une sortie hors Top 5 sur les deux dernières, une fiabilité d'au moins 50 % et un potentiel de rebond positif. Celui-ci mesure l'écart entre le meilleur Top 5 antérieur aux deux dernières sorties et le maximum des points de la dernière sortie et de la moyenne des deux dernières. Une victoire récente ne constitue donc pas un rebond à venir.
3. Classer les E par 0,8 × score + 20 × rebond et retenir trois profils. À égalité, privilégier le score, puis le nombre de sorties pertinentes, puis le numéro croissant. Les deux F ont priorité pour les doubles admissibilités.
4. Présenter les cinq retenus par score sportif décroissant et jusqu'à trois réserves. Sans couverture complète ou sans les deux quotas, ticket et réserves restent vides. Les motifs sont fournis dans reasons. Les P5 peuvent exister même si le quota E manque.

E désigne uniquement le potentiel de rebond sportif. La sous-évaluation éventuelle relève d'une comparaison ultérieure au marché. Le moteur ignore les cotes, le résultat de la course et les données de carrière pour le score. Les compteurs de carrière servent seulement au contrôle de cohérence du statut inédit. La classe, les chronos, la distance, la piste, la ferrure et les statistiques des professionnels restent à construire avec des données datées.

## Relecture technique

Depuis la racine, exécuter `python -m scripts.replay_sport pmu_live_audit.json` sur le rapport extrait de l'artefact GitHub Actions du [run 52020956305](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/52020956305). La relecture vérifie les empreintes et ignore les arrivées pour le calcul. Elle ne mesure pas la précision prédictive.

| Date 2026 | Course | Spécialité | Scorés / partants | P5 | 3E + 2F |
|---|---|---|---:|---|---|
| 26 décembre | R1C1 | Monté | 8 / 12 | Non | Non |
| 26 décembre | R1C2 | Attelé | 11 / 11 | Oui | Oui |
| 26 décembre | R2C1 | Plat | 1 / 4 | Non | Non |
| 26 décembre | R6C1 | Obstacle | 1 / 10 | Non | Non |
| 25 décembre | R1C1 | Attelé | 13 / 13 | Oui | Oui |
| 25 décembre | R1C2 | Monté | 0 / 13 | Non | Non |
| 25 décembre | R2C1 | Obstacle | 6 / 6 | Oui | Non, moins de trois E |

40 partants scorés sur 69. Les 29 autres restent visibles. Une musique lisible ne garantit pas trois sorties dans la spécialité. Les deux sélections concernent uniquement l'attelé. Suivre séparément la couverture et les performances par discipline, y compris les abstentions. Comparer ultérieurement la sélection contrainte au classement sportif libre et au marché sur les mêmes courses, avec séparation chronologique.

## Couverture étendue en version 0.2

Les sorties sont comptées uniquement dans la spécialité demandée, ou dans la famille h/s/c si la catégorie fournie est OBSTACLE. Le champ `score` et le compteur `scored` restent réservés aux profils complets. Le champ `coverage` distingue strict (complets), provisional (provisoires), assessed (somme des deux), unassessed (sans évaluation) et archive_used (historique remplacé par des résultats vérifiés). Les non-partants sont exclus.

Pour une ou deux sorties, `observed_score` décrit les performances visibles. Si au moins deux autres partants ont des sorties pertinentes, le moteur calcule `provisional_score` en rapprochant le score observé de la moyenne des scores observés des autres chevaux. Chaque autre partant compte une fois, y compris les profils courts, sans réutiliser les scores provisoires. Le poids individuel n / (n + 2) vaut un tiers pour une sortie et la moitié pour deux. Le coefficient 2 est expérimental. Les champs own_weight, peer_count et peer_mean permettent de vérifier le calcul.

Cette estimation dépend de la composition du peloton. Elle ne constitue ni une P5 ni une preuve de régularité. Le statut INSUFFICIENT_HISTORY est maintenu. Aucun cheval provisoire ne peut remplir un quota E ou F. Les P5 de la course entière restent suspendues dès qu'un partant est sans score complet.

### Enrichissement hors ligne

Exécuter depuis la racine :

```sh
python -m scripts.replay_sport cible.json --history ancien1.json --history ancien2.json
```

Utiliser des rapports PMU d'origine fiable. Chaque option ajoute un rapport de référence. Les empreintes valident la cohérence du contenu avec le rapport sans authentifier sa provenance. La relecture exige une arrivée définitive réconciliée et un identifiant idCheval. Elle exclut les disciplines ambiguës, les ex æquo et les incidents non reconnus. Un résultat doit concerner un jour antérieur et les deux collectes doivent précéder à la fois la capture cible et minuit à Paris le jour de la course cible. Les doublons sont dédupliqués et les contradictions entre rapports bloquent le traitement.

Lorsqu'une musique est courte ou absente, la série archivée doit être plus longue et reprendre exactement les performances visibles les plus récentes dans la spécialité. Elle remplace la série au lieu de s'y ajouter. La liste archive_races conserve les références des courses. Les inédits sont exclus de cette procédure. Les archives peuvent être lacunaires et les courses les plus récentes ne sont pas nécessairement toutes connues. L'API en ligne ne reçoit aucune archive de l'appelant.

### Comparaison hors ligne sur le rapport 52020956305

| Course | Complets | Provisoires | Sans évaluation |
|---|---:|---:|---:|
| 26 décembre R1C1 | 8 | 3 | 1 |
| 26 décembre R1C2 | 11 | 0 | 0 |
| 26 décembre R2C1 | 1 | 2 | 1 |
| 26 décembre R6C1 | 1 | 8 | 1 |
| 25 décembre R1C1 | 13 | 0 | 0 |
| 25 décembre R1C2 | 0 | 7 | 6 |
| 25 décembre R2C1 | 6 | 0 | 0 |
| Total | 40 | 20 | 9 |

Sur 69 partants, la couverture descriptive atteint 60/69 (87,0 %). La couverture complète reste à 40/69 (58,0 %). Les 32 observations individuelles des trois arrivées archivées ne fournissent aucun remplacement admissible sur cet échantillon. Cinq inédits et quatre chevaux sans sortie visible dans la spécialité sont sans évaluation. Les trois courses avec P5 et les deux sélections restent identiques à la version 0.1. Aucun gain de précision n'est établi.

## Version 0.3 — contexte et chronologie

La route sportive accepte en complément un objet PMU `course` facultatif. Elle lit `distance` avec `distanceUnit=METRE` et `hippodrome.codeHippodrome`. Chaque partant reçoit une fiche `context`. Les gains par sortie restent dans l’unité source. Les gains dépendent de la dotation, du pays et du circuit. Ils ne constituent pas une mesure validée de la classe. Les résultats dans les autres disciplines restent séparés, y compris pour un cheval passant de l’attelé au monté.

Un inédit peut avoir des références d’entourage. En l’absence de preuve, les taux sont nuls au sens JSON (null). Un effectif de zéro signale l’absence d’observation admissible. La route en ligne ne consulte aucune base historique et ne reçoit aucun résultat externe. Les statistiques historiques sont disponibles en relecture avec `--history`.

La relecture compte les sorties, les Top 5 et les disqualifications pour le professionnel, l’entraîneur, le cheval à distance exacte et le cheval sur le même hippodrome. Les filtres de date et de discipline restent actifs. Les noms PMU sont rapprochés en majuscules après normalisation des espaces. Les homonymes et les variantes de nom restent une limite. Les effectifs concernent des partants, y compris plusieurs chevaux du même entraîneur dans une course. Ces indicateurs restent descriptifs et ne modifient ni le score, ni les P5, ni la sélection.

### Contrôle temporel

Le rapport 1.2 privilégie la course à venir la plus proche par catégorie, sans ajouter de requêtes. À défaut, il conserve une course pour le diagnostic de structure. Le programme et les participants doivent tous deux avoir été reçus strictement avant `heureDepart` (millisecondes UTC). Les états sont BEFORE_SCHEDULE, AT_OR_AFTER_SCHEDULE et UNKNOWN. Une date prévue ne garantit pas l’heure réelle du départ.

Le champ `checks[].forecast` du rapport JSON conserve le calcul expérimental ou une abstention. Le moteur refuse les indices d’arrivée déjà renseignés, les champs invalides et un calcul terminé trop tard. La prévision figure dans l’artefact temporaire du workflow. Elle n’est pas ajoutée aux snapshots D1. La relecture n’antidate jamais une prévision. Pour évaluer les résultats futurs, conserver les rapports de prévision avant expiration, rapprocher les partants définitifs et valider les arrivées officielles.

### Vérification sur les archives du 26 décembre 2026

- [Run 52020956305](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/52020956305) : 64 profils avec gains par sortie et taux de victoire, 5 inédits. Les 4 profils limités à une autre discipline sont inclus dans les 64. Quatre captures après l’heure prévue et trois sans horaire associé.
- [Run 51948377693](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/51948377693) : deux captures avant l’heure prévue, R1C2 et R6C1, deux tardives et trois sans horaire associé. Les courses recoupent le premier échantillon. Les résultats d’un calcul effectué aujourd’hui sur ces données restent rétrospectifs.
