# Format d'import Excel attendu par pyabcd — pour la génération de fichiers par aléa climatique

Dépôt analysé : `D:/gitlab/pyabcd` (lecture seule). Toutes les citations donnent le chemin **relatif au repo** et un extrait exact (pas de paraphrase).

---

## 0. Résumé de l'architecture (indispensable pour comprendre le format)

pyabcd ne stocke pas les aléas climatiques dans des tables dédiées ("table RGA", "table Canicule", etc.). Il utilise un système générique de "**kind**" (type de calcul/évaluation) :

- `backend/pyabcd/migrations/data/kind.sql` liste les 9 "kind" existants, dont 5 aléas climatiques :

```sql
INSERT INTO pyabcd.kind (id, name) VALUES
    (1, 'Evaluation Canicule'),
    (2, 'Evaluation Carbone'),
    (3, 'Evaluation Consommations'),
    (4, 'Evaluation Fortes pluies'),
    (5, 'Evaluation Inondation par débordement'),
    (6, 'Evaluation Inondation par ruissellement'),
    (7, 'Evaluation RGA'),
    (8, 'Evaluation Administrative'),
    (9, 'Evaluation Biodiversité');
```

- Pour chaque `kind_id`, la table `pyabcd.inputs` (`backend/pyabcd/migrations/data/inputs.sql`) définit la liste des champs de saisie attendus :

```sql
CREATE TABLE IF NOT EXISTS pyabcd.inputs (
    id serial NOT NULL,
    kind_id bigint,
    excel_simple_name text,
    name text,
    type text,
    help text,
    possible_values text,
    PRIMARY KEY (id)
);
```

- **Il n'existe PAS d'endpoint d'import Excel spécifique à un aléa** (pas de "import RGA", "import Canicule" séparé). Il existe **un seul mécanisme générique d'import de données bâtiment** (`POST /v1/bataddxlsx`, doublé d'un workflow en 3 étapes `/v1/batprepareimport` → `/v1/batprocessentity` → `/v1/batcleanupimport`), qui insère les valeurs dans une table `{groupe}inputs` **commune à tous les kinds**. C'est **uniquement l'ensemble des colonnes présentes dans le fichier Excel** (leurs noms, une fois normalisés) qui détermine quel(s) aléa(x) sont réellement renseignés/exploitables pour le calcul.

- Il existe séparément un import Excel "admin", `POST /v1/calculationadd` (backend : `backend/pyabcd/api/v1/endpoints/calculations/calculation_add.py`), mais celui-ci sert à **définir/redéfinir la méthodologie de calcul d'un kind** (formules d'origine du classeur Excel ABCD, feuilles `sheet_Inputs`, `sheet_Ref`, `sheet_local_visible`, etc.) — ce n'est **pas** le mécanisme pour saisir des données de bâtiments. Ne pas confondre les deux : voir section 5.

---

## 1. Point d'entrée réel pour importer des données "prêtes à l'emploi" depuis le front

### 1.1 Endpoint HTTP

Backend : `backend/pyabcd/api/v1/endpoints/buildings/bat_add_xlsx.py`, fonction `add_bat_from_excel`, exposée en `POST /v1/bataddxlsx` (routage confirmé côté frontend) :

```python
@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def add_bat_from_excel(request):
    A = autorization(request.user.get("email"))
    group_id = request.POST.get('group_id')
    ...
    file = request.FILES.get('file')
    ...
    if not file.name.lower().endswith(('.xlsx', '.xls')):
        return JsonResponse({'error': 'INVALID_FILE_TYPE'}, ...)
    ...
    nhead = request.POST.get('nhead')   # défaut = 1
```

Frontend : `frontend/src/app/services/excel_service.ts`

```ts
addBuildingsFromExcel(params: BatAddXlsxParams): Observable<BatAddXlsxResponse> {
    const url = "/v1/bataddxlsx";
    const formData = new FormData();
    formData.append('file', params.file);
    formData.append('group_id', params.group_id.toString());
    if (params.nhead !== undefined) {
      formData.append('nhead', params.nhead.toString());
    }
```

Paramètres de requête (multipart/form-data) :
- `file` (obligatoire) : le fichier `.xlsx`/`.xls`
- `group_id` (obligatoire) : entier, identifie le groupe/organisation cible
- `nhead` (optionnel, défaut `1`) : numéro de la ligne d'en-tête dans la feuille

### 1.2 Variante "workflow en 3 étapes" (utilisée par l'UI d'admin actuelle)

La page frontend réellement branchée pour l'import (`frontend/src/app/pages/admin/bats_import/bats_import_simplified.component.ts`) n'appelle pas directement `/v1/bataddxlsx` mais un workflow équivalent en plusieurs appels :
1. `POST /v1/batprepareimport` (backend `backend/pyabcd/api/v1/endpoints/buildings/bat_prepare_import.py`, fonction `bat_prepare_import`) — parse le fichier et le stocke temporairement (mêmes paramètres `file`/`group_id`/`nhead`, **même logique exacte de parsing** que `bat_add_xlsx.py`, code quasi identique).
2. `POST /v1/batprocessentity` ligne par ligne (backend `bat_process_entity.py`).
3. `POST /v1/batcleanupimport` en fin de traitement.

Le **format Excel attendu est strictement identique** dans les deux cas (même fonction de lecture, même signature `file`/`group_id`/`nhead`). Le reste de ce document décrit ce format commun.

Cette page est rangée sous `pages/admin/...` côté frontend, mais l'autorisation backend vérifiée est `A.group(group_id)` (accès au groupe), **pas** `A.admin()` — donc rien dans le code backend ne réserve cet import aux seuls administrateurs (voir zone d'incertitude en fin de document).

---

## 2. Format Excel exact attendu (commun à tous les aléas)

### 2.1 Feuille

**Une seule feuille est lue : la feuille active du classeur (`wb.active`)**, quel que soit son nom. Aucun nom de feuille n'est imposé ni vérifié.

```python
# backend/pyabcd/api/v1/endpoints/buildings/bat_add_xlsx.py, lignes 159-164
wb = load_workbook(filename=io.BytesIO(file.read()), data_only=True)
ws = wb.active
if not ws:
    return JsonResponse({'error': 'EMPTY_EXCEL_FILE'}, ...)
```

Le composant frontend (`bats_import_simplified.component.ts`) lit lui-même le classeur côté navigateur (librairie `xlsx`) et propose une liste déroulante `availableSheets`/`selectedSheetName` pour changer de feuille avant l'upload — mais au final c'est bien la feuille *active du fichier envoyé au backend* qui sera lue (le composant peut réécrire un nouveau classeur mono-feuille "Data" à l'upload, voir §2.5).

### 2.2 Ligne d'en-tête

Ligne définie par le paramètre `nhead` (défaut = ligne 1). Les colonnes sont lues **par position**, de la colonne 1 jusqu'à la première cellule vide de la ligne d'en-tête (limite de sécurité 100 colonnes pour `bataddxlsx`, 1000 pour `batprepareimport`) :

```python
# bat_add_xlsx.py, lignes 178-193
L_names = []
header_row = nhead
colint = 1
max_cols = 100
while colint <= max_cols and ws.cell(row=header_row, column=colint).value:
    cell_value = ws.cell(row=header_row, column=colint).value
    if cell_value:
        L_names.append(simplify(str(cell_value).strip()))
    colint += 1
```

**Chaque en-tête est passé dans `simplify()`** (`backend/pyabcd/api/v1/Utils/Text.py`) avant d'être utilisé comme clé :

```python
# backend/pyabcd/api/v1/Utils/Text.py
def simplify(text,maj=False,num=False,other={}) :
    stext=""
    Min = "abcdefghijklmnopqrstuvwxyz"
    Maj = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    Num = {"0":"zero","1":"un","2":"deux", ...}
    for x in text :
        if x in Min : stext+=x
        elif x in Maj :
            if maj : stext+=x
            else : stext+=Min[Maj.index(x)]
        elif x in Num :
            if num : stext+=x
            else : stext+=Num[x]
        elif x in other : stext+=other[x]
    return stext[:50]
```

Comportement exact de `simplify()` (**important, contre-intuitif**) :
- minuscules forcées (les majuscules sont juste basculées en minuscules, `maj=False` par défaut) ;
- **tout caractère qui n'est pas une lettre a-z/A-Z est purement supprimé** par défaut (`other={}` vide) : espaces, accents (é, à, ç…), apostrophes, parenthèses, underscores, tirets disparaissent — ils ne sont PAS remplacés par `_` ;
- les chiffres 0-9 sont, par défaut, épelés en toutes lettres françaises (`num=False`) : "1" → "un" ;
- troncature à 50 caractères.

Exemples concrets tirés de `pyabcd.inputs` :
- `"Id Site"` → `idsite`
- `"Id Batiment"` → `idbatiment`
- `"Cotation Végétation (RGA)"` → `cotationvgtationrga` (le "é" disparaît, ne devient pas "e")
- `"_latitude_"` → `latitude`

**Conséquence pratique pour générer un fichier "prêt à l'emploi" : les en-têtes Excel n'ont pas besoin d'être déjà "simplifiés" — utiliser le libellé humain exact tel qu'il figure dans `pyabcd.inputs.name` (voir §3) suffit, car le backend applique `simplify()` lui-même.** Ce qui compte est que le résultat de `simplify(en-tête du fichier)` soit strictement égal à `simplify(name)` de la table `pyabcd.inputs` correspondante.

### 2.3 Lignes de données

Une ligne = un enregistrement. Lecture séquentielle par position de colonne (pas par lettre de colonne Excel), valeurs `None`/vides ignorées, limite de sécurité 10 000 lignes :

```python
# bat_add_xlsx.py, lignes 195-217
L_values = []
max_rows = 10000
current_row = header_row + 1
...
while current_row <= ws.max_row and processed_rows < max_rows and has_data:
    curr_line = {}
    has_data = False
    for col in range(len(L_names)):
        cell = ws.cell(row=current_row, column=col + 1)
        if cell.value is not None:
            cell_value = cell.value
            if isinstance(cell_value, str):
                cell_value = cell_value.strip()
            curr_line[L_names[col]] = cell_value
            has_data = True
    if has_data:
        L_values.append(curr_line)
        ...
```

### 2.4 Identification de la ligne (clé de rapprochement bâtiment)

`backend/pyabcd/api/v1/Utils/identifiants.py` :

```python
L_identifiants =[
    "Id Section",
    "Id Batiment",
    "Id Site"
]
```

Dans `Bats.add_line()` (`backend/pyabcd/api/v1/batiments/batiments.py`, lignes 863-876) :

```python
if "id" in values_dict :
    conditionned = True
    conditions = [["id","=",values_dict["id"]]]
else :
    conditionned=False
    condition = {}
    conditions = []
    for identifier in L_identifiants:
        for idsec in values_dict :
            if (simplify(idsec) == simplify(identifier)) and not(values_dict[idsec] in ["",None]):
                condition[simplify(idsec)] = values_dict[idsec]
                conditionned=True
    for cond in condition :
        conditions.append([cond,"=",condition[cond]])
```

Règles :
- **Au moins une** des colonnes "Id Site" / "Id Batiment" / "Id Section" doit être présente et non vide dans la ligne, sinon erreur `Aucun identifiant valide fourni pour l'ajout/mise à jour`.
- Si plusieurs de ces 3 colonnes sont renseignées, elles sont combinées en **ET** pour retrouver une ligne existante (upsert) : si aucune ligne ne correspond → création ; sinon → mise à jour de la/les ligne(s) trouvée(s).
- Ces 3 libellés (avant simplification) sont ceux utilisés systématiquement en colonnes A/B/C de `sheet_Inputs!A2`/`B2`/`C2` pour **tous** les kinds (Canicule, RGA, Fortes pluies, Inondation débordement, Inondation ruissellement — voir §3), donc il est recommandé de toujours inclure les 3 colonnes `Id Site`, `Id Batiment`, `Id Section` en tête de fichier.

### 2.5 Ce qui se passe pour une colonne dont le nom ne correspond à aucun champ connu

Le backend **ne rejette pas** une colonne inconnue : `database.add_row()`/`update_row()` (`backend/pyabcd/api/v1/Database/BDD_set.py`) **crée automatiquement une nouvelle colonne SQL** dans la table `{groupe}inputs`, en déduisant le type SQL du type Python de la valeur (str→TEXT, bool→BOOLEAN, int→BIGINT, float→DOUBLE PRECISION, datetime→TIMESTAMP) :

```python
# backend/pyabcd/api/v1/Database/BDD_set.py, lignes 104-108 (add_row)
if isinstance(row[x], str):
    if x not in columns:
        logger.debug(f"Ajout colonne {x} de type TEXT")
        self.add_column(x, "TEXT")
```

Conséquence importante : **une colonne mal orthographiée n'échoue pas silencieusement — elle est stockée dans une colonne parasite mais n'est jamais lue par le moteur de calcul** (`calculation.load_inputs()` dans `batiments.py` ne va chercher que les colonnes dont le nom simplifié correspond à une entrée `pyabcd.inputs.name` du `kind_id` traité). Autrement dit : **aucune erreur ne remontera si le nom de colonne généré par l'IA est légèrement différent du nom canonique — la donnée sera silencieusement ignorée par le calcul de l'aléa.** L'exactitude du nom (après `simplify()`) est donc critique bien qu'aucune validation stricte ne le impose au moment de l'upload.

### 2.6 Validation / contraintes constatées dans le code

- Extension de fichier : `.xlsx` ou `.xls` uniquement pour `bat_add_xlsx.py`/`bat_prepare_import.py` (backend) — le composant frontend accepte en plus `.xlsm`.
- Taille max : 10 Mo (`bat_add_xlsx.py`/`bat_prepare_import.py`), 50 Mo côté validation frontend `bats_import_simplified.component.ts`.
- `nhead` : entier ≥ 1 si fourni, sinon défaut 1.
- **Aucune validation de type/valeur n'est appliquée sur le contenu des cellules au moment de l'import.** Le champ `type` de `pyabcd.inputs` (ex. `"Oui/Non"`, `"float"`, `"1/2/3/4/5"`) et `possible_values` **ne sont pas vérifiés** par `add_bat_from_excel`/`bat_prepare_import` : ce sont des métadonnées informatives utilisées seulement pour construire l'UI de saisie manuelle et pour le mapping assisté du frontend (voir §2.7). Une valeur hors de l'énumération attendue sera acceptée et stockée telle quelle (colonne TEXT) sans erreur.
- La seule contrainte dure de type intervient si la colonne SQL existe déjà avec un type incompatible (ex. écrire une chaîne non numérique dans une colonne déjà typée `DOUBLE PRECISION`) — cela provoquera une erreur SQL/PostgreSQL propagée en `DATABASE_ERROR`. Non trouvé dans le dépôt : message d'erreur détaillé pour ce cas précis (le code capture l'exception générique).

### 2.7 Mapping assisté côté frontend (aide, pas une contrainte stricte du format)

`frontend/src/app/pages/admin/bats_import/bats_import_simplified.component.ts` récupère la liste canonique des champs via `GET /v1/valuedatas?kind_id=-1&group_id=...` puis propose un **mapping automatique par similarité** (Jaccard sur bigrammes + inclusion de sous-chaîne) entre les en-têtes du fichier et les noms canoniques :

```ts
private matchScore(a: string, b: string): number {
    if (a === b) return 3;
    if (a.includes(b) || b.includes(a)) return 2;
    ...
}
...
this.columnMapping[col] = bestScore >= 0.3 ? bestInput : '';
```

Si le score est ≥ 0.3, la correspondance est proposée automatiquement (l'utilisateur peut la corriger avant upload) ; en dessous, la colonne reste "non mappée" et l'utilisateur doit choisir manuellement. **Pour qu'un fichier généré par l'IA soit importable sans intervention manuelle, ses en-têtes doivent correspondre EXACTEMENT (score=3) au champ `name` retourné par `GET /v1/valuedatas?kind_id={id}` pour l'aléa visé — l'auto-mapping approximatif n'est qu'un filet de sécurité pour les utilisateurs humains, pas une garantie d'exactitude.**

---

## 3. Spécificités par aléa climatique (colonnes attendues)

Il n'existe pas 4 formats de fichier distincts : **il existe un format unique**, dont le **sous-ensemble de colonnes** varie selon l'aléa visé. Les colonnes ci-dessous sont extraites de `backend/pyabcd/migrations/data/inputs.sql` (table `pyabcd.inputs`), filtrées par `kind_id`, dans l'ordre d'apparition (colonne Excel A, B, C… dans le classeur méthodologique d'origine — cet ordre n'est PAS imposé pour l'import bâtiment, seul le nom compte).

Ces mêmes listes sont exposées dynamiquement (donc plus fiables qu'une copie figée si la base évolue) via :
```
GET /v1/valuedatas?kind_id={id}&group_id={id optionnel}
```
implémenté dans `backend/pyabcd/api/v1/endpoints/values/value_datas_get.py`, qui renvoie pour chaque input `{name, col_name (= simplify(name)), type, help}`.

### 3.1 Chaleur / Canicule — `kind_id = 1` ("Evaluation Canicule")

81 colonnes définies. Colonnes communes à tous les kinds en tête :
`Id Site` (str), `Id Batiment` (str), `Id Section` (str)

Extrait (noms exacts, tirés de `inputs.sql`, `kind_id=1`) :
| Colonne (`name`) | `type` |
|---|---|
| Nom établissement | str |
| Adresse | str |
| Commune | str |
| Gestionnaire | str |
| `_latitude_` | float |
| `_longitude_` | float |
| Année de construction (ou dernière rénovation majeure) | float |
| Nombre d'occupants | float |
| Surface (SDP en m²) | float |
| Densité d'occupation | `Forte/Moyenne/Faible` |
| Présence d'équipements à fort dégagement calorifique | `Oui/Non` |
| COTATION Apports internes | float |
| Aménagement de la parcelle | `Artificialisée foncée/Artificialisée claire/Végétalisée/Mixte` |
| Type de végétalisation de la parcelle | énum (3 valeurs) |
| Les façades sont des façades rideaux | `Oui/Non` |
| Taux de vitrage du bâtiment (hors façades nord) | `0 à 15%/15 à 33%/33 à 66%/66 à 100%` |
| Type de toiture | `Toiture terrasse/Combles perdus/Combles aménagés` |
| Couleur des toitures | `Couleur de fort albedo/Couleur claire/Couleur foncée` |
| Isolation thermique des murs | `Aucune/ITI/ITE` |
| Ventilation mécanique | énum (3 valeurs) |
| Bâtiment traversant | `Oui/Non` |
| Présence de systèmes de rafraichissement | énum (4 valeurs) |
| Présence de brasseurs d'air | énum (4 valeurs) |
| tx35_plus_2_7, tr_plus_2_7, tx35_plus_4, tr_plus_4 | float (indicateurs climatiques externes) |
| niveau_icu_meteofrance, niveau_icu_cerema, vitesse des vents, population de la ville, niveau_icu_formule_de_oke | float |

(liste complète : 81 lignes dans `inputs.sql` pour `kind_id=1`, colonnes `sheet_Inputs!A2` à `sheet_Inputs!CD2`)

### 3.2 Fortes pluies — `kind_id = 4` ("Evaluation Fortes pluies")

19 colonnes (le format le plus court des 4 aléas) :

| Colonne (`name`) | `type` |
|---|---|
| Id Site / Id Batiment / Id Section | str |
| Type de toiture | `Toiture terrasse/Combles perdus/Combles aménagés` |
| Travaux d'étanchéité de la toiture | `<15 ans/> 15 ans` |
| Présence de noues sur toiture | `Oui/Non` |
| Présence de chéneaux entre deux éléments de toit | `Oui/Non` |
| COTATION Toiture | float |
| Commentaire COTATION Toiture | str |
| Alerte COTATION Toiture | str |
| Points singuliers en toiture hors vitrages horizontaux (Chien assis/lucarnes/cheminées/conduits) | `Oui/Non` |
| Présence de vitrages horizontaux | énum (4 valeurs) |
| COTATION Points singuliers en toiture | float |
| Commentaire COTATION Points singuliers en toiture | str |
| Alerte COTATION Points singuliers en toiture | str |
| norrx1d_plus_2_7, norrx1d_plus_4, norrrq99_plus_2_7, norrrq99_plus_4 | float |

### 3.3 Inondation par débordement — `kind_id = 5`

41 colonnes. Champs distinctifs :

| Colonne (`name`) | `type` |
|---|---|
| Id Site / Id Batiment / Id Section | str |
| Exposition_inondation_ppri | `Hors du zonage/Risque Faible/Risque Moyen/Risque Fort` |
| Exposition_inondation_remonte_de_nappes | énum (3 valeurs) |
| Présence d'une zone refuge pour les inondations | `Oui/Non` |
| Aménagement de la zone refuge | énum |
| Positionnement de la zone refuge | `Au-dessus des plus hautes eaux connues/Autre` |
| Plain-pied | `Oui/Non` |
| COTATION Zone refuge | float |
| Niveau le plus bas abritant des équipements | `Sous-sol/Rez-de-chaussée/Au-dessus du premier étage` |
| Niveau le plus bas abritant des activités | idem |
| Réseaux électriques séparés par hauteur d'eau | énum |
| Présence de portes-fenêtres en Rez-de-chaussée | `Oui/Non` |
| Entrave à l'entrée de l'eau prévue | `Aucune/Batardeaux/Possibilité de se fournir de sacs de sable` |
| Clapet anti-retour réseau EU | `Oui/Non` |
| Bâtiment dans une cuvette | `Oui/Non` |
| Aménagement de la parcelle | `Artificialisée foncée/Artificialisée claire/Végétalisée/Mixte` |
| COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement) | float |

### 3.4 Inondation par ruissellement — `kind_id = 6`

34 colonnes, thématiquement proches de l'inondation par débordement mais orientées matériaux/second-œuvre :

| Colonne (`name`) | `type` |
|---|---|
| Id Site / Id Batiment / Id Section | str |
| Matériaux second œuvre des sols des pièces exposées | énum (2 valeurs) |
| COTATION Matériaux second oeuvre des sols des pièces exposées | float |
| Matériaux second œuvre des murs des pièces exposées | énum (2 valeurs) |
| Isolation thermique des murs | `ITE/ITI/Aucune` |
| Prise en compte des crues pour l'isolation | `Oui/Non` |
| Réseau électrique en hauteur | `Oui/Non` |
| Equipements en hauteur | `Oui/Non` |
| Clapet anti-retour réseau EU | `Oui/Non` |
| norrx1d_plus_2_7, norrx1d_plus_4, norrrq99_plus_2_7, norrrq99_plus_4 | float |
| Bâtiment dans une cuvette | `Oui/Non` |
| Aménagement de la parcelle | énum (4 valeurs) |
| COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement) | float |

### 3.5 RGA (retrait-gonflement des argiles) — `kind_id = 7` ("Evaluation RGA")

38 colonnes :

| Colonne (`name`) | `type` |
|---|---|
| Id Site / Id Batiment / Id Section | str |
| `_latitude_` / `_longitude_` | float |
| Année de construction (ou dernière rénovation majeure) | float |
| nombre d'étages | float |
| ERP | `Oui/Non` |
| catégorie d'erp | `1/2/3/4/5` |
| Présence de fissures | `Oui/Non` |
| Végétation (RGA) | énum (4 valeurs : distance arbres/bâtiment) |
| Cotation Végétation (RGA) | float |
| Commentaires Cotation Végétation (RGA) | str |
| Alerte Cotation Végétation (RGA) | str |
| Fondations | énum (4 valeurs) |
| Respect des normes parasismiques | `Oui/Non` |
| Etude de sol | `Oui/Non` |
| Cotation Fondations | float |
| Sous-sol (RGA) | énum (3 valeurs) |
| Cotation Forme architecturale (RGA) | float |
| Pente de la parcelle | `Faible pente/Forte pente` |
| Perméabilité des pourtours | `Perméables/Imperméables` |
| Cotation Eaux pluviales à la parcelle (RGA) | float |
| Evacuation des eaux pluviales (RGA) | énum (3 valeurs) |
| Cotation Evacuation des eaux pluviales (RGA) | float |
| Zone de risque RGA | `Hors du zonage/Risque Faible/Risque Moyen/Risque Fort` |
| exposition_rga_surcout_rcp_45, exposition_rga_surcout_rcp_85 | `0% - 25%/25% - 50%/50% - 100%/100% - 200%/> 200%` |
| norswi_plus_2_7, norswi_plus_4 | float |

### 3.6 Différence structurante entre les 5 aléas

- Les colonnes `Id Site` / `Id Batiment` / `Id Section` sont **identiques et obligatoires** dans les 5 cas (clé de rapprochement, §2.4).
- Chaque aléa a son propre jeu de colonnes de type **"cotation" (float, saisie directe d'un score numérique par l'évaluateur)**, accompagnées systématiquement d'une colonne "Commentaires ..." (str) et "Alerte ..." (str) — ce triplet `Cotation X` / `Commentaires Cotation X` / `Alerte Cotation X` est un motif récurrent dans les 5 aléas.
- Chaque aléa a ses propres colonnes climatiques externes pré-calculées (ex. `tx35_plus_2_7` pour la canicule, `norrx1d_plus_2_7` pour les pluies/ruissellement, `norswi_plus_2_7` pour le RGA) — ce sont des indicateurs météo/climat qu'il faut fournir en entrée (float), pas des résultats calculés par l'app.
- RGA et Inondation par débordement partagent un motif de colonne "Zone de risque" en 4 niveaux (`Hors du zonage/Risque Faible/Risque Moyen/Risque Fort`), Canicule et Fortes pluies n'en ont pas d'équivalent direct.
- Aucun fichier ne comporte de colonne explicite désignant l'aléa (pas de colonne "type_aléa" ou "kind_id" dans la feuille) : **c'est la présence des colonnes spécifiques à un aléa qui identifie implicitement l'aléa concerné**, pas un champ dédié ni le nom de feuille, ni un paramètre séparé de la requête HTTP (`bat_add_xlsx.py`/`bat_prepare_import.py` ne prennent **aucun paramètre `kind_id` ou `aléa`** dans leur signature — seuls `file`, `group_id`, `nhead`).

---

## 4. Documentation existante trouvée dans le dépôt

- `backend/pyabcd/api/v1/endpoints/calculations/README_EXPORT.md` : documente le format d'export/réimport **du mécanisme admin** (`calculation_export.py`/`calculation_add.py`), avec un format à 8 feuilles (`Données_Completes`, `sheet_Inputs`, `sheet_Defaults`, `indicators{kind}{nom}`, `data{kind}{nom}`, `data_calculated{kind}{nom}`, `sheet_Ref`, `Metadonnees_Detaillees`). **Attention** : cette documentation décrit un comportement plus riche que le code actuel de `calculation_export.py`, qui délègue simplement à `Excel_writter(...).get_excel_bytes()` et **refuse explicitement `kind_id=-1`** :
```python
# backend/pyabcd/api/v1/endpoints/calculations/calculation_export.py, lignes 72-76
if kind_id == -1:
    return JsonResponse(
        {'error': 'Export multi-kind non supporté. Veuillez spécifier un kind_id valide.'},
        status=status.HTTP_400_BAD_REQUEST
    )
```
alors que le README affirme le contraire ("Mode tous les kinds (`kind_id = -1`)"). **Cette documentation est donc partiellement obsolète/aspirationnelle** — à ne pas utiliser telle quelle comme spécification du format d'entrée pour la génération par IA.
- `backend/pyabcd/api/v1/endpoints/buildings/ACCESS_KEYS_README.md` : concerne la génération de clés d'accès (formulaire public par bâtiment), sans rapport direct avec le format d'import Excel.
- Aucun test unitaire ni fixture `.xlsx` de test n'a été trouvé pour `bat_add_xlsx.py`/`bat_prepare_import.py`/`calculation_add.py` (recherche `find . -iname "*.xlsx"` côté tests et `tests/` : non trouvé dans le dépôt).
- Le dossier `flyway_migrations/` à la racine du dépôt est **vide** (0 fichier) : les migrations réelles de schéma se trouvent dans `backend/pyabcd/migrations/` (migrations Django classiques `0001_initial.py`...`0004_...py`, sans rapport avec les tables `inputs`/`indicators`/`kind`) et surtout dans `backend/pyabcd/migrations/data/*.sql` (dumps de données décrivant le schéma "métier" — c'est cette dernière source qui a servi de base à ce document).
- `SETUP.md` à la racine du dépôt ne documente pas pyabcd : c'est un fichier générique du framework d'outillage "Claudify" (non lié au métier).

---

## 5. Ne pas confondre avec l'autre mécanisme d'upload Excel du dépôt

`POST /v1/calculationadd` (backend `calculation_add.py`, fonction `upload_excel`, **réservé aux admins** via `A.admin()`) attend un tout autre type de fichier : un classeur méthodologique complet avec des **formules Excel** (feuilles `sheet_Inputs`, `sheet_Ref`, feuille d'indicateurs choisie par paramètre `indicator_sheet`), utilisé pour **créer ou remplacer la définition d'un `kind`** (les formules de calcul elles-mêmes), pas pour saisir des données de bâtiment :

```python
input_sheet = request.data.get('input_sheet')       # obligatoire
indicator_sheet = request.data.get('indicator_sheet') # obligatoire
header_rows = int(request.data.get('header_rows', 1))
...
ER.add_indicators(indicator_sheet, header_rows, header_rows + 1)
ER.add_inputs(input_sheet, header_rows, header_rows + 1, "sheet_Ref", 2, 3)
```

Ce n'est donc **pas** le mécanisme à cibler pour générer des fichiers de saisie de données par IA — il a été exploré ici uniquement pour clarifier la distinction (et parce qu'il a permis de retrouver, via `inputs.sql`, la liste exacte des colonnes attendues pour chaque aléa).

---

## 6. Synthèse opérationnelle pour générer un fichier Excel "prêt à importer"

Pour chaque aléa, un fichier généré par l'IA doit :
1. Contenir **une seule feuille** (peu importe son nom), qui sera la feuille active du classeur.
2. Avoir en **ligne 1** les en-têtes de colonnes, dans l'ordre de son choix (l'ordre n'est pas contraint), reprenant **exactement** (accents/casse/ponctuation inclus, tels que dans `pyabcd.inputs.name` ou la sortie de `GET /v1/valuedatas?kind_id=X`) les libellés voulus.
3. Inclure obligatoirement les colonnes `Id Site`, `Id Batiment`, `Id Section` (au moins une non vide par ligne ; idéalement les trois pour un rapprochement fiable).
4. Inclure les colonnes spécifiques à l'aléa visé (§3.1 à 3.5), avec des valeurs respectant les énumérations `type` **par précaution** (même si non strictement validées à l'import) car ces libellés sont ensuite utilisés tels quels par le moteur de calcul et l'UI.
5. Une ligne = un bâtiment/section (lignes 2, 3, ...).
6. Être envoyé en `POST /v1/bataddxlsx` avec `file` + `group_id` (+ `nhead=1` si la ligne d'en-tête est la ligne 1, valeur par défaut).

---

## 7. Incertitudes et zones grises à trancher

1. **Confidentialité/portée de l'accès** : l'import `bat_add_xlsx.py`/`bat_prepare_import.py` n'exige que `A.group(group_id)` (accès au groupe), pas de droit "admin", mais la page frontend qui l'utilise (`bats_import_simplified.component.ts`) est rangée sous `pages/admin/`. Non déterminé dans ce dépôt (le routing Angular et les guards de route n'ont pas été inspectés) : un utilisateur "standard front" peut-il réellement atteindre cette page, ou est-elle de facto réservée aux comptes admin côté routing/menu ? Cela conditionne si l'IA doit produire un fichier pour un "utilisateur front" au sens large ou pour un opérateur admin.
2. **Tolérance de nommage réelle en production** : le backend crée silencieusement une colonne parasite pour tout en-tête non reconnu (§2.5) au lieu de rejeter le fichier — un écart mineur dans un libellé généré par l'IA (accent oublié, espace en trop, un caractère différent de `pyabcd.inputs.name`) ne provoquera **aucune erreur visible**, mais rendra la donnée invisible pour le calcul de l'aléa. Il est donc fortement recommandé que les prompts IA récupèrent la liste des noms exacts via `GET /v1/valuedatas?kind_id={id}` (ou une copie à jour de `pyabcd.inputs`) plutôt que de les recopier "à la main" depuis ce document, qui peut devenir obsolète si la base évolue.
3. **`README_EXPORT.md` partiellement obsolète** (§4) : il documente un format d'export à 8 feuilles et un mode `kind_id=-1` que le code actuel de `calculation_export.py` refuse explicitement. Impossible de savoir, sans accès à l'historique git ou à l'équipe backend, si c'est le code ou la doc qui reflète l'intention cible — à vérifier auprès des développeurs avant de s'appuyer dessus pour un autre usage que celui documenté ici.
4. **Validation métier des "cotations"** : les colonnes `Cotation ...` (float) sont saisies directement par l'utilisateur/l'IA comme un score, sans qu'aucune plage (min/max) ne soit visible dans `pyabcd.inputs` (colonne `possible_values` vide dans tous les échantillons consultés) ni vérifiée par le code d'import. Aucune règle de plage numérique n'a été trouvée dans le dépôt — à confirmer auprès du métier si des bornes existent ailleurs (pas dans le code).
