# [UX — Designer interface] Transmission Dev2 · #47 / #53

Audit statique de #46 à 7b47b1dcbed10601bf29726584fb44fe71c3331e. Les cinq contrôles GitHub réussis concernent cette base. Aucun verdict appareil. Priorité à la consultation Android initiale. FAQ et personnalisation peuvent suivre séparément. Aucun besoin d’activer des fonctions prédictives.

## Ce qui existe

- MainActivity.java 31–49, 81–157. Le lanceur ouvre une démo hors ligne, y compris en variante consultation. Une erreur de chargement des exemples coupe aussi l’accès au bouton officiel. Découpler les accès. En consultation, placer « Consulter le Quinté+ officiel » avant une entrée secondaire « Découvrir avec des exemples fictifs ». L’historique de démo change le titre mais reprend la même liste. Aucun gel authentifié. Conserver la simulation dans la démo seule.
- ConsultationActivity.java 38–105. Adresse, date Paris et accès privé, chargement, indisponibilité générique, expiration, rejet de contrat, abstention motivée, effectif Vigie, Atlas dépliable, NP séparés et couverture. Source, champ et disponibilité lisibles si fournis. Codes techniques et boutons répétés. Afficher d’abord phase, fraîcheur et motif puis « Ordre du programme », partants et NP. Un seul niveau de détails à la demande, sans animation automatique ni couleur de performance.
- MainActivity 20–24, 175–193. Fond #F3F6F5, carte blanche, bouton #08766A. Consultation 109 impose #142B28 sur fond hérité. Pas de sélecteur commun. Atelier indépendant a deux modes de lecture, import et export SAF, choix système/clair/sombre, familles et curseur 0–359 enregistrés. Le dialogue montre les degrés sans aperçu complet ni réinitialisation. Aucun de ces ajouts ne prouve leur intégration à #46.
- Référence [recette v0.2.1](https://github.com/eachbinaasmart-collab/cpk5-intelligence/issues/47#issuecomment-8306657993). SHA256 tokens attendu c0fe5ace0214c4ed089fc8a2aa1d385c3b7769164d74b87a21f59abf97473850. Fichier canonique non identifié dans les sources examinées, conformité binaire non attestée.

## Recette Android à exécuter depuis l’icône

Chaque ligne est NON TESTÉE sur appareil. Employer un environnement privé avec jeux synthétiques puis un import autorisé distinct. Consigner variante, SHA, empreinte APK, API, dimensions, cas, PASS/FAIL/NON TESTÉ et écart. Garder les preuves sensibles privées.

| Cas | Action | Attendu |
|---|---|---|
| A1 | Lancer demoDebug puis consultationDebug, ouvrir la consultation officielle, saisir une date impossible, simuler refus réseau puis retenter | Démo clairement isolée, erreur annoncée, aucune ancienne fiche présentée comme actuelle, accès secret absent au retour |
| A2 | Charger les cinq contextes (attelé volte, attelé autostart, plat, haies, steeple) puis départ inconnu et contexte inconnu, inclure NP, puis une course ordinaire | Quinté+ officiel seul en cible. NP nommés hors base. Tous les actifs en ordre programme en abstention, sans rang prédictif, P5, candidat ni ticket. Course ordinaire exclue de la cible |
| A3 | Laisser expirer au premier plan puis revenir après verrouillage, décaler l’heure locale | Données périmées masquées, relance explicite. Instant.now et reprise locale ne prouvent pas l’heure serveur. Hors ligne afficher « Heure non vérifiée », aucun aperçu |
| A4 | Même jour et fuseau, consulter à 09 h pour gel à 10 h, à 15 h pour départ à 14 h 15 avec PRE, à 14 h 20 pour résultat disponible à 14 h 55 | Respectivement aucun FROZEN, aucun aperçu, aucun POST. Vérifier aussi au retour arrière et après rotation. Si heure attestée et résultat disponible, séparer bilan et gel immuable. #46 reste en abstention |
| A5 | Atelier ou futur import, ouvrir via sélecteur système un JSON versionné puis tronqué, doublonné, mauvaise date, source absente ou NP incohérent | Contrôler identité, version, effectif, qualité, horodatages. Refuser sans remplacement du dernier cache autorisé. Marquer « Archive importée » et date, jamais « direct ». Hors parcours réseau #46 |
| B1 | TalkBack, balayer du titre au dernier NP, ouvrir puis fermer deux Atlas | Associer chaque libellé à son champ, annoncer chargement et erreur une fois. « Atlas, partant numéro X, réduit/développé ». Focus conservé sur déclencheur, contenu fermé ignoré. Actuellement simple bascule de visibilité lignes 88–97 |
| B2 | Largeur 320 dp, police 200 %, clavier affiché, paysage puis portrait dans Atlas | Aucun texte critique coupé, boutons multilignes, dernière action accessible. Conserver route, date, panneau et position sans sauvegarder le secret. Main sauvegarde index et historique, consultation désactive la sauvegarde des champs et détruit le résultat. Si accès perdu, proposer reconnexion |
| B3 | Mesurer chaque zone active avec inspecteur, y compris retour, sélecteurs, curseur et dialogues | Au moins 48 × 48 dp sans chevauchement. Minimum vertical explicite en démo seulement parmi les deux activités #46. Remplacer marges en pixels de consultation par dp |
| B4 | Parcourir 9 familles puis chaque degré en clair et sombre, basculer le système, annuler, enregistrer, tuer et rouvrir, réinitialiser | Aperçu carte, action, focus et avertissement. Annuler restaure, enregistrer persiste, reset revient au système et accent par défaut. Libellé et symbole fixes pour alerte, manque, abstention et NP. Texte ≥4,5 et graphiques utiles ≥3 sur fond rendu, y compris focus |

## Atlas et FAQ Learning

ConsultationData ne distingue que valeurs observées et manques dans les cellules examinées. Pour le nouveau DTO Dev3, lire séparément l’applicabilité et la présence d’une valeur. Ne jamais traduire un null en zéro.

1. **Bilan couverture · FAQ-12 « Que faire si le facteur est absent ? »** Injecter cinq cellules pour un même facteur. Parmi trois cas applicables, deux valeurs sont observées dont un zéro et une valeur manque. Ajouter un cas sans objet (N/A) et un cas d’applicabilité inconnue. Attendre « 2/3 applicables renseignés · 1 valeur manquante parmi les applicables · 1 sans objet · 1 applicabilité inconnue ». Les deux derniers cas restent hors dénominateur et séparés entre eux. Vérifier le détail, le motif, la source et l’heure. Si le cas inconnu devient applicable sans valeur, attendre 2/4. S’il devient sans objet, attendre 2/3 et deux sans objet. Si tous sont sans objet, afficher « Sans objet ». Si aucun cas applicable n’est confirmé et qu’il reste des inconnus, afficher « Applicabilité à vérifier » avec les effectifs séparés. Aucun pourcentage dans ces deux derniers états.
   - Contrôler les champs `observed, applicable, unknown_applicability, missing_applicable, not_applicable, total` dans cet ordre. Cas mixte attendu (2, 3, 1, 1, 1, 5). Le nombre applicable regroupe les valeurs observées et les manques applicables. Le total regroupe les applicables, les sans objet et les applicabilités inconnues. Rejeter les partitions incohérentes. Ne pas reclasser les anciens manques sans version explicite.
   - Position autostart sur trois partants. Volté confirmé (0, 0, 0, 0, 3, 3), départ inconnu (0, 0, 3, 0, 0, 3), taux null dans les deux cas. Autostart confirmé (2, 3, 0, 1, 0, 3), afficher 2/3. Afficher les faits communs une fois au niveau course.
2. Depuis un facteur, ouvrir « Comprendre », filtrer les fiches FAQ-01 à FAQ-13 par discipline, facteur et statut, chercher une chaîne absente puis effacer. Retour au même partant. Fiche courte avec question, réponse provisoire, exemple, contre-exemple, contexte, preuve datée, limites, test prévu, version et statut. Séparer invariant de qualité, hypothèse à tester et constat rétrospectif. Aucun effet automatique.
3. FAQ-01 « Les derniers résultats suffisent-ils ? » Deux places identiques peuvent concerner des oppositions différentes. Si le niveau manque, comparaison incertaine. À niveau comparable, vérifier aussi le contexte avant toute conclusion.
4. FAQ-03 « Une marge de gains basse est-elle un bon engagement ? » Elle peut indiquer une opportunité de catégorie, sans garantir la forme. Gains égaux au plafond, zéro observé. Un plancher seul ne définit pas un plafond. Afficher unité et provenance une seule fois. Renvoyer à FAQ-12 pour les absences. Sans plafond prévu, marge sans objet. Plafond prévu mais valeur absente, marge applicable manquante. Conditions non vérifiées, applicabilité inconnue.
5. FAQ-13 « Un concurrent déjà qualifié pour une finale doit-il être pénalisé automatiquement ? » Non. Une qualification acquise ne révèle pas l’objectif du jour. Un concurrent déjà qualifié peut encore gagner une épreuve préparatoire. Afficher la preuve disponible avant la course et distinguer le contre-exemple rétrospectif. Vérifier que la consultation de cette hypothèse ne modifie ni classement ni gel.
6. Contribution depuis la fiche ou la course. Choisir portée, observation ou contre-exemple, source facultative et contexte temporel. Prévisualiser, annuler, enregistrer localement, relire, supprimer. Export SAF séparé après confirmation de la destination privée avec avertissement sur le stockage cloud. Tester annulation, échec et double appui. Aucun envoi implicite, secret, journal public, modification du gel ou entraînement. Exclure les cas réservés de toute suggestion de règle. Afficher « Observation privée, non validée ».

## Mesure reproductible

Copier le bloc dans un fichier et lancer avec Python 3. Calcul indépendant sur couleurs opaques du prototype, sans exécution Java ni inspection de pixels. Les 738 accents passent, minima clair 4,5002 et sombre 4,5011. Blanc sur bouton démo 5,512. Contour démo sur blanc 1,290 et contours Atelier sur surface 1,418 et 1,923. Réserver ces traits à la décoration et utiliser un anneau d’accent contrasté pour le focus.

```python
import colorsys
def lum(hexcode):
    v = [x/255 for x in bytes.fromhex(hexcode)]
    return sum(w*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4)
               for x,w in zip(v,[.2126,.7152,.0722]))
def ratio(a,b):
    x,y=sorted([lum(a),lum(b)])
    return (y+.05)/(x+.05)
for c in '142B28 435B57 08766A 894308 DAE5E1'.split():
    print(c,round(ratio(c,'FFFFFF'),3))
for dark,colors in enumerate(['F8F7F1 FFFEFA E9F0E8 192D28 4E6259 CEDBD1 794000 FFF0D9',
                              '10251F 18382E 23473B F2F7F2 C2D4CB 426359 FFDA9B 493721']):
    bg,surface,var,ink,muted,border,warn,notice=colors.split()
    def minimum(c):
        return min(ratio(c,b) for b in [bg,surface,var])
    assert min(minimum(ink),minimum(muted),ratio(warn,notice))>=4.5
    samples=list(zip([5,28,48,158,179,213,272,331,0],[68,78,76,62,65,70,61,63,0]))
    samples.extend((h,64) for h in range(360))
    values=[]
    for h,s in samples:
        for l in (range(52,101) if dark else range(48,-1,-1)):
            c=bytes(int(255*x+.5) for x in colorsys.hls_to_rgb(h/360,l/100,s/100)).hex()
            if minimum(c)>=4.5:
                values.append(min(minimum(c),max(ratio(c,b) for b in ['FFFFFF','000000'])))
                break
    assert len(values)==369 and min(values)>=4.5
    print(dark,len(values),round(min(values),4),round(ratio(border,surface),3))
```

## Après Android · #52

Rejouer A1–A5 et FAQ sur iPhone et iPad avec VoiceOver, Dynamic Type maximal, cibles de 44 pt minimum, mode sombre, rotation et fenêtre partagée. Vérifier le retour liste/détail et l’annulation du sélecteur Fichiers. Aucun test iOS exécuté.
