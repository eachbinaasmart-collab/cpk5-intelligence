# CPK5 — mémoire prospective du déroulement (recherche privée)
 
**Statut :** prototype SHADOW, aucun score public, aucune mise, aucune
promotion automatique. L'ancien gel sans champ `race_reasoning` reste lisible ;
il n'est jamais complété rétroactivement. Le code épinglé en production ne change pas.

1. Le gel conserve la version, les probabilités conditionnelles effectivement
   calculées, le classement déterministe, Q lorsque disponible et les raisons
   limitées au modèle réellement exécuté. Tous les partants sont présents.
   Départ, placement, rythme, incidents et accélération sont des axes du
   scénario. Faute de modèle de scénario validé, leurs probabilités conjointes
   restent nulles. Q individuel ne démontre pas un scénario collectif.
2. Le règlement après arrivée conserve rangs, ex æquo, incidents et
   non-partants tardifs séparés, temps PMU absolus en ms quand présents et
   cohérents, écart T6–T5 et IAG7 exploratoire, commentaire
   PMU brut s'il existe. Absence de positions intermédiaires, de chronos
   segmentés ou de schéma officiellement validé : aucune reconstruction
   fictive, ni interprétation automatique du commentaire. Les deux empreintes
   pré et post sont liées aux documents privés D1 existants. La lecture
   d'apprentissage recalcule la mémoire à partir des quatre snapshots et
   vérifie les deux engagements serveur.
3. Les résidus P5/Q et entrées/sorties du Top5 sont conservés par version.
   Les égalités de score à la frontière ne sont pas des erreurs de choix ;
   ex æquo officiels à la frontière et non-partants sont traités séparément.
   Une cause reste non résolue : classe, aptitude, rythme, résistance,
   incident et proximité restent des hypothèses distinctes. Incident observé
   ne veut pas dire cause prouvée. Une note n'est jamais modifiée après course.
4. Rapport privé authentifié : trois courses distinctes (seuil de recherche
   provisoire) de contexte strictement identique, même version/module et sens
   d'erreur, génèrent une hypothèse et non une correction. Le rapport contient
   les empreintes des documents, le nombre de courses comparables et exclut
   les résultats non disponibles à la coupure. La similarité de catégorie ne
   constitue pas une mesure de force individuelle des adversaires.
5. Toute nouvelle version devra être exécutée en parallèle, archivée avant
   départ, 30 courses de calibration fixe puis au moins 60 nouvelles courses
   indépendantes communes, avec couverture sur tous les Quinté+ programmés.
   Le comparateur fournit les intervalles bootstrap descriptifs appariés
   Brier et Top5. La règle expérimentale exige amélioration des deux, bornes
   favorables, pas de baisse de 5/5 ni de couverture, puis revue humaine.
   Les intervalles ne corrigent pas la dépendance entre réunions ou les
   comparaisons multiples : ils n'autorisent jamais une promotion.

## Cas Nilla Lane / Koufra Iris'Eyes
Signal utilisateur à examiner, pas une preuve D1 de prévision ou de
déroulement. Ne pas entrer ce cas rétroactivement dans le corpus de validation.
Pour déterminer si une erreur est liée à la fin de course, collecter les
chronos et les positions intermédiaires officiels lorsqu'ils existent, ou
conserver la cause indéterminée. Une arrivée seule ne donne ni la trajectoire
ni l'accélération. Aucun changement de coefficient sur une seule course.

## V2 — diagnostic par caractéristique et proximité interne (31/12)
Le compteur générique V1 n'est plus un signal d'apprentissage. Les anciens
gels/règlements V1 restent reproductibles ; aucune caractéristique ne leur est
ajoutée après coup. V2 fige les catégories de ferrure PMU reconnues et la place
autostart déclarée si toutes les places des partants sont renseignées et
distinctes. Une place déclarée n'est pas une ligne géométrique ni une position
réelle dans le peloton. Classe et aptitude individuelles, rythme et résistance
ne sont pas déduits de ces champs.

Pour chaque contexte strict, version, base de probabilité et niveau de
caractéristique, le rapport compare P5 observé moins prévu à celui des autres
niveaux connus de la même course. Il conserve tous les résidus disponibles,
les erreurs et non-erreurs séparément, et les sélections indéterminées en cas
d'égalité à la frontière. Les catégories inconnues ne sont pas témoins.
Les contrastes sont moyennés à poids égal par course ; un signal exploratoire
demande au moins trois contrastes non nuls dans le même sens, aucun contraste
contraire, et des occurrences avec et sans erreur dans le groupe. Ce seuil
n'est pas une preuve de significativité ou de causalité. Le contrôle intra-course
ne neutralise ni les gains, ni l'aptitude, ni les autres facteurs individuels.
Aucune correction de score n'en découle automatiquement. Les groupes trop
petits demeurent descriptifs.

Proximité : conserver T6−T5 et (T7−T1)/6, et ajouter les 21 écarts absolus
par paires des sept classés. Pour chaque fenêtre descriptive w en ms
(10, 50, 100, 200, 500), compter la fraction des 21 paires à distance <= w,
et le nombre (sur six voisins) à distance <= w du cinquième.
Ces fenêtres sont des choix de diagnostic, pas des seuils prédictifs.
Les écarts bruts permettent une calibration ultérieure sur l'historique.
Ex æquo traversant la septième place : profil indisponible (échantillon
ambigu). Aucun remplacement de temps manquant. Les deux mesures distinguent
une concentration globale et un risque local à la frontière du Top5.

Exemple synthétique : [0,100,200,300,400,500,600] et
[0,1,2,3,400,500,600] ont 100 ms d'espacement moyen, 100 ms de T6−T5,
mais à 50 ms respectivement 0/21 et 6/21 paires proches. La densité du
cinquième est nulle dans les deux cas : ne pas confondre le groupe de tête
et les chevaux autour de la frontière.

La recherche de la géométrie SETF reste ouverte : le règlement 2023 confirme
l'attribution par gains au premier rang, mais ne prouve pas une largeur
universelle ; le programme officiel du 1er janvier 2027 n'a pas pu être
consulté par la recherche du 31 décembre. Aucun enregistrement actif ajouté.

## V3 — commentaires PMU (01/01/2027)
Le format PMU signalé pour le Prix Oscar Collard du 19/12 contient un objet
`commentaireApresCourse: {"texte": "...", "source": "DATAHIPPIQUE"}`.
Le format chaîne demeure accepté. V3 conserve le texte non vide tel quel
(`official_comment_raw`) et la source explicitement fournie
(`official_comment_source`), sans attribuer de source au format chaîne.
Les champs malformés restent inconnus. La mention
`QUALITATIVE_UNINTERPRETED` distingue le commentaire des mesures
chronométriques ou des positions officielles. Aucun fait sportif, cause,
rythme ou accélération n'en est inféré. Le test emploie la structure réelle
signalée avec un texte synthétique, pas une citation inventée de la course.
Les règlements V1/V2 sont reproduits selon leur schéma d'origine, sans
réécriture des archives ; les résidus sportifs V2/V3 sont comparables car
le changement ne touche pas les probabilités et caractéristiques.

## V4 — chronologie qualitative et intervalles ouverts (01/01/2027)

La chronologie qualitative privée, déterministe et versionnée, reconnaît
un vocabulaire français limité par clauses complètes : prise/conservation
de tête, recul (ligne explicitement décrite), progression, comportement
final et accélération affirmée ou niée. Chaque observation contient
la citation exacte, les offsets Unicode [début, fin), la source déclarée,
la nature de l'événement et la phase uniquement si explicitement indiquée
(ou si le verbe décrit intrinsèquement la fin). La ligne de placement
n'est pas un rang numérique officiel. Le premier événement rapporté ne
signifie pas la position au départ. La chronologie est l'ordre du texte,
pas une mesure temporelle. Les clauses non reconnues rendent la couverture
partielle ; les négations explicites restent négatives et l'information
non mentionnée ne reçoit aucun label. Un changement ambigu de sujet
bloque l'attribution implicite jusqu'à mention explicite du cheval.
L'évidence est qualitative, non causale, et n'est jamais utilisée comme
chronométrage ou comme variable disponible avant la course. Les taux
d'erreur d'extraction restent à mesurer sur un corpus annoté indépendant.
Les règles sont testées sur une reformulation synthétique du cas Manhattan
Emge, pas sur un commentaire PMU réellement récupéré ici. V1–V3 restent
reproductibles sans ajout de cette chronologie à leurs règlements.

Correction du diagnostic par caractéristique : `[null, 245000]` et
`[35000, null]` sont des intervalles connus avec une borne ouverte ;
`null` ou `[null, null]` ne sont pas un contexte de gains vérifié.
Les intervalles identiques seulement sont regroupés dans l'autocritique
et les effets stricts ; le modèle hiérarchique conserve ses strates
distinctes et refuse les intervalles invalides. Aucune imputation.

## V5 — audit des formulations réelles (01/01/2027)
Source publique PMU : https://www.pmu.fr/turf/19122026/r1/c8/ .
Sur les 13 textes de la page indexée (pas un export D1), V1 : 0/13
et 0 événements ; V2 : 13/13 et 33 événements extraits. C'est le corpus
de développement, pas une validation de précision. Le vocabulaire inclut
les participes de placement, le recul par relais, la queue de peloton,
le décalage, l'effort final et les négations de suivi/possibilité de
s'exprimer. Les mots de liaison connus ne sont pas des preuves ; un changement
de sujet ambigu reste bloquant. Les phases isolées ne sont pas rattachées
arbitrairement. Le V4 continue à appeler l'ancienne grammaire pour restaurer
ses documents exacts ; le V5 utilise la nouvelle.

Contrôle distinct, https://www.pmu.fr/turf/19122026/r1/c7/ : 12 commentaires
de course et une ligne de disclaimer (contrôle négatif distinct). Une
annotation provisoire de 24 événements a été réalisée par l'auteur du
correctif, avant l'exécution du nouveau parseur sur ces textes, mais après
développement de la grammaire. **Elle n'est pas indépendante**, une partie
de la page avait déjà été aperçue, et la complétude/précision du gold n'est
pas établie. Correspondance stricte des offsets, type, valeur, polarité,
phase et ligne : V1 0/12, précision indéfinie, rappel 0 ; V2 8/12, 8 TP,
1 FP strict (décalage d'annotation de phase/span possible), 16 FN,
précision 88,89 %, rappel 33,33 %, F1 48,48 %. Ces chiffres décrivent
uniquement cet essai, et ne démontrent ni précision réelle ni performance
prédictive. Le manifeste public ne contient que les hashes des textes,
les annotations et les métriques, aucun commentaire intégral.
`scripts/evaluate_chronology.py` vérifie les hashes des textes privés
avant de mesurer les scores et ne publie que des agrégats. Un corpus
d'annotation humaine indépendante, figé avant réglage, est toujours requis.
Sources gratuites, aucun pari ; aucun changement du gel SHADOW épinglé.

## V6 — séparation par course et correction regex (01/01/2027)
Le caractère U+0008 de l'ancienne séparation est reproduit uniquement
par `chr(8)` dans le chemin de restauration V5 (sémantique historique).
La grammaire V3 active utilise une frontière de mot `\b`, sans
caractère de contrôle dans le fichier source. Le test « A progressé
mais bloqué dans le dernier tournant » produit deux événements distincts ;
l'ancienne version doit continuer à rendre zéro événement sur ce texte.

Plan figé `data/research/chronology_split_v1.json` : R1C8 et R1C7 du
19 décembre, et R1C4 du 27 décembre sont réservés au développement.
La R1C7, précédemment utilisée en contrôle provisoire, n'est plus une
validation aveugle. Les 18 textes de R1C4 ont été consultés uniquement
pour le développement ; V2 7/18 (9 événements), V3 15/18 (28 événements).
Les deux courses signalées par l'utilisateur (Salvanhac, 31/12 R1C6 ;
Ariste Hémard, 12/12 R1C8) sont réservées à la validation, pas de texte
utilisé pour ajuster la grammaire V3. Baseline utilisateur 1/30 non
reproduite ; aucune précision ni rappel indépendant disponible. La
mesure par type et par valeur (TP/FP/FN, précision, rappel, F1) est
implémentée, avec null pour un dénominateur nul. Le comparateur refuse
le mélange des courses et une validation sans annotation indépendante
attestée et completude par course. L'attestation est une métadonnée
fournie, non une preuve d'identité externe. Le plan contient les hashes
des textes de développement et les références aux annotations, aucun
commentaire intégral. Les métriques R1C7 restent celles d'une annotation
provisoire, non indépendante. Les futurs résultats de validation
ne doivent pas être utilisés pour retoucher les règles de la même version.

### Verrou d'intégrité de la validation qualitative

Le statut `INDEPENDENT_REVIEWED` et le nombre de commentaires ne
suffisent plus. Le plan doit correspondre à l'empreinte enregistrée dans
`data/research/chronology_validation_trust_v1.json`, qui ne reçoit
aucune approbation via les arguments CLI ou les fichiers des annotateurs.
La référence privée, de schéma
`cpk5-chronology-validation-reference-v1`, contient `plan_sha256` et
`labels` (une ligne par identité réelle course + numéro officiel du cheval).
Chaque label fixe aussi l'identifiant unique, le nom exact, la source,
l'empreinte SHA-256 du texte UTF-8 exact, `is_comment`, le statut de revue
et toutes les annotations `gold`. L'empreinte du JSON canonique entier
doit être approuvée par une modification revue du registre de confiance
après capture PMU indépendante et contrôle des annotations.
Le texte brut demeure privé. Le comparateur refuse les chevaux absents,
substitués, dupliqués, les sources, textes et labels modifiés, le mélange de
courses et tout manifeste auto-approuvé. Il n'exécute pas le score en cas
de divergence. Le registre est actuellement sans empreinte approuvée :
aucune validation indépendante ne peut donc être produite. Ce statut
n'est ni une mesure de qualité ni une preuve de disponibilité D1.
Pour une validation future, utiliser le CLI avec `--split-plan`,
`--partition validation` et `--reference-manifest` pointant vers la
référence privée approuvée ; sans partition, la métrique est explicitement
provisoire. Une empreinte ne prouve pas à elle seule l'origine PMU ni
l'indépendance humaine : ces contrôles incombent à la revue de la
référence avant l'approbation du registre.

### V7 / grammaire V4 : déroulement et couverture d'effort

Le Prix Dominik Cordeau du 1er janvier 2027 (R1C6) est un nouveau cas de
développement, jamais une course de validation de V4. Audit utilisateur :
V3 7/16 commentaires reconnus, 8 événements, chiffres non reproduits par
le développeur faute d'accès aux textes PMU intégraux. Les tests V4
reprennent des formulations synthétiques issues de la description de
l'utilisateur, non les commentaires bruts. Le plan de validation
Salvanhac / Ariste Hémard et son empreinte restent inchangés.

Les observations explicitement rapportées distinguent effort avec abri,
effort sans abri, dépense d'effort, attaque, perte qualitative de
vitesse, faiblesse finale, perte de temps rapportée, dégagement tardif
ou impossible. Une deuxième ligne ne décrit qu'un placement, pas un
handicap ni la présence d'un abri. Ces événements ne sont ni des
chronos, ni un modèle du rythme, ni des labels de causalité. Aucun
effet prédictif ou pondération de position n'est adopté à ce stade.
Chaque preuve conserve le fragment exact et les offsets du commentaire.
Les anciennes prévisions V6 restent rejouables avec la grammaire V3 ;
les versions V1 à V5 sont également préservées. Les nouvelles données
de course ne doivent jamais modifier le gel original.

### V8 / grammaire V5 : contrôle sur le corpus de développement Cordeau

La lecture directe PMU des 16 commentaires de R1C6 du 1er janvier a
reproduit V3/V4 : 7/16 et 8 événements. V5 : 15/16 et 43 événements.
Ce sont des mesures de couverture sur une course utilisée pour développer
les règles, pas des mesures de précision ni une validation hors échantillon.
Les événements du n°2 restent inconnus. Aucun texte intégral n'est publié :
le manifeste `data/research/chronology_development_cordeau_v5.json` fixe
les identités, sources, empreintes et nombres d'événements. Pour reproduire,
utiliser `python -m scripts.audit_chronology_development --payload <JSON PMU privé>`.
Le contrôleur refuse une cohorte ou un commentaire divergent.

Les relations nommées de V5 exigent un autre partant identifié sans
ambiguïté dans la même course (nom normalisé, pas de correspondance
approximative). Un rival inconnu, dupliqué ou identique au sujet bloque
l'événement et l'attribution implicite suivante. Les attaques subies ne
sont pas des attaques lancées ; le dégagement tardif n'est pas une
mesure de vitesse. Le score strict vérifie également le nom du rival.
La grammaire V4 et les prévisions V7 restent immuables. Le plan et le
registre de confiance du corpus indépendant restent inchangés.

Le manifeste de développement V2 fixe aussi le statut de chaque partant.
Le SHA-256 est calculé sur les octets originaux, avant tout décodage JSON ;
un changement de statut, d'espace ou de tout autre octet est refusé.
Chaque bilan individuel et global doit reproduire exactement les valeurs
figées, sinon le contrôle échoue. Le fichier PMU récupéré de nouveau le
1er janvier a présenté exactement la même empreinte que la première
capture : les 16 statuts PARTANT ont ainsi pu être vérifiés.

### Blind validation and MUSIC coverage (2027-01-01)

- Freeze the V5 extractor at commit d2ec768196d50aacb7d1e35c9858421a11c39021. No V5 outputs go to reviewers. The development course of 01/01 is excluded.
- Use `app.blind_annotation.worksheet` with independently verified identities and exact private texts. Each reviewer receives the same source comments separately, plus the worksheet. PENDING / null means unreviewed; REVIEWED / [] means reviewed with no event. Reviewers must annotate exact Unicode offsets and the taxonomy, including polarity, phase, line and verified rival. No inferred speed or time. Keep all files private.
- `agree` checks both complete corpora and reports exact row agreement and positive agreement F1 per kind (not model performance). A distinct arbitrator resolves every discrepancy with a reason; `arbitrate` creates a candidate reference only. Independent identities and review provenance still require human verification; distinct strings are not proof of independent humans. The trust registry stays blocked until reviewed approval. Then run the existing strict scorer on the frozen V5, never tune and reuse scores. Reserve another entire-race corpus for external confirmation.
- Run `python -m scripts.music_preflight --date YYYY-MM-DD` before the freeze on an authorized environment. It distinguishes missing, invalid and insufficient attelé histories without imputation, shows per-runner counts, and refuses post-start data. No change to the five-run threshold. Incomplete history keeps the full race abstention.
- `app.music_history.reconstruct_history` accepts four verified D1 references per historic race, matches exact PMU horse ID and enforces event and availability cutoff. Its findings are explicitly partial evidence, not a replacement music or proof of full coverage. Country-specific official archives must be individually verified and linked by stable IDs before any new adapter; no automatic foreign name matching.

### Rejection controls (2027-01-01, follow-up audit)

Blind agreement, arbitration and approved-reference evaluation reject invalid
kind/value pairs, polarity, phase, line and non-canonical, ambiguous, self or
out-of-race rival identities before computing any validation metric. This
validates the annotation schema, not the truth of a plausible label. It never
invokes the extractor during blind review, and a valid semantic polarity can
remain a false negative even if no current grammar rule produces it.
The V5 extractor and the unapproved validation trust registry are unchanged.

History reconstruction isolates each `PMUArchiveError` in its own candidate
race. Its partial report includes a bounded rejection journal (attempt, race
identity when verified from references, failed stage, safe reason code), never
the exception text or archive IDs. Later races are still processed; budget
truncation and incomplete coverage are explicit, with no music substitution.

### Independent business vocabulary (follow-up)

`app.annotation_schema` now defines the fixed business taxonomy
`cpk5-chronology-business-taxonomy-v1` (61 kind/value pairs), with a
canonical SHA-256, entirely independent from extractor rules. Both
`POSITION_CHANGE / OVERTAKEN` and `POSITION / STARTED_BEHIND` appear in the
historical annotation file and stay eligible even when V5 fails to extract
them. The strict reference scorer counts them as false negatives rather
than deleting them from the recall denominator. Worksheet, double review,
arbitrated reference and approved-reference evaluation bind this taxonomy
version and digest. Older worksheets without this binding must be reissued,
not silently treated as finished independent annotations. No reserved
comment was used to tune the taxonomy; the existing V5 extractor and trust
root remain unchanged. Future semantic expansions require a reviewed new
version, then a new held-out validation, not retrospective score changes.

### Quinté+ exclusive target (2027-01-01)

The reserved corpus is 15 official Quinté+ comments (Salvanhac) and 15
ordinary auxiliary comments (Ariste Hémard). PMU programme classification
and response digests are recorded in the pinned split plan. The strict
approved-reference evaluator produces target-only metrics and a separate
ordinary auxiliary report, never a pooled score. The reference remains
unapproved. See [Quinté+ target policy](QUINTE_TARGET_POLICY.md).

### Full human arbitration and semantic agreement (2027-01-01)

The two AI worksheets are blind reviews, not certified gold. Exact agreement
requires identical offsets and all label fields. Semantic agreement drops
only the two offsets, preserving kind, value, polarity, phase, line and
rival, and matching repeated labels one-to-one as multisets. Report both
metrics and the offset-only / semantic dispute counts per verified
population. Model evaluation reports the same two matching conventions
only after trusted reference approval; it does not change the extractor.

The qualified human must review **every** comment in the reserved corpus,
including exact AI agreements, independently of model output. Each decision
requires an explicit reviewed gold list (possibly empty) and a reason.
`arbitrate` rejects incomplete reviews and requires the named reviewer's
qualification and blind-review attestation. The attached human review facts
are declarations, not proof of identity or qualification: a responsible
human maintainer must verify these before approving the reference digest.
The approved-reference evaluator also rejects missing or incomplete human
review metadata. Approval remains null; neither two AI reviews nor an
agreement score can substitute for this gate. Do not use any reserved
comments to tune V5. Nozay can run private prospective research regardless
of this separate reader certification; no retrospective changes.

### Three-reviewer AI diagnostic (2027-01-01)

`app.ai_consensus_diagnostic.compare_three_ai` compares three complete
A/B/C worksheets on the exact same hash-bound roster and taxonomy, with
declared AI-only provenance. It never calls the extractor or scores V5.
It separates Quinté+ from ordinary diagnostics, reports pairwise strict
and semantic agreement and per-signature multiplicity, majority and
unanimous counts. A majority is not ground truth: no final gold list is
produced and every row still requires qualified human review. Minority
events are retained. Different semantic attributes are not merged.
Any offset disagreement remains visible even when two reviewers share
a span; offsets are not copied into an automatically chosen span. No
comment text is emitted by the diagnostic (only offsets and labels);
its reports are private and must never be published in the repository.
Review provenance metadata is a declaration, not certification of
independence or expertise. The trusted reference digest remains null.
The prospective SHADOW cycle can proceed independently.
