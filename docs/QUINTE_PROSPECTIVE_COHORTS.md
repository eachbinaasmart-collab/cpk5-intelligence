# #40 — Cohortes prospectives Quinté+ (recherche)

Ce premier incrément est un évaluateur hors ligne, sans réseau et sans écriture
D1. Il complète le reçu sportif agrégé de la PR #30 (non fusionnée lors de sa
conception). Il ne remplace ni le vérificateur authentifié, ni l'inventaire PMU,
ni le calibrateur et ne permet aucune certification/activation.

## Protocole opérationnel

1. Avant le premier gel, ouvrir le pilote et annoncer la règle d'inclusion :
   tous les prochains Quinté+ officiellement désignés, dans l'ordre des départs,
   jusqu'à deux reçus complets (les tentatives manquées et exclusions restent
   inscrites). Pour chaque course, consigner identité, date/heure réelle
   d'inscription, départ officiel et preuve programme PMU **avant gel** dans
   un registre privé append-only horodaté par une source indépendante. Ne
   jamais reconstruire un enregistrement après la course. Ne pas filtrer sur
   discipline, résultat ou succès du modèle. Les courses ordinaires restent
   hors cohorte. Inscrire explicitement les annulations et captures manquées.
2. Laisser tourner le cycle SHADOW épinglé ; après règlement officiel, obtenir le
   reçu de santé **en lecture seule**, issu du diagnostic vérifié #30. Vérifier
   réellement quatre snapshots distincts, engagements serveur, empreintes,
   roster, arrivée, population, versions. Le reçu est conservé en privé.
   Un reçu ancien ne compte pas. Une abstention peut compter pour la complétude
   technique du pilote, mais jamais comme un score ni une réussite prédictive.
3. Fermer le pilote seulement après deux reçus et résolution de toutes les
   inscriptions. Examiner les échecs sans conclure sur la qualité statistique.
   Une version exploratoire suivante peut être préparée, jamais modifier les gels.
4. Ouvrir ensuite une nouvelle cohorte sur ≥30 Quinté+ officiels distincts.
   Conserver toutes les tentatives ; exigence conservatrice supplémentaire :
   ≥30 scores P5 du candidat avant de clôturer la calibration. L'ajustement
   effectif du modèle/calibrateur reste un chantier distinct. Une fois réalisé,
   geler la liste exacte des courses d'ajustement, l'artefact, le modèle et
   paramètres. Enregistrer les SHA-256 et horodatages en privé avant validation.
5. Ouvrir la validation sur ≥60 nouveaux Quinté+ (jamais pilote/calibration/
   entraînement). Fixer moteur, version, variante et artefact avant son premier
   gel. Exigence conservatrice : ≥60 scores du candidat, en plus des 60 reçus.
   Toutes les prévisions de validation devront être authentiquement liées au
   même hash d'artefact. Le reçu #30 actuel n'expose pas ce champ vérifié ;
   **la validation réelle reste bloquée** jusqu'à son ajout côté vérificateur.
   Un hash ajouté manuellement à un JSON n'est pas une preuve. Ne pas ajuster
   le modèle après lecture des résultats de validation.

Le producteur de reçu doit prouver le statut Quinté+ sur programme pré-course ;
les statuts inconnus ou reçus invalides ne sont pas promus en succès. Les dates
de phase, courses inscrites et liste des données d'entraînement sont attestées
à l'extérieur du présent script. Contrôler l'exhaustivité contre le programme
officiel et la provenance append-only ; le calculateur ne peut les authentifier
à partir de JSON seul. Si un reçu est incompatible, le calcul s'arrête : corriger
le raccordement ou consigner explicitement l'échec, sans changer les faits.

## Contrat privé V1

Les trois entrées sont des fichiers JSON **hors dépôt**, non publiés en
artefacts CI. Exécuter depuis la racine sur un environnement privé :

```sh
python -m scripts.quinte_cohort --plan /private/plan.json \
  --receipts /private/receipts.json --missed /private/missed.json
```

Le plan est une projection du registre append-only, pas une preuve en soi.
Exemple purement synthétique (dates fictives, aucune course réelle) :

```json
{
  "schema": "CPK5_QUINTE_COHORT_V1",
  "training_race_ids": [],
  "phases": [{
    "name": "PILOT",
    "opened_at_utc": "2035-01-01T00:00:00Z",
    "closed_at_utc": null,
    "engine_revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "candidate_module": "RIC_FULL",
    "candidate_version": "synthetic",
    "candidate_variant": "raw",
    "music_version": "synthetic",
    "races": [{
      "race_id": "2035-01-01/R1/C1",
      "registered_at_utc": "2035-01-01T08:00:00Z",
      "scheduled_start_utc": "2035-01-01T14:00:00Z",
      "declared_population": "QUINTE_PLUS"
    }]
  }]
}
```

En réel, `training_race_ids` doit être la liste attestée exhaustive des
courses déjà utilisées pour entraînement/réglage (ne pas recopier le tableau
vide de l'exemple). Les phases forment un préfixe de PILOT, CALIBRATION,
VALIDATION, dans cet ordre ; après clôture d'une phase, ouvrir la suivante
à une date strictement postérieure. Pour VALIDATION ajouter `calibration_lock`
avec `frozen_at_utc`, `artifact_sha256`, `fit_race_ids` (≥30 identités
effectivement scorées de CALIBRATION), `engine_revision`, `candidate_module`,
`candidate_version`, `candidate_variant` du modèle de validation.
Le reçu de validation doit porter `calibration_artifact_sha256` authentifié.

- `receipts.json` : objet race_id → reçu complet #30, jamais une
  saisie manuelle ou des probabilités par partant. Préalable : authentification
  réelle et contrôle du reçu sur le SHA de production exact.
- `missed.json` : objet race_id → MISSED_CAPTURE, CANCELLED ou
  OFFICIAL_STATUS_UNCONFIRMED, sur justification auditée extérieurement.
  Un reçu et une capture manquée ne peuvent coexister. Les courses sans
  état terminal restent FUTURE ou AWAITING_RECEIPT.
- L'exécution ne modifie aucun fichier. Utiliser un emplacement privé pour
  conserver le rapport avec les preuves de source, même si l'outil n'émet
  que des identifiants de course et métriques agrégées. Ne pas lancer sur CI
  publique avec de vraies données.

## Métriques et limites

- Comptages distincts inscrits, reçus complets, captures manquées, exclusions,
  abstentions, variante indisponible et scores. Couverture = reçus ou scores
  divisés par inscriptions, annulations comprises et identifiables séparément.
- Hits 0–5 (effectifs, moyenne), Brier P5 moyen par course. Musique brute,
  uniforme hypergéométrique (espérance ; jamais un faux ticket déterministe),
  candidat préenregistré. Comparaison des trois sur les **mêmes** courses
  scorées, comparaisons contre l'uniforme aussi par paires ; afficher les
  dénominateurs et couverture à côté des scores.
- Intervalle prédictif uniforme exact à 95 % par course. Pour les moyennes
  et différences appariées : bootstrap descriptif de courses (2 000 tirages,
  graine 40) seulement à partir de 30 courses appariées/évaluables.
  L'hypothèse iid n'est pas une preuve d'indépendance sportive : dépendance
  temporelle/hippodrome, dérive et stratification demandent un examen séparé.
  Aucun intervalle de performance fiable sur deux courses.
- Le script rejette une identité répétée, une empreinte réutilisée, une race
  déjà utilisée en entraînement, une phase prématurée, un gel tardif, une
  révision/variante incohérente ou un reçu sans restauration/réconciliation.
  Il ne vérifie pas une signature cryptographique du fichier importé.
- L'état de sortie reste toujours RESEARCH_DIAGNOSTIC_ONLY et la certification
  NOT_ESTABLISHED, même lorsque tous les compteurs synthétiques passent.
  Le contrôle de la calibration réelle, des seuils de qualité prédictive et
  de l'indépendance du test appartient à une recette auditée distincte.

## Inscription privée pré-fenêtre (P0.1)

`scripts/quinte_enrollment.py` enveloppe exclusivement un vrai passage du
cycle SHADOW du pin a309b99153aec76bd9dd88c131232d0857ee527f. Il vérifie le
programme relu D1, reconstruit les Quinté+ officiels exhaustifs, exige l'état
pré-départ et l'intégralité des entrées WAITING_WINDOW, ajoute le manifeste
pilote au rapport, puis exige le GET exact, le hash et l'heure serveur
strictement antérieurs à la fenêtre. Le lecteur D1 du pin contrôle le contenu
et les métadonnées source. L'inscription ne donne aucun crédit de règlement.
Une preuve déjà présente est relue ; sinon, le wrapper neutralise uniquement
la réutilisation du programme historique du jour dans le vrai cycle épinglé.
Même inventaire ne signifie pas même capture : le programme fraîchement
collecté est archivé et relu avec ses métadonnées exactes. Les cycles anciens
restent intacts. Une perte de réponse est résolue par GET
exact, sans créer un nouveau document. La présence de plusieurs manifestes
est rejetée. La lecture peut être coûteuse : pagination complète, budget fini,
échec fermé si incomplet. La concurrence entre inscriptions doit être
sérialisée par l'opérateur autorisé (le workflow proposé #51 partage le
groupe cpk5-shadow-private-cycle, sans annuler un passage en cours). Cette
sérialisation ne constitue pas une contrainte d'unicité atomique côté D1 ;
ne pas lancer de clients concurrents hors de ce groupe.

Exécution seulement après revue du code, dans un environnement privé disposant
des trois variables D1 habituelles et d'un checkout Git propre du pin exact.
Le workflow de production reste inchangé ; ne pas exposer les secrets à un
workflow de PR ni contourner les protections main.

```sh
python /chemin/recherche/scripts/quinte_enrollment.py --engine-root /chemin/pin --date YYYY-MM-DD
```

Le programme ne produit que le reçu agrégé PASS (identité du jour, compteur et
empreintes) ou un blocage catégorisé. Aucun manifeste ni contenu brut dans les
journaux publics. Aucun secret ne doit être envoyé dans la conversation.
Le reçu authentique n'a pas encore été obtenu dans l'environnement local :
les trois variables D1 sont absentes. Un résultat de fixture ne constitue pas
une inscription. Ne jamais recréer rétroactivement une preuve manquée.

## Contrôles de comparaison et provenance du calibrateur

La phase VALIDATION exige un seuil de courses appariées préenregistré
(`min_paired_races` >= 60). `minimum_met` décrit les compteurs techniques ;
`benchmark_comparison_ready` et `validation_comparable` restent distincts.
Les abstentions ne deviennent pas des scores. Le verrou de calibration exige
le modèle source exact, version de transformation et empreinte du corpus
d'entrée (identités et empreintes de gel/règlement). Toute migration de modèle
ou de variante est refusée jusqu'à compatibilité authentifiée explicite ;
l'évaluateur ne prouve pas la signature du calibrateur ou la provenance D1
des JSON. Aucune certification.
