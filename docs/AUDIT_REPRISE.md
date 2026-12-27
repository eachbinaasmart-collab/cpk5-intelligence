# CPK5 Intelligence V1 — audit de reprise du 26 décembre 2026

Base vérifiée : `cdf33e773f87ad3cad85139a714b43fa3bca9594`, PR 5, arbre Git `936f245fbe7bc701d1abad594d57ff425037386f` (34 fichiers). La branche main observée pointe sur `6d3cc4d`. Les succès GitHub #96, #97 et #68 concernent le code avant correction. Ce rapport couvre la copie locale, sans modification de GitHub ou des services distants.

## Résultats et décisions

| Priorité | Constat | Changement et limite |
|---|---|---|
| P0 | Une anomalie D1 pouvait transformer FAIL en WARN et renvoyer 0. | Le JSON conserve pmu_status et archive. Une erreur D1 en mode archive donne FAIL et sortie 1. Une alerte PMU reste WARN et sortie 0 avec annotation. |
| P0 | Un push pouvait écrire dans D1. | Audit seul par défaut. La planification quotidienne sur main exige les deux secrets. Lancement manuel avec archive uniquement sur main. Le déploiement reste manuel, limité à main. |
| P1 | Un doublon pouvait renvoyer un identifiant fictif. La limite de 100 lignes masquait des collectes. | Lecture de l’identifiant existant et filtre par empreinte et instant avant LIMIT. Une lecture par snapshot augmente le nombre de requêtes. Aucun changement de schéma. |
| P1 | Confusion entre attelé et monté, entre galop générique et plat. | Jockey au monté. Un galop sans sous-discipline identifiable reste inconnu. Les champs structurés priment sur le nom du prix. |
| P1 | Cotes inexploitables et identifiants mal formés. | Contrôles des nombres, des identifiants et des rapports directs. Les données sources sont conservées. |
| P1 | Classement sensible au tirage, aux égalités et à l’ordre de saisie. | Tri par numéro avant simulation, graine conservée, mêmes tirages sport et marché, moyenne pour les poids égaux. Les égalités de P5 affichées restent ordonnées par numéro. |
| P1 | Imputation à 50 susceptible de créer une valeur artificielle. | Toute note omise est signalée. La P5 reste indicative et les ratios sont suspendus pour toute la course. Une note explicitement saisie à 50 reste une observation déclarée. |

## Validation locale

Avant correction, 43 tests Python et 3 tests Worker réussis. Après correction, 58 tests Python et 4 tests Worker réussis. Le contrôle SQLite en mémoire vérifie la lecture du plus ancien des 150 snapshots synthétiques et la réinsertion sans nouvel identifiant. Test local de l’exemple HTML via FastAPI, de l’historique et du refus des numéros en double. Syntaxe JavaScript et lecture YAML contrôlées. Aucun appel de production.

Depuis la racine, après installation des dépendances du projet, Python 3.12 et Node 24 :

```sh
python -m compileall -q app scripts tests
python -m unittest discover -s tests -v
node --check cloudflare/d1/src/index.js
(cd cloudflare/d1 && npm test)
node scripts/check_archive_sqlite.mjs
```

## Contrôles restant avant mise en service

1. Exécuter la CI distante sur la branche corrigée. Vérifier les déclencheurs, les secrets et les permissions dans GitHub. La restriction de branche dans le YAML ne remplace pas une protection des secrets côté GitHub. Les anciennes branches peuvent conserver des workflows différents.
2. Contrôler les coûts et quotas gratuits avant activation. Vérifier les prévisualisations Vercel existantes. Prévoir une mise à jour du Worker pour activer les filtres, puis une validation D1 séparée. Le contrôle actuel compare des métadonnées et ne recalcule pas l’empreinte du contenu relu. SQLite local ne prouve pas la disponibilité du service.
3. Mesurer la couverture réelle par discipline et par jour. Le script échantillonne une course par catégorie. Les 11 snapshots historiques ne permettent aucune conclusion sur la saison. Distinguer les absences de musique, les chronos indisponibles et les cas sans cote. L’historique SQLite local reste éphémère.
4. Avant entraînement, figer les variables disponibles avant départ et exclure les résultats et cotes ultérieures. Ne pas assimiler nombrePlaces à un Top 5. Définir les règles de gestion des non-partants et ex æquo. Réserver des périodes chronologiques distinctes pour l’apprentissage, la calibration et le test. Grouper les partants par course.
5. Comparer la sélection sportive libre, 3E + 2F et le marché sur les mêmes courses. Rapporter le nombre moyen de chevaux trouvés sur cinq, le score de Brier et la calibration par discipline avec effectifs et incertitude par course. La P5 marché reste une approximation Plackett-Luce. Ni les poids, ni la température 18, ni les seuils de valeur ne sont validés. Le moteur E/F reste à construire.

## Application du correctif

Depuis la branche Phase 3 au commit indiqué, dans un arbre propre, créer une branche dédiée puis utiliser `git am /chemin/CPK5-phase3.patch`. Le correctif inclut ce rapport. Le ZIP contient aussi une copie complète déjà corrigée. Ne pas appliquer le patch une seconde fois sur cette copie. Aucun changement de production n’est requis pour les tests locaux.
