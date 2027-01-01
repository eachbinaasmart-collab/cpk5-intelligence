# CPK5 — cible Quinté+ exclusive (2027-01-01)

Objectif : sélectionner cinq chevaux sur des Quinté+ officiels, toutes
disciplines, indépendamment des cotes. Aucune mise, aucune promesse de gain
ou de réussite certaine. Les courses ordinaires ne sont que des auxiliaires.

## Règles de développement

1. Base cible : identité PMU explicite `paris.typePari`, partants, conditions,
   historiques disponibles avant départ et résultats officiels vérifiés.
2. Séparer strictement les courses ordinaires (apprentissage auxiliaire,
   diagnostics du lecteur qualitatif) des indicateurs de réussite Quinté+.
3. Préflight musical par partant avant chaque gel ; recherche officielle
   par identifiant/date en cas de lacune ; abstention si incomplet.
   Gel D1 avant départ, jamais de réécriture a posteriori.
4. Apprendre séparément le départ, placement, rythme, abri, efforts, incidents,
   accélération, proximité à l'arrivée ; aucune donnée inventée.
5. Deux annotations indépendantes à l'aveugle, taxonomie métier versionnée,
   arbitrage et référence approuvée ; précision, rappel et F1 stricts par
   événement. Les événements manqués comptent comme faux négatifs.
6. Effets classe, parcours, ferrure, position, incidents distincts, avec
   incertitude et contrôle de disponibilité ; pas de cotes dans RIC.
7. Calibration sur au moins 30 Quinté+ authentifiés, par discipline/version,
   puis bloc prospectif d'au moins 60 nouveaux Quinté+ authentifiés,
   chronologiquement indépendants, même calibrateur. Comparateurs uniforme
   et musical, Brier, distribution 0 à 5 chevaux trouvés, 3/5, 4/5, 5/5,
   ordre, couverture sur programmes et abstentions. Aucun résultat
   synthétique ne satisfait ce jalon.
8. Revue des preuves, échecs et blocages avant fusion/promotion. PR #26
   reste expérimentale ; tests informatiques ≠ preuve sportive.

## Corpus qualitatif réservé

Programme PMU interrogé directement le 2027-01-01. Le plan versionné
conserve les types de paris et les SHA-256 des réponses d'origine, pas
les commentaires privés, cotes ou autres données brutes.

| Course | Population | Commentaires réservés |
|---|---|---:|
| 2026-12-31 R1C6 Salvanhac | Quinté+ officiel | 15 |
| 2026-12-12 R1C8 Ariste Hémard | Ordinaire (Super Pick 5, pas Quinté+) | 15 |
| 2027-01-02 R1C4 Nozay | Candidat Quinté+ officiel, course à venir | Non disponible |

Aucune note ni métrique V5 de validation n'est disponible. Les deux
premières courses restent réservées (pas de réutilisation pour entraîner
la grammaire). Nozay est un candidat d'extension, pas une annotation,
un résultat, ni un exemple déjà admis. Vérifier après course la totalité
du roster et les empreintes de commentaires indépendamment du lecteur ;
exclure ce candidat s'il a servi au développement de la grammaire.
Réserver d'autres Quinté+ entiers et diversifier les disciplines.
Le plan modifié est épinglé ; l'empreinte de référence approuvée reste null.
Le scoring ne mélange jamais les populations, même après approbation :
les métriques de premier niveau sont exclusivement Quinté+, avec un
objet séparé `auxiliary_ordinary`. Un corpus qualitatif élargi ne remplace
jamais le bloc prospectif de prédictions sportives.

## Tableau d'avancement

| Chantier | Preuve / état | Suite |
|---|---|---|
| D1 gel/règlement | Run 53168370817 : PASS 4/4 le 01/01 | Répéter sur nouveaux Quinté+ |
| Couverture MUSIC | 01/01 abstention réelle MISSING_MUSIC ; préflight 02/01 annoncé 18/18 | Recontrôler avant gel, historiques officiels |
| Population qualitative | 15 cible + 15 auxiliaires ; statuts PMU vérifiés | Compléter corpus cible, annotation indépendante |
| Taxonomie | 61 couples métier ; événements non lus = FN | Validation à l'aveugle et arbitrage |
| Effets sportifs/RIC | Modules expérimentaux ; RIC_FULL abstention réelle | Apprendre effets et comparer modules |
| Calibration prospective | Minimum 30 + 60 prévu, pas de bloc suffisant attesté | Accumulation de vrais Quinté+ |
| Arrivées groupées | Indicateurs de chronométrage en recherche | Calibrer sur historique, tester hors échantillon |
| Confidentialité | Aucun commentaire ou prévision privée publié par cette correction | Conserver privés les fichiers d'annotation |

La réussite d'un cycle technique, d'une CI ou du lecteur qualitatif ne
constitue pas une validation de performance sportive.
