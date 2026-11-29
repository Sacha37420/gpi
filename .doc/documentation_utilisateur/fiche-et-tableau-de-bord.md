# Fiche bâtiment et tableau de bord

<!-- pour: gestionnaire, decideur -->

Deux pages exploitent les indicateurs calculés :

- la **fiche bâtiment** (une carte d'identité par bâtiment) : *Bâtiments › Fiche bâtiment pour
  le groupe* ;
- le **tableau de bord** du parc, qui est la page *Bâtiments › Statistiques du parc*.

Les deux sont consultables par tout membre du parc, sans rôle particulier. Leur contenu est
fixé par le **gabarit du groupe**, que seul un administrateur modifie (voir
[Paramétrage du groupe](parametrage-du-groupe.md)) : deux collectivités peuvent donc voir des
fiches et des tableaux de bord différents.

Avant de commencer, choisissez le parc et la méthode dans le bloc « Sélection » (voir
[Prendre en main](prise-en-main.md), § 3).

---

## 1. La fiche bâtiment

Page *Bâtiments › Fiche bâtiment pour le groupe*, intitulée « Cartes d'identité — Analyse
individuelle v2 ».

![Carte d'identité d'un établissement scolaire : emplacement de la photo, bloc d'identité, alertes détectées et radar comparant le réel et le potentiel.](captures/01-fiche-batiment.png)
*Une carte d'identité avec le gabarit par défaut : la photo, le bloc d'identité, les alertes
(« État actuel ») et le radar « Analyse comparative — Réel vs Potentiel ».*

### Afficher les fiches

1. Choisissez le parc de travail et la méthode d'évaluation. Posez éventuellement des filtres
   pour restreindre la liste des bâtiments.
2. Le panneau rappelle le parc, la méthode, les **« Notes détectées »** et les filtres actifs.
3. Cliquez sur **« Lancer l'analyse »**. Une barre de progression suit le chargement.
4. Un **« Résumé »** donne le nombre de bâtiments analysés, avec et sans potentiel.
5. Les **« Cartes d'identité »** s'affichent, une par bâtiment.

« Effacer les résultats » vide seulement l'affichage : rien n'est supprimé.

### Ce qu'une fiche peut contenir

Le gabarit du groupe choisit les blocs. Le gabarit par défaut montre :

- un **bloc d'identité** : établissement, usage, adresse, commune, gestionnaire, année de
  construction, occupants, surface (« Non renseigné » quand la valeur manque) ;
- une **photo** (« Pas de photo » à défaut) ;
- les **alertes** : « État actuel », puis « → Après améliorations » quand le potentiel en
  porte ;
- le radar **« Analyse comparative — Réel vs Potentiel »** des notes et cotations. Sous le
  graphique, la fiche nomme les **critères non évalués**, absents du graphique : une note
  manquante n'est jamais dessinée comme une bonne note ;
- les **conseils** : des fiches de conseil (titre, thématique, description, rubriques).

Sur les conseils :

- les fiches qui ressortent aussi pour le jumeau potentiel sont rangées sous **« Conseils non
  applicables à priori »** (repli à déplier) : l'action y est probablement déjà prise en
  compte ;
- sans jumeau potentiel, la fiche l'écrit : « Comparaison impossible : ce bâtiment n'a pas de
  jumeau potentiel » ; aucune fiche n'a alors pu être écartée ;
- le badge **« condition toujours vraie »** signale une fiche qui sort pour tous les bâtiments
  du parc : ce n'est pas une recommandation propre à ce bâtiment.

### Les blocs de module (Performances réelles et Bilan thermique)

Un administrateur peut ajouter à la fiche des **blocs de module**. Ils n'affichent pas des
colonnes du parc mais les résultats des modules Performances réelles (PR) et Bilan thermique
(BT) pour le bâtiment.

| Bloc | Ce qu'il montre |
|---|---|
| PR — Tableau des relevés | La courbe des relevés des compteurs du bâtiment (totaux mensuels ou relevés bruts) et leur tableau. Si le tableau est tronqué, ce sont les lignes **les plus anciennes** qui sont masquées, et la fiche le dit. |
| PR — Contrôle qualité | Pour chaque vérification, le nombre de résultats valides et d'échecs, avec les messages d'échec si demandé. |
| PR — Gains | Consommation réelle, théorique et gain, en tableau ou en graphique ; au choix, les DJU et DJF qui ont servi au calcul et les indicateurs de qualité du modèle (R², CV(RMSE), NMBE). |
| PR — Degrés-heures | Les degrés-heures mesurés sur les sondes intérieures, en tuiles, tableau ou graphique ; au choix, les sondes écartées par le contrôle qualité et pourquoi. |
| BT — Besoins, DH et T max | Besoins de chauffage et de refroidissement, degrés-heures au-dessus de 26 et 28 °C, températures maximales ; au choix, le bilan de l'air par poste. |
| BT — Flux par paroi | La vue 3D du bâtiment, chaque paroi colorée par la chaleur qui la traverse, avec l'échelle de couleur ; en hiver, en été, ou avec des boutons « Hiver » / « Été ». |
| BT — Météo | Le résumé de la série météo (tuiles) et/ou ses courbes journalières. |
| BT — Environnement, enveloppe | La vue 3D de l'enveloppe, de l'environnement (végétation, terrain, bâtiments voisins), ou des deux ; au choix, les parois colorées par famille. |
| BT — Température du sol | La température du sol par profondeur, le type de sol et, au choix, si la colonne de sol a convergé. |

Comment les lire :

- **« Aucun résultat de ce module pour … »** : le bâtiment n'a pas encore de résultat dans ce
  module. Ce n'est ni une panne, ni un zéro.
- **« Résultat périmé : il ne décrit plus l'état actuel du bâtiment. »** : l'étude de bilan
  thermique a changé depuis le calcul. Les chiffres restent affichés, avec le motif.
- Un indicateur demandé mais absent du résultat est **omis**, jamais affiché à zéro ; la fiche
  le signale.
- R², CV(RMSE) et NMBE décrivent la qualité du **modèle** de calcul, pas celle du bâtiment.
  De même, le bouclage du bilan et la convergence du sol décrivent la qualité du **calcul**.
- « Aucun contrôle qualité n'a encore été lancé sur les capteurs de ce bâtiment. « Non testé »
  n'est pas « valide ». »
- Les vues 3D se chargent à la demande (« Chargement de la vue 3D… »). Un glisser fait tourner
  la vue, la molette zoome.

> [!IMPORTANT]
> **Droits.** Le module Bilan thermique est réservé aux administrateurs, mais un bloc de
> module posé dans la fiche **ouvre la lecture de ces résultats à tous les membres du groupe,
> sur tous les bâtiments du parc**. C'est un choix de l'administrateur qui paramètre le groupe.
> Voir [Profils et droits](profils/README.md).

### Exporter les fiches

Dans le bloc « Sélection », repli « Exporter » :

- **« Exporter toutes les fiches (HTML) »** : une fiche HTML autonome par bâtiment ;
- **« Exporter toutes les fiches (PDF) »** : une fiche PDF par bâtiment.

Chaque fiche est récupérée et téléchargée une par une, pour **tous les bâtiments
correspondant aux filtres**, sans qu'il soit nécessaire d'avoir lancé l'analyse. Les
graphiques (radar, courbes, vues 3D) sont **figés en image** dans les fichiers exportés, et la
mention « Résultat périmé » y figure aussi.

Les boutons restent grisés tant qu'aucun parc n'est choisi, que la méthode ne comporte pas de
notes, ou qu'une analyse est en cours.

Le radar porte aussi, dans sa barre d'outils, un bouton de téléchargement en image, si le
gabarit l'a laissé actif.

### Messages possibles

- « Sélectionnez un groupe dans le sélecteur ci-dessus. » : aucun parc n'est choisi.
- « Ce gabarit de carte d'identité ne décrit aucun élément… » : le gabarit du groupe est vide ;
  un administrateur doit le corriger dans *Admin › Dev › Paramétrer le groupe*.
- Un avertissement en tête des cartes signale que la fiche utilise le gabarit par défaut,
  faute de gabarit propre au groupe.

---

## 2. Le tableau de bord (Statistiques du parc)

Page *Bâtiments › Statistiques du parc*, intitulée « Statistiques du parc — v2 ». Ce tableau
de bord **est** le « tableau de bord du groupe » : il n'existe pas d'autre page de tableau de
bord.

![Statistiques du parc après le lancement de l'analyse : radar des moyennes des cotations du parc, puis tableau du résumé statistique par indicateur.](captures/02-statistiques-parc.png)
*Le tableau de bord après « Lancer l'analyse » : le radar global « Vue d'ensemble — Moyennes
de tous les indicateurs », puis le « Résumé statistique » (valides, exclus, moyenne, médiane,
quartiles, minimum, maximum et répartition).*

### Lancer l'analyse

1. Choisissez le parc et la méthode. Le choix « Bâtiments / potentiels » est actif sur cette
   page.
2. Le panneau liste les **« Indicateurs numériques détectés »**.
3. Posez les filtres utiles (voir ci-dessous).
4. Cliquez sur **« Lancer l'analyse »**.

« Effacer » vide l'affichage. **« Exporter en HTML »** et **« Exporter en PDF »** recalculent
les statistiques pour les filtres en cours, puis téléchargent le tableau de bord ; les
graphiques sont figés en image.

### Trois populations comparées

Les graphiques comparent jusqu'à trois populations, nommées dans les légendes :

| Libellé | Population |
|---|---|
| « Parc entier (N bâtiments, M exclus) » | tous les bâtiments du parc pour la méthode |
| « Sélection mots-clés (N bâtiments) » | les bâtiments retenus par les filtres texte et listes |
| « Sélection indicateurs (N bâtiments) » | les bâtiments retenus par les filtres numériques (*Filtres avancés › Filtres numériques*) |

### Les éléments possibles

Selon le gabarit du groupe :

- **Radar global** : moyenne de chaque indicateur sélectionné ;
- **Box charts** : une boîte à moustaches par indicateur ;
- **Camemberts** : la répartition par catégorie ;
- **Distribution** : un histogramme par indicateur ;
- **Tableau stats** : moyenne, médiane, quartiles, minimum, maximum, nombre de valeurs valides
  et manquantes, catégories ;
- **HTML libre** : un texte de présentation.

Les catégories (très bons, bons, mauvais, très mauvais, incomplets) reposent sur les seuils
1,5 / 2,5 / 3,5. Elles n'ont de sens que pour des **notes de 1 à 4** : appliquées à des kWh ou
à des degrés-heures, elles rangeraient tout le parc dans la même catégorie.

Les résultats du Bilan thermique recopiés dans le parc (colonnes « BT … » : besoins,
degrés-heures, températures maximales) s'affichent comme n'importe quel indicateur.

### Les éléments de module

Quatre éléments lisent directement les modules métier :

| Élément | Ce qu'il montre | Population |
|---|---|---|
| PR — Récapitulatif du contrôle qualité | les échecs par étape de vérification, et ce qui reste fiable | filtre final seulement |
| PR — Distribution des gains | gain (kWh ou %), consommation mesurée ou théorique ; peut écarter, en les comptant à part, les bâtiments dont un compteur échoue au contrôle qualité | filtre final seulement |
| PR — Distribution des degrés-heures | chauffage et/ou refroidissement : sonde la moins sollicitée, moyenne, sonde la plus sollicitée | filtre final seulement |
| BT — Distribution des indicateurs météo | température moyenne, minimale et maximale, ensoleillement global, jours couverts | filtre final, filtre principal ou parc |

> [!WARNING]
> **Piège : posez un filtre numérique.** Le « filtre final » est la population retenue par les
> deux niveaux de filtres. Tant qu'aucun filtre numérique n'est posé, cette population
> n'existe pas : les éléments de module affichent un message d'information au lieu de leurs
> données. Une fois les filtres posés, ils indiquent « Population du filtre final : N
> bâtiment(s) ».

> [!IMPORTANT]
> Comme pour la fiche, poser l'un de ces éléments ouvre la lecture du module à tous les
> membres du groupe.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
