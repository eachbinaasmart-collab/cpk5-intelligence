# CPK5 Intelligence • Contrôle statistique 0.4

Le module mesure les prévisions déjà enregistrées. Il ne modifie ni le moteur sportif ni ses poids. La version du moteur de prévision reste indépendante de celle du contrôle.

## Exécution

Depuis la racine du dépôt, après extraction de chaque rapport PMU dans un répertoire distinct :

```sh
python -m scripts.evaluate_sport archives/*/pmu_live_audit.json --output evaluation.json --summary bilan.md
```

Le bilan court est lisible sur téléphone. Le JSON détaille chaque course, les exclusions, les probabilités, la calibration et les résultats par version et discipline. Aucun accès réseau ou secret n’est nécessaire à la commande.

Quand ce workflow sera actif sur main, la tâche quotidienne recherchera les rapports disponibles des 14 dernières exécutions planifiées de main, exécution courante comprise si celle-ci figure dans la liste. Elle privilégiera les courses de la veille ayant une prévision enregistrée, à raison d’une par catégorie. La comparaison utilise la date, la réunion et la course exactes. Les lancements manuels et les push ne téléchargent pas l’historique planifié. Le bilan GitHub Actions et l’artefact cpk5-evaluation sont distincts de l’archive PMU. Rétention prévue de 14 jours. Un artefact indisponible réduit la fenêtre observée. Les prévisions ne sont pas persistées dans D1.

## Admissibilité

- Utiliser des rapports de confiance. Les empreintes contrôlent le contenu PMU, sans signature de la prévision ni garantie indépendante de l’horloge.
- Seule la première prévision enregistrée par course est retenue. Les doublons identiques ne changent pas l’effectif. Les conflits sont exclus.
- Programme et participants reçus avant l’heure prévue, calcul achevé avant celle-ci, aucun résultat déjà visible. Une heure de départ révisée peut rendre une prévision inéligible. La date prévue ne prouve pas le départ réel.
- Le contrôle exige une arrivée officielle définitive, la réconciliation des incidents et la même correspondance des numéros et identifiants PMU. Un retrait tardif entraîne une exclusion. Le champ doit dépasser cinq partants. Tout ex æquo dans les cinq premiers est exclu par prudence.
- Une archive sans prévision demeure inéligible même si ses données ont été reçues avant le départ. Une course en attente ou exclue n’est pas un échec. Les abstentions avec arrivée valide sont comptées séparément.
- Les cinq favoris sont les cinq plus petites cotes gagnantes directes PMU horodatées et disponibles à la capture. Une cote absente, invalide ou tardive, ou une égalité au seuil de la cinquième place, exclut uniquement la comparaison au marché.

## Lecture des résultats

- Moyenne de chevaux trouvés sur cinq pour les tickets effectivement émis. Le classement libre par P5 est comparé sur les mêmes tickets, avec départage des P5 égales par numéro.
- Bloc E sur trois choix et F sur deux, avec total des choix, réussites et taux. Une course sans ticket ne compte dans aucun des blocs.
- Marché sur courses appariées uniquement. Les victoires, égalités et défaites comparent les nombres de chevaux trouvés. Ce ne sont pas des rendements financiers.
- Brier = moyenne de (P5 / 100 − indicatrice de présence dans le Top 5) au carré sur les partants. Plus bas est meilleur. Le calcul inclut les courses avec P5 complètes même si le quota E/F impose une abstention. Une course avec davantage de partants pèse davantage. Les partants d’une course ne sont pas indépendants.
- Calibration par tranches de dix points, borne basse incluse, borne haute exclue sauf 100 %. Chaque tranche occupée donne l’effectif, la probabilité moyenne et la fréquence constatée. Les valeurs manquantes restent nulles au sens JSON (null).
- Les erreurs distinguent les chevaux manqués, les sélections hors Top 5, les écarts par rapport au classement libre et les favoris ou non-favoris manqués. La fréquence compte les courses touchées parmi les courses comparables. Deux occurrences sur des courses différentes produisent un signal descriptif, sans démontrer un biais statistique.

## Validation initiale

Les rapports GitHub Actions 51948377693, 51961832075 et 52020956305 portent sur les mêmes quatre courses cibles, avec trois autres courses historiques. Aucune prévision figée n’y est enregistrée. Le premier bilan ne contient donc aucune mesure de performance. Les tests de calcul et le rapprochement de deux journées reposent sur des données simulées. Avant toute modification des poids, accumuler des prévisions prospectives et conserver une période ultérieure indépendante.
