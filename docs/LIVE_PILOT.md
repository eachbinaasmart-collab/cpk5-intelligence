# Pilote prospectif local (attelé)

Le chemin D1 reste la référence pour les études prospectives durables; ce pilote
isolé permet de vérifier rapidement l'application sur des données PMU réelles
sans identifiants Drive, sans cotes ni déploiement. Il ne crée aucun reçu D1.

1. `python -m scripts.pmu_capture_day --date YYYY-MM-DD --mode pre --category trot_attele --max-races 8 --output /chemin/prive/capture.json`
2. `python -m scripts.live_pilot freeze --capture /chemin/prive/capture.json --meeting 1 --race 8 --output /chemin/prive/forecast.json`
3. Conserver le journal privé et publier uniquement son empreinte SHA-256 avant
   le départ, dans un emplacement horodaté. Ne pas remplacer le fichier.
4. Après arrivée définitive :
   `python -m scripts.live_pilot settle --forecast /chemin/prive/forecast.json --expected-sha256 EMPREINTE --output /chemin/prive/result.json`.

Le script refuse les captures tardives, états de course inconnus, empreintes
divergentes, musiques insuffisantes, changement de roster et arrivée non
définitive ou ambiguë. Les incidents explicitement reconnus sont séparés des
non-partants. À défaut de Top5 unique, le pilote s'abstient au lieu d'inventer.
La garde d'une minute s'applique avant et après calcul. L'heure annoncée du
départ n'est pas une preuve de l'heure réelle; le pilote s'appuie sur le
contrôle de statut et le journal horodaté.

Deux candidats sont figés ensemble : référence musique existante et RIC réduit
sans scénario de rythme appris ni adaptation. La composante sportive du RIC
est calculée sur les performances sans incident; Q est l'estimation lissée
Beta(1,1) des incidents signalés par la musique attelée. Le niveau de bruit
normal reprend l'écart-type de la loi Gumbel du PL de référence, avec un terme
d'incertitude heuristique décroissant avec le nombre de performances.
Ces paramètres ne sont pas calibrés; ni le vrai réseau de confrontations
ni l'aptitude au parcours ni le risque historique 3.1 ne sont attestés ici.
E3+F2 et RIC 3.1 restent explicitement en abstention. Les P5 conditionnelles
totalisent cinq; les P5 non conditionnelles totalisent les places réellement
occupées. Le comparatif après-course ne réestime aucun modèle.

Premier pilote : 29/12/2026, R1C8, Vincennes, 2100 m, 12 partants, prévision
figée à 16:31:34 UTC pour départ annoncé 17:00 UTC. Empreinte publiée dans
la PR #7 à 16:32:06 UTC. La route FastAPI RIC a renvoyé HTTP 200 et un
résultat identique au calcul figé pour la même requête.
La course n'est pas le Quinté du jour. Aucun résultat sportif revendiqué
avant rapprochement. Journal et données brutes non publiés dans le dépôt.

## Évolution : porte sportive obligatoire
Le CLI `freeze` ne produit plus de sélection musicale/RIC réduite par défaut :
le journal v2 enregistre un audit et une abstention. Voir
`docs/SPORTING_FOUNDATION.md`. L'ancien format v1 reste compatible avec
`settle`; les probabilités historiques ne sont jamais modifiées.
