# CPK5-RIC 3.1 — Protocole d'évaluation historique hors période

Plan fixé avant extraction des résultats des deux séries nouvelles, 28/12/2026.

- Deux familles choisies pour la stabilité du parcours, non pour leur taux
  d'incident : Prix d'Amérique (attelé) et Prix de Cornulier (monté), Paris-
  Vincennes, 2700 m. Examiner les éditions annuelles de 2014 à 2026
  incluses; conserver uniquement les éditions dont les conditions,
  l'effectif effectivement parti et les non-classés sont vérifiables.
- Période d'apprentissage fixe 2014–2020; période d'évaluation 2021–2026.
  Ne jamais inclure une arrivée d'évaluation dans la calibration de la
  période d'évaluation. Pas de sélection des éditions selon les résultats.
- Seuil minimum de cinq éditions d'apprentissage par famille. Exclure
  explicitement la famille entière si seuil non atteint. Exclure une édition
  dont discipline, distance, effectif ou résultat ne peuvent être réconciliés
  et publier le motif; ne pas remplacer les absences par des zéros.
- La série Pau 2014–2025 a déjà été utilisée lors du développement de RIC
  3.1; elle reste séparée de cette évaluation sur nouvelles familles.
- Hyperparamètres RIC 3.1 déjà publiés: demi-vie 5 ans, lissage 4,
  `MEAN_SHIFT` par défaut, `HISTORICAL_MIXTURE` expérimental. Aucun ajustement
  sur le holdout. Pour la prédiction agrégée de K non-classés, les q individuels
  pré-course ne sont pas disponibles. Comparer la binomiale homogène du
  taux régularisé moyen RIC et le mélange régularisé sur les mêmes courses,
  ainsi que la binomiale de base issue du taux brut d'apprentissage
  (lissage Jeffreys 0,5/1). L'effectif effectif de départ est fourni
  rétrospectivement (conditionnement sur le nombre de départs).
- Critère principal: log-loss de la loi exacte du nombre de non-classés;
  secondaires: MAE d'E[K], biais moyen, Brier de l'événement K >= ceil(n/3),
  couverture d'intervalle prédictif 80%. Calcul par famille et ensemble
  sur la même cohorte. Les observations de courses, pas les chevaux, sont
  l'unité de score; petit échantillon, publier les différences appariées,
  sans prétendre à une significativité. Aucune promotion automatique du
  mélange ni recalibrage des scores P5.
- Cette validation est rétrospective hors période, **pas prospective**;
  résultats publics connus au moment de l'extraction, donc pas
  une expérience aveugle. Les deux épreuves sont des Groupes I atypiques,
  non représentatifs de toutes les courses. Le classement P5, le risque
  individuel et la sélection E3+F2 ne sont pas validés par ces comptes.

Clarification de la cible lors de la réconciliation documentaire : le
non-classement sportif est celui du résultat du jour; les sanctions
administratives postérieures identifiées sont séparées (et non imputées à
une faute en course). Elles ne peuvent pas ajouter de l'information future
aux données 2014–2020. Aucun hyperparamètre ou critère de score n'a changé.
