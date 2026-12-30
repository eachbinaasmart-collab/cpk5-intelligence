# RIC 3.1 — Auteuil, deuxième validation rétrospective hors période

Relevé du 28/12/2026, [protocole fixé avant extraction](RIC31_AUTEUIL_PROTOCOL.md).
Les URL par édition et notes de réconciliation sont dans
`data/research/auteuil_risk_2014_2026.json`. Résultats publics consultés
gratuitement (Canalturf, Racing Post, ZEturf, Geny, Zone-Turf et autres
archives de résultats), sans données de marché ni sélection de tiers.
Aucune écriture Google Drive.

## Couverture et contrôles

| Famille | Éditions retenues/prévues | Départs | Non-classés | Taux |
|---|---:|---:|---:|---:|
| Grand Steeple-Chase de Paris (6000 m) | 13/13 | 186 | 61 | 32,80 % |
| Grande Course de Haies d'Auteuil (5100 m) | 12/13 | 138 | 30 | 21,74 % |
| Ensemble | 25/26 | 324 | 91 | 28,09 % |

Apprentissage : 13 éditions, 174 départs, 49 non-classés.
Test : 12 éditions, 150 départs, 42 non-classés.
Haies 2014 exclue car un code 0 ambigu ne permet pas de distinguer une
arrivée au-delà de la neuvième place d'un incident. Haies 2016 : Ubak est
codé 0 par Zone-Turf mais sa fiche Canalturf indique 10e; seuls 2 arrêtés
sont retenus. Les non-partants sont exclus des dénominateurs. Pour le
steeple 2024, la table Racing Post complète enregistre 6 incidents et 7
classés sur 13 départs, un incident de plus que le résumé Canalturf.
Les deux éditions 2020 reportées en octobre gardent leur famille,
discipline, distance et piste; elles sont incluses selon le protocole.
Les corpus sont des agrégats factuels, pas des captures PMU pré-course
ni des résultats indépendamment authentifiés.

## Calcul reproductible

```bash
python -m scripts.ric_pipeline risk-holdout --history data/research/auteuil_risk_2014_2026.json
```

Même paramètres, mêmes trois lois que Vincennes. Le manifeste exige 26
couples famille/année documentés, même pour une exclusion; les tests
modifient les résultats de 2021–2026 et vérifient que les distributions
prédites ne bougent pas.

| Modèle | Log-loss (↓) | MAE (↓) | Biais E[K]−K | Brier seuil n/3 (↓) | Couverture 80 % |
|---|---:|---:|---:|---:|---:|
| Binomiale de référence | 1,7182 | 1,0566 | +0,0379 | 0,2155 | 12/12 |
| RIC décalage moyen | 1,7290 | 1,0642 | −0,2226 | 0,2191 | 12/12 |
| RIC mélange | 1,7994 | 1,0642 | −0,2226 | 0,2138 | 12/12 |

| Famille (6 tests chacune) | Référence LL | RIC moyen LL | RIC mélange LL |
|---|---:|---:|---:|
| Steeple | 1,7092 | 1,7613 | 1,8802 |
| Haies | 1,7272 | 1,6967 | 1,7186 |

Écarts appariés moyens vs référence : +0,0108 (RIC moyen, 7 meilleures,
5 moins bonnes), +0,0812 (mélange, 2 meilleures, 10 moins bonnes).
Le mélange perd les 6 éditions test steeple face à la référence.
La référence prévoit 42,455 non-classés, RIC moyen/mélange 39,329 contre
42 observés. La couverture discrète 12/12 n'établit pas de calibration
fiable d'un intervalle 80 %. Le Brier de queue légèrement meilleur
du mélange ne compense pas son échec sur le critère principal prédéfini.

## Décision et cumul

Vincennes + Auteuil : 51 éditions, 778 départs, 187 non-classés; 24
courses de test distinctes, 361 départs, 86 non-classés. Le critère
principal global n'établit pas de supériorité du RIC moyen ou du mélange
sur la binomiale. Le résultat par famille haies est exploratoire.
La binomiale demeure référence; le mélange demeure scénario de stress
expérimental; aucun coefficient changé ni modèle promu. Le diagnostic
individuel Q/P5 est ajouté au journal prospectif, mais alimenté seulement
par de véritables prévisions pré-course et des arrivées réconciliées.
Ces 51 éditions évaluent les comptages agrégés, non la capacité à trouver
le Top 5. Elles couvrent quatre familles d'élite et deux hippodromes;
aucune extrapolation au plat, au cross ou aux handicaps ordinaires.
