# Données sportives PMU consultables (#32 / #35)

Les règles historiques du lot 1 ci-dessous sont complétées et, en cas de
contradiction, remplacées par la section Lot 2.

Branche indépendante de recherche. Aucune modification du moteur épinglé,
de D1, des gels, du client PMU, des workflows, des PR #26/#44/#46 ou de l'API.
Aucun fichier de données réel n'est ajouté au dépôt.

## Exécution et limite d'usage

`python -m app.dev3_sporting_observations --race YYYY-MM-DD/R1/C1`

Répéter `--race` pour 1 à 10 courses distinctes. Deux GET par course via
`app.pmu_client` (programme et participants officiels, source gratuite,
sans authentification payante). Cette API publique n'est pas contractuellement
garantie. Pas de réessais automatiques, pas d'écriture D1 ni de sortie brute ;
le CLI imprime des agrégats identifiés par course et un registre des refus
(race_id et code), et retourne 1 si une course est refusée.
Les tests utilisent exclusivement des fixtures fictives et ne font aucun GET.

En processus privé uniquement : `collect_public_observation` renvoie la
matrice, `normalize_observation` accepte les deux snapshots déjà acquis,
`project_mobile` compose le DTO, `aggregate_report` produit les agrégats.
Ne pas enregistrer les objets individuels dans des logs ou artefacts publics ;
ne pas monter ces fonctions comme route publique. Aucun accès D1 requis.
Le SHA du payload canonique est recalculé ; l'URL source attendue et l'identité
programme/roster sont contrôlées. Une empreinte valide n'authentifie pas une
archive ni une déclaration datant d'avant la course.

## Contrat, disponibilité, qualité et couverture

- Version `cpk5.sporting-observation.v1`. Chaque ligne du roster déclaré est
  conservée ; les non-partants sont exclus uniquement des dénominateurs et du
  DTO des partants. Roster absent, ambigu, incomplet, identités/statuts
  inconnus : refus, sans substitution.
- 25 facteurs à statut OBSERVED ou MISSING ; valeur nulle si manque, motif
  explicite ; zéro réellement déclaré reste zéro. Provenance pour tout fait
  et pour chaque champ demandé à une source consultée : URL, champ, SHA-256,
  captured_at, available_at (instant de collecte prudent, jamais antidaté).
  Source nulle signifie aucune source historique reliée. SOURCE_REPORTED
  indique une valeur de source, non une normalisation sportive certifiée.
- Couverture par facteur sur les partants, avec numérateur/dénominateur et
  motifs d'absence ; exclusions séparées. La couverture mesure la présence
  et la forme des faits, pas la performance ni la validité statistique
  d'un facteur. Les valeurs sont une liste blanche, jamais la fiche brute.
- Phases séparées : observation publique courante non authentifiée, observation
  publique rétrospective, phase publique inconnue. Si collecte après la coupure
  demandée, rejet intégral (même le roster) ; si après départ ou présence d'un
  indice de résultat, rétrospective. Aucun de ces objets n'est D1 authentifié
  ou éligible moteur.
- La désignation Quinté+ repose exclusivement sur les codes positifs du
  programme ; toute autre désignation reste UNKNOWN dans ce premier lot.
  Aucun champ de rapports/cotes n'est copié. Le type de pari n'est pas un
  facteur sportif. Le traitement ORDINARY vérifié reste celui de #26.
- Le mode de départ est explicitement structuré ; pas de déduction du volté,
  pas d'inférence de position en son absence. Distance en mètres seulement
  lorsque l'unité est METRE. Les codes de ferrure sont des déclarations, pas
  des effets. La position désigne le slot autostart, non la géométrie ou une
  ligne de départ, et n'est pas un facteur galop.
- Classe/âge/gains normalisés, parcours comparable, opposition, confrontations,
  incidents et rythme restent nuls tant que la jointure vérifiée n'est pas
  effectuée. Le texte de conditions officiel est recueilli, sans inférence
  arbitraire ni duplication des règles de #26.

## Coordination avec les contrats #43 et #41

#44 (f19fb8a) : `retrospective_batch_v1` émet un SourceBatchV1 compatible
pour les 17 champs déclarés et typés seulement, en lecture de recherche
rétrospective ; les 8 slots historiques sans type approuvé restent dans le DTO.
Pas de type de provenance
D1 inventé et pas de promotion d'un lot après départ en matrice pré-course.
Le contrat ne représentant pas l'observation courante publique non authentifiée,
celle-ci reste exclusivement dans le DTO de consultation. Une éventuelle
extension du contrat sera arbitrée par Dot. Le module #44 n'est pas importé dans
cette branche et ne doit pas être livré en copie.

#46 (d415d34) : projection v1 existante RESEARCH/ABSTAIN, provenance_verified
false, frozen_at null, rang/P5 null, candidates vide. Extension proposée
sporting_facts_v1 : date d'observation, phase, désignation, départ prévu,
sources, facteurs et manques, couverture et exclusions. Le parseur Android v1
ignore les champs supplémentaires ; leur affichage requiert un incrément
Dév. 2. DTO privé uniquement ; l'authentification, la route et le cache ne
sont pas déployés ici. Aucune donnée privée ou pronostic ne doit être publié.

## Recette à poursuivre

1. Revue indépendante des tests et du mapping de champ PMU par Dot.
2. Raccordement sécurisé au lecteur D1 vérifié de #26/#43 ; conserver les
   quatre preuves et la coupure authentifiée avant tout usage pré-course.
3. Récupération historique officielle sur plage contrôlée (lots bornés),
   réconciliation des arrivées et incidents, séparation des jeux publics
   rétrospectifs et archives authentifiées, sans additionner leurs supports.
4. Normalisation de #26 : âge/gains, classe exacte/proche/inconnue,
   confrontation entre classés seulement, incidents séparés ; ne pas
   transformer des seuils descriptifs en coefficients prédictifs.
5. Handoff de la couche privée au Dév. 2 et recette Android réelle.

## Lot 2 — correctifs audit #48 et raccord de recherche #35

Le lot 2 étend la matrice à **35** slots (27 déclarés/structurés, 8 historiques
non raccordés). Les facteurs restent descriptifs ; la couverture ne signifie
ni qualité prédictive ni disponibilité authentifiée avant gel.

### Provenance et garde-fous

- Les dates du programme et réunion, les numéros R/C du contenu et l'heure de
  départ sont vérifiés avec les décalages `timezoneOffset` PMU (millisecondes),
  y compris minuit local. Seule la désignation explicite `isDepartAJPlusUn`
  autorise le jour local suivant pour la même réunion. Écart de collecte
  programme/participants au plus 5 minutes, seuil technique provisoire.
- Roster : identités uniques, statuts et nombre déclaré ; comparer le roster
  embarqué au roster participants s'il est disponible. PMU retourne souvent
  une liste embarquée vide : le statut `COUNT_AND_ENDPOINT_ONLY` signale que
  cette concordance indépendante n'a pas pu être réalisée. Une liste
  divergente est rejetée ; la preuve d'affichage officielle complète renforce
  la concordance numéros/noms sans prétendre authentifier les identifiants D1.
- `gains_carriere_raw` conserve l'entier non négatif réellement déclaré,
  y compris 0 ; valeur/unité manquantes restent explicites. Ne jamais déduire
  la devise ou le facteur de conversion de la grandeur du nombre. Le paramètre
  privé `gain_display` accepte un extrait complet de la page officielle PMU
  (identité de course, URL exacte, date de collecte, numéro/nom/montant EUR
  affiché). Les deux rosters et tous les montants doivent correspondre
  exactement à raw=100×EUR avec au moins un montant positif. Le SHA porte
  sur cet extrait canonique, non le HTML brut. Une attestation est limitée à
  cette course et à cette capture ; une source non fournie reste
  UNIT_UNVERIFIED. L'adaptateur ne prouve pas l'authenticité du transport de
  l'extrait fourni par le collecteur privé ; aucune attestation globale ni
  automatisation HTML n'est revendiquée. Les valeurs euros conservent source
  brute et preuve d'affichage, et ne sont pas aplaties dans le contrat
  SourceBatchV1 à source unique.
- `sporting_family` distingue PLAT, HAIE, STEEPLECHASE, ATTELE_AUTOSTART,
  ATTELE_VOLTE, MONTE ; départ/discipline inconnu → null. Les codes surface
  (typePiste, libellé explicite parcours, pénétromètre) sont rapprochés
  prudemment, contradiction → null et source conservée. Mesure terrain et
  météo sont séparées. Horaire de mesure local source validé ; une mesure
  future relativement à la capture ne devient pas un fait. Météo collecte
  date de prévision et description (température/vent bruts sourcés sans
  unité inventée). Handicap poids/recul brut séparé selon discipline avec
  unité inconnue tant que le codage n'est pas attesté.
- Le DTO mobile est exclusivement QUINTE_PLUS désigné positivement par les
  codes PMU, sinon rejet stable TARGET_NOT_VERIFIED_QUINTE_PLUS. Ordinaire
  explicite selon nomenclature conservatrice #26 ou UNKNOWN reste consultation
  technique/audit, jamais cible. La projection courante expire au plus à
  15 minutes de la capture la plus ancienne ou au départ annoncé ; historique
  rétrospectif seulement à la demande `allow_history=True`, indiqué comme tel.
  Les non-partants restent dans un registre séparé consultable. Aucun
  classement, P5 ou gel généré. Actualiser le cache privé et gérer refus
  explicites dans #41 ; les seuils temporels sont techniques, pas sportifs.

### Recette D1 — voie privée et isolée

`app/dev3_d1_evidence.py` ne dépend des interfaces #26 qu'à l'appel :
SHA `7067f6246a716ebaad3606e468ce9b63c58bf6d3` attesté par Dot. Le module
n'est pas un lecteur/écrivain D1 alternatif. Les tests d'intégration sont
exécutés dans un checkout séparé avec ce SHA exact (workflow de recherche
sans secrets). Aucun code #26 n'est copié dans main ou les PR concurrentes.

`restore_manifest(reader, entries, as_of=...)` : manifeste privé issu d'un
reçu D1, une entrée par course (race_id et exactement quatre références
SnapshotRef complètes dans l'ordre programme, participants pré, participants
final, résultat). Vérification de l'identité, unicité, lecture exacte via
ArchiveReader, empreinte et source vérifiées par le lecteur, coupure,
horodatages serveur et réconciliation officielle par les interfaces #26.
L'archive manquante, tardive, identité divergente, source invalide, résultat
non définitif, population inconnue/Quinté historique dans cette voie
ordinaire ou doublon sont exclus avec code stable. Les données ordinaires
sont uniquement des observations d'apprentissage descriptif, jamais des
prévisions, des cibles de calibrage ou des résultats de validation.

`build_descriptive` prend une paire cible Quinté+ pré-course vérifiée et les
manifestes ordinaires. Compare uniquement chevaux classés d'une même famille
connue et distincte ; les incidents/non-partants ne sont jamais des rangs.
Le contexte exact/inconnu/différent est étiqueté, pas de pooling entre
familles, pas de coefficient appris ; réutilise les règles exact/proche de
#26 pour attelé dans la même famille. Autres disciplines : confrontations
descriptives, aucune normalisation de classe/gains ou effet transféré
implicitement. Absence de données = abstention.

Recette opérateur (checkout isolé comprenant les interfaces #26 et les
adaptateurs du lot 2) :

```sh
python -m app.dev3_d1_evidence --ordinary-day 2027-01-01 --expected-count 15
```

Utilise exclusivement `CPK5_ARCHIVE_URL` et `CPK5_ARCHIVE_READ_TOKEN` fournis
par l'environnement autorisé privé ; pas de fallback writer, secret dans
argument ou fichier, affichage de payload ou prévision. Réutilise
`restore_training` #26 avec vérification de quatre preuves et conserve
le dénominateur du reçu (15), indépendamment des archives retrouvées.
Si configuration absente, code 2, aucune observation prétendument relue.
Le reçu agrégé du 02/01 run 53263380353 rapporte 2/15 complets et 13 sans
pré-course vérifiée ; les deux ne peuvent être déclarés reproduits sans
accès authentifié. Les manifests exacts et résultats individuels restent
privés. Raccord cible réel soumis à Dot, pas de déploiement.
