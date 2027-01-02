# CPK5 Android natif — mode opératoire recherche 0.1.0

> Guide historique du premier lot. Pour la version 0.2.0 et les deux APK distincts, voir [consultation officielle](android-native-consultation-v1.md).

**Tickets :** #41, #42. **Statut :** incrément hors ligne sur fixtures fictives ; aucun moteur sportif intégré, aucune validation RIC_FULL ou certification. Ce document accompagne exclusivement l'arborescence `android-native/` et n'annonce pas la livraison finale.

## Choix techniques et isolation

- Application Android native Java + Android SDK (Activity, ScrollView, TextView, Button, AlertDialog), sans WebView, PWA ni raccourci. Le choix Java réduit le nombre de plugins et dépendances nécessaires au premier build ; une migration Kotlin/Compose pourra rester interne à l'interface, sans modification du contrat de données.
- Application ID `fr.cpk5.research`, version 0.1.0-recherche, Android 8.0/API 26 minimum, compile/target API 35. Projet Gradle séparé du backend.
- `RaceRepository` sépare la source de la présentation. `DemoRepository` ne charge que les deux ressources JSON fictives livrées avec l'APK. `RaceJson` et `RaceSnapshot` appliquent les invariants versionnés ; aucune pondération, déduction de cote ou sélection calculée sur le mobile.
- Aucun secret/API D1/Worker, aucune permission réseau, aucune sauvegarde Android, aucune écriture de données réelles sur disque. Les captures et partages d'écran sont désactivés par `FLAG_SECURE` ; cette option vise la confidentialité, sans prétendre résister à un appareil compromis.
- Le dépôt étant public, les deux fixtures portent des dates historiques volontairement fictives et des noms « Exemple ». Les ordres et candidats sont des exemples d'interface et ne se rapportent à aucune course, aucun cheval ni aucune probabilité réelle.

## Installer les outils et reproduire

Prérequis gratuits : JDK 17, Gradle 8.9 (distribution officielle ou Android Studio), Android SDK Platform 35 et Build Tools 35.0.0 ; SDK Platform Tools pour ADB. Accès réseau nécessaire pour télécharger les dépendances publiques Google/Maven/Gradle. Installer les outils depuis leurs canaux officiels et accepter les licences SDK ; configurer `ANDROID_HOME` ou un `android-native/local.properties` local non commité.

Depuis une copie de la **branche de l'incrément** :

```sh
python -m pip install jsonschema==4.23.0
python -m unittest discover -s android-native/tests -v
cd android-native
gradle --version
gradle --no-daemon :app:testDebugUnitTest :app:assembleDebug
"$ANDROID_HOME/build-tools/35.0.0/apksigner" verify --verbose app/build/outputs/apk/debug/app-debug.apk
adb devices
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Le debug APK est signé par la clé de test Android générée localement ; ce n'est pas la clé release. Le projet n'embarque aucune clé. Le workflow `Android native research` compile et teste la PR sur GitHub Actions ; son artefact debug ne doit contenir que l'application et les deux fixtures fictives. Ne télécharger un APK que depuis une exécution réussie et vérifier le SHA-256 du journal de cette exécution. Aucun APK réel n'est promis avant disponibilité de cette preuve. L'artefact de recherche expire après trois jours.

Une mise à jour avec `adb install -r` exige la même signature et un versionCode compatible ; une clé debug régénérée provoquera potentiellement `INSTALL_FAILED_UPDATE_INCOMPATIBLE`. Ne désinstaller qu'après sauvegarde autorisée (le prototype ne conserve aucun historique privé). Le test de désinstallation utilise `adb uninstall fr.cpk5.research`.

### Contrôle manuel sur Android (à exécuter, pas encore attesté)

1. Installer et ouvrir : bandeau permanent « DÉMONSTRATION FICTIVE », sans connexion.
2. Choisir la course fictive du 01/01/2000 : sept lignes en ordre de rang fictif, toutes avec explications et facteurs manquants ; aucune P5 réelle.
3. Ouvrir « Vérifier l'aperçu fictif » : cinq exemples au maximum ; annuler puis confirmer la vérification simulée ; aucun envoi ni paiement.
4. Revenir puis ouvrir la course fictive du 02/01/2000 : sept partants en ordre de numéro, abstention et motif, aucun rang/P5/candidat/aperçu.
5. Vérifier l'historique de démonstration, le retour Android, la rotation, le défilement et une police système agrandie. Vérifier TalkBack sur les boutons, les titres et les lignes. Vérifier en mode avion.
6. Réouvrir après arrêt, mettre à jour avec le même certificat puis désinstaller. Documenter OS/appareil/version, résultat par étape, sans capture ou donnée privée sur GitHub.

Le PC sert ici à compiler et tester. La recette sur appareil/émulateur et l'accessibilité n'ont pas encore été exécutées ; le test Android CI n'est pas une recette appareil.

## Contrat mobile v1 — proposition à faire approuver par Dot / #43

Schéma : `android-native/contract/race-v1.schema.json`. Type racine `RaceSnapshot`, transport indépendant. Le client ne décide pas de l'état sportif ; la donnée doit provenir d'une projection privée du résultat versionné.

Routes **proposées**, non implémentées/deployées dans ce lot :

- `GET /api/mobile/v1/races?date=YYYY-MM-DD` : index de courses accessibles (à formaliser).
- `GET /api/mobile/v1/races/{race_id}` : projection lecture seule du roster complet et justification/facteurs manquants.
- `GET /api/mobile/v1/history` : index paginé d'artefacts immuables (à formaliser).

Le client exige tous les champs structurants. Les ajouts non utilisés peuvent être ignorés en v1 ; un changement incompatible doit recevoir une nouvelle version. Les états sont distincts :

| Mode / état | Affichage autorisé par le contrat |
|---|---|
| DEMO / RANKED | Rangs fictifs, sans P5 ni provenance réelle ; uniquement aperçu de simulation. |
| DEMO / ABSTAIN | Roster fictif, motif, aucun rang ni P5 ni candidat. |
| RESEARCH / ABSTAIN | Roster avec manques, motif, aucun rang ni P5 ni candidat. |
| VALIDATED / RANKED | Rang complet, P5 en [0,1], version, gel et provenance vérifiés ; **non activé par cette application**. |
| VALIDATED / ABSTAIN | Roster et motif, aucun rang ni P5 ni candidat. |

Le schéma vérifie les types et les règles conditionnelles ; le domaine Java impose également égalité du nombre de partants, numéros uniques, rangs complets contigus, candidats appartenant au roster, non dupliqués et ordonnés. Une incohérence ou version inconnue échoue sans résultat partiel. `provenance_verified` n'est **pas** une preuve cryptographique : le backend devra authentifier et revalider l'artefact gelé avant de produire cette projection. Cette exigence reste un gate bloquant pour un client connecté.

## Intégration, accès privé et cache : lots suivants

- Aligner DTO/règles sur les contrats #43 et le moteur réellement intégré, sans import du moteur dans Android ni impact sur les gels existants. Définir la provenance signée/vérifiée, l'identité de course et la révision immuable ; ne pas confondre legacy V1, recherche et moteur RIC_FULL.
- Implémenter une API HTTPS privée lecture seule et une authentification utilisateur à jeton limité, expirant et révocable ; vérifier autorisation à chaque ressource, empêcher les redirections vers un autre hôte. Aucun secret permanent dans APK, logs, code ou artefacts publics.
- Implémenter cache privé chiffré (clé non exportable Android Keystore, stockage interne, sans backup), version et horodatage visibles, suppression à la déconnexion, contrôle d'intégrité et politique de cache en cas d'expiration/révocation. Ce lot ne stocke que des ressources publiques fictives ; le cache et l'authentification réels restent à réaliser.
- Gérer états chargement, erreur, expiration, réseau indisponible et cache périmé sans inventer de valeur ou reprendre une sélection non vérifiée.
- Le futur brouillon de ticket ne contiendra que les candidats explicitement fournis par un artefact autorisé ; confirmation **personnelle** et aucune soumission, mise, paiement ni redirection vers un prestataire depuis ce lot. Une abstention supprime le brouillon.
- Prévoir clé release privée hors dépôt, signature reproductible, vérification du certificat, mise à jour préservant données locales, tests sur appareil réel. Aucun déploiement, fusion ou Play Store sans revue et décision.

## Incidents et maintenance

- Gradle/SDK/JDK absents : vérifier `gradle --version`, `java -version`, `ANDROID_HOME` et SDK 35 ; utiliser la CI sans secrets comme preuve de build si le poste n'a pas le SDK.
- Contrat invalide : l'application affiche une erreur et aucun classement. Reproduire uniquement avec une fixture fictive, relever version et SHA.
- Si la CI échoue, publier dans #41/#42 le message exact et le lien, sans secret, puis solliciter Dot selon le protocole #31.
- Ne pas qualifier cet APK recherche de produit final ; conserver ce document avec la version et les preuves de tests. La validation sportive relève du chantier #40 séparé.

