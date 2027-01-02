# Journal prospectif RIC 3.1 (pilote)

## Pourquoi un nouveau journal ?
Le journal V2/ancien RIC exige un Top 5 officiel unique. Or une arrivée
avec moins de cinq classés ou un ex æquo à la frontière du cinquième rang
est précisément une observation intéressante pour le modèle d'incidents.
Le journal 3.1 utilise un **fichier SQLite dédié**; il ne modifie ni ne
migre les prévisions anciennes, ni le posterior bayésien V2. Les deux
journaux refusent d'ouvrir la base de l'autre. Le schéma de sauvegarde
(empreintes, triggers append-only, lien prévision/arrivée) est compatible
avec le coffre Drive/D1 existant; le test local inclut une sauvegarde
SQLite et une restauration vérifiée.

## Pré-course
Les commandes lisent des références D1 exactes en GET; aucun secret en clair
dans les manifestes, aucune écriture D1. Même identités, mêmes noms et statuts
PMU, mêmes snapshots, revue de paramètres datée et verrou 60 secondes avant
le départ annoncé. Aucun champ de marché n’entre dans la simulation. Le programme est
également contrôlé pour la date, la discipline/spécialité, le code PMU de
l'hippodrome et la distance déclarés dans le contexte historique.
Le nom de course PMU et l'explication de la famille comparable sont figés.
La famille historique et les coefficients sont **déclarés** par revue;
leurs preuves externes ne sont pas automatiquement authentifiées.

Le pont 3.1 accepte les couples documentés dans le schéma PMU :
ATTELE/TROT_ATTELE, MONTE/TROT_MONTE, HAIE/OBSTACLE et
STEEPLECHASE/OBSTACLE. Le registre sportif V2 reste limité à l'attelé.
Plat et cross restent en abstention jusqu'à vérification de leurs schémas.
Les tests de réconciliation de ces disciplines sont sur fixtures
artificielles, pas sur des arrivées PMU réellement collectées en direct.

Au moment de figer :
- simuler une seule fois l'ancien RIC et RIC 3.1 avec la même revue et graine;
- conserver les vecteurs, l'historique, les scénarios, P1/P3/P5, Q_i exacts,
  les tickets E3+F2 lorsque admissibles, et les histogrammes de groupes;
- conserver les lois exactes du nombre d'incidents (ancienne, décalage moyen,
  mélange et variante active), avec leur empreinte via le payload figé.
La comparaison des classements porte sur l'ancienne version et la variante
3.1 active choisie avant le départ; les deux variantes historiques sont
toujours comparées pour la loi du nombre d'incidents.
La preuve prospective repose sur l'horloge du runtime, les horodatages D1 et
l'intégrité locale. Il n'existe pas encore d'attestation externe immuable
ni de vérification indépendante du départ physique.

## Après la course (aucune nouvelle simulation)
Réconcilier les références exactes du programme, des partants et des
résultats définitifs. Toute identité modifiée, non-partant tardif, incident
inconnu ou couverture officielle incomplète est rejeté et documenté.
Les non-partants connus ne sont pas des incidents. Le résultat peut avoir
moins de cinq classés, y compris aucun, ou une égalité à la cinquième place.

| Évaluation | Top 5 unique et complet | Moins de 5 classés | Ex æquo à la frontière |
|---|---|---|---|
| Brier/log-loss des risques individuels | Oui | Oui | Oui |
| Log-score de la loi exacte du nombre d'incidents | Oui | Oui | Oui |
| Brier P5 inconditionnelles | Oui | Oui, tous les classés | Abstention |
| Brier P5 conditionnelles et groupes E3+F2 | Si suffisamment de simulations complètes | Abstention | Abstention |

Le log score est borné par un seuil 1e-12 commun; les événements rares
restent visibles dans les probabilités brutes (y compris zéros).
Le rapport met en regard les variantes sur la même course, et sépare les
cohortes discipline/mode historique. Il compte les prévisions, les courses
en attente, les réconciliations bloquées, les arrivées courtes et les
égalités; reporte les bins des incidents, les écarts appariés Brier P5,
la couverture conditionnelle et les hits marginal/joint/E3+F2.
Les scores d'incidents ne sont pas limités aux arrivées complètes.
Aucune mise à jour automatique de coefficients n'est autorisée :
il faut accumuler un historique prospectif puis valider les modifications.

## Utilisation
Configurer les variables d'environnement D1 en lecture seule
(`CPK5_ARCHIVE_URL`, `CPK5_ARCHIVE_READ_TOKEN`) selon le guide du
pipeline, sans les enregistrer dans Git. Le manifeste freeze contient
`programme`, `pre` (références exactes D1) et `ric31_review` :
l'objet RICReview existant enrichi de `risk_context` (contrat 3.1) et
`family_evidence` (justification de la comparabilité).
Le manifeste settle contient `programme`, `pre`, `after`, `result`.
Les révisions de prévisions sont interdites après le gel.

```bash
python -m scripts.sporting_pipeline freeze-31 --db cpk5-ric31.sqlite3 --manifest freeze-31.json
python -m scripts.sporting_pipeline settle-31 --db cpk5-ric31.sqlite3 --manifest settle-31.json
python -m scripts.sporting_pipeline report-31 --db cpk5-ric31.sqlite3
```

Les commandes de rapport et clôture ne créent pas de journal manquant.
Le fichier de la base doit rester hors du dépôt. Les sauvegardes réelles
Drive restent soumises à la configuration OAuth et au pilote de stockage.
Ni les tests de code ni le rapport prospectif vide ne prouvent que le
moteur est plus précis sur les vraies courses.

## Diagnostic individuel complémentaire (lecture seule)

`report-31` expose, par discipline/mode et modèle, Q, P5 inconditionnelle
et P5 conditionnelle dans `individual_validation`. Pour chaque course,
la référence échangeable attribue la même probabilité à chaque cheval,
égale à la moyenne des probabilités **figées du modèle**, et non au
taux réalisé. Elle conserve donc sa masse prévisionnelle mais supprime
la différenciation sportive. Pour les P5 conditionnelles la référence vaut
5/n. Pour Q et P5 inconditionnelles, elle reste entièrement pré-course.
Brier et log-loss sont calculés à pondération égale par course; les bins
de calibration donnent les dénominateurs en départs (pondération par cheval).
Brier skill = 1 − Brier modèle/Brier référence, non défini si référence
nulle. Ce comparateur mesure la discrimination intra-course au-delà de
la masse prévue; ce n'est pas un modèle concurrent complet ni un test
d'indépendance des chevaux. Cohorte conditionnelle commune aux deux
modèles; arrivée courte incluse pour P5 inconditionnelle, ex æquo au
cinquième rang exclu des deux scores P5, incidents toujours évalués.
Zéro course réelle réglée signifie zéro preuve de performance. Le rapport
ne modifie aucune prévision, base ni coefficient.

## Cohorte Quinté+ prospective

Le gel conserve `quinte_evidence` : désignation officielle lue dans
`programme.reunions[].courses[].paris[].typePari`, référence et empreinte
du programme, contrôle de l'état pré-départ. Le code explicite Quinté+
prime; une liste de types reconnus sans Quinté+ et `hasEParis=true`
désigne une course ordinaire. Liste absente, vide, type non reconnu sans
Quinté+ explicite, contradiction de codes ou état non attesté : UNKNOWN.
Ni le numéro de course, ni le nom, ni les cotes ne servent de substitut.
Le statut est une métadonnée d'évaluation, jamais un facteur sportif.

Le rapport `metrics.by_quinte_status` sépare QUINTE_PLUS, ORDINARY et
UNKNOWN (toujours affichés, même vides). Les anciens enregistrements sans
preuve figée restent UNKNOWN; aucune réécriture après l'arrivée.
Le bilan comporte les Brier P5 conditionnel et inconditionnel, leurs
effectifs, les distributions de réussites de 0 à 5, les abstentions du
Top 5 et E3+F2, les taux de publication et les références échangeables.
Une abstention sans score n'est pas un échec sportif à zéro.
La couverture de publication est calculée sur les seules courses figées
dans ce journal, pas sur toutes les courses offertes par PMU; les courses
non tentées ne sont pas encore recensées. Le pilote local v2 conserve
aussi la preuve dans ses fichiers de gel et de clôture; ces fichiers ne
sont pas agrégés automatiquement au journal D1 et ne doivent pas y être
comptés deux fois.

Le cas de régression distingue les types de paris de R1C1 (Quinté+) et
R1C8 (ordinaire) avec des fixtures pré-course synthétiques. Une observation
du programme après le départ peut confirmer le type observé, mais ne
constitue jamais une preuve pré-course pour une ancienne prévision.
