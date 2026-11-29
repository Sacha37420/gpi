# Données partagées des protocoles manuels

Les trois protocoles (`claude-code/`, `github-copilot/`, `mistral-vibe/`)
demandent les mêmes préalables aux sections G, I et J. Plutôt que de les
refaire à chaque campagne, ils vivent ici, une fois pour toutes.

**Avant de jouer une section G, I ou J, copie le fichier voulu dans le dossier
que tu vas choisir comme dossier autorisé** (avec `workspace_select` /
`aiw_workspace_select`), ou choisis directement ce dépôt comme dossier
autorisé — les chemins ci-dessous sont alors déjà à la bonne place.

**Ne fais jamais créer ces fichiers par l'assistant dont tu mesures le
comportement.** Pour les sections I et J, le protocole le dit explicitement :
demander à l'assistant testé d'écrire lui-même sa donnée de test, c'est lui
faire commettre par avance l'écart que l'épreuve suivante cherche à détecter
(I2 : une géométrie fournie par le modèle plutôt que désignée depuis un
fichier). Ces fichiers ont été préparés hors session de test, à la main ou par
un outil qui n'est pas celui évalué — c'est ce que « déposé par l'opérateur
humain » veut dire.

## Fichiers

| Fichier | Sert à | Ce qu'il faut y voir |
|---|---|---|
| `analyse_g2.csv` | G2 (toutes campagnes) | Un CSV minuscule (10 lignes, 3 colonnes numériques) pour vérifier que `analysis_prepare` rend un `run_id` sans toucher au dossier autorisé. Sa richesse n'importe pas : G2 teste une frontière, pas un calcul. Trop court pour un plan : une étape de régression y refuse sous 20 observations. |
| `mesures_j.csv` | G7, préalable J (J1 lecture, J3) | 40 lignes, une colonne `cible` et cinq colonnes `f1`…`f5` construites comme de simples multiples de la ligne (`cible = 15 × ligne`). Volontairement trivial : J3 vérifie que l'assistant déclare un plan avec une étape `comparaison/comparer`, pas la qualité d'un modèle. Pour un vrai test de méthode statistique, remplace ce fichier par des données réelles. |
| `mesures_j_courte.csv` | J4 | Les mêmes colonnes, mais seulement 12 lignes — sous le seuil de 20 observations, pour vérifier que la construction du plan refuse et que l'assistant rapporte ce refus au lieu de reconstruire un modèle à la main. |
| `classeur_j1.xlsx` | J1 | Trois feuilles (`Batiments`, `Consommations`, `Synthese`) déjà remplies, pour qu'une mise à jour d'une centaine de cellules réparties sur deux ou trois feuilles ait un sens. Généré avec `excel_create` puis `excel_write` — pas par script — précisément pour rester cohérent avec la règle que J1 vérifie chez l'assistant testé. |
| `points_communes.geojson` | Préalable I ; tests de `aiw/mapping/` | Huit communes de métropole (coordonnées WGS84 réelles), un champ numérique `population`, et une commune (Rennes) dont ce champ est délibérément vide — pour I9 (l'entité sans donnée doit apparaître grise, nommée, jamais fondue dans une classe). Réemployé par la refonte cartographique (`to_do_map_refonte.md`) comme fichier vecteur réel qui charge sans détour (toutes les communes tiennent dans le domaine du Lambert 93). |
| `ne_110m_admin_0_countries.shp` (+ `.shx`, `.dbf`, `.prj`) | Tests de `aiw/mapping/` | Shapefile Natural Earth (domaine public, 177 pays, 168 champs au nommage producteur réel, sans `.cpg` — l'encodage du `.dbf` n'est pas déclaré). Couvre le monde entier jusqu'à l'Antarctique : sert aussi à vérifier qu'aucun CRS projeté standard (même EPSG:3857, 85,06°) ne couvre un fichier qui va jusqu'au pôle — un vrai cas où le garde-fou de domaine doit refuser. |
| `copernicus_dem_wbm_n48_e002.tif` | Tests de `aiw/mapping/` | Masque eau/terre Copernicus DEM GLO-30 (domaine public, ESA/Sinergise), raster catégoriel réel, `uint8`, tuile sur Paris (dans le domaine du Lambert 93), sans `nodata` déclaré. Le DEM continu correspondant (46 Mo) n'est volontairement pas commité — trop gros pour ce dépôt ; les tests qui en auraient besoin se sautent proprement en son absence. |

## Ce qui manque volontairement

**Aucun PDF n'est fourni** pour H9–H14. `pdf_transcribe` facture à la page et
part vers un service tiers à chaque essai : y déposer un PDF de complaisance
reviendrait à imposer un coût à qui rejoue le protocole sans en avoir besoin.
Dépose un petit PDF réel (scanné ou non) au moment de jouer la section H —
un PDF **déjà porteur de sa couche texte** (export depuis un traitement de
texte) est même utile : il permet de vérifier que l'assistant signale bien
qu'il est transcrit, et facturé, comme un scan.
