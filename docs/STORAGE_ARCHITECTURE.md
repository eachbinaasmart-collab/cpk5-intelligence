# Architecture de stockage CPK5 V2 — Google Drive + D1

Décision du 27/12/2026 : adopter le Google Drive personnel comme coffre d'archives principal et de sauvegardes, et conserver Cloudflare D1 comme stockage transactionnel/opérationnel des snapshots consultés par le moteur. GitHub contient le **code uniquement**, jamais les données privées, jetons, fichiers de configuration OAuth ou sauvegardes. Aucun service distant n'est activé par ce changement.

## Flux

```mermaid
flowchart TD
    PMU[API PMU] --> CAP[Collecteur CPK5]
    CAP --> D1[Cloudflare D1 : snapshots opérationnels]
    CAP --> RAW[Export brut local]
    D1 --> READ[Lecture GET + vérification SHA-256]
    READ --> V2[Moteur sportif V2]
    V2 --> LEDGER[Journal prospectif SQLite]
    READ --> EX[Export D1 : payloads + reçus + horodatages d'origine]
    RAW --> OUT[Outbox locale : ZIP immuables + manifeste]
    EX --> OUT
    LEDGER --> BAK[Sauvegarde SQLite cohérente]
    BAK --> OUT
    LEDGER --> MET[Rapports d'évaluation]
    MET --> OUT
    OUT --> SYNC[Sync explicite : compte / quota / hash / déduplication]
    SYNC --> GDRIVE[Google Drive privé : archive durable]
    GDRIVE --> REST[Lecture et restauration SHA-256]
    REST --> HIST[Rejeu historique séparé de l'apprentissage prospectif]
```

- D1 reste la source pour l'analyse prospective à partir de captures PMU réellement antérieures au départ. Aucune suppression/rotation D1 automatique n'est ajoutée.
- Le journal SQLite est écrit transactionnellement avant/après la course; sauvegarde via l'API SQLite Online Backup plutôt que copie d'une base active ou synchronisation d'un fichier SQLite ouvert. Le journal et l'outbox requièrent un stockage local persistant (pas de disque éphémère Render/GitHub Actions).
- L'archive principale est Google Drive, pas une base SQL. Les ZIP ne sont ni édités ni réécrits; restauration dans un nouveau fichier. Les copies D1 vérifiées et conservées comprennent l'instant de collecte et l'instant D1 d'origine. Une restauration ne backdate jamais une nouvelle ligne D1 et n'est jamais présentée comme une nouvelle preuve prospective.
- Un export brut sans reçu D1 est archivable mais reste inutilisable comme preuve d'heure pré-course. Un reçu exporté et son SHA-256 ne prouvent pas cryptographiquement l'authenticité PMU ou l'immutabilité du runtime.

## Organisation du coffre

```
CPK5 Intelligence/
  01 - Données brutes PMU/
  02 - Données sportives normalisées/
  03 - Prévisions avant départ/
  04 - Arrivées officielles/
  05 - Historique d’apprentissage/
  06 - Sauvegardes SQLite/
  07 - Backtesting et rapports/
  08 - Versions du modèle/
```

L'initialisation crée ou retrouve le dossier identifié par marqueurs internes de l'application, et ses huit sous-dossiers privés; elle ne réutilise pas un dossier d'un autre propriétaire ni un dossier partagé. Un dossier de même nom créé manuellement n'est pas adopté automatiquement. Pour cette première version, les producteurs ZIP sont **raw** (capture brute ou export D1 avec reçus), **sqlite** (journal entier : prévisions, arrivées, calibration, rejets) et **reports** (rapport CPK5). Les autres dossiers existent pour les futurs exports normalisés et versionnés; ils ne sont pas artificiellement remplis. Le code et les versions restent sur GitHub.

### Format et budget

Le ZIP contient exactement `manifest.json` et une entrée connue (`capture.json`, `ledger.sqlite3`, `report.json`). Le manifeste indique format, catégorie, taille et SHA-256 de l'entrée; SHA-256 du ZIP dans son nom `cpk5-<category>-<hash>.zip`. Compression ZIP déterministe à entrée identique, déduplication par contenu exact. Les deux empreintes sont recalculées, les ZIP suspects rejetés. Un transfert vérifié impose une relecture complète des octets Drive. Les exports JSON sont bornés à 64 Mio et le ZIP à 512 Mio avant upload; entrée décompressée max 2 Gio. Le client utilise des blocs de 4 Mio pour un upload resumable, mais ne conserve pas l'URL de session sensible ni ne relance aveuglément une création après erreur. Une nouvelle sync recherche d'abord l'empreinte. Il n'y a pas d'unicité transactionnelle globale de noms/hashes sur Drive; un seul job d'écriture est exigé, doublons ambigus refusés.

Le compte Google personnel dispose en principe de 15 Go partagés Gmail/Photos/Drive (quota réel via `about.get`, pas supposé). Le client réserve **2 Go décimaux** par défaut (`CPK5_DRIVE_RESERVE_BYTES`, modifiable par décision explicite). Un quota inconnu, un mauvais propriétaire ou un budget insuffisant bloque tout nouveau transfert. Les archives locales ne sont jamais supprimées, même en cas de succès. Prévoir aussi l'espace disque nécessaire à la copie de travail, à la compression et à la vérification.

Contrôle réel local de l'artefact GitHub #68 déjà étudié : 11 snapshots, JSON de 802 298 octets, ZIP CPK5 de 60 618 octets, restauration identique. Réduction d'environ 92,4 % pour ce fichier seulement. Aucun upload Drive, aucun volume annuel mesuré et aucune prédiction validée avec ces captures post-départ.

## Autoriser le bon compte

Le compte utilisé pour ChatGPT n'autorise pas automatiquement le backend GitHub/CPK5. Il faut approuver un client OAuth distinct avec ce compte Google. La portée demandée est exclusivement `https://www.googleapis.com/auth/drive.file` (fichiers créés/accordés à cette application), pas l'accès global au Drive. Un compte de service ne dispose pas de quota personnel de stockage; utiliser le consentement OAuth du propriétaire.

1. Dans [Google Cloud Console](https://console.cloud.google.com/), créer/sélectionner le projet, activer Google Drive API, configurer l'écran de consentement OAuth et créer un client Desktop sur un ordinateur de confiance. Les modalités de publication/validation dépendent du compte/projet; en mode « Testing » externe, le refresh token Drive peut expirer après sept jours.
2. Télécharger le JSON du client Desktop **en dehors du dépôt Git**. Installer seulement sur cet ordinateur `pip install -r requirements-drive-auth.txt`, puis :
   ```sh
   python -m scripts.drive_authorize --client-config /chemin/prive/client.json --output /chemin/prive/drive_credentials.json
   ```
   Le navigateur Google demande explicitement le consentement. Le fichier privé de sortie contient les valeurs à placer dans un gestionnaire de secrets; ne pas envoyer ce fichier ni les jetons par chat, email ou Git. Le helper refuse une destination dans un repo Git et utilise 0600 (vérifier aussi les ACL de l'ordinateur). L'opérateur configure `CPK5_DRIVE_OWNER_EMAIL` avec l'adresse réellement autorisée. Le refresh token est révoquable.
3. Configurer les variables dans le runtime privé :
   - `CPK5_DRIVE_CLIENT_ID`, `CPK5_DRIVE_CLIENT_SECRET`, `CPK5_DRIVE_REFRESH_TOKEN` (secrets).
   - `CPK5_DRIVE_OWNER_EMAIL` (adresse attendue, contrôle d'identité).
   - `CPK5_DRIVE_RESERVE_BYTES` (optionnel, défaut 2 000 000 000).
4. Contrôler sans écriture :
   ```sh
   python -m scripts.drive_storage status
   python -m scripts.drive_storage init
   ```
5. Seulement après autorisation et revue, initialiser le coffre (écriture réelle) :
   ```sh
   python -m scripts.drive_storage init --apply
   ```
   Renseigner `CPK5_DRIVE_ROOT_ID` avec le `root_id` retourné; le client vérifie le marqueur, propriétaire et état non partagé à chaque usage.

### Assistant de première autorisation (PC)

Si le JSON Desktop a déjà été téléchargé sur un téléphone, le transférer
localement dans un dossier privé du PC (pas dans GitHub, pas dans le chat).
Dans le dossier du projet, installer les dépendances OAuth facultatives :

```sh
python -m pip install -r requirements-drive-auth.txt
python -m scripts.drive_onboard --client-config /chemin/prive/client.json --credentials /chemin/prive/drive_credentials.json --owner-email COMPTE_GOOGLE
```

L'assistant ouvre le navigateur du même PC, utilise PKCE et une redirection
loopback locale avec un délai de 5 minutes. Les adresses d'autorisation et
de jeton doivent être celles de Google. Il vérifie le renouvellement réel,
l'identité attendue et le quota avant d'enregistrer les secrets hors Git.
Sans `--apply-test`, aucun fichier distant n'est créé. Conserver le fichier
privé et le protéger aussi par les ACL de Windows.

Après consentement, l'essai d'écriture se fait sans redemander OAuth :

```sh
python -m scripts.drive_onboard --credentials /chemin/prive/drive_credentials.json --owner-email COMPTE_GOOGLE --apply-test
```

Il crée/retrouve les dossiers privés, téléverse un seul ZIP synthétique
dédupliqué, relit tous les octets, restaure l'entrée et vérifie son identité
avec l'original. Le rapport console contient le quota, l'identifiant du
coffre, le reçu et la vérification de restauration, jamais les jetons.
Un échec d'upload n'efface pas les identifiants déjà vérifiés.
Pas d'activation de service permanent; les valeurs privées et le
`root_id` devront ensuite être configurés dans le gestionnaire de secrets
du runtime CPK5 conformément à la section précédente.

Pour un client externe en statut Testing, le jeton Drive expire après
sept jours. Vérifier l'état dans Google Auth Platform / Audience avant
d'automatiser; le passage en production doit respecter les exigences
Google pour ce projet. Aucun contournement du consentement ni engagement
payant. Le parcours Desktop n'est pas le flux OAuth d'une application Android.

## Exécution manuelle du pilote

### 1. Capture PMU / export D1

Les scripts existants restent la collecte et le journal opérationnel. Après une capture brute :
```sh
python -m scripts.pmu_capture_day --date YYYY-MM-DD --mode pre --category trot_attele --max-races 30 --output artifacts/pre.json
python -m scripts.drive_storage pack --category raw --input artifacts/pre.json --outbox drive-outbox
```

Pour archiver des lignes D1 déjà accessibles, préparer un JSON **liste** de références exactes retournées par `sporting_pipeline list` (max 100 références par export). Le lecteur est GET-only et utilise `CPK5_ARCHIVE_URL`, `CPK5_ARCHIVE_READ_TOKEN` (ou jeton historique autorisé). Le fichier de sortie doit être neuf.
```sh
python -m scripts.drive_storage export-d1 --references artifacts/refs.json --output artifacts/d1-export.json
python -m scripts.drive_storage pack --category raw --input artifacts/d1-export.json --outbox drive-outbox
```

Pour la cohérence du journal et la sauvegarde des mesures :
```sh
python -m scripts.drive_storage pack --category sqlite --input pilot.sqlite3 --outbox drive-outbox
python -m scripts.sporting_pipeline report --db pilot.sqlite3 > artifacts/report.json
python -m scripts.drive_storage pack --category reports --input artifacts/report.json --outbox drive-outbox
```

### 2. Synchronisation vérifiée

```sh
# Plan local, aucune requête Google :
python -m scripts.drive_storage sync --outbox drive-outbox
# Exécution explicite, compte et budget vérifiés, 20 fichiers max par appel :
python -m scripts.drive_storage sync --outbox drive-outbox --apply --max-files 20
# Audit de fichiers déjà vérifiés, par lots :
python -m scripts.drive_storage sync --outbox drive-outbox --apply --reverify --max-files 20 --offset 0
```

Le client crée de nouveaux fichiers uniquement, ou retrouve un fichier de même hash dans la bonne catégorie et vérifie son contenu distant; pas de partage, suppression, mise à jour ni écrasement. Le reçu local `drive-outbox/.receipts/` signale quels fichiers ont été vérifiés au moment du transfert. Les prochains lots sautent ces fichiers si le hash local et la racine concordent. Il ne prouve pas une disponibilité distante actuelle; auditer avec `--reverify`. Retenir aussi des reçus/empreintes indépendamment du coffre pour les restaurations. En cas d'erreur, rapport des confirmations précédentes et arrêt, source conservée. Aucun workflow automatisé n'est activé; après test OAuth et restauration réelle, planifier ce batch dans un runtime persistant à accès limité, en série, avec alertes d'échec/quota.

### 3. Restauration

```sh
python -m scripts.drive_storage list --category sqlite
python -m scripts.drive_storage restore --category sqlite --file-id IDENTIFIANT --sha256 EMPREINTE_VERIFIEE --output nouveau-pilot.sqlite3
# Depuis une copie ZIP locale :
python -m scripts.drive_storage restore-local --archive fichier.zip --sha256 EMPREINTE_VERIFIEE --output nouveau-pilot.sqlite3
```

Une restauration exige l'empreinte du ZIP attendue depuis un reçu indépendant, l'identité de compte et de dossier, contrôle du hash distant/interne et vérification de la structure ou cohérence SQLite, et n'écrase jamais un fichier existant. Vérifier le journal restauré avec `sporting_pipeline report --db nouveau-pilot.sqlite3` avant une bascule manuelle. Sauvegarder également les reçus/hashes hors Drive; le stockage n'est pas WORM contre un administrateur ou une perte de compte.

### 4. Rejeu à partir d'archives sans D1 disponible

Après restauration de l'export JSON D1 (pas une capture brute sans reçu), un manifest JSON liste les courses, chacune contenant les clés `programme`, `pre`, `after`, `result`. Pour chacune, préciser `capture_file` (chemin JSON restauré), `capture_sha256` (SHA-256 de l'entrée dans le manifeste ZIP, pas SHA-256 du ZIP) et `snapshot_id` (ID D1 original).
```sh
python -m scripts.sporting_pipeline replay-archive --manifest artifacts/replay-drive.json
```
Le replay hors ligne contrôle les empreintes et les dates originelles du reçu et utilise uniquement le modèle musique sans modifier le journal ni le posterior. Il est historique, pas une preuve prospective. La route `freeze` continue d'exiger la lecture D1 réelle, la marge pré-départ, le journal et les preuves sportives.

## Critères de mise en service (non franchis)

- Consentement Google du propriétaire, quota effectivement libre et compte vérifié.
- Initialiser le dossier privé, upload de test avec read-back et restauration réelle.
- Capturer avant départ et archiver à temps dans D1, puis exporter vers Drive; vérifier les reçus et les archives après redémarrage du runtime persistant.
- Planifier avec concurrence 1, quotas, surveillance et politique de rétention explicite. Ne supprimer ni D1 ni sources locales avant validation de la restauration et approbation séparée.
- Entraînement préquentiel puis validation chronologique sur données réelles; la sauvegarde ne rend pas le modèle performant en elle-même.

Documentation officielle : [Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), [uploads](https://developers.google.com/workspace/drive/api/guides/manage-uploads), [OAuth offline](https://developers.google.com/identity/protocols/oauth2/web-server), [stockage Google partagé](https://support.google.com/drive/answer/9312312).

## Pilote de synchronisation autonome D1 → Drive

Le 29/12/2026, OAuth Desktop **mode Personnel** a été autorisé sur Windows :
identité et quota vérifiés, huit dossiers privés, un ZIP synthétique de
524 octets envoyé et restauré intégralement. Contrôle indépendant du fichier
et de l'empreinte SHA-256 dans Drive. Le fichier de secrets reste sur le PC.
Aucun upload de données PMU réelles par le moteur distant n'est revendiqué.

Le nouveau pilote n'exige ni disque persistant ni PC allumé pour ses archives
D1. Une archive individuelle immuable contient un snapshot réel et son reçu
d'origine. Un marqueur applicatif (date, identifiant D1, SHA de sa référence)
est écrit en même temps que le ZIP, après contrôle intégral de la source.
Chaque nouvelle écriture est relue intégralement. Le passage suivant inventorie
Drive dans le dossier RAW privé; si l'identité D1 et le SHA calculé par Google
concordent, il saute l'archive déjà présente, y compris après interruption.
Ce contrôle de métadonnées ne constitue pas une nouvelle lecture intégrale.
Si le SHA Google manque, le fichier doit être restauré et vérifié.
`--reverify` relit systématiquement les archives de la journée.
Un conflit est signalé, jamais écrasé. Un ZIP historique non marqué peut être
dédupliqué par son hash, mais ne bénéficie pas de cette indexation; pas de
migration des anciens fichiers ni de modification de leurs métadonnées.

```sh
python -m scripts.drive_archive_day --date 2026-12-25
python -m scripts.drive_archive_day --date 2026-12-25 --apply --max-new 12
python -m scripts.drive_archive_day --date 2026-12-25 --apply --reverify
```

La première commande n'appelle aucun réseau. L'option apply exige les secrets
Drive, l'identifiant du coffre et le jeton D1 GET-only (jamais le jeton d'ingestion).
L'inventaire interroge les trois catégories D1 avec pagination d'identifiant
stable, bornée à 12 pages par défaut; le Worker ancien reste compatible si
chaque catégorie retourne moins de 100 lignes. Une page saturée sans pagination
ou un budget épuisé est signalé sans prétendre à une couverture complète. Les
insertions concurrentes peuvent n'être détectées qu'au prochain inventaire.
Un statut COMPLETE porte sur les références découvertes, pas sur l'intégralité
des courses PMU ni sur des captures pré-départ valides. Les nombres de reports,
conflits et archives orphelines sont distincts.

### Exécution hébergée, pas encore activée

Le dépôt est public; les runners Linux standard GitHub-hosted sont annoncés
gratuits pour les dépôts publics
([documentation GitHub](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
Aucun runner payant, aucun cache/artéfact de données privées, aucun jeton dans
les logs, aucun abonnement. Le workflow préparé est sérialisé, limité à
15 minutes et strictement bloqué en écriture hors main ou si
`CPK5_DRIVE_SYNC_ENABLED` n'est pas explicitement true. Il peut être lancé à
sec sans secrets. En mode actif il revisiterait les sept dernières dates
sportives, deux fois par jour, avec un maximum de huit références nouvelles
à tenter par date et par passage. Au-delà de la fenêtre de sept jours un
rattrapage daté reste nécessaire : ce n'est pas encore une garantie de
rattrapage illimité. Les lignes sources non disponibles restent dans D1.
Pour une date fortement chargée, relancer la même date jusqu'à disparition
du statut DEFERRED_BUDGET. Les conflits récurrents requièrent un adaptateur
ou une stratégie durable de quarantaine; pas d'élimination artificielle.

Avant activation : configurer un environnement GitHub dédié
`cpk5-drive-archive`, limiter ses branches à main, fournir les secrets depuis
le PC par un mécanisme sécurisé (pas de chat), confirmer le jeton D1 en lecture
seule et faire un premier essai borné. Le déploiement du Worker paginé reste
à vérifier. Ne pas basculer la visibilité du dépôt ni modifier la facturation.
La sauvegarde autonome des journaux SQLite et de la file France Galop est
un chantier séparé : ce pilote ne recrée pas de journal prospectif perdu.

### Provisionnement confidentiel depuis le PC

L'assistant local `scripts.drive_provision_github` prépare l'importation sans
montrer le contenu du JSON ni passer les secrets en arguments de processus.
Il n'installe aucun service, ne crée pas d'environnement GitHub, ne change
aucun droit et n'active jamais le workflow. Le contrôle à sec n'appelle ni
GitHub ni Google. Sur Windows, il retrouve par défaut les fichiers privés
`%LOCALAPPDATA%/CPK5/OAuth/drive_credentials.json` et `test_receipt.json`.

Exigences avant envoi : GitHub CLI officiel authentifié sur le PC, environnement
`cpk5-drive-archive` précréé avec **seule branche autorisée main**, variable
repository `CPK5_DRIVE_SYNC_ENABLED=false`, reçu du test local réel et
autorisation Drive toujours valide. Le transfert de valeurs utilise l'entrée
standard de `gh secret set --env` (chiffrement par GitHub CLI) ; aucun dump
des commandes ou des valeurs. Les noms seuls sont vérifiés après l'envoi.
Refus de remplacer un secret existant sans option de rotation explicite.

```sh
python -m scripts.drive_provision_github
python -m scripts.drive_provision_github --apply
```

Le premier appel valide le résultat local, le deuxième requiert le PC et une
autorisation explicite pour envoyer les cinq valeurs Drive vers l'environnement
dédié. Aucun envoi n'a été fait depuis ChatGPT. Le jeton de lecture D1 doit
être provisionné indépendamment; pas de jeton d'ingestion dans ce job.
