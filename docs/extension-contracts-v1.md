# CPK5 — contrat d'extension V1 (recherche privée)

Ticket #43 : premier incrément d'architecture, indépendant de la production.
Aucun changement au moteur épinglé, au Worker D1, au gel SHADOW, à la calibration
ni aux routes HTTP. Les contrats ne sont pas une preuve d'authenticité : le
lecteur D1 doit toujours vérifier les quatre archives, les identités et les
empreintes avant de construire des objets de recherche.

## Frontières proposées

| Couche | Entrée / sortie | Etat |
|---|---|---|
| Acquisition et vérification | Archives et métadonnées officielles -> adaptateur source | Existants à raccorder |
| Adaptateur de facteurs | `SourceBatchV1` (course, identité et version de l'adaptateur, cellules sourcées) | Contrat |
| Composition | Registre explicite de `FactorSpec` + lots -> `FactorMatrixV1` | Implémenté |
| Moteur/calibration | Matrice privée -> effets appris, incertitude, P5 ou abstention | A implémenter et valider |
| Journal pré-course D1 | Décision figée, engagement serveur et quatre archives | Existant, inchangé |
| Explications et sélection | Décision authentifiée -> classement et justifications versionnés | A raccorder |
| Préparation locale | `ResearchSelectionV1` -> `ManualPreviewV1` | Contrat de recherche pur |
| Android natif | API authentifiée versionnée, aucun secret embarqué | A développer (#41) |

Les identifiants de facteurs sont nommés et versionnés ; les modules ajoutent des
spécifications et lots sans modifier le composeur. Les lots doivent cibler la
même course. Toute observation a une source, son type (D1 pré-course vérifiée,
publique rétrospective, ou fixture synthétique), son empreinte et ses dates
de disponibilité et capture. Le composeur refuse les doublons, types erronés,
facteurs non déclarés et observations postérieures à la coupure. Il complète
seulement les cellules absentes par une absence explicite, jamais par 0.
Le zéro observé reste une valeur distincte.

La provenance de type publique rétrospective n'est jamais une preuve D1
pré-course passée. Le contrat ne certifie pas le contenu d'une source ou sa
classification : seuls des adaptateurs approuvés et des lecteurs authentifiés
peuvent émettre ces contrats. Les fixtures synthétiques restent réservées aux
tests. La population est déclarée explicitement ; la vérification PMU du
Quinté+ demeure obligatoire en amont. Les courses ordinaires ne sont pas
transformées en résultats Quinté+.

Le format JSON est désérialisé par `parse_wire` avec version attendue explicite ;
version absente/inconnue, clé JSON dupliquée ou version incompatible = rejet.
V1 est figée ; un changement incompatible exigera un nouveau contrat et une
migration explicite testée. Aucune migration ni compatibilité V2 n'est encore
livrée.

La préparation d'aperçu ne fait aucun accès réseau, n'accepte ni compte, ni
mise, ni paiement, ni soumission. Elle rejette l'abstention, les doublons et
plus de cinq candidats. Elle ne certifie pas le gel : l'appelant doit
authentifier le SHA avant tout usage réel. Le modèle de recherche ne délivre
aucune décision de production. Le placement de toute mise reste personnel.
Les données privées et aperçus ne sont ni journalisés publiquement ni exposés
par une route dans cet incrément.

## Recette de ce lot

- Extension synthétique par nouveau facteur ET second adaptateur, sans
  changement de composeur ; round-trip JSON et séparation valeur zéro/absence.
- Rejet de course différente, double observation, futur, incohérence de
  provenance, version non reconnue et champ excédentaire.
- Préparation pure sans socket, sans soumission ni donnée financière.
- Suite CI du dépôt sur base main exacte.

## Reste à faire

Raccorder les lecteurs D1 et vérifications de population au contrat, construire
la matrice réelle (#32), définir le contrat de classement/explications et
les modèles de recherche (#39), puis tests de migration, activation/rollback
et API privée avec client Android natif signé. Aucun score sportif acquis.
