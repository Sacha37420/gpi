# Bilan thermique d'un bâtiment

<!-- pour: econome, expert, admin -->

## À quoi sert le module

Le module **Bilan thermique** simule, heure par heure sur une année, le comportement
thermique d'**un bâtiment** du parc dans son environnement réel — bâtiments voisins,
arbres et relief qui lui masquent le soleil. Il complète les indicateurs calculés à partir
des méthodes Excel : là où ceux-ci appliquent une formule à tout le patrimoine, le bilan
thermique décrit finement un bâtiment choisi.

Il rend :

- les **besoins de chaud et de froid**, en kWh et en kWh/m² ;
- les **degrés-heures au-dessus de 26 °C et de 28 °C**, qui disent combien le bâtiment
  surchauffe l'été sans climatisation ;
- le **bilan par poste** (parois, solaire transmis, cadres, ventilation, apports internes) ;
- une **vue 3D** du bâtiment dans son environnement, chaque paroi colorée par la chaleur
  qui la traverse : sortante en hiver, entrante en été ;
- la **température du sol** par profondeur, sur l'année.

Un bâtiment, ici, est un couple **Id Site + Id Batiment** d'un groupe, toutes ses sections
réunies : le module ne travaille jamais à l'échelle de la section.

> [!IMPORTANT]
> **Module réservé aux administrateurs.** Toutes les pages du module — y compris la
> consultation des résultats, la carte du site, l'orchestration du parc et l'aide — ne sont
> ouvertes qu'aux utilisateurs portant le rôle **ADMIN**, membres du groupe concerné. Un
> calcul occupe le serveur pendant des minutes et une seule tâche lourde tourne à la fois
> sur toute la plateforme : c'est un administrateur qui décide d'en lancer. Le menu *Bilan
> thermique* n'apparaît qu'avec ce rôle, une fois la section cochée dans « Mes sections » sur
> la page d'Accueil.
>
> **Les résultats peuvent être lus par les autres membres, de deux façons :**
>
> - une fois calculé, le bilan est **recopié dans le parc** (colonnes « BT … ») et se lit,
>   comme les autres données, dans le **tableau de données**, les **statistiques du parc**, la
>   **fiche bâtiment** si son gabarit affiche ces colonnes, et les méthodes de calcul (voir
>   [Noms réservés](inputs_transversaux/README.md)) ;
> - un administrateur peut poser dans la fiche bâtiment ou le tableau de bord des **éléments
>   de module** (besoins, flux par paroi en 3D, météo, environnement et enveloppe,
>   température du sol) : ce geste **ouvre la lecture de ces résultats à tous les membres du
>   groupe, sur tous les bâtiments du parc** (voir [Fiche et tableau de
>   bord](fiche-et-tableau-de-bord.md) et [Paramétrage du groupe](parametrage-du-groupe.md)).

## Qui s'en sert

| Profil | Usage |
|---|---|
| [Administrateur plateforme](profils/07-administrateur-plateforme.md) | Conduire les études (environnement, enveloppe, météo, calcul), bâtiment par bâtiment ou pour tout le parc |
| [Économe de flux](profils/03-econome-de-flux.md) | Lire les besoins, les déperditions et la surchauffe d'été calculés ; demander un bilan à un administrateur |
| [Expert calcul / auditeur](profils/04-expert-calcul-auditeur.md) | Fournir à l'administrateur les hypothèses d'enveloppe, puis lire et contrôler les résultats repris dans le parc |
| [Décideur](profils/05-decideur.md) | Consulter les résultats repris dans les statistiques et, si le groupe les affiche, dans la fiche bâtiment |

Un économe de flux ou un expert qui conduit lui-même les études doit se voir attribuer le
rôle ADMIN (*Admin › Gestion des rôles*).

## Le parcours en quatre étapes

Chaque page porte en tête le même sélecteur — groupe, site, bâtiment — et le résumé de
l'étude : *Environnement ✓ · Bâtiment ✓ · Météo ✓ · Résultats ✓* (ou « périmés »).
Choisir un bâtiment **ouvre son étude** (la crée la première fois) et la resynchronise
avec la table du groupe.

| Étape | Ce qu'on y fait | Ce que cela périme |
|---|---|---|
| **1. Environnement** | Générer les obstacles dans un rayon de 10 à 250 m autour du point moyen du bâtiment ; vérifier le bâtiment proposé et ses accolés, en ajouter ou en retirer au clic ; valider. Retirer ou restaurer un obstacle. | Générer : le bâtiment validé (à valider de nouveau ; sa configuration est gardée), l'ombrage, les résultats. Valider, retirer ou restaurer : l'ombrage et les résultats. |
| **2. Bâtiment** | Vitrages (pourcentage, part protégée, type) ; murs, toiture et plancher bas pris au catalogue ; ventilation ; capacité thermique et apports internes ; sol et fondations ; maillage du calcul ; surface de référence. Puis, façade par façade : surcharges, fenêtres posées à la main, protections solaires. Appliquer. Voir le détail ci-dessous. | L'ombrage et les résultats. |
| **3. Météo** | Récupérer une année type (PVGIS, par défaut) ou une année réelle (Open-Meteo) ; saisir les consignes de chaud et de froid. | Les résultats. |
| **4. Calcul et résultats** | Lancer le calcul, lire les résultats et la vue 3D. | — |

Une seule tâche lourde (génération, récupération, calcul) tourne à la fois sur toute la
plateforme. Un calcul prend de l'ordre de 25 secondes pour un bâtiment de 1 600
triangles (mesure du 2026-10-06).

La page **Parc (orchestration)** enchaîne ces quatre étapes sur tous les bâtiments d'un
groupe, un bâtiment à la fois, à partir d'un mappage des données du parc vers les
paramètres du bilan ; l'IA peut proposer ce mappage. La page **Carte du site** réunit les
bâtiments étudiés d'un site dans une même vue 3D, avec une seule légende.

La page **Aide** du module (menu *Bilan thermique › Aide*) détaille chaque étape, toutes les
limites du modèle et les sources des données.

## L'étape Bâtiment en détail

La page *Bilan thermique › Bâtiment* ne s'ouvre utilement qu'une fois le bâtiment **validé** à
l'étape Environnement ; sinon elle l'indique (« Aucun bâtiment validé »). Une saisie
précédente est conservée et sera appliquée dès la validation.

Toute modification se fait dans le formulaire puis **« Appliquer la configuration »** (ou
« Appliquer les modifications ») ; « Revenir à la saisie appliquée » annule les changements non
appliqués. Chaque application reconstruit les baies à partir de l'enveloppe et rend l'ombrage
et les résultats à recalculer.

### Parties hors du volume chauffé (appendices)

Les parties trop minces (mur de clôture, refend saillant, acrotère) ou trop basses (muret,
annexe très basse) sont **classées d'office en appendice** : elles ombrent et chauffent, mais
n'échangent pas avec l'air intérieur, et leurs déperditions ne sont pas comptées. La page les
liste et les colore. Si l'une est une pièce réelle, **« Rendre au volume chauffé »** ;
« Reclasser en appendice » revient en arrière. Les seuils de ce classement se règlent dans
*Admin › Bilan thermique (réglages)*.

### Vitrages

Le **pourcentage de vitrage** s'applique à chaque façade exposée, jamais à un mur mitoyen.
Le **vitrage protégé** (part en %) ne reçoit pas de rayonnement direct (protection fixe) :
chaque vitrage reçoit le reste du direct, et tout le diffus.

### Surcharges par façade

Un clic sur une façade dans la vue 3D (ou sur une ligne du tableau) la **désigne**. Le bloc
« Surcharges » permet alors de lui donner ses propres valeurs ; un champ laissé vide garde la
valeur globale, et « Retirer la surcharge » revient au global :

- **mur** : modèle de mur, pourcentage de vitrage, part protégée, type de vitrage ; un mur
  mitoyen ne porte pas de baie, seul son modèle se surcharge ;
- **toiture** : modèle de toiture et absorptance solaire α ; quand elle a été mesurée sur
  l'orthophoto, « Reprendre la mesure » l'utilise ;
- **plancher bas** : modèle de plancher.

### Fenêtres posées à la main

Sur une façade, la case **« fenêtres posées à la main »** remplace le pourcentage par une
disposition explicite : le pourcentage devient un résultat. Le tableau **« Rangées de
fenêtres »** décrit, pour chaque rangée, l'allège, la hauteur, le placement (« réparti » :
fenêtres à intervalles égaux ; « explicite » : bord gauche et largeur de chaque fenêtre) et
le nombre de fenêtres. « Ajouter une rangée », « Partir des baies actuelles », « retirer ».
Une **élévation** de la façade montre le contour réel du mur, la zone où les fenêtres doivent
tenir, la partie enterrée et les baies.

> [!WARNING]
> Une fenêtre hors du cœur du mur, sous la cote d'enterrement ou trop proche d'une autre est
> **refusée** à l'application, et nommée (« rangée 2, fenêtre 3 ») : rien n'est rogné.

### Protections solaires (sur chaque fenêtre)

Sur une façade, on peut poser des **protections solaires** (casquette, joues, lames…) sur
chaque fenêtre, avec leurs dimensions, leur paroi et, au besoin, leur caractère ajouré. Elles
ombrent **selon la hauteur du soleil** — l'été, pas l'hiver —, ce que ne fait pas un
pourcentage protégé, et **le remplacent** sur cette façade. Les valeurs proposées sont des
ordres de grandeur : modifiez-les. Une coupe à travers la première fenêtre montre le résultat.

> [!TIP]
> Si la maille des vitrages est trop grossière pour ces protections, la page le signale et
> donne la maille conseillée : réglez « Maille des vitrages et appendices ».

### Sol et fondations

Type de sol, **dalle sur terre-plein** ou **vide sanitaire** (hauteur, ventilation et muret
périphérique), profondeur enterrée. Le sol est simulé en colonne d'une dimension au droit du
bâtiment ; la profondeur enterrée fait passer le bas des murs exposés en contact avec le sol,
sans baie ni soleil. L'enterrement est uniforme sur tout le périmètre : un terrain en pente ne
se décrit pas.

### Maillage du calcul

**« Maille maximale »** et **« Maille des vitrages et appendices »** : les triangles plus grands
sont subdivisés, ce qui affine l'ombrage et la carte des flux mais allonge le calcul. La maille
des vitrages fait la précision de l'ombre d'une protection sur une fenêtre. Un raffinement qui
dépasserait le **plafond de triangles** (réglage d'administration commun à tous) est refusé à
l'application, avec le compte.

## Lire les résultats

- **Ce sont des besoins, pas des consommations** : l'énergie qu'un thermostat idéal
  devrait apporter à l'air ou lui retirer pour le tenir entre les consignes, sans aucun
  rendement de système, sans eau chaude ni éclairage. Une comparaison avec les
  consommations mesurées (module [Performances réelles](performances-reelles.md)) n'est
  qu'indicative.
- **Deux calculs en un** : le premier chauffe et refroidit (besoins, bilan, vue 3D) ; le
  second chauffe seulement, pour laisser l'été évoluer librement (degrés-heures).
- **Saisons** : hiver du 1ᵉʳ octobre au 30 avril, été du 1ᵉʳ juin au 30 septembre ; mai
  n'appartient à aucune.
- **Degrés-heures** : même calcul (par trapèzes) que la page *Degrés-heures* des
  performances réelles.
- **Ratios par m²** : sur une surface de référence saisie, ou **estimée** (emprise × niveaux
  de 2,8 m) — la page dit laquelle. Saisissez-la dès qu'elle est connue.
- **Vue 3D** : cinq classes de couleur de 0 à une borne qui laisse 98 % de la surface en
  deçà, et une classe « au-delà » ; les valeurs réelles sont écrites sous la légende. Au-delà
  d'un certain nombre de triangles, la vue est allégée et le dit.
- **Indicateur de qualité** : l'erreur de bouclage du bilan doit rester sous 0,1 %.
- **Résultat périmé** : il reste lisible, avec la raison (consignes changées, bâtiment
  reconfiguré…). Relancer le calcul le remet à jour.

## Limites à connaître

Le modèle est **mono-zone** (une seule température d'air), sans ponts thermiques ni
humidité ; le solaire transmis chauffe l'air instantanément ; l'échange extérieur est
constant (22 W/(m²·K), sans vent) ; le sol est simulé en colonne homogène (ni nappe, ni
neige) ; la végétation garde ses feuilles l'hiver ; l'usage (ventilation, apports) est
constant à toute heure ; aucune protection mobile (volet, store) n'est modélisée : une
protection est toujours fixe.

**Vitrage : deux modes de pose, et un taux obtenu qui n'est pas toujours le taux demandé.**
Jusqu'à 60 %, les baies sont des fenêtres types de 1,2 × 1,35 m, une rangée par étage de
2,8 m, élargies puis rehaussées quand la place manque : ce qui ne tient pas est perdu, et le
taux obtenu est inférieur au demandé (≈ 56 % pour 60 % demandés). Au-delà de 60 % — façade
rideau —, une **trame** est calculée pour que la surface vitrée soit **exactement** celle
demandée : des baies identiques réparties en rangées, séparées par des trumeaux et des
bandeaux dont l'épaisseur se déduit du taux. Sur un mur qui n'est pas rectangulaire (pignon,
ressaut), les baies qui ne tiennent pas sont écartées et le taux obtenu redescend. **100 %
n'est jamais atteint** : il faut un cadre opaque autour des baies, sans quoi le mur ne peut
pas être modélisé — un taux trop élevé n'est pas refusé, la trame est posée à son maximum et
le compte rendu l'indique, façade par façade. Pour maîtriser exactement la disposition,
posez les fenêtres à la main.

**Murs mitoyens** : un mur longé par un voisin est traité comme adiabatique (aucun échange,
aucun soleil, aucune baie). **Défaut connu** : il est marqué mitoyen sur toute sa hauteur,
sans comparer la hauteur du voisin. Pour un bâtiment accolé à un voisin plus bas, les
besoins de chaud sont sous-estimés ; la page Calcul affiche la surface mitoyenne.

**Ombrage** : il est précalculé sur une grille de positions du soleil (pas de 15° par défaut,
réglable par un administrateur). Un pas grossier suit mal l'ombre d'une casquette.

**Environnement** : sur le chemin LiDAR HD (quand la plateforme l'autorise et que la zone
est couverte), toitures, arbres et terrain sont mesurés ; sinon, les bâtiments viennent de
la BD TOPO avec des toits plats et des hauteurs d'attribut, et le sol ne réfléchit pas le
soleil.

Le module ne fonctionne qu'en France métropolitaine et en Corse.

## Réglages d'administration

La page *Admin › Bilan thermique (réglages)* s'applique à **tous les groupes et tous les
utilisateurs** :

- **plafond de triangles d'un bâtiment** : protège le serveur ; l'abaisser ne casse rien
  d'existant, mais le prochain calcul d'une enveloppe plus fine est refusé ;
- **grille d'ombrage** (pas de 15°, 10°, 5° ou 2,5°) : un pas fin suit mieux une casquette mais
  multiplie la durée de l'ombrage ; le changement s'applique au prochain calcul de chaque
  étude ;
- **seuils des appendices** (élément mince e_min, partie basse h_min) : ils s'appliquent à la
  prochaine validation de chaque bâtiment, pas aux bâtiments déjà validés.

## Droits

| Ce qui est concerné | Ouvert à |
|---|---|
| Tout le module : Environnement, Bâtiment, Météo, Calcul et résultats, Carte du site, Parc (orchestration), Aide | Administrateurs (rôle **ADMIN**) membres du groupe |
| Lancements : génération de l'environnement, récupération de la météo, calcul, passage du pipeline sur le parc (et son arrêt), proposition de mappage par l'IA | Administrateurs (rôle **ADMIN**) membres du groupe |
| Réglages d'administration (plafond, grille d'ombrage, seuils) | Administrateurs (rôle **ADMIN**) |
| Résultats repris dans le parc (colonnes « BT … » du tableau, des statistiques, des méthodes de calcul et, si le gabarit les affiche, de la fiche bâtiment) | Tout membre du groupe, comme les autres données du parc |
| **Éléments de module** posés dans la fiche bâtiment ou le tableau de bord (besoins, flux par paroi, météo, environnement et enveloppe, température du sol, distribution des indicateurs météo) | **Tout membre du groupe, sur tous les bâtiments du parc**, dès qu'un administrateur pose l'élément ; le retirer referme l'accès |

Ces droits sont vérifiés **par le serveur**, pas seulement par l'interface : un utilisateur
sans le rôle ADMIN est refusé même s'il appelle l'API directement. Être ADMIN ne suffit pas
non plus : il faut être membre du groupe de l'étude. Sans le rôle, la section *Bilan
thermique* n'apparaît ni dans le menu ni sur la page d'accueil, même si elle avait été
cochée auparavant ; le réglage est conservé et reprend effet si le rôle est attribué.

Une étude n'a pas de bouton de suppression : elle disparaît avec les lignes de son bâtiment
ou avec son groupe, et l'écran de suppression dit combien d'études ont été touchées. Si
seules certaines sections d'un bâtiment sont supprimées, l'étude est gardée, marquée « à
revoir », et ses résultats sont périmés.

## Sources des données

Chaque page cite ses sources sous la donnée affichée :

- **IGN**, sous Licence Ouverte Etalab 2.0 : BD TOPO® (bâtiments, végétation), LiDAR HD
  (toitures, arbres, terrain), RGE ALTI® (altitude), orthophotographies (scène, albédo),
  CoSIA (essence des arbres) ;
- **OpenStreetMap** (© les contributeurs, licence ODbL) : bâtiments en repli, arbres isolés ;
- **PVGIS** (© Union européenne, Commission européenne, Centre commun de recherche) :
  année météo type ;
- **Open-Meteo** (CC BY 4.0) : année météo réelle (réanalyse ERA5, Copernicus), et
  altitude en repli (Copernicus DEM).

## Pages concernées

| Page | Route |
|---|---|
| Environnement | `/app/thermal-balance/environment` |
| Bâtiment | `/app/thermal-balance/building` |
| Météo | `/app/thermal-balance/weather` |
| Calcul et résultats | `/app/thermal-balance/run` |
| Carte du site | `/app/thermal-balance/site` |
| Parc (orchestration) | `/app/thermal-balance/parc` |
| Aide (bilan thermique) | `/app/thermal-balance/help` |
| Admin › Bilan thermique (réglages) | `/app/admin/thermal_settings` |

Toutes ces pages sont réservées au rôle ADMIN. Les résultats repris dans le parc se lisent
dans le tableau de données (`/app/batdata/manual-fill/table`), les statistiques du parc
(`/app/batdata/analyse/frontend-stats-v2`) et, selon le gabarit du groupe, la fiche
bâtiment (`/app/batdata/analyse/singularv2`).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
