# CPK5-RIC 3.1 — calibration historique des incidents (pilote)

## Périmètre et statut
RIC 3.1 ajoute une calibration du risque de non-classement au simulateur RIC
expérimental.2, sans modifier son comportement historique. Les performances
sportives, les P1/P3/P5, la sélection E3+F2 lorsque les profils sont attestés
et les groupes conjoints restent traités par le simulateur existant. Aucune
cote, aucun pronostic tiers ni ratio de marché n'intervient ici.

L'archive agrégée de recherche [Pau 2014–2025](../data/research/pau_georges_pastre_2014_2025.json)
reconstitue les douze éditions précédentes du Prix Georges Pastré (haies, 3500 m,
handicap de quatre ans). Elle conserve les liens et détails de comptage par édition.
Ce sont des résultats publics vérifiés manuellement, et non des captures PMU
authentifiées en D1. Ils ne modifient pas le périmètre PMU de la collecte
opérationnelle. Les non-partants ne constituent pas des incidents; un cheval
disqualifié peut être non classé sans avoir physiquement abandonné. En 2021,
le procès-verbal de France Galop donne 15 partants effectifs (16 déclarés).
Le résultat 2026 n'est pas dans l'archive.

| Période | Éditions | Départs | Non-classés | Taux brut |
|---|---:|---:|---:|---:|
| 2014–2025 | 12 | 185 | 63 | 34,05 % |
| 2021–2025 | 5 | 75 | 19 | 25,33 % |
| 2014 | 1 | 16 | 9 | 56,25 % |

## Méthode
Pour chaque cheval, les logits d'incident conditionnels au scénario sportif
sont corrigés avec un décalage commun : Q_i(Z,r) = sigmoid(logit(q_i) +
b_i Z + delta_r). Le solveur monotone choisit delta_r de sorte que la
moyenne pondérée des Q_i sur les chevaux et les scénarios sportifs égale le
taux cible r. Les différences de log-odds sont préservées dans un même
scénario, et non les différences absolues de probabilités.

Seules les courses antérieures au jour cible de même discipline, piste,
famille et distance (tolérance configurable, zéro par défaut) sont acceptées.
Au moins cinq éditions sont requises; les doublons, types inconnus et
mélanges de données fictives/réelles sont rejetés. Chaque édition a un poids
décroissant avec son ancienneté (demi-vie de cinq ans). Son taux est régularisé
par quatre pseudo-départs centrés sur le taux historique pondéré. Ces valeurs
sont des hypothèses de départ, non des coefficients entraînés. Les champs
d'historique sont déclaratifs et ne prouvent pas à eux seuls la provenance.

Deux variantes sont disponibles:
- MEAN_SHIFT (par défaut): un seul décalage, vers la moyenne pondérée des taux
  régularisés. Les scénarios sportifs restent actifs.
- HISTORICAL_MIXTURE (expérimental): un taux régularisé par édition, tiré
  selon les poids temporels; les décalages partagés induisent des dépendances
  supplémentaires. On suppose indépendants contextes historiques et scénarios
  sportifs; faute de données explicites, ces contextes ne sont pas des états
  de météo ou de terrain identifiés. L'effectif effectif doit atteindre trois
  éditions pour ce mode.

La loi du nombre de non-classés est calculée exactement sous les hypothèses
du modèle : produit des lois de Bernoulli conditionnelles (Poisson-binomial),
puis moyenne pondérée sur les scénarios. Les deux variantes et le risque
antérieur sont retournés afin de comparer les queues de distribution sans
bruit Monte Carlo. Le classement est toujours simulé. Les P5
inconditionnelles somment à E[min(5,K)] où K est le nombre de classés;
les P5 conditionnelles à K >= 5 somment à cinq. La variation des P5 selon les
scénarios est diagnostique et non un intervalle de confiance.

## Diagnostic chronologique et décision
Pour les 7 éditions 2019–2025, utiliser uniquement les 5 à 11 éditions
précédentes. Sans q_i archivés pour ces courses, le contrôle ne porte que sur
le nombre agrégé de non-classés (risques homogènes). Le score est -log de la
probabilité du nombre observé, plus petit = meilleur.

| Variante | Log-loss moyenne |
|---|---:|
| Binomiale simple, taux moyen historique | 1,927326 |
| Mélange empirique historique | 1,957511 |

Ce petit contrôle exploratoire rétrospectif ne suffit pas à valider la
généralisation. Le moment de dispersion observé ne montre pas d'excès
sur la variance binomiale homogène (rho brut environ -0,010); la composition,
le faible échantillon et les tendances temporelles interdisent d'en déduire
l'absence de risque collectif. Le mode simple est retenu par prudence; le
mélange reste disponible comme stress-test et candidat à valider.
Le classement P5 n'a pas été évalué sur cette archive.

Pour une cible datée 2026-12-28, la moyenne pondérée et régularisée est
30,8454 % (9,85 éditions effectives). Illustration **fictive**, 18 partants
de même risque initial q_i=2,18/18, sans effet incident des scénarios sportifs :

| Variante | E[non-classés] | P(non-classés >= 9) |
|---|---:|---:|
| Antérieure | 2,18 | 0,0097 % |
| MEAN_SHIFT | 5,55 | 6,996 % |
| HISTORICAL_MIXTURE | 5,55 | 12,240 % |

Ces nombres ne reproduisent pas la prévision historique déclarée pour Pau
(5,34 et 6,76 %), dont les vecteurs individuels et scénarios pré-course
figés ne sont pas fournis. Ils ne constituent ni un pronostic réel ni une
validation postérieure par l'arrivée 2026.

## Interface et commandes
La route existante POST /api/v3/ric/simulate conserve son comportement.
La route POST /api/v3/ric/simulate-31 accepte un objet strict :
`{"race": <RICRace>, "risk_context": {"target": <RaceContext>,
"historical_races": [<RiskHistoryRace>, ...], "risk_mode": "MEAN_SHIFT"}}`.
Les identités de course cible doivent correspondre et les q_i de 3.1
doivent être strictement compris entre zéro et un.
Les données de recherche sont également exploitables hors ligne.

```bash
python -m scripts.ric_pipeline risk-walk-forward --history data/research/pau_georges_pastre_2014_2025.json
python -m scripts.ric_pipeline risk-profile --input risk-context.json
python -m scripts.ric_pipeline simulate-31 --input ric31-request.json
python -m unittest discover -s tests
```

## Étapes encore nécessaires
- Relier les disciplines du galop à la collecte PMU, réconcilier les
  statuts d'arrivée et étendre le journal prospectif RIC sans fragiliser
  le journal attelé existant. La route 3.1 ne fige pas encore automatiquement
  ses prévisions dans ce journal.
- Rendre les entrées sportives, le risque individuel, les scénarios,
  l'historique utilisé et leurs empreintes immuables avant la course.
- Après chaque arrivée, évaluer le Brier/log-loss individuel des incidents,
  le log-score du nombre d'incidents, P5 et groupes conjoints; traiter les
  arrivées incomplètes séparément, sans recalculer une prévision ancienne.
- Élargir l'historique chronologique par discipline et mesurer la calibration
  hors échantillon; contrôler aussi les chevaux, la provenance et l'aptitude
  aux conditions. Apprendre les coefficients et les seuils de confiance
  sur suffisamment de courses avant tout changement de défaut.
- Contrôler l'archivage réel PMU/D1 et la sauvegarde OAuth Drive. Aucun
  secret, appel d'écriture aux services ou déploiement n'est requis pour ce pilote.
