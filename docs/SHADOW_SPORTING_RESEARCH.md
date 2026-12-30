# CPK5 — apprentissage sportif et SHADOW_RESEARCH

Recherche privée, **pas de pronostic public ni de promotion automatique**.
Les versions de production et les anciennes prévisions ne sont ni modifiées
ni recalculées. Aucune cote, aucun pari, aucun service payant.

## 1. Deux dates indépendantes

`HistoricalRace.event_at` est l'heure de départ portée par le résultat
officiel PMU (pas une mesure indépendante du départ effectif).
`available_at` est la plus tardive des captures nécessaires et, pour D1,
des heures d'archivage. Les deux dates sont obligatoires et ordonnées.
Le filtre de 180 jours et la demi-vie utilisent exclusivement event_at.
Une observation disponible à/après la coupure est exclue du gate et
du fit contextuel; l'ancien CLI du graphe conserve son refus explicite
des entrées tardives. Un résultat ancien téléchargé récemment ne devient
pas récent. Les archives locales ont une preuve d'intégrité, non un
horodatage tiers. Les données finales de ferrure/position sont marquées
FINAL_ONLY, jamais des déclarations pré-course réputées disponibles
à une course passée.

## 2. Effets mutualisés (prototype)

`python -m scripts.ric_pipeline fit-effects --manifest <manifest.json>`
lit des archives D1 restaurées, identifiées par capture_file,
capture_sha256 et snapshot_id. Le manifeste comprend as_of, target
(programme, meeting, race) et races (programme, pre, after, result,
geometry facultative). Chaque geometry documente front_width, reference,
available_at avant la déclaration. La largeur n'est jamais déduite du
nombre de partants; une référence de géométrie est une preuve déclarée
à vérifier indépendamment. Sans elle, abstention. Les anciennes cartes
finales ne suffisent pas pour apprendre les gains déclarés.

Seules les courses ordinaires attestées avant départ sont admissibles
pour ce fit; Quinté+ et statut inconnu restent hors de cet apprentissage.
Les courses comparables sont sélectionnées sans exiger que chaque cheval
cible ait déjà couru à la même place et ferrure : piste, parcours,
autostart, distance, classe, sexe, âge et bornes de gains explicites
constituent des strates prudentes. Les plafonds/planchers non reconnus
restent inconnus; pas d'élargissement arbitraire des catégories.
Les covariables sont extraites de pre (ferrure, position, gains carrière,
âge, driver, entraîneur). Les attributs finaux sont séparés. La
configuration de ferrure est mutualisée, avec effets cheval et
interactions cheval-ferrure seulement pour des contrastes répétés;
les positions sont catégorielles à l'intérieur de la ligne.
Logistique ridge pour Q sur tous les partants, et Bradley–Terry ridge
entre classés de la même ligne (paires pondérées par course, ex æquo = 0,5).
Les effets ne sont pas causaux; la ligne et les gains restent des
facteurs de confusion. Pas d'avantage D4 ou d'un numéro fixé.
Seuils exploratoires: 30 courses, 10 départs et 5 chevaux par niveau
et référence, 3 départs dans au moins 2 configurations pour une
interaction individuelle. Ni ces seuils ni ridge=0,2 ne sont optimisés.
Pas d'effet interligne interprété en avantage sportif; pas de conversion
arbitraire des log-odds en P5. Le gate public reste strict.

## 3. Recherche prospective locale

`python -m scripts.shadow_cycle --date YYYY-MM-DD --root artifacts/shadow-private`

Le cycle inventorie les désignations Quinté+ explicites du programme PMU
avant toute tentative. Il fige automatiquement les courses dans les
30 minutes avant départ (verrou de 60 secondes), puis réconcilie les
arrivées au plus tôt 15 minutes après le départ. Réexécution idempotente,
budget borné, tentative tardive visible, report budget distinct.
Les artefacts sont privés (répertoire ignoré par Git, fichiers mode 0600
sous POSIX) et n'écrasent jamais un gel. La preuve SHA-256 conservée
séparément lie règlement et prévision. En cas de réception incomplète,
ne pas fabriquer une preuve. Le scheduler doit appeler le cycle toutes
les 5 minutes; il n'est pas lancé ni hébergé par cette commande.
Les fichiers locaux et leurs empreintes n'offrent pas une preuve
d'horodatage indépendante; ne pas les publier sur GitHub.

Chaque gel conserve le roster, les deux références source, l'heure et
les versions des modules. P5 uniforme pour toutes les disciplines
PMU reconnues, y compris PLAT uniquement en shadow; musique et RIC réduit
pour l'attelé si calculables. RIC complet demeure en abstention.
Les P5 sont conditionnelles à cinq classés; arrivées courtes/ex æquo
frontière sans P5 évaluable; Q est scoré indépendamment quand disponible.
Aucune sélection ou sortie publique fiable.

## 4. Calibration et validation

Shrinkage exact P5=(1−lambda)*5/N+lambda*P5_brute, lambda minimisant
le Brier moyen par course, borné [0,1]. Si variance nulle, abstention.
Test synthétique N=6 et deux résultats : lambda=0,25, masse=5,
Brier brut 0,1666667, uniforme 0,1388889, calibré 0,1354167.
Ce sont des métriques d'entraînement synthétique, non de validation.
La calibration utilise uniquement des courses Quinté+ reconnues, même
discipline/version, arrivée unique, prévision+règlement aux empreintes
vérifiées et disponibilité strictement antérieure. Minimum 30 courses
avant calcul de lambda (jalon initial, non preuve statistique).
Chaque fit est gelé avec les références de tous ses exemples.
Par défaut apprentissage walk-forward. Pour un bloc chronologique
indépendant, fournir --calibration-cutoff ISO avant le bloc et garder le
même ensemble d'apprentissage et même lambda durant le bloc.
Le rapport regroupe les blocs par empreinte exacte du calibrateur.

`python -m scripts.shadow_cycle --report-only --root artifacts/shadow-private`

Le rapport authentifié exige `CPK5_ARCHIVE_URL` et
`CPK5_ARCHIVE_READ_TOKEN`, sans repli vers le jeton d'écriture.
`--local-only` est le seul opt-out explicite. Le schéma de rapport v2
sépare `D1_AUTHENTICATED` et `LOCAL_UNAUTHENTICATED` : tous les Brier,
Q, abstentions et effectifs sont calculés séparément. Les reçus D1
divergents ou non restaurables sont rejetés, jamais rétrogradés en local.
Un bloc chronologique doit disposer d'au moins 30 paires d'entraînement
D1 authentifiées (références exactes, même discipline/version et lambda
recalculé à l'identique), puis de 60 Quinté+ distincts authentifiés
de validation avec le même calibrateur figé. Les courses locales ne
contribuent jamais au jalon. Le bootstrap par course reste descriptif.
Le dénominateur reste celui des paires réglées, pas de tous les Quinté+
programmés; les inventaires conservent courses manquées et déférées.
Aucun échantillon réel de taille suffisante n'est attesté à ce stade.
Aucune promotion automatique.
