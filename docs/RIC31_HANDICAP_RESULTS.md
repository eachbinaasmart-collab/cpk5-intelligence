# RIC 3.1 — résultats de l'extension handicaps, 28/12/2026

## Corpus et intégrité

Protocole : [RIC31_HANDICAP_PROTOCOL.md](RIC31_HANDICAP_PROTOCOL.md).
Deux familles, 13 éditions chacune (2014–2026), sans exclusion. Les
effectifs observés sont des départs réels, pas les déclarés. Sources gratuites
au niveau de chaque édition dans `data/research/handicap_risk_2014_2026.json`.
Les rangs et numéros de programme, seuls, sont enregistrés séparément dans
`data/research/handicap_labels_2014_2026.json` : 444 résultats individuels
(369 classés, 75 non-classés explicitement documentés). Un numéro n'est
pas une identité de cheval persistante. Le fichier n'est ni une archive
PMU native ni un instantané pré-course et ne contient ni cotes, ni pronostics,
ni texte éditorial. Les éditions sont revues sur résultats publics,
pas authentifiées automatiquement par PMU.

- Grand Handicap de Deauville : 216 départs, aucun non-classé.
- Président de la République : 228 départs, 75 non-classés (32,89 %).
- Non-partants exclus (9 au total). Aucun code 0 interprété automatiquement
  comme incident. France Sire rétablit les rangs 10 à 13 en 2014 ; bulletin
  France Galop, page 27, confirme Fayas 10e en 2017. Zone-Turf donne
  les 15 rangs et les quatre incidents en 2019. Le corpus distingue
  explicitement les codes de non-classement des rangs même tardifs.
- Portée étroite : deux familles de handicaps seulement, dont une sans
  aucun incident observé; ce zéro n'est pas un taux applicable à tout le plat.

## Risque agrégé : séparation fixe

| Famille | Train courses / départs / NC | Test courses / départs / NC |
|---|---:|---:|
| Deauville, plat | 7 / 112 / 0 | 6 / 104 / 0 |
| Président, steeple | 7 / 131 / 44 | 6 / 97 / 31 |
| Total | 14 / 243 / 44 | 12 / 201 / 31 |

Apprentissage 2014–2020, test 2021–2026, trois distributions identiques
aux deux études antérieures. Log-loss du compte observé, moyenne par course
(plus petit = meilleur) :

| Famille | Binomiale poolée | RIC décalage moyen | RIC mélange |
|---|---:|---:|---:|
| Deauville | 0,076866 | 0,022467 | 0,022467 |
| Président | 1,948895 | 1,937969 | 2,021769 |
| Total | 1,012880 | 0,980218 | 1,022118 |

| Indicateur (12 tests) | Binomiale | RIC moyen | RIC mélange |
|---|---:|---:|---:|
| NC attendus (31 observés) | 33,161 | 31,407 | 31,407 |
| MAE compte | 0,756467 | 0,745294 | 0,745294 |
| Brier queue (NC >= ceil(n/3)) | 0,120918 | 0,121581 | 0,122163 |
| Couverture intervalle nominal 80 % | 11/12 | 12/12 | 11/12 |

RIC moyen améliore la log-loss sur 9 courses, la dégrade sur 3.
Le résultat Deauville bénéficie mécaniquement d'un risque lissé plus
proche de zéro; il ne démontre pas l'identification des chevaux à risque.
La couverture de 100 % ne démontre pas une meilleure précision des intervalles.

Cumul des trois études descriptives, 77 éditions, 1 222 départs et 262
non-classés; 36 courses de test, 562 départs, 117 non-classés.
Log-loss moyenne par course : binomiale 1,532279, RIC moyen 1,526126,
mélange 1,568055. Avantage du moyen sur référence d'environ 0,40 %,
non probant vu effectifs et dépendances. Ce cumul n'est pas la
validation générale France ni un test prospectif.

## Référence individuelle calculable sans covariables

La nouvelle commande `label-holdout` contrôle le raccordement exact des
labels aux effectifs agrégés, l'unicité des numéros et les rangs complets.
Les ex æquo ne sont pas acceptés par ce premier schéma; un autre corpus
en contenant nécessitera une représentation explicite. Absence du rang
signifie non-classement **confirmé**, jamais rang inconnu. Les checks
n'authentifient pas par eux-mêmes les sources.

Pour une distribution du nombre d'incidents K et n partants, le modèle
nul échangeable donne à chacun Q = E[K]/n et P5 = E[min(5,n-K)]/n.
La somme des P5 est donc E[min(5,n-K)], égale à 5 seulement si les
arrivées courtes ont une probabilité nulle. Il ne départage aucun cheval.
Sur les 12 courses et 201 départs de test, en moyenne par course :

| Brier | Binomiale | RIC moyen | RIC mélange |
|---|---:|---:|---:|
| Q | 0,105681 | 0,105232 | 0,105232 |
| P5 inconditionnelle | 0,209215 | 0,209212 | 0,209221 |

La proximité des résultats P5 est attendue : les modèles n'exploitent
que les effectifs. Aucun gain sportif ou E3+F2 ne peut être démontré
avec ces labels seuls. Le champ effectif est connu rétrospectivement,
et l'évaluation ne constitue pas un pronostic figé avant départ.
Les probabilités restent identiques si l'on change les labels et counts
des éditions de test. La référence ne sera pas utilisée pour imposer
un taux Q à une course non comparable.

## Reproduction

```bash
python -m scripts.ric_pipeline risk-holdout --history data/research/handicap_risk_2014_2026.json
python -m scripts.ric_pipeline label-holdout --history data/research/handicap_risk_2014_2026.json --labels data/research/handicap_labels_2014_2026.json
python -m unittest discover -s tests -q
```

Décision (aucune promotion) : maintenir `MEAN_SHIFT` comme variante
expérimentale par défaut, `HISTORICAL_MIXTURE` comme stress-test,
et la binomiale comme référence obligatoire. Prochaine priorité : véritables
covariables disponibles avant départ, identités chevaux et chronologie
vérifiables, afin de comparer les P5 individuelles et E3+F2 sur les mêmes
courses et les mêmes partants. Aucun refit basé sur les 36 tests.
Stockage Drive suspendu; aucune collecte payante ou déploiement.
