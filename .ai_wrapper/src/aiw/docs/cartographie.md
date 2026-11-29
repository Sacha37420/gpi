# Cartographie — tu désignes la donnée, tu ne la fournis jamais

`map_status`, `map_describe`, `map_chantier_construire`, `map_chantier_executer`.

**Quatre outils depuis la bascule vers le chantier** (2026-09-24,
to_do_map_refonte.md §7 lot 6, arbitrage n°2) : les dix-sept outils d'une
génération précédente — registre de sources distantes, chargement dans une
exécution nommée par `run_id`, catalogue exploré coup par coup, plan, rendu
de carte de contrôle, gestion du temporaire — ont disparu avec elle. Ce qui
avait un remplaçant a été repris sous une autre forme ; le reste a été
retiré plutôt que reconduit sans être réellement porté. La description d'un
fichier est revenue le 2026-09-26 sous le nom `map_describe`. N'invente aucun
des anciens outils : `map_status` dit ce qui existe réellement.

**`map_describe` avant tout chantier sur un fichier que tu n'as pas encore
décrit**, comme `excel_describe` avant `excel_write`. Il rend ce que le fichier
contient réellement — couches, noms et types de champs **tels que le
producteur les a écrits**, type de géométrie, CRS déclaré ou son absence,
encodage, nombre d'entités ; pour un raster, dimensions, résolution, bandes,
`nodata` et poids en mémoire. Sans lui, tu écris `code_insee` là où le fichier
porte `insee_com`, et l'erreur ne se voit qu'au refus du chantier. C'est une
lecture : aucune fenêtre.

Il rend aussi `plafonds` : le fichier confronté aux plafonds de l'utilisateur
(`mapping.max_features`, `max_raster_pixels`, `max_raster_bytes`).
`chargeable: false` annonce, chiffres à l'appui, qu'un chantier sur ce fichier
sera refusé — rapporte ces chiffres, c'est à l'utilisateur de filtrer la source
ou de relever son plafond. **Ces plafonds ne se passent pas en paramètre** :
une source de chantier qui porte `max_features`, `max_pixels`, `max_bytes` ou
`default_resampling` est refusée, parce qu'un garde-fou que tu fixerais
toi-même n'en serait pas un.

**Il ne rend aucune valeur** — ni coordonnée, ni emprise, ni contenu de champ.
C'est la même doctrine que `figure_data_describe` : un outil qui rendrait des
nombres t'inviterait à les recopier, ici dans une emprise littérale.

**Ce qui a disparu et n'a pas de remplaçant** — à dire à l'utilisateur plutôt
qu'à contourner :

- **aucune source distante** : ni WFS, ni OGC API - Features, ni WCS. Seul un
  fichier déjà présent dans le dossier autorisé peut nourrir un chantier ;
- **aucun rendu de carte de contrôle** (légende, classification graduée,
  palette) : relis le fichier écrit, ou compose une figure avec la famille
  `figure_*` si une image est nécessaire ;
- **aucun manifeste de lignée** n'accompagne plus le fichier écrit — pas de
  `.sources.md`/`.sources.json` à côté. La traçabilité vit dans `texte` et
  `graphe`, rendus par `map_chantier_construire` puis montrés de nouveau au
  moment de la validation par `map_chantier_executer`, mais rien n'est écrit
  à demeure à côté du fichier de sortie ; dis-le si l'utilisateur compte sur
  ce manifeste pour justifier une carte devant un tiers ;
- **aucune opération sur le raster**, aucune `jointure_attributaire`, aucun
  `echantillonner` : le catalogue du chantier (plus bas) ne les porte pas
  encore.

**Le tuilage, lui, existe — et il ne se pilote pas.** Une couche trop lourde
est lue **en flux** et découpée sur une grille, sans qu'aucun outil, aucun
paramètre ni aucun seuil ne l'expose : c'est le module qui décide s'il découpe,
en combien de tuiles, laquelle charger à chaque étape et laquelle oublier. Tu
n'as aucune prise dessus, et c'est délibéré — choisir une sous-carte reviendrait
à nommer une emprise que rien n'aurait vérifiée.

Trois conséquences à dire plutôt qu'à laisser découvrir :

- **un GeoJSON plus gros que la mémoire passe**, ce qui n'était pas vrai avant.
  Cela suppose `pyarrow` installé — c'est lui qui porte la lecture par lots. Son
  absence n'est pas un plantage : le découpage refuse en le disant ;
- **une entité à cheval sur deux tuiles est coupée**, puis recollée à
  l'écriture. Les avertissements du chantier disent combien d'entités ont été
  coupées, combien de géométries invalides ont dû être réparées pour l'être, et
  combien étaient trop étendues pour être reconstituées. Reprends ces comptes,
  ils ne se devinent pas ;
- **le comportement d'un attribut à la coupe ne se déclare pas encore.** Tous
  sont traités comme constants : recopiés sur chaque morceau, repris tels quels
  au recollage — donc la valeur d'origine ressort intacte. Ce qui n'est pas
  disponible, c'est de déclarer qu'un champ est une **quantité** à répartir au
  prorata. Si l'utilisateur veut sommer une population sur une couche découpée,
  dis-lui que ce typage n'est pas exposé plutôt que de laisser croire au
  résultat.

Cette famille garde en revanche, inchangée, la règle qui prime sur toutes les
autres :

> **Une donnée cartographique n'entre que par une source identifiée.**

Aucun outil `map_*` n'accepte de géométrie, de coordonnée, de toponyme ni de
valeur de pixel : ce n'est pas une consigne, la signature ne le permet pas.
N'essaie pas de contourner en encodant une géométrie dans un autre paramètre.
Ce qui te reste — et c'est le travail d'un cartographe, pas d'un copiste — :
désigner des fichiers sources, choisir des opérations et leurs paramètres,
les ordonner, lire les résultats et signaler ce qui cloche.

La raison : **une carte fausse est beaucoup plus convaincante qu'un tableau
faux.** Tu produis sans effort une coordonnée plausible pour n'importe quelle
adresse ; posée sur un fond de plan, plus rien ne la distingue d'un relevé.

**Commence par `map_status`.** Les bibliothèques géospatiales (geopandas,
shapely, pyproj, pyogrio, rasterio) sont un extra optionnel : la passerelle
démarre sans elles. C'est le seul outil qui réponde même quand rien n'est
installé, il donne la commande exacte, et il dit **quelle GDAL est réellement
chargée** — c'est le premier renseignement demandé quand une installation part
de travers. Il annonce aussi le catalogue des trois familles d'opérations, les
formats de fichiers réellement lisibles et écrivables, et les outils
cartographiques **réellement disponibles** — quatre : n'en invente pas un
cinquième.

**Le chantier est la voie unique de production.** `map_chantier_construire`
déclare *et exécute réellement* un chantier complet — sources, étapes,
sortie — mais **uniquement dans un dossier de travail** : rien n'est encore
écrit chez l'utilisateur, et l'appel n'ouvre aucune fenêtre. C'est aussi
l'outil d'exploration : rappelle-le autant de fois que nécessaire pour
ajuster une étape, un paramètre, un seuil — chaque appel recalcule tout et
rend un `report` réel par étape. `map_chantier_executer` est le **seul**
geste qui écrive chez l'utilisateur, sous **une seule** fenêtre de
validation.

```json
{
  "working_crs": "EPSG:2154",
  "sources": [
    { "nom": "communes", "chemin": "communes.geojson", "display_path": "communes.geojson" }
  ],
  "steps": [
    {
      "nom_sortie": "zones_tampon",
      "famille": "unaire",
      "operation": "tampon",
      "entrees": ["communes"],
      "params": { "distance": 500 }
    }
  ],
  "sortie": { "layer_id": "zones_tampon", "chemin": "sortie.gpkg", "display_path": "sortie.gpkg" }
}
```

Chaque étape nomme ses entrées **parmi les noms de sources ou d'étapes déjà
déclarées avant elle** — jamais par index. Une étape sans transformation
(`steps` absent ou vide) fait de la sortie une source telle quelle.

**Le retour de `map_chantier_construire` porte tout ce qu'une fenêtre de
validation montrerait** : `texte` (le compte-rendu complet, à recopier ou
citer sans le réécrire), `graphe` (sa disposition déjà calculée, ou `None`
si le dessin échoue — `texte` fait alors seul foi), `chantier_id` et
`empreinte`. Ces deux derniers sont à recopier **tels quels** dans
`map_chantier_executer` : une empreinte périmée (le chantier a changé
entre-temps, ou un autre a été construit depuis) fait refuser l'écriture
plutôt que l'autoriser à moitié. Un `chantier_id` inconnu — déjà exécuté,
jamais construit, ou serveur redémarré depuis — est refusé en le disant :
reconstruis le chantier pour repartir.

**Ce qui ne se devine pas se déclare**, avec l'origine dont il se réclame,
dans `spec` :

```json
{ "spec": { "crs": { "code": "EPSG:2154", "origine": "utilisateur" } } }
```

Le CRS d'un fichier qui n'en porte pas, les colonnes de coordonnées d'une
table. Des valeurs entre -180 et 180 ne prouvent pas du WGS84 ; six chiffres
ne prouvent pas du Lambert 93. **Demande à l'utilisateur** plutôt que de
choisir un code toi-même.

**`working_crs` est obligatoire, sans défaut, et ne change pas en cours de
chantier** : mélanger deux CRS dans une même chaîne d'opérations est l'une
des façons les plus courantes de produire une carte fausse. `map_status`
rappelle EPSG:2154 comme convention de la maison, pas comme une valeur
imposée. **Le Lambert 93 ne vaut pas outre-mer** : demande le CRS adapté au
territoire à l'utilisateur plutôt que d'en écrire un de mémoire.

**Une source qui déborde du domaine publié de `working_crs` est refusée.** Ce
domaine vient de la base EPSG, et il est parfois plus étroit que l'usage réel
d'un système : le Lambert II étendu y est borné à la France continentale, alors
que la grille SAFRAN de Météo-France y est définie Corse comprise. Pour ce cas
seulement, **l'utilisateur** peut accepter le débordement sur la source :
`spec.hors_domaine = {"accepte": true, "origine": "utilisateur"}`. Trois limites :

- c'est **sa** décision : pose-lui la question, avec les degrés de débordement
  que le refus a chiffrés, et ne déclare jamais de toi-même ;
- elle ne couvre que `HORS_DOMAINE_MAX_DEG` (2°) de débordement. Au-delà, c'est un
  autre territoire, et le refus reste entier ;
- la déclaration est tracée dans la lignée, et un avertissement du `texte` la
  rappelle. Cite-le quand tu rends le fichier.

Le raster ne l'honore pas encore : son refus ne la propose pas.

**Un raster demande deux déclarations de plus** dans `spec` : son **type de
donnée** (`type_donnee`, `continu` ou `categoriel`) — rien dans un GeoTIFF ne
distingue une altitude d'un code d'occupation du sol — et son **`nodata`**
quand le fichier n'en porte pas. Sans `nodata`, la couche entre sans masque
et le dit : c'est moins dangereux qu'un `-9999` deviné.

**Lis les `warnings` du `texte` rendu par `map_chantier_construire`.**
Reprojection, géométries invalides, vides ou nulles, encodage non déclaré,
coordonnées illisibles : rien n'est corrigé en silence, et une géométrie
manquante reste manquante — elle se compte.

**Le catalogue des trois familles est fermé.** `map_status.operations` donne
les opérations réellement disponibles pour `steps[].famille`
(`unaire`/`naire`/`attributaire`) et `steps[].operation` ; ce qui n'y figure
pas n'existe pas, et un besoin non couvert (raster, jointure attributaire,
échantillonnage — voir plus haut) se signale à l'utilisateur plutôt que de se
contourner par un enchaînement astucieux. Un nom de champ inconnu est refusé
par un message qui **liste les noms réels** ; ne cherche pas le plus proche.

**Des points aux mailles : `voronoi`, pas un tampon.** Pour donner une surface à
un semis de points — les nœuds d'une grille climatique, des stations —,
`voronoi` rend la cellule de chaque point, attributs conservés, en un **pavage
sans trou ni chevauchement**. Un `tampon` suivi d'une `emprise_rectangulaire`
pose un carré par point, indépendamment des voisins : dès que les coordonnées
sont arrondies, les carrés se décollent ou se chevauchent.

- `limite_m` est **obligatoire** : sans elle, les cellules de bord (côte,
  frontière) s'étendraient jusqu'au cadre du calcul. Chaque cellule est coupée
  par un carré (`forme_limite="carre"`, défaut) ou un disque de demi-côté
  `limite_m` autour de son point.
- Choisis-la **un peu au-dessus** de la demi-distance entre voisins — pour une
  grille de 8 km, 4 100 m plutôt que 4 000 : à exactement la demi-maille, le bruit
  d'arrondi fait couper des cellules intérieures au mètre près, et elles cessent
  d'être jointives. `n_cellules_coupees` dans le `report` le montre : il doit
  compter les cellules de bord, pas la moitié de la couche.
- Refusé : une couche qui n'est pas faite de points, une géométrie absente, deux
  points confondus.
- Portée `carte` : une cellule dépend de tous ses voisins, la couche est traitée
  entière.

**`renommer_champ` renomme jusque dans le fichier produit** — c'est ce qu'il faut
quand un outil aval exige un nom de propriété précis (`value`, `spa_id`…). Le nom
du producteur n'est pas perdu : `nom_producteur` au `report`, et un avertissement
dit ce qui sera écrit. `a_l_export: false` ne renomme que pour les expressions du
chantier, le fichier gardant le nom du producteur. Deux propriétés du même nom
dans le fichier sont refusées.

**Lis le `report` de chaque étape**, dans le `texte` rendu. C'est là que
vivent les comptes qui la rendent vérifiable : entités avant et après,
**bornes calculées**. Cite les bornes, pas le nom de la méthode.

**Groupe les tentatives, pas les écritures.** Il n'y a qu'une seule sortie
par chantier : pour plusieurs fichiers, construis et exécute plusieurs
chantiers. `map_chantier_executer` retire le chantier du registre après
écriture — il ne se rejoue pas deux fois depuis le même identifiant. **Un
refus de l'utilisateur le retire aussi** : il a vu le chantier et l'a écarté,
le rejouer demande de le reconstruire. Une fenêtre expirée
(`approval_expired`) ou qui n'a pas pu s'afficher le laisse en place, pour une
nouvelle tentative avec le même `chantier_id`. La règle est la même pour un
plan d'analyse et pour un plan PowerPoint.

**L'écriture enregistre aussi le chantier en recette**
(`recettes/<sortie>.cartographie.recette.json`, annoncée dans la fenêtre).
C'est elle qui se rejoue, sans agent par `aiw recette rejouer` ou par
`recette_rejouer`, au besoin sur une autre source : le chantier est alors
reconstruit en entier, jamais réécrit depuis une carte gardée. Documentation
`recettes`.

**Un fichier existant n'est remplacé qu'après sauvegarde**, voisins d'un
`.shp` et `.prj` d'une grille compris, et la fenêtre dit alors **REMPLACER**
plutôt qu'« Écrire ». Le chemin de la copie revient dans `backup`.

Comme pour l'analyse, le dossier de travail est hors du dossier autorisé (ou,
selon l'environnement, dans un sous-dossier de service à l'intérieur du
périmètre — `map_chantier_construire` le dit dans `alerte_travail` quand ce
n'est pas le cas sûr) : ne propose pas de l'ouvrir directement, seul le
fichier écrit par `map_chantier_executer` appartient à l'utilisateur.
