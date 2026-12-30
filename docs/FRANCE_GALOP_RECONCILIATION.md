# Contribution Dot — France Galop, garde-fou de réconciliation

Revue manuelle du 28/12/2026. Sources consultables sans paiement :
- [Index des bulletins officiels et valeurs](https://www.france-galop.com/fr/content/bulletins-officiels-valeurs).
- [Bulletin plat nº 26, 31/12/2025, PDF page 11](https://www.france-galop.com/sites/default/files/2026-01/25plat26.pdf#page=11).
- [Geny, arrivée définitive, Deauville 18/12/2025 R1C1](https://www.geny.com/course/1622530-2025-12-18-deauville-prix-de-la-suisse-normande/arrivee-rapports).

Les 16 chevaux sont présents dans le bulletin. Six rangs sont masqués par
un tiret, mais le classement complet complémentaire les classe du 11e au 16e
rang. Le rapprochement manuel des noms et cordes au numéro de programme
Geny donne les numéros 6, 16, 15, 9, 2, 4 pour ces six lignes. Attention :
le numéro de corde n'est pas le numéro de programme, et le numéro de
compte-rendu de course précédente n'est pas un numéro de cheval.
Le risque observé est 0/16, pas 6/16 (37,5 %). Une absence de preuve
ne fournit ni un échec ni une réussite.

## Contrat de réconciliation

| Statut normalisé | Q observé | Rang |
|---|---:|---|
| RANKED | 0 | positif et documenté |
| UNPLACED | 0 | absent, uniquement si source confirme le cheval arrivé |
| FINISHED_UNRANKED | 0 | absent mais arrivée confirmée |
| UNKNOWN | inconnu | inconnu, y compris tiret ou 0 non résolu |
| INCIDENT | 1 | absent, motif sportif explicite |
| NONSTARTER | hors dénominateur | absent |

`UNKNOWN` plus un résultat explicite peut être résolu après vérification
de la même course et du même concurrent. Un rang et un incident explicite
simultanés, des motifs contradictoires, un écart d'effectif ou une erreur
de roster bloquent la réconciliation. Si une ambiguïté subsiste, aucun
taux de risque global n'est injecté dans l'apprentissage. Une arrivée
confirmée sans rang peut documenter Q mais pas le classement complet.
Les sanctions administratives postérieures et les ex æquo nécessitent
une voie dédiée (non assimilés à des incidents sportifs).

Le cas réel est testé par les numéros de programme et rangs factuels
uniquement, sans reproduire le document ni les cotes.
La CLI est utilisable pour une autre revue manuelle :
```bash
python -m scripts.ric_pipeline reconcile-reviewed-result --input tests/fixtures/suisse_normande_2025_reviewed.json
```
Le retour comprend les labels Q admissibles, la disponibilité d'un
classement complet vérifiable et les statuts sources. Ce n'est pas
un parseur automatique PDF, ni une authentification des sources, ni
une promotion de données vers le journal PMU. Les numéros et les
identités de course doivent être appariés avant l'appel. Le cas de
régression 2025 n'est pas ajouté aux cohortes fixed holdout handicaps.

## Tracking — recherche séparée, sans collecte massive

[Exemple France Galop : Deauville 26/12/2023 R1C1](https://www7.france-galop.com/Casaques/Tracking/20231226DEA01_last_times_fr.pdf#page=10)
présente les passages par repères, durées de segments, positions, distances
et vitesses. Le premier segment n'est pas forcément de 200 m (ici
départ à 1000 m de l'arrivée pour 1300 m au total : 300 m). La consultation
gratuite n'établit pas une licence de réutilisation ou de redistribution.
Aucune copie du tableau, collecte systématique, entraînement ou achat
n'est effectué. Vérifier les conditions de réutilisation et la provenance
avant tout import; si elles sont insuffisantes, garder l'étude qualitative
ou utiliser des trajectoires synthétiques uniquement pour tests techniques.

Le tracking d'une course est **post-course** : il ne doit jamais être
utilisé pour prévoir l'arrivée de cette même course. Un futur modèle
pourrait inférer des caractéristiques historiques de rythme à partir des
courses antérieures, datées, par hippodrome, distance et type de piste.
Prévoir contrôle des longueurs de tronçon, cohérence des temps cumulés,
lacunes/positions et comparaison chronologique des scénarios. Toute
calibration RIC de rythme et P5 devra être évaluée hors échantillon et
contre une référence simple. Aucun coefficient n'en est dérivé ici.

**Suite du 29/12/2026 :** [l'adaptateur automatique](FRANCE_GALOP_AUTOMATION.md)
remplace le rapprochement manuel pour les formats de plat couverts.
La CLI de revue manuelle ci-dessus reste une voie diagnostique uniquement.
