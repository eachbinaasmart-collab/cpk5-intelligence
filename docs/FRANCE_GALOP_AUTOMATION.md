# France Galop x PMU — rapprochement automatique (29/12/2026)

## Décision

Aucun rapprochement courant n'est à la charge du propriétaire du projet.
La revue manuelle de `FRANCE_GALOP_RECONCILIATION.md` reste un outil de
diagnostic, mais une nouvelle voie de recherche effectue elle-même les
rapprochements. L'opération est en lecture seule vis-à-vis de France Galop
et PMU; les sorties ne sont ni des prédictions pré-course, ni des écritures
dans le journal opérationnel.

## Chaîne automatique

1. Détecter les réunions françaises de plat du programme PMU; exclure
   les courses étrangères, autres disciplines ou identités non valides.
2. Sur l'index public France Galop, identifier au maximum trois bulletins
   réguliers selon la date de publication (45 jours après la course au plus).
   Télécharger au plus trois PDF par lot; cache seulement dans le lot.
3. Extraire le texte et ses coordonnées (Poppler `pdftotext -bbox-layout`).
   Chercher le titre, la date, l'hippodrome, la distance et les effectifs.
   Ne lire que la région cible et la colonne des rangs. Ne pas confondre
   précédent classement (avant le nom) et arrivée (colonne de droite).
4. Récupérer les fiches finales PMU et l'arrivée définitive. Vérifier
   provenance, hash des payloads, identités course, dates, discipline,
   vrai effectif, statut et cohérence entre les deux endpoints.
5. Rapprocher les chevaux par **nom normalisé + numéro de corde**,
   stricts et uniques. Le numéro de programme est fourni par PMU,
   jamais déduit du numéro de corde. Accent, ponctuation typographique et
   suffixes pays autorisés seulement; aucun rapprochement approximatif.
6. Rétablir les rangs absents à partir de PMU lorsque l'identité est
   certaine. Incident : motif explicite dans les deux sources. Ne jamais
   utiliser un tiret comme incident; NP hors dénominateur.
7. Sortie structurée avec preuve de provenance, page, empreinte PDF,
   reçus PMU, labels et statut `RECONCILED`, `QUARANTINED` ou `DEFERRED_BUDGET`.
   En cas de conflit, pas de label inventé. Une limite de courses ou de PDF
   ne constitue pas un conflit : motif `RACE_LIMIT` ou `PDF_LIMIT`.

Périmètre actuel : **plat français**, bulletins textuels à deux colonnes,
table complète sur une page, rangs non ex æquo, schémas PMU documentés dans
le pilote. Les layouts non couverts, données absentes, incidents ambigus
(notamment administratifs) sont mis en quarantaine. Pas de OCR,
de parsing automatique des anciens bulletins obstacle, de transfert
universel des formats ni de réutilisation des données de tracking.

## Exécution ponctuelle ou par journée

Dépendance système gratuite : Poppler (`pdftotext`, p. ex. paquet
`poppler-utils` sous Debian/Ubuntu). Aucun service payant.

```bash
python -m scripts.fg_reconcile --date 2025-12-18 --meeting 1 --race 1 --output artifacts/fg_r1c1.json
python -m scripts.fg_reconcile --date 2025-12-18 --max-races 3 --output artifacts/fg_day.json
python -m scripts.fg_reconcile --retry artifacts/fg_day.json --output artifacts/fg_day.json
```

Sans réunion/course, les candidates sont trouvées par programme. Le budget
est 8 courses, 3 PDF au maximum par exécution; les courses restantes sont
explicitement différées. Retry conserve les réussites, priorise les courses
différées, puis les cas à réexaminer. Aucune écriture de raw PDF ni de
tableau fournisseur dans le dépôt; la lecture publique n'est pas une licence
de redistribution massive. Respecter les droits et limites d'accès.

## Exécution autonome : file persistante

`scripts.fg_reconcile_queue` est le point d'entrée de l'ordonnanceur.
Chaque tick inscrit automatiquement la journée française J-21, rattrape au
plus 7 journées manquées depuis le dernier curseur, découvre au plus
2 journées PMU en attente et traite au plus 8 courses, avec un seul cache
de 3 PDF. SQLite conserve les résultats et les preuves, l'état en
quarantaine et le prochain essai (délai progressif 1/2/4/7 jours).
Les reports `DEFERRED_BUDGET` conservent le compteur de tentatives,
sont éligibles immédiatement et passent en priorité au prochain tick.
Un candidat PDF déjà en cache peut encore être examiné après la limite.
Seul un échec réel entraîne le délai progressif; les anciens états
`QUARANTINED` ne sont pas reclassés sans preuve.
Le rapport distingue les nombres de réconciliés, différés et quarantaines.
Les réussites ne sont pas rappelées, même après redémarrage. Un conflit
ne bloque pas les autres courses. Les transactions SQLite empêchent
de considérer un traitement interrompu comme réussi.

```bash
python -m scripts.fg_reconcile_queue --db /chemin/persistant/fg_reconciliation.sqlite
```

Exemple de programmation locale à installer uniquement sur l'hôte
d'exécution durable après revue, sans démarrer de service payant :

```cron
15 8,12,16 * * * cd /chemin/CPK5 && /chemin/venv/bin/python -m scripts.fg_reconcile_queue --db /chemin/persistant/fg_reconciliation.sqlite
```

La date sportive est celle de Paris. Aucune saisie quotidienne de numéro
ou de bulletin. `--enqueue-date` est facultatif pour reprise historique.
Le budget peut laisser une file en retard les jours chargés; le contrôle
des totaux et d'une éventuelle croissance du backlog est nécessaire.
Les cas structurellement non couverts resteront en quarantaine jusqu'à
l'ajout d'un adaptateur, sans intervention du propriétaire.
Le job planifié n'est **pas activé** sur un serveur de production et
Drive reste suspendu; SQLite sur hôte éphémère ne garantit pas la reprise.
Le code ne prétend pas tourner si aucun ordonnanceur/hôte n'est actif.

## Validation

Le test réel du Prix de la Suisse Normande (18/12/2025 R1C1) a trouvé
le bulletin nº 26 du 31/12, PDF p. 11, et récupéré directement les 16
rangs PMU. 6 rangs absents rétablis, 0 NC. Même course que le test Dot,
sans fichier de correspondance manuel ni Geny. Le Prix du Merlerault
(R1C2) a révélé une apostrophe typographique dans Nevada D’Aubrelle:
normalisation stricte corrigée et nouveau test; 10 partants classés et
1 non-partant confirmés. R1C3 (Prix de la Placière) : 11 partants, 1 non-partant et 1
rang absent rétabli. Le lot final 3/3 représente 37 départs, 7 rangs absents rétablis et 2 non-partants; 6 autres courses françaises différées par budget. Les tests unitaires rejouent des géométries
synthétiques avec des identifiants factuels, sans reproduire le PDF.
Le rapprochement n'est pas encore validé à grande échelle.

## Raccordement à l'apprentissage

Les sorties sont prêtes à être filtrées par admissibilité Q et P5,
mais restent des résultats post-course. Il faut encore raccorder la
file et ses preuves au pipeline historique existant, définir un cutoff
chronologique de publication/collecte et vérifier la couverture du
plat avant tout apprentissage. Aucun coefficient RIC, classement P5
ni sélection E3+F2 n'est promu ici. Une validation prospective séparée
reste indispensable.
