# RIC 3.1 — Vincennes : validation rétrospective hors période

Date du relevé : 28 décembre 2026. Voir le [protocole](RIC31_HOLDOUT_PROTOCOL.md).
Les résultats sportifs sont des faits agrégés reconstitués à partir de pages
publiques, non des captures PMU pré-course horodatées. Les URL et notes de
réconciliation sont conservées édition par édition dans
`data/research/vincennes_risk_2014_2026.json`. Pas de cotes ni de pronostics
dans l'archive. Aucun accès payant, aucun accès Google Drive.

## Qualité et définition

Les 26 éditions prévues ont été réconciliées : 454 départs effectifs,
96 non-classés sportifs (21,15 %). Prix d'Amérique : 231 départs, 40
non-classés (17,32 %). Cornulier : 223 départs, 56 non-classés (25,11 %).

- Les codes 0/Nc de certains fournisseurs anciens sont ambigus : les tables
  peuvent ne présenter que les neuf premiers. Les rangs 10–15 ont été
  vérifiés dans les classements complets, fiches de carrière et confrontations
  publiques. Ne jamais transformer un code tronqué en incident.
- Les non-partants ne sont pas des départs. L'Amérique 2017 et 2023 compte
  respectivement 17 et 16 départs, non 18.
- Clarification apportée pendant la réconciliation, avant calcul des scores :
  le risque étudié est le **non-classement à la décision sportive du jour**.
  Les sanctions administratives prononcées ultérieurement sur des chevaux
  ayant terminé sont exclues; en particulier Propulsion, Amérique 2017–2020,
  sanction française publiée le 23/12/2021 (bulletin SECF référencé dans
  l'archive). Les labels postérieurs à la coupure 2021 ne doivent pas
  contaminer l'apprentissage. Cette cible n'est donc pas nécessairement le
  dernier classement administratif publié. Le journal P5 officiel reste
  distinct. La distinction individuelle devra être systématisée.
- Cornulier 2017 : les quatre disqualifications sont visibles dans le tableau
  complet Geny et confirmées par Zone-Turf; une autre source en omet une.
- Vérification humaine de sources publiques : pas d'authentification PMU
  automatique, de garantie d'exhaustivité des corrections ultérieures, ni de
  réutilisation de textes ou de tableaux bruts.

## Exécution déterministe

```bash
python -m scripts.ric_pipeline risk-holdout \
  --history data/research/vincennes_risk_2014_2026.json
```

Le manifeste exige les 26 couples famille/année ou une exclusion documentée.
Il refuse les doublons, les disciplines ou distances divergentes, les
données marché et le mélange de données synthétiques et réelles. Les
distributions de test n'acceptent pas l'issue de la course cible. Les cohortes
d'apprentissage sont identifiées par leur SHA-256. Les 7 éditions de chaque
famille 2014–2020 sont figées, les 6 suivantes ne sont jamais réinjectées.
Le test de contamination modifie **tous** les résultats de test et vérifie
que les distributions demeurent identiques.

| Période | Éditions | Départs | Non-classés |
|---|---:|---:|---:|
| Apprentissage (2014–2020) | 14 | 243 | 52 |
| Test (2021–2026) | 12 | 211 | 44 |

| Modèle | Log-loss (↓) | MAE (↓) | Biais E[K]−K | Brier seuil n/3 (↓) | Couverture 80 % |
|---|---:|---:|---:|---:|---:|
| Binomiale pool Jeffreys | 1.865744 | 1.307501 | +0.156785 | 0.115057 | 12/12 |
| RIC 3.1 décalage moyen | 1.869143 | 1.305552 | +0.071129 | 0.114355 | 12/12 |
| RIC 3.1 mélange historique | 1.882655 | 1.305552 | +0.071129 | 0.114872 | 12/12 |

Le biais est exprimé en chevaux/course. Le log-loss mesure la probabilité
exacte assignée au nombre observé (logarithme naturel); le Brier se rapporte
à K >= ceil(n/3). La couverture discrète peut dépasser 80 % sans
signifier que la calibration est prouvée.

| Famille (6 tests chacune) | Référence LL | RIC moyen LL | RIC mélange LL |
|---|---:|---:|---:|
| Amérique | 1.665944 | 1.677793 | 1.711380 |
| Cornulier | 2.065543 | 2.060493 | 2.053930 |

Différence appariée de log-loss vs référence : +0.003399 pour le RIC moyen
(7 courses meilleures, 5 moins bonnes), +0.016911 pour le mélange (5 meilleures,
7 moins bonnes). Le RIC moyen/mélange prévoit 44.8536 non-classés contre
45.8814 pour la référence et 44 observés. La proximité du total et la faible
différence de MAE ne prouvent pas la supériorité des modèles.

## Décision

Conserver la référence simple et RIC moyen expérimental; laisser le mélange
en mode stress expérimental. Les poids ne sont pas ajustés après ce test,
aucune promotion ou calibration P5 automatique. Ce holdout est chronologique
et rétrospectif, pas aveugle ni prospectif, et conditionné sur les effectifs
réels, sans variables individuelles pré-course. Il évalue uniquement le nombre
d'incidents agrégé. Douze courses, toutes de Groupe I sur le même parcours,
ne suffisent pas pour une généralisation.

Prochaines priorités : des séries plus hétérogènes de haies, steeple, plat et
trot hors élite; prévisions individuelles réellement gelées, recoupement des
partants et résultats et confrontation du Brier Q/P5 à une référence simple.
La série de Pau utilisée dans le développement reste hors de ce test.
