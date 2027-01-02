# Lot 1 — données sportives PMU consultables (#32 / #35)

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
