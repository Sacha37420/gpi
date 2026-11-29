# Prendre en main pyabcd

Cette page vaut pour tous les utilisateurs, quel que soit leur profil. Elle décrit ce que
l'on retrouve sur presque tous les écrans : la page d'accueil et le choix des sections, le
menu, le sélecteur « Sélection », la notion de bâtiment *potentiel*, les marqueurs qui disent
d'où vient chaque valeur, la page « Accès refusé » et vos paramètres personnels.

Ce que chacun a le droit de faire dépend de ses rôles : voir [Profils et droits](profils/README.md).

---

## 1. L'accueil et « Mes sections »

L'application s'ouvre sur la page d'**Accueil**. Elle est consultable sans être connecté.

En haut de page, le nom de l'application est composé des sections que vous avez retenues :
« ABCD » pour la section Bâtiments, « ABCD · Performances réelles » si vous ajoutez les
performances réelles, etc. Un badge rappelle la version (« POC · v… »).

### Choisir ses sections

Le bloc **« Mes sections »** propose trois sections, à cocher ou décocher d'un clic :

| Section | Ce qu'elle contient | Proposée à |
|---|---|---|
| **Bâtiments** | Tableau de données, carte, fiche bâtiment et statistiques du parc | tous |
| **Performances réelles** | Relevés des capteurs, contrôle qualité, analyse de performance et degrés-heures | tous |
| **Bilan thermique** | Environnement 3D, enveloppe, météo horaire et calcul du bilan | rôle ADMIN seulement |

1. Cochez les sections dont vous avez besoin.
2. Cliquez sur **« Accéder à l'application »**. Si vous n'êtes pas connecté, la connexion vous
   est demandée.
3. Vous arrivez sur la page d'entrée de la première section retenue :
   - Bâtiments : « Tableau de données » ;
   - Performances réelles : « Consulter les relevés » ;
   - Bilan thermique : « Calcul et résultats ».

Sous ce bloc, la page d'accueil présente chaque section retenue avec ses raccourcis et un
court texte explicatif.

> [!IMPORTANT]
> **À savoir**
>
> - **Par défaut, seule la section Bâtiments est retenue.** Le menu « Performances réelles »
>   n'apparaît qu'une fois cette section cochée.
> - Le choix est **enregistré dans votre navigateur**, pas dans votre compte. Sur un autre
>   poste, dans un autre navigateur ou en navigation privée, vous retrouvez le réglage par
>   défaut.
> - Les sections règlent un **affichage**, pas des droits. Décocher une section ne retire
>   aucun droit ; la cocher n'en donne aucun.
> - Si vous décochez tout, le menu n'affiche plus que l'Accueil : la page vous le signale
>   (« Aucune section retenue : le menu latéral n'affichera que l'accueil. »).
> - La section Bilan thermique n'apparaît pas sans le rôle ADMIN, même si elle avait été
>   cochée auparavant. Votre choix est conservé et reprend effet si le rôle vous est attribué.

Pour modifier vos sections plus tard, revenez à l'Accueil (premier lien du menu).

---

## 2. Le menu latéral

Le menu n'affiche que ce que vos sections et vos rôles ouvrent. Une entrée absente signifie
soit que sa section n'est pas cochée, soit qu'il vous manque le rôle nécessaire. Un groupe
d'entrées dont aucune n'est visible est masqué en entier.

| Menu | Entrées | Rôle nécessaire pour voir l'entrée |
|---|---|---|
| Accueil | — | aucun |
| **Bâtiments** | Tableau de données · Carte · Fiche bâtiment pour le groupe · Statistiques du parc | aucun |
| | Formulaire bâtiment | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| Bâtiments › **Usage avancé** | Collecte via API | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| | Résumé des colonnes select | ANALYSTE, GESTIONNAIRE ou ADMIN |
| | Importer des bâtiments | GESTIONNAIRE ou ADMIN |
| Bâtiments › Usage avancé › **Édition** | Champs de données · Indicateurs calculés · Méthodes de calcul · Formules de calcul · Dérivation des valeurs · Conseils — inventaire · Conseils — règles d'affichage | ADMIN |
| **Performances réelles** | Consulter les relevés · Analyse performance · Degrés-heures · Aide | aucun |
| | Import capteurs · Contrôle qualité · Météo — DJU / DJF | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| **Bilan thermique** | Environnement · Bâtiment · Météo · Calcul et résultats · Carte du site · Parc (orchestration) · Aide | ADMIN |
| **Admin** | Gestion des groupes · Gestion des rôles · Bilan thermique (réglages) | ADMIN |
| Admin › **Dev** | Paramétrer le groupe · Tâches asynchrones | ADMIN |

> [!NOTE]
> Les captures d'écran de cette documentation datent de septembre 2026 et montrent l'ancien
> menu latéral : les chemins de menu écrits dans le texte font foi.

En haut à droite de l'écran, le menu de votre profil donne accès à **« Mes paramètres »**
(voir § 7) et à la déconnexion (« Logout »).

**Anciens liens et favoris.** Les adresses de l'ancienne organisation restent valables : elles
sont redirigées vers la page actuelle, en conservant les filtres qu'elles portaient. Les
anciennes pages « Modifier la fiche d'identité du groupe » et « Modifier le tableau de bord du
groupe » mènent désormais à « Paramétrer le groupe ».

---

## 3. Le sélecteur « Sélection »

La plupart des pages commencent par le même bloc **« Sélection »**. Il fixe le parc et la
méthode sur lesquels porte toute la page : si un écran semble vide ou incomplet, vérifiez
d'abord ce bloc.

### Parc de travail et méthode

- **« Parc de travail »** : le groupe, c'est-à-dire le patrimoine d'une collectivité (ou d'une
  partie de collectivité). Vous ne voyez que les parcs dont vous êtes membre.
- **« Méthodes d'évaluation »** : une méthode de calcul (Évaluation Canicule, Évaluation
  Carbone…) ou **« Toutes les méthodes de calcul »**. Certaines actions exigent une méthode
  précise : l'export Excel avancé, l'export des fiches, le modèle Excel d'import.
- Sous les deux listes, le nombre de **bâtiments correspondants** à la sélection et aux filtres
  (affiché « ≥ 100 000 » au-delà).

Deux messages peuvent apparaître :

- « Vous n'êtes membre d'aucun parc. Un administrateur peut vous y ajouter depuis « Gestion
  des groupes ». »
- « La liste des parcs n'a pas pu être chargée. Rechargez la page pour réessayer. »

### Bâtiments, potentiels, ou les deux

Trois boutons radio choisissent les enregistrements pris en compte : **« Bâtiments
uniquement »**, **« Bâtiments + potentiels »**, **« Potentiels uniquement »**. Sur certaines
pages (fiche bâtiment, formulaire, performances réelles…), ce choix est grisé. Voir § 4 pour
la notion de potentiel.

### « Filtres »

Le repli **« Filtres »** propose les champs les plus courants, quand la méthode les contient :
Commune, Adresse, Nom établissement, Id_Site, Id_Batiment, Id_Section, Etat d'utilisation,
Usage. Un badge indique le nombre de filtres actifs.

- **Champ texte** : tapez votre recherche (« Rechercher... »), puis appuyez sur Entrée ou
  quittez le champ.
- **Champ à liste de valeurs** : toutes les cases sont cochées au départ. **Décocher une valeur
  écarte les bâtiments qui la portent.** Le bouton « ⇄ Inverser » inverse la sélection.

### « Filtres avancés »

Le repli **« Filtres avancés »** contient les autres champs texte et à liste, puis un tableau
**« Filtres numériques »** : pour chaque champ numérique, une borne « Min » et une borne
« Max ». Un badge « Entrée » ou « Calculé » dit s'il s'agit d'une donnée saisie ou d'un
indicateur calculé. Le bouton ✕ retire le filtre d'un champ.

Dans les statistiques du parc, les filtres par mots-clés (texte et listes) forment la
**« Sélection mots-clés »** et les bornes numériques la **« Sélection indicateurs »** (voir
[Fiche et tableau de bord](fiche-et-tableau-de-bord.md)).

### « Exporter »

Le repli **« Exporter »** regroupe les sorties de fichiers. Selon la page, on y trouve :

| Bouton | Ce qu'il fait | Condition |
|---|---|---|
| « Exporter en CSV », « Exporter en XLSX », « Exporter en GeoJSON » | Exporte les données du parc de travail | — |
| « Export Excel avancé » | Télécharge le modèle Excel structuré de la méthode sélectionnée | une méthode précise doit être choisie |
| « Générer les clés d'accès (CSV) » / « (Excel) » | Génère une clé d'accès par bâtiment du parc et télécharge un fichier contenant les liens (voir [Référent de site](profils/06-referent-de-site.md)) | rôle GESTIONNAIRE ou ADMIN |
| « Formulaire offline (bâtiment existant) » / « (nouveau bâtiment) » | Produit un formulaire HTML à remplir hors ligne | page « Formulaire bâtiment » seulement |
| « Exporter toutes les fiches (HTML) » / « (PDF) » | Télécharge une fiche par bâtiment correspondant aux filtres | page « Fiche bâtiment » seulement |

---

## 4. Bâtiment réel et bâtiment *potentiel*

Un bâtiment peut avoir un **jumeau potentiel** : un second enregistrement, portant les mêmes
identifiants, qui décrit le bâtiment **après les améliorations envisagées**. Toute la
comparaison « avant / après » de l'application repose sur lui :

- sur la fiche bâtiment, le radar « Analyse comparative — Réel vs Potentiel » superpose les
  notes des deux enregistrements, et les alertes indiquent « État actuel » puis « → Après
  améliorations » ;
- les fiches de conseil qui ressortent aussi pour le potentiel sont rangées sous « Conseils
  non applicables à priori » : l'action y est déjà prise en compte ;
- le formulaire bâtiment affiche, à côté de chaque champ, la valeur « Potentielle » quand un
  enregistrement potentiel existe ;
- appliquer une carte ou déplacer un point sur la carte modifie aussi le potentiel.

Sans jumeau potentiel, la fiche le dit : « Comparaison impossible : ce bâtiment n'a pas de
jumeau potentiel. »

---

## 5. Ce que disent les cases du tableau et du formulaire

Une valeur peut avoir été saisie par un agent, lue dans un document, importée, calculée ou
recopiée depuis un autre module. Le tableau de données le dit par des **marqueurs** : un mot
et une icône, jamais une simple couleur. Cliquer sur un marqueur déplie l'explication
complète.

### La nature de la valeur

| Mot affiché | Signification |
|---|---|
| saisi | Valeur déclarée par le parc. |
| repli | Le parc ne l'a pas déclarée : la méthode a utilisé sa valeur de repli. |
| réécrit | Le parc l'a déclarée, la méthode l'a traduite avant de calculer. |
| calculé | Valeur calculée par la méthode : elle ne se déclare pas. |
| projeté | Valeur recopiée depuis un autre module (Bilan thermique, Performances réelles). |
| rien | Ni saisie, ni repli : il n'y a rien. |
| sourcée | Valeur d'origine connue autre qu'une saisie à la main (document, import, cartographie, enrichissement…) : l'explication dépliée dit laquelle. |
| origine inconnue | Valeur écrite avant que l'application n'enregistre l'origine des valeurs. |

Quand une case est vide, un **mot remplace le nombre** pour éviter toute confusion avec un
zéro : « rien saisi », « rien », « rien, après repli » ou « jamais calculé » (la méthode n'a pas
tourné pour cet enregistrement — ce n'est pas une erreur).

Une case vide peut aussi montrer une **suggestion** grisée, précédée d'une ampoule et d'un mot
qui dit d'où elle vient : « saisie », « indicateur », « défaut », « projection » ou « absente ».

### L'origine de la valeur

Dépliée, l'explication indique l'origine : « Saisie à la main », « Lue dans un document
déposé », « Lue dans une cartographie, à la position du bâtiment », « Venue d'un classeur
importé », « Renseignée par un enrichissement automatique », « Projetée par le Bilan
thermique », « Projetée par les Performances réelles ».

### Pourquoi une case est grisée

| Mot affiché | Raison |
|---|---|
| calculé | Valeur calculée par la méthode : elle ne se saisit pas. |
| réservée | Colonne remplie par un module (Bilan thermique ou Performances réelles) : elle est projetée, jamais saisie. |
| lecture seule | Protégée par le réglage du groupe, d'après l'origine de la valeur : elle se lit et se conteste, elle ne s'écrase pas. |
| rôle manquant | La saisie demande le rôle CONTRIBUTEUR. |
| enregistrement | Enregistrement en cours. |

### Calcul en échec et valeurs masquées

- Un badge **« calcul en échec »** marque une valeur que la méthode n'a pas pu calculer ; un
  badge **« cause possible »** marque les saisies dont elle dépend, à vérifier en premier.
- Le groupe peut **masquer** les champs déjà renseignés selon l'origine de leur valeur (voir
  [Paramétrage du groupe](parametrage-du-groupe.md)). La case porte alors la mention
  « masquée », et un bandeau en haut du tableau compte les valeurs masquées de la page.
  Masquer n'est pas supprimer.

---

## 6. La page « Accès refusé »

Si vous ouvrez une page pour laquelle il vous manque un rôle (par un lien, un favori ou en
tapant l'adresse), l'application affiche **« Accès refusé »** : « Votre compte n'a pas le rôle
nécessaire pour ouvrir cette page. Un administrateur peut vous l'attribuer depuis « Gestion des
rôles ». » La page demandée est rappelée, avec un bouton « Retour à l'accueil ».

Si votre profil n'a pas pu être chargé, la page s'intitule **« Profil indisponible »** et
propose « Réessayer » : rechargez la page ; si le problème persiste, le service est peut-être
indisponible.

---

## 7. « Mes paramètres » : votre clé Albert

Plusieurs fonctions de l'application font appel à **Albert**, le service d'IA de l'État
(DINUM) : lecture de documents, pré-complétion lors de l'enrichissement, explication des
erreurs, assistants latéraux. Par défaut, ces appels passent par la clé Albert commune de
l'application.

La page **« Mes paramètres »** (menu du profil, en haut à droite) permet d'utiliser **votre
propre clé** : vos appels sont alors décomptés de votre budget.

1. Saisissez la clé dans « Votre clé d'API Albert ».
2. Cliquez sur **« Utiliser cette clé »**. Albert la vérifie avant qu'elle soit retenue.
3. Le badge passe à **« Clé personnelle »** et la page rappelle la fin de la clé utilisée.

Ensuite, « Remplacer » change la clé et **« Retirer ma clé »** la supprime de ce navigateur
(une confirmation est demandée).

> [!CAUTION]
> **À savoir**
>
> - La clé reste **dans ce navigateur** : le serveur ne la conserve pas. Elle est gardée en
>   clair, pour votre compte, même après la déconnexion. **Sur un poste partagé, retirez-la
>   avant de partir.**
> - Si Albert refuse votre clé, vos appels d'IA échouent : la clé de l'application ne reprend
>   la main que si vous retirez la vôtre.

> [!NOTE]
> - L'administrateur de la plateforme peut désactiver les clés personnelles. La page l'indique
>   (« Clés personnelles désactivées ») et vos appels passent alors par la clé de
>   l'application.
> - Les messages d'erreur d'IA renvoient vers cette page quand la clé est en cause (clé
>   refusée, compte expiré, budget épuisé).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
