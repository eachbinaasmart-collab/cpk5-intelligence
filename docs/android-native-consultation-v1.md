# Android CPK5 0.2.0 — consultation officielle (recherche, #41/#42)

Ce lot complète le guide 0.1.0. Il ne modifie ni moteur, ni D1, ni gel, ni PR concurrente.
Aucun endpoint de production n'est déployé ; aucune clé ou donnée réelle n'est dans le dépôt/APK.

## Architecture et séparation

- `demoDebug` : APK fictif hors ligne, aucune permission INTERNET.
- `consultationDebug` : APK distinct (`fr.cpk5.research.consultation`), permission INTERNET pour le service HTTPS privé configuré par l'utilisateur. Aucun appel PMU depuis Android. Paramètres de session non enregistrés, jeton renseigné manuellement et effacé du champ au chargement ; pas de cache, de sauvegarde Android, de capture écran ni d'envoi de ticket. Un jeton en mémoire Java n'est pas un secret matériel non exportable.
- `android-native/server/mobile_api.py` : ASGI autonome, **non monté par le backend de production**. Source officielle via le client PMU existant et normalisation #48 épinglée au SHA bb5bc27d59bab63a6f563b7d5a42b37b9428b4af, chargés depuis un checkout séparé ; aucune copie ni fusion de la PR #48. N'utilise pas le projecteur permissif #48. Double vérification date officielle programme/réunion/départ (Europe/Paris), désignation Quinté+ positive unique, URLs + empreinte canonique (pas authentification D1), cohérence des deux dates de collecte (≤2 minutes), fraîcheur ≤5 minutes, compte déclaré et identités/statuts distincts. Ne jamais remplacer une course inconnue par une autre.
- `GET /api/mobile/v1/quinte?date=YYYY-MM-DD` : une consultation par date, deux GET PMU au maximum. Jeton Bearer dédié à la lecture de cette route, refus par défaut si absent/mauvais ; aucune clé D1/Worker/moteur. Réponse no-store ; refus cohérents sans exception privée, limite 1,5 Mo. Auth d'accès ≠ preuves D1 ≠ validation sportive.
- Les états réels de ce lot sont exclusivement RESEARCH/ABSTAIN, provenance_verified=false, sans gel, rank/P5 null, candidats vides. L'ancien mode VALIDATED n'est plus accepté par le schéma ni Java, même si un JSON autodéclare son statut ; aucun comparateur expérimental authentifié n'est encore activé. Le DTO versionné `sporting_facts_v1` / `consultation-1` contient identité/date/source, version, population, contexte, roster actif, registre non-partants nominatif séparé, manques, sources et couverture. Vérifications des deux contrats en Python et validation sémantique Java avant rendu ; pas de classement réel. Les P5 brutes ne sont pas affichées.
- Cinq contextes : plat, haies, steeple-chase, attelé volté, attelé autostart. Si code non reconnu ou départ non établi, afficher INCONNU ou ATTELE_DEPART_INCONNU ; ne déduire ni volté ni terrain. Les 25 champs #48 sont conservés ; 6 slots supplémentaires surface/terrain/météo/handicap/poids/gains carrière. Une prévision météo explicitement déclarée par PMU via `meteo.nebulositeLibelleLong|datePrevision` est étiquetée prévision, jamais mesure ; accès à unité de gains/poids non vérifiée et mappings terrain/surface/handicap non vérifiés restent manquants. Ne pas présenter le texte des conditions comme un effet appris.
- Chaque fait indique source, qualité, champ, date de disponibilité et motif de manque. Source nulle signifie aucune preuve reliée. L'UI liste les partants en ordre documentaire et les NP séparément ; Atlas déplie les preuves, Vigie synthétise couverture et état. Cette séparation fonctionnelle prépare #47 : **aucune intégration visuelle des tokens v0.2 non validés**, pas de palette finale ou d'IA adaptative.
- Hors ligne, 401/503, contrat incohérent, expiration : effacement des résultats ; nouveau chargement explicite. Aucune réutilisation silencieuse d'une capture périmée. Version, phase actuelle/rétrospective/inconnue et heure d'observation restent visibles. Le choix de date historique n'est jamais une preuve pré-gel.

## Recette reproductible (PC)

Prérequis du guide 0.1.0, Python 3.12, deux checkouts séparés. Depuis la branche Dev2, préparer **en lecture seule** un checkout distinct de #48 au SHA exact cité. Installer les dépendances dans un environnement Python local :

```sh
python -m pip install 'fastapi>=0.115,<1' 'uvicorn>=0.30,<1' 'httpx>=0.27,<1' jsonschema==4.23.0
cd android-native
export PYTHONPATH="/chemin/vers/checkout-handoff:$PWD/server"
python -m unittest discover -s tests -v
python server/mobile_api.py --smoke 2027-01-02
gradle --no-daemon :app:testDemoDebugUnitTest :app:testConsultationDebugUnitTest :app:assembleDemoDebug :app:assembleConsultationDebug
```

Le smoke effectue la vraie requête HTTP au service ASGI en mémoire (jeton aléatoire éphémère),
accès source officielle, et ne produit **que des agrégats**. Il ne prouve pas une installation Android ni une preuve D1.
Exécuter sans capture de payload ; ne pas joindre de données individuelles au dépôt ou à CI.

## Recette privée Android/PC à réaliser après revue Dot

1. En environnement privé, définir `CPK5_MOBILE_READ_TOKEN` (aléatoire ASCII, ≥32 caractères, dédié et révocable, hors journal/commande publique/stockage APK). Ne pas réutiliser un secret D1 ni Worker. Démarrer le service avec le même PYTHONPATH : `uvicorn mobile_api:app --host 127.0.0.1 --port 8765 --no-access-log`. Aucun accès extérieur direct sur ce port.
2. L'administrateur doit fournir une origine HTTPS privée autorisée, certificat valide reconnu Android, reverse proxy vers ce service, contrôle d'accès et limitation de débit. Ne pas activer une URL publique Vercel, ne pas exposer le service sans authentification. Ne jamais contourner TLS par HTTP, certificat permissif ou redirection. L'origine et le jeton ne sont **pas fournis** dans le dépôt.
3. Installer `app/build/outputs/apk/consultation/debug/app-consultation-debug.apk` (signature debug vérifiée). Ouvrir Consultation officielle ; entrer l'origine HTTPS sans chemin, date, jeton dédié. Vérifier le roster total, source et facteurs par cheval, NP, couverture, contexte et abstention ; ne partager aucune capture réelle dans GitHub.
4. Tester jeton faux, réseau coupé, date non Quinté+, expiration, rotation, retour, texte agrandi/TalkBack, reprise, mise à jour et désinstallation. La rotation ne restaure pas le jeton ni les données réelles ; il faut consulter à nouveau. Dans l'APK demo, vérifier aucune permission réseau. Recette d'appareil, cache chiffré Keystore, compte utilisateur fin, déploiement privé, release signée et history immuable restent à réaliser.
5. Comparateur de recherche authentifié non calibré et décision validée devront être **deux** états différents, avec preuves distinctes #43 : indépendance du roster officiel, gel antérieur au départ, engagement serveur, empreinte/id de l'artefact, révision du modèle et attestation de validation, définition P5 et raison de sélection. Aucun boolean client ne devra activer la certification. Ce lot maintient une abstention réelle jusqu'à cette recette.

## Résultat du premier contrôle réel local

Consultation par date 02/01/2027, via programme + participants officiels et requête au service privé en mémoire :
18 déclarés, 18 actifs, 0 NP, 31 facteurs exposés, 16 complets ; désignation QUINTE_PLUS, ABSTAIN.
Les valeurs de chevaux, identités, snapshots et clés n'ont pas été conservés. Seuls agrégats publiables.
27 tests Python locaux réussis ; tests Android et CI sont à lier au SHA livré.
Ne pas interpréter 16/31 comme un résultat de prédiction ou une validation du moteur.

