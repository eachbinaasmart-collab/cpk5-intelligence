# CPK5-RIC — Réseau, Incertitude, Confrontation

Statut : prototype expérimental non calibré, en parallèle de CPK5 V2.
Aucune activation en production, aucun pronostic réel validé, aucune cote externe.

## 1. Architecture

1. **Réseau temporel** : les arrivées PMU réconciliées par le pont existant fournissent des comparaisons entre finisseurs identifiés par idCheval. Toute arrivée cible, postérieure ou égale au cutoff, ou course dupliquée est rejetée. Le pilote ajuste un Bradley–Terry régularisé à partir de paires pondérées : poids de course = exp(-ln(2) × âge/180 jours - 0,5 × ((distance - distance cible)/500 m)²). Ce sont des valeurs initiales configurables, non optimisées. La somme des poids des paires d'une course ne dépasse pas son poids. Les classements ex æquo donnent 0,5 ; les incidents ne sont pas des défaites de performance. Les composantes déconnectées sont signalées et ne doivent pas être comparées automatiquement. Les coefficients de classe sont en log-odds, pas en unités de performance gaussienne.
2. **Adaptation A** : interface déclarative stricte pour une estimation sportive des conditions. Le pilote ne l'apprend pas encore et n'impute pas les champs manquants.
3. **Scénarios communs Z** : distribution discrète, réactions individuelles B, éventuellement pondérée par la pression de rythme déclarée de tous les partants. Les interactions sont des dépendances via un facteur partagé, pas encore une simulation dynamique des trajectoires.
4. **Incertitude** : bruit de performance et bruit épistémique déclarés, indépendants conditionnellement à Z. Ils ne sont pas encore identifiés ni estimés à partir du graphe. Les paramètres ne sont pas automatiquement transférés du réseau au simulateur.
5. **Incidents Q** : estimation historique bêta lissée distincte, avec poids de comparabilité; simulation d'un risque conditionnel logistique logit(Q_i(Z)) = logit(q0_i) + D_i Z. Le cas q0 = 0 ou 1 est fixe. À ce stade D est fourni, non appris. Le pont actuel n'accepte que les courses ayant au moins cinq classés, ce qui limite l'estimation historique du risque et peut sous-représenter les incidents extrêmes.
6. **Monte Carlo** : X_i = C_i + A_i + B_i Z + sigma_performance_i * epsilon_i + sigma_epistemic_i * eta_i. Les incidents sont tirés séparément puis exclus du classement. P1/P3/P5 et histogramme des groupes non ordonnés sont comptés dans des mêmes simulations.

## 2. Contrôles et décision

Pour K = nombre de finisseurs, somme_i P(T_i <= k) = E[min(K,k)].
Si K >= 5, la somme des P5 conditionnelles est exactement 5 (500 %) ; en
l'absence de simulations complètes la probabilité conditionnelle est indéfinie.
Il ne faut jamais forcer 500 % en gonflant les probabilités inconditionnelles.

Pour un ticket S de cinq partants, deux objectifs différents :
- maximiser E[|S intersect Top5|] = somme_i dans S P5_i ;
- maximiser P(Top5 = S), groupe exact sans ordre.

Le premier maximise le nombre attendu de chevaux trouvés, le second la
probabilité de retrouver les cinq ensemble. Le moteur présente les deux. Pour
E3 + F2, il explore les groupes admissibles et une partition E/F disjointe,
avec éligibilités attestées et facultativement un nombre minimal de partants
du premier échelon. Il s'abstient quand les données d'éligibilité ne suffisent
pas. Les profils ne sont pas prédits par RIC à ce stade.

Les intervalles Wilson mesurent uniquement l'erreur Monte Carlo ; le groupe
modal reste une estimation exploratoire, sensible au choix de scénarios,
à l'échantillonnage et à la sélection parmi de nombreux groupes. L'abstention
pour moins de 1000 tirages complets n'est pas une garantie de précision au-dessus
de ce seuil. Un groupe non observé n'est pas impossible.

## 3. Utilisation (locale, expérimentale)

- API : POST /api/v3/ric/simulate. Le schéma exige les paramètres déclarés,
  la provenance textuelle et le caractère synthétique ou expérimental des
  données ; il refuse les clés inconnues, notamment les cotes. Il ne peut
  toutefois pas prouver à lui seul que les estimations déclarées sont sans
  influence du marché. P5 marché et ratio CPK5 sont nuls (indisponibles).
- CLI : `python -m scripts.ric_pipeline simulate --input course.json`
- Graphe sur exports D1 restaurés et vérifiés par leur SHA-256 :
  `python -m scripts.ric_pipeline fit-archive --manifest historie.json --as-of 2026-12-27T12:00:00+00:00 --distance 2700 --target-race-id 2026-12-27/R1/C4`.
  Même format de manifeste que `sporting_pipeline replay-archive`.
  Aucun résultat n'est ajouté si un manifeste est invalide ; aucune écriture D1,
  Drive ni journal prospectif effectuée.
- Tests : `python -m unittest discover -s tests -p 'test_ric.py' -v`.
  Exemple reproductible dans `tests/test_ric.py`.

Exemple artificiel, sept chevaux, quatre scénarios, 50 000 tirages, seed 2026 :
groupe marginal {1,2,5,6,7}, fréquence 30,140 %, espérance 3,95508 trouvés ;
groupe conjoint {3,4,5,6,7}, fréquence 34,632 %, espérance 3,69264. Les deux
satisfont la partition E3+F2 donnée dans le test. À classe et adaptation égales
et sans scénarios, le Plackett–Luce du V2 donne 5/7 à chacun. Cette illustration
prouve la différence de représentation, pas une précision supérieure en course réelle.

## 4. Conditions avant toute adoption opérationnelle

- Collecter des historiques réellement horodatés, pré-départ et post-course
  PMU, couvrant les conditions, styles de course, ferrure et incidents.
- Apprendre et valider l'échelle de classe, A, B, D, les deux variances et les
  probabilités de scénarios par données observées (pas de coefficients inventés).
  Identifier l'incertitude des paramètres séparément du bruit sportif ; la
  séparation actuelle est déclarative.
- Étendre la collecte/réconciliation aux courses avec moins de cinq
  finisseurs, aux ex æquo à la frontière et aux changements tardifs du roster.
- Intégrer RIC dans le journal prospectif existant : geler avant départ
  version, données/empreintes, paramètres, seed, tickets et probabilités de
  groupes. Ne jamais ajuster à l'arrivée avant d'enregistrer le score.
- Comparaison chronologique walk-forward sur les mêmes courses et partants,
  V2 fixe/adaptatif, référence musique et RIC. Évaluer les P5 (Brier, log loss,
  courbes de calibration), P1/P3, incidents, nombre de chevaux trouvés, taux
  de groupes exacts et couverture/abstentions. Estimer les différences et
  l'incertitude par course, analyser les types de course et les biais.
- Ne faire évoluer les coefficients qu'à partir des courses antérieures au
  cutoff, puis valider sur un bloc temporel laissé de côté. L'échantillon réel
  audité précédemment n'offre aucune série historique admissible ; aucun
  résultat d'efficacité sportive RIC n'est revendiqué ici.
