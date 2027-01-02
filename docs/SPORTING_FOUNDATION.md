# Socle sportif CPK5 — attelé autostart
## Contrat
Ne pas confondre disponibilité de champs bruts et capacité prédictive. Le
moteur sportif doit précéder toute augmentation de la complexité Monte-Carlo.
Cette étape ne calibre pas P5 et ne transforme pas la musique en sélection.
Le simulateur RIC reste un outil de recherche sur paramètres fournis, pas un
service de pronostics validé. Le CLI live utilise désormais le gel avec
abstention (v2); les anciens fichiers v1 restent rapprochables sans recalcul.

## Collecte historique
`python -m scripts.sporting_history --target-capture CAPTURE --meeting R --race C --date YYYY-MM-DD --date YYYY-MM-DD --max-races 3 --output CAPTURE_HISTORIQUE`

Au plus sept programmes et six paires résultat/participants par lancement.
Dates strictement antérieures à la cible, même hippodrome, parcours, distance,
départ autostart, classe explicite, condition de sexe et âge explicite.
Une catégorie inconnue est manquante, pas une valeur neutre. Les rangs et
incidents doivent être réconciliés entre les deux endpoints PMU; l'identifiant
cheval est celui de PMU, non une correspondance approximative par nom.
Les captures restent privées. La date d'accès au résultat est sa date de
collecte (non la date historique de la course). Un résultat collecté après le
gel ne peut pas être réinjecté dans ce gel. Une date budgétairement différée
n'est pas une erreur de données.

## Porte de couverture
`python -m scripts.live_pilot freeze --capture CAPTURE --meeting R --race C --history CAPTURE_HISTORIQUE --output JOURNAL`

Politique prudente provisoire, **non optimisée sur des résultats** : sur les
180 derniers jours d'historique disponible à la coupure, chaque partant doit
avoir 3 performances classées dans un contexte identique, dont au moins 2
avec la même catégorie brute de ferrure, et 2 au même numéro de départ.
Chaque critère est compté séparément; aucune bonification arbitraire.
Les positions courantes doivent être uniques et connues. Le graphe des
confrontations des chevaux cibles doit être connecté. Une seule insuffisance
bloque la sélection. Ces minima sont des règles de collecte initiales, pas
une preuve de suffisance statistique. Leur pertinence devra être étudiée sur
une cohorte d'apprentissage indépendante. Même porte franchie, abstention
tant que les effets sportifs et les probabilités n'ont pas été calibrés.

## Évaluation
Le graphe Bradley–Terry existant ne compare que les chevaux classés, sur
courses admissibles. Les fautes contribuent uniquement au risque individuel.
Les effets spécifiques d'aptitude, ferrure et position restent à estimer sur
un échantillon adéquat; aucun effet n'est implicitement égal à zéro.
Le résultat d'un gel en abstention compte comme abstention et non comme
score nul ni victoire. Les anciens gels v1 sont évalués avec une concordance
par paires classées et un diagnostic Top 5 versus autres finisseurs (les
ex æquo de frontière sont exclus). Ce diagnostic porte sur la localisation
sportive figée, sans risque ni nouvelle simulation. Les comparaisons entre
versions devront utiliser uniquement les courses communes prévues avant
départ, et publier aussi le taux d'abstention sur toutes les courses cibles.
