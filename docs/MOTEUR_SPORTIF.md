# Moteur sportif CPK5 — sport-music-0.1

Prototype de recherche. Les seuils et poids ci-dessous sont des hypothèses. Ils ne sont ni appris ni calibrés. Aucun pronostic de production ne doit être déduit de la relecture d'une arrivée passée.

## Utilisation

Dans FastAPI, ouvrir /docs et choisir POST /api/sporting/analyze. Fournir la spécialité et le tableau complet participants de la réponse PMU. Exemple minimal fictif pour examiner un profil et le refus d'un ticket incomplet :

```json
{"discipline":"TROT_ATTELE","participants":[
  {"numPmu":1,"nom":"EXEMPLE","statut":"PARTANT","musique":"7a6a1a2a","nombreCourses":4}
]}
```

La route ne persiste rien. Le client doit fournir le champ complet et vérifier l'heure de collecte. L'API ne peut détecter un partant omis ou une musique mise à jour après le départ. Pour une course future, conserver séparément les données PMU et la prévision horodatées avant le départ. La route historique /api/analyze reste inchangée et indépendante.

## Calcul par partant

- La musique PMU est lue de la sortie la plus récente à la plus ancienne. Conserver au plus dix sorties correspondantes. Attelé a, monté m, plat p, haies h, steeple s, cross c. La catégorie générique obstacle regroupe h, s et c. Un repère annuel ne donne pas la durée d'une absence.
- Au moins trois sorties pertinentes sont nécessaires. Les inédits, incohérences, formats inconnus et historiques insuffisants sont signalés sans score. Les non-partants restent visibles et exclus. Les doublons de numéro ou d'identifiant fourni et les statuts inconnus bloquent la requête.
- Pour une place de 1 à 9, les points valent (10 − place) / 9. Zéro et incidents donnent zéro point sans inventer le rang. Forme = moyenne pondérée des points avec les poids 1, 0,8, 0,64 et ainsi de suite.
- Régularité = proportion de Top 5 visibles. Fiabilité = proportion sans D, A, T ou J. Le taux de D est fourni séparément. Ces fréquences descriptives ne prédisent pas à elles seules un incident futur.
- Score sur 100 = 45 × forme + 35 × régularité + 20 × fiabilité. Les incidents influencent plusieurs composantes. Il faudra mesurer l'effet de cette pénalisation et la sensibilité aux petits échantillons.
- Si tous les partants sont scorés et qu'ils sont au moins cinq, simulation Plackett-Luce sur les poids exp((score − meilleur score) / 18), 20 000 tirages et graine 42. Les P5 en pourcentage totalisent 500 avant arrondi. À cinq partants, elles valent toutes 100 par construction. La simulation suppose cinq places attribuées et ne simule pas les incidents séparément.

## Sélection 3E + 2F

1. Prendre les deux meilleurs scores F avec au moins 50 % de Top 5 et 75 % de sorties sans incident.
2. Parmi les autres, exiger pour E au moins une sortie hors Top 5 sur les deux dernières, une fiabilité d'au moins 50 % et un potentiel de rebond positif. Celui-ci mesure l'écart entre le meilleur Top 5 antérieur aux deux dernières sorties et le maximum des points de la dernière sortie et de la moyenne des deux dernières. Une victoire récente ne constitue donc pas un rebond à venir.
3. Classer les E par 0,8 × score + 20 × rebond et retenir trois profils. À égalité, privilégier le score, puis le nombre de sorties pertinentes, puis le numéro croissant. Les deux F ont priorité pour les doubles admissibilités.
4. Présenter les cinq retenus par score sportif décroissant et jusqu'à trois réserves. Sans couverture complète ou sans les deux quotas, ticket et réserves restent vides. Les motifs sont fournis dans reasons. Les P5 peuvent exister même si le quota E manque.

E désigne uniquement le potentiel de rebond sportif. La sous-évaluation éventuelle relève d'une comparaison ultérieure au marché. Le moteur ignore les cotes, le résultat de la course et les données de carrière pour le score. Les compteurs de carrière servent seulement au contrôle de cohérence du statut inédit. La classe, les chronos, la distance, la piste, la ferrure et les statistiques des professionnels restent à construire avec des données datées.

## Relecture technique

Depuis la racine, exécuter `python -m scripts.replay_sport pmu_live_audit.json` sur le rapport extrait de l'artefact GitHub Actions du [run 52020956305](https://github.com/eachbinaasmart-collab/cpk5-intelligence/actions/runs/52020956305). La relecture vérifie les empreintes et ignore les arrivées pour le calcul. Elle ne mesure pas la précision prédictive.

| Date 2026 | Course | Spécialité | Scorés / partants | P5 | 3E + 2F |
|---|---|---|---:|---|---|
| 26 décembre | R1C1 | Monté | 8 / 12 | Non | Non |
| 26 décembre | R1C2 | Attelé | 11 / 11 | Oui | Oui |
| 26 décembre | R2C1 | Plat | 1 / 4 | Non | Non |
| 26 décembre | R6C1 | Obstacle | 1 / 10 | Non | Non |
| 25 décembre | R1C1 | Attelé | 13 / 13 | Oui | Oui |
| 25 décembre | R1C2 | Monté | 0 / 13 | Non | Non |
| 25 décembre | R2C1 | Obstacle | 6 / 6 | Oui | Non, moins de trois E |

40 partants scorés sur 69. Les 29 autres restent visibles. Une musique lisible ne garantit pas trois sorties dans la spécialité. Les deux sélections concernent uniquement l'attelé. Suivre séparément la couverture et les performances par discipline, y compris les abstentions. Comparer ultérieurement la sélection contrainte au classement sportif libre et au marché sur les mêmes courses, avec séparation chronologique.
