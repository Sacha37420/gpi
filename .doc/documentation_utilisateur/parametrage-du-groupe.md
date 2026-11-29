# Paramétrer un groupe

<!-- pour: admin -->

*Page réservée aux administrateurs (rôle ADMIN).*

La page *Admin › Dev › Paramétrer le groupe*, intitulée « Paramétrage du groupe », réunit les
quatre réglages d'affichage d'un groupe :

1. la **carte d'identité du bâtiment** (le contenu de la fiche bâtiment) ;
2. le **tableau de bord statistique** (le contenu de la page Statistiques du parc) ;
3. la **page carte géographique** (cartes, données affichées, bulles, déplacement, LCZ) ;
4. le **masquage des champs déjà renseignés** dans le formulaire et le tableau.

Ces réglages ne touchent pas aux données : ils décident de ce que les membres du groupe voient
et de la façon dont ils le voient.

> [!IMPORTANT]
> **Qui peut enregistrer ?** Le menu ne montre cette page qu'aux administrateurs. Un
> GESTIONNAIRE peut l'ouvrir par son adresse, mais **l'enregistrement de chacun des quatre
> blocs est refusé par le serveur sans le rôle ADMIN**. Un gestionnaire qui souhaite faire
> évoluer la fiche ou le tableau de bord le demande donc à un administrateur.

---

## Avant de commencer

1. Choisissez le groupe dans le bloc « Sélection » en haut de page : **un seul sélecteur pour
   les quatre blocs**. Sans groupe, la page le rappelle.
2. Choisissez aussi une méthode : certains éditeurs ne proposent les colonnes disponibles
   qu'une fois la méthode choisie.
3. Les boutons du sommaire font défiler la page jusqu'au bloc voulu. Les quatre blocs restent
   chargés : passer de l'un à l'autre ne perd rien de ce qui n'est pas encore enregistré.
   « Replier » et « Déplier » masquent ou montrent un bloc.
4. **Chaque bloc s'enregistre séparément**, par son propre bouton (« Sauvegarder » ou
   « Enregistrer »).

L'**assistant IA** de la page (panneau de droite) peut lire le gabarit affiché, répondre à vos
questions et préparer des modifications : voir [Assistants IA](assistants-ia.md).

---

## 1. Carte d'identité du bâtiment

Bloc « Template de carte d'identité ».

L'éditeur comporte trois zones :

- **à gauche**, la liste des **éléments** (monter, descendre, supprimer), les boutons
  **« Ajouter un élément »** et les **propriétés de la carte** : largeur maximale, nombre de
  colonnes de la grille, espacement, marge intérieure, couleur de fond, arrondi ;
- **au centre**, les propriétés de l'élément sélectionné, en onglet « Propriétés » ou « JSON
  brut » ; chaque élément a une position (colonne de départ, colonnes occupées, ordre) ;
- **à droite**, un **« Aperçu (données fictives) »**.

Les éléments de base :

| Élément | Réglages principaux |
|---|---|
| 📝 Bloc HTML | Un contenu HTML avec des champs de substitution entre doubles accolades, chacun relié à un champ (identifiants, établissement, usage, adresse, commune, gestionnaire, année de construction, occupants, surface, ou toute colonne) et à une valeur de repli. |
| 🖼️ Image | Le champ source (par exemple la photo), le texte alternatif, la hauteur, l'ajustement. |
| 📊 Radar chart | Titre, hauteur, plage, axes automatiques (selon un motif de noms : NOTE, COTATION…) ou choisis colonne par colonne, transformations des libellés, zones de fond colorées, traces « réel » et « potentiel », légende, grille, bouton d'export en image. |
| 💡 Conseils | Titre, colonnes de conseil (automatique : celles qui commencent par « conseil »). |
| ⚠️ Alertes | Titre, colonnes d'alerte (automatique : celles qui commencent par « alerte »). |

### Les éléments de module

Sous **« Résultats des modules métier »**, neuf éléments affichent les résultats des modules
Performances réelles et Bilan thermique : « PR — Tableau des relevés », « PR — Contrôle
qualité », « PR — Gains », « PR — Degrés-heures », « BT — Besoins, DH et T max », « BT — Flux
par paroi », « BT — Météo », « BT — Environnement, enveloppe », « BT — Température du sol ».
Ce qu'ils montrent est décrit dans [Fiche et tableau de bord](fiche-et-tableau-de-bord.md).

> [!IMPORTANT]
> **Poser un élément de module ouvre un accès.** Il ouvre la lecture du module à **tous les
> membres du groupe, sur tous les bâtiments du parc**, même à ceux qui n'ont pas accès au
> module lui-même (le Bilan thermique est réservé aux administrateurs). Seuls les blocs
> affichés s'ouvrent : les pages, les calculs et les réglages des modules restent fermés.
> **Retirer l'élément referme l'accès.** Une confirmation le rappelle à chaque ajout.

Quelques réglages à manier avec soin :

- **Relevés bruts** (« PR — Tableau des relevés ») : ils pèsent des mégaoctets là où les
  totaux mensuels tiennent en quelques kilo-octets. Au-delà d'une borne fixée par le serveur,
  seuls les totaux mensuels sont transmis, et la fiche le dit.
- **Année « derniere »** (« PR — Gains ») : suit le parc sans qu'il faille retoucher le
  gabarit chaque année.
- **« Montrer la mention « résultat périmé » »** (« BT — Besoins ») : la décocher fait afficher
  des chiffres plausibles mais faux sans rien pour s'en douter ; l'éditeur l'avertit.
- **« Montrer l'échelle de couleur »** (« BT — Flux par paroi ») : sans échelle, une paroi
  rouge ne dit pas si elle perd 5 ou 200 kWh/m².
- **Vue « Environnement »** (« BT — Environnement, enveloppe ») : la scène pèse des centaines de
  kilo-octets par bâtiment ; elle n'est transmise que si un élément la demande.

### Enregistrer

- **« Sauvegarder »** enregistre le gabarit du groupe. Les avertissements du serveur s'affichent
  sous l'éditeur : ils ne bloquent pas, mais signalent souvent un réglage involontaire. Les
  erreurs, elles, empêchent l'enregistrement.
- **« Réinitialiser »** remet le gabarit par défaut dans l'éditeur, après confirmation (il
  faut ensuite sauvegarder).
- **« Voir JSON complet »** permet de lire ou de coller un gabarit entier.

---

## 2. Tableau de bord statistique

Bloc « Template de tableau de bord statistique ». Même organisation que la carte d'identité :
liste des éléments, ajout, propriétés, aperçu, « JSON complet », « Réinitialiser »,
« Sauvegarder ».

Éléments de base : « 📊 Radar global », « 📦 Box charts », « 🥧 Camemberts », « 📈 Distribution »,
« 📋 Tableau stats », « 📝 HTML libre ». Pour chacun, on choisit les indicateurs (automatique
ou liste), les populations montrées (parc entier, sélection mots-clés, sélection indicateurs)
et la présentation.

Le panneau **« Paramètres — Kind N »** restreint, méthode par méthode, la liste des indicateurs
numériques utilisés par le tableau de bord.

Éléments de module : « PR — Récapitulatif du contrôle qualité », « PR — Distribution des
gains », « PR — Distribution des degrés-heures », « BT — Distribution des indicateurs météo ».
Mêmes conséquences d'accès que sur la fiche. Ils portent sur la population des **deux
filtres** : sans filtre numérique posé, ils n'affichent rien et le disent.

> [!TIP]
> Les besoins, degrés-heures et températures maximales du Bilan thermique n'ont pas d'élément
> propre : ce sont des colonnes du parc (« BT … »). Montrez-les avec « Tableau stats »,
> « Box charts » ou « Distribution », comme n'importe quelle colonne. Évitez les catégories
> (notes de 1 à 4) sur ces valeurs en kWh ou en °C·h.

---

## 3. Page carte géographique

Bloc « Page carte géographique », avec ses boutons **« Enregistrer »** et « Réinitialiser » (la
réinitialisation conserve les règles des fonds et les données affichées).

### Sommaire de la liste des cartes

La liste de la page carte montre **une carte par règle**, plus les LCZ si elles sont
activées. Ici, on range ces cartes en **catégories** (ordre, nom, cartes cochées). Les cartes
qu'aucune catégorie ne cite restent accessibles sous le **« Libellé du groupe de repli »** :
elles ne disparaissent jamais de la liste.

### Cartes et règles des fonds

Une **règle** fait d'un fond une carte de la liste, sous son nom. Pour chaque règle :

1. « Nom de la carte dans la liste » ;
2. « Fond » : un fichier importé ou une couche WFS ;
3. « Attribut de la carte » : la propriété du fond qui colore la carte ;
4. « Donnée d'entrée écrite (facultative) » : si elle est renseignée, le bouton « Appliquer »
   de la page carte lit l'attribut sous chaque bâtiment, le traduit par la **correspondance des
   valeurs**, et l'écrit dans cette donnée — sur l'enregistrement actuel comme sur le
   potentiel. Sans donnée, la carte ne fait qu'afficher.
5. « Correspondance des valeurs » (valeur lue, nombre d'objets, valeur écrite, couleur) et
   « Représentation ». « Recalculer les correspondances proposées » repart de la proposition
   automatique : les corrections faites à la main sur la règle sont alors perdues.

**Règles par défaut — communes à tous les groupes.** Elles apparaissent dans la liste de chaque
groupe, sauf si le groupe a sa propre règle de même clé ou les a retirées. Pour chacune :
« Retirer pour ce groupe » / « Rétablir pour ce groupe » (enregistré avec le paramétrage),
« Personnaliser pour ce groupe », et **« Supprimer des règles par défaut »**, qui vaut pour
**tous les groupes**. Une règle du groupe ne devient règle par défaut que par « Ajouter aux
règles par défaut ».

### Données affichées sur les bâtiments

Ce bloc règle la liste des données proposées pour colorer les points des bâtiments :

- les **catégories**, dans l'ordre de la liste (« Proposer la liste d'avant » reprend les
  indicateurs « cotation », « note » et « quote ») ;
- les **données affichables de ce groupe** : libellé, catégorie, couleurs (seuils de la
  méthode ou échelle propre) ;
- le **catalogue des méthodes du groupe**, où « Afficher » ajoute une donnée ;
- les **valeurs par défaut, communes à tous les groupes**.

### Sources importées et flux WFS — communs à toute l'instance

> [!CAUTION]
> **Attention : ces deux blocs valent pour tous les groupes de la plateforme.**

- **Sources importées.** « Importer un fichier GeoJSON » crée une source. Un fichier importé
  n'apparaît sur la page carte qu'à travers les règles qu'on lui donne. Une source peut se
  compléter **par lots** (un département à la fois, par exemple) : réimporter un lot le
  remplace, une fois tous ses paquets arrivés, sans toucher aux autres. « Supprimer un lot » et
  « Supprimer » (la source entière) sont définitifs ; une source supprimée disparaît pour tous
  les groupes, et les règles qui la lisent restent, sans effet.
- **Flux WFS.** Indiquez l'« Adresse du service » (Géorisques par défaut), cliquez sur « Lire
  les couches du service », cochez les couches voulues puis « Ajouter N couche(s) aux fonds ».
  Une couche n'est ajoutable que si le service le permet. « Retirer » enlève un fond WFS de la
  page carte de tous les groupes, avec ses règles par défaut.

### Bulles, déplacement, LCZ

- **« Bulle au clic »** : la fiche qui s'ouvre au clic sur un bâtiment, avec des champs à
  insérer. **« Bulle au survol »** (facultative, « Afficher une infobulle au survol ») : un
  résumé court ; au-delà de 400 caractères, le serveur avertit. Un aperçu sur un bâtiment
  d'exemple montre les deux.
- **« Déplacement des points »** : « Autoriser le déplacement » permet à un CONTRIBUTEUR de
  déplacer un bâtiment à la souris (position enregistrée comme une saisie manuelle, bâtiment
  potentiel déplacé avec lui) ; « Demander une confirmation avant d'enregistrer » ajoute une
  confirmation.
- **« LCZ du Cerema »** : « Afficher les LCZ du Cerema » ajoute à la liste les zones
  climatiques locales, lues sur le service de tuiles du Cerema ; le bloc règle l'adresse du
  service et les **« Coefficients de calcul des LCZ »** utilisés par « Appliquer ».

---

## 4. Masquage des champs déjà renseignés

Bloc « Masquage des champs déjà renseignés ». Pour chaque **origine de valeur**, on choisit ce
que le formulaire de saisie (et le tableau de données) font d'un champ **déjà rempli** :

| État | Effet |
|---|---|
| Visible | Le champ s'affiche, modifiable. C'est le réglage par défaut pour toutes les origines. |
| Lecture seule | Le champ s'affiche avec sa valeur et sa provenance, mais ne se modifie pas. |
| Caché | Le champ ne s'affiche pas. |

Origines réglables : « Saisie à la main », « Lue par l'IA dans un document », « Lue dans une
cartographie », « Venue d'un classeur importé », « Enrichissement automatique », « Projetée par
le Bilan thermique », « Projetée par les Performances réelles », « Origine inconnue ».

> [!NOTE]
> **À savoir**
>
> - Un champ **vide reste toujours visible** : c'est celui qui reste à remplir.
> - Dans le formulaire, un bouton permet toujours de **tout réafficher** : masquer n'est pas
>   supprimer.

> [!WARNING]
> - « Origine inconnue » regroupe tout ce qui a été écrit avant que l'application n'enregistre
>   l'origine des valeurs : sur un parc ancien, c'est l'essentiel du parc. La cacher viderait
>   le formulaire.
> - Cacher la « Saisie à la main » empêcherait un agent de corriger sa propre saisie.

> [!TIP]
> - « Lecture seule » convient bien aux valeurs lues par l'IA : on peut les contester sans les
>   écraser par distraction.

« Enregistrer » applique le réglage ; « Tout afficher » remet toutes les origines à
« Visible » (après confirmation).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
