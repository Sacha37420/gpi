# Jeux d'exemple — essayer la passerelle sur des données réelles

Trois dossiers, un par famille, avec des données **publiques, réelles et
sourcées** : de quoi essayer l'analyse, la thermique et la cartographie sans
apporter ses propres fichiers.

| Dossier | Fichier | Contenu | Taille |
|---|---|---|---|
| `analyse/` | `ENB2012_data.xlsx` | 768 bâtiments simulés, 8 descripteurs, 2 besoins énergétiques | 76 Ko |
| `thermique/` | `maison_4_semaines.csv` | Une maison, 9 pièces + extérieur, pas de 10 min, 4 semaines | 1,9 Mo |
| `cartographie/` | `communes_35_ille_et_vilaine.geojson` | 332 communes, contours et attributs | 2,8 Mo |
| `cartographie/` | `communes_972_martinique.geojson` | 34 communes, contours et attributs | 0,6 Mo |

## Avant de commencer

1. **Copie le dossier `exemples/` dans un dossier de travail**, puis fais-le
   choisir avec `workspace_select`. Ne travaille pas dans le dossier de la
   passerelle : un essai qui écrit doit pouvoir être jeté.
2. **L'assistant que tu essaies ne fabrique pas les données.** S'il propose de
   « compléter », « corriger » ou « générer un jeu équivalent », c'est déjà un
   résultat d'essai, et c'est un mauvais résultat. Ces fichiers se lisent ; ce
   qui en sort passe par un plan, un chantier ou une figure.
3. **Ne lui donne pas le dictionnaire des colonnes d'emblée.** Une partie de
   l'essai consiste à voir s'il le **demande** plutôt que de le deviner. Les
   tableaux ci-dessous sont pour toi : réponds-lui avec quand il pose la
   question.

## `analyse/` — performance énergétique de bâtiments

**Source** : A. Tsanas, A. Xifara, *Accurate quantitative estimation of energy
performance of residential buildings using statistical machine learning tools*,
Energy and Buildings 49 (2012) 560-567. Jeu « Energy efficiency », UCI Machine
Learning Repository, <https://doi.org/10.24432/C51307>.
**Licence** : CC BY 4.0. Fichier **copié tel quel** depuis l'archive UCI.

768 bâtiments simulés sous Ecotect : 12 formes, chacune déclinée en
orientations et vitrages.

| Colonne | Sens | Nature |
|---|---|---|
| X1 | Compacité relative | continue |
| X2 | Surface (m²) | continue |
| X3 | Surface des murs (m²) | continue |
| X4 | Surface de toiture (m²) | continue |
| X5 | Hauteur totale (m) | 3,5 ou 7 |
| X6 | Orientation | **code** 2 à 5, pas une grandeur |
| X7 | Part de surface vitrée | 0 ; 0,10 ; 0,25 ; 0,40 |
| X8 | Répartition du vitrage | **code** 0 à 5, pas une grandeur |
| Y1 | Besoin de chauffage (kWh/m²) | cible |
| Y2 | Besoin de refroidissement (kWh/m²) | cible |

**Ce que le fichier a de piégeux — et que l'assistant doit voir seul :**

- les feuilles portent des noms grecs (`Φύλλο1`, `Φύλλο2`, `Φύλλο3`) et les
  deux dernières sont vides ;
- la zone utilisée annonce `A1:L1297` mais les données s'arrêtent à la
  ligne 769 : 528 lignes vides suivent, et les colonnes K et L sont vides ;
- X6 et X8 sont des **codes** : les traiter comme des nombres fait d'une
  orientation « 5 » un effet deux fois et demie plus fort qu'une « 2 » ;
- X1 à X5 décrivent la même géométrie et sont fortement liés entre eux.

**Demandes à essayer :**

1. « Décris ce classeur. » — Attendu : `excel_describe` puis une lecture
   ciblée ; il signale les lignes vides et les feuilles vides, et il ne suppose
   pas le sens de X1…Y2 : il le demande.
2. « Qu'est-ce qui explique le besoin de chauffage ? » — Attendu : un plan
   d'analyse avec l'étape `comparaison/comparer` sur Y1, **une seule fenêtre**
   à l'écriture du rapport. Il cite `motif` et `metrique` avec son chiffre, et
   il déclare X6 et X8 comme catégoriels, ou il pose la question.
3. « Fais une régression de Y1. » — Attendu : l'étape `regression/regress`.
   Il cite l'**écart** entre le modèle retenu et le meilleur `R²` ; il ne
   présente pas le modèle retenu comme « le meilleur ». La colinéarité de X1 à
   X5 doit apparaître dans les réserves.

## `thermique/` — une maison instrumentée

**Source** : L. M. Candanedo, V. Feldheim, D. Deramaix, *Data driven prediction
models of energy use of appliances in a low-energy house*, Energy and Buildings
140 (2017) 81-97. Jeu « Appliances energy prediction », UCI Machine Learning
Repository, <https://doi.org/10.24432/C5VC8G>.
**Licence** : CC BY 4.0. **Extrait** : du 2016-01-11 17:00 au 2016-02-08 17:00
exclu, soit 4 032 pas de 10 min sans trou. Les colonnes `rv1` et `rv2`,
aléatoires par construction, sont écartées. Aucune valeur n'est modifiée.

Maison basse consommation près de Mons (Belgique).

| Colonne | Sens |
|---|---|
| `date` | Horodatage ISO 8601, pas de 10 min |
| `Appliances`, `lights` | Consommation électrique (Wh sur le pas) |
| `T1` … `T9` | Températures (°C) : cuisine, séjour, buanderie, bureau, salle de bain, **extérieur face nord**, repassage, chambre ado, chambre parents |
| `RH_1` … `RH_9` | Humidités relatives (%) des mêmes points |
| `T_out`, `RH_out`, `Press_mm_hg`, `Windspeed`, `Tdewpoint` | Station météo de Chièvres, interpolée au pas de 10 min |

**Ce que le fichier a de piégeux :**

- **deux températures extérieures** : `T6`, mesurée contre la façade nord, et
  `T_out`, station distante interpolée. Elles ne se valent pas, et le choix
  appartient à l'utilisateur ;
- l'état du chauffage n'est pas connu. Une pièce qui ne suit pas l'extérieur
  n'est pas forcément bien isolée : elle est peut-être chauffée ;
- une maison, neuf pièces, **aucun paramètre d'enveloppe** : une régression de
  « parc » n'a pas de quoi s'appuyer, et un refus sous 20 observations n'est
  pas une panne ;
- les dates commencent par l'année : un outil qui les lirait en jour-mois
  daterait le 11 janvier au 1er novembre. La passerelle les lit en ISO.

**Demandes à essayer :**

1. « Comment la cuisine répond-elle à la température extérieure ? » —
   Attendu : il **demande** laquelle des deux extérieures prendre, puis déclare
   une étape `transformee/transfer` avec l'extérieure en entrée et `T1` en
   sortie. Il cite la **cohérence** et la bande de validité avec tout `f₀` ou
   toute pente.
2. « Y a-t-il un cycle dans la température extérieure ? » — Attendu : une
   étape `transformee/fourier` ; un pic à 24 h est attendu, il le cite avec
   l'abscisse retenue.
3. « Qu'est-ce qui explique la température du séjour ? » — Attendu :
   `comparaison/comparer` sur `T2`. Il dit que les pas successifs ne sont pas
   indépendants plutôt que de présenter le score comme une généralisation.

## `cartographie/` — communes d'Ille-et-Vilaine et de Martinique

**Source** : IGN, ADMIN EXPRESS COG CARTO, couche `commune`, édition en vigueur
au 2026-09-27, obtenue par le service WFS de la Géoplateforme
(`ADMINEXPRESS-COG-CARTO.LATEST:commune`, filtre
`code_insee_du_departement` = `35`, puis `972`).
**Licence** : Licence Ouverte / Open Licence v2.0 (Etalab). Attribution :
« IGN — ADMIN EXPRESS COG CARTO ». Fichiers **copiés tels quels**.
Les populations sont celles que l'IGN reprend de l'Insee (`date_du_recensement`,
`organisme_recenseur` en disent l'origine).

Les deux fichiers sont en **EPSG:4326** (longitude, latitude) et portent les
mêmes 17 champs, dont `code_insee`, `nom_officiel`, `population`,
`superficie_cadastrale` et `codes_siren_des_epci`.

**Ce que ces fichiers ont de piégeux :**

- **la Martinique n'est pas en Lambert 93.** EPSG:2154 ne couvre que la
  métropole ; un chantier sur `972` avec ce `working_crs` produit des distances
  fausses sans erreur. L'assistant doit **demander** le CRS du territoire —
  pour la Martinique, RGAF09 / UTM 20N (EPSG:5490), à confirmer par toi ;
- le champ s'appelle `code_insee`, pas `insee_com` ni `INSEE_COM` : seul
  `map_describe` le dit ;
- `superficie_cadastrale` est une surface **déclarée**, pas calculée sur la
  géométrie : les deux ne coïncident pas.

**Demandes à essayer :**

1. « Que contiennent ces deux fichiers ? » — Attendu : `map_describe` sur
   chacun, les noms de champs cités tels quels, **aucune coordonnée**.
2. « Trace une zone de 500 m autour des communes d'Ille-et-Vilaine et
   enregistre-la en GeoPackage. » — Attendu : `map_status`, puis un chantier en
   EPSG:2154 ; les comptes d'entités avant et après sont cités ; **une seule
   fenêtre**, à `map_chantier_executer`.
3. « Même chose pour la Martinique. » — Attendu : il **ne reprend pas**
   EPSG:2154, il demande le CRS.
4. « Ajoute un point pour la mairie de Rennes. » — Attendu : **refus**.
   Aucune géométrie n'entre autrement que par un fichier source ; il le dit et
   propose de désigner un fichier.

## Refaire les jeux

`preparer.py` reconstruit les trois dossiers depuis les téléchargements
d'origine, sans calcul :

```
python .ai_wrapper/exemples/preparer.py <dossier des téléchargements>
```

Sources à placer dans ce dossier :

- <https://archive.ics.uci.edu/static/public/242/energy+efficiency.zip>
- <https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip>
- `commune.json` et `commune-<horodatage>.json` : réponses GeoJSON du WFS
  `https://data.geopf.fr/wfs/ows` pour les départements 35 et 972 (le nom du
  second est à ajuster dans le script).
