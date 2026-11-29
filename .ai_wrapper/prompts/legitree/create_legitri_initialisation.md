# LEGITREE — Reconstruire la migration initiale à partir des arbres documentés

## Objectif

Le dépôt `legitree` porte aujourd'hui six migrations dont les données ne
correspondent plus au projet. Il faut les **remplacer par une initialisation
unique**, construite à partir des arbres réglementaires réellement décrits dans
les documents du dossier autorisé (PDF, PowerPoint, Word, Excel).

Le produit final est un jeu de fichiers SQL et une paire de migrations Django
qui, appliqués sur une base vide, donnent des arbres :

- **justes** — chaque branche vient d'un document, aucune n'est inventée ;
- **cohérents avec le moteur** — le formulaire les évalue comme le rédacteur
  l'entend ;
- **parfaitement affichés** — aucun lien croisé, aucun nœud traversé, aucune
  correction de position au chargement.

Ces trois exigences ne sont pas du même ordre. La première dépend des sources.
Les deux autres dépendent de règles précises, écrites et vérifiables, qui vivent
dans un seul document : **`migration_format.md`, à la racine du dépôt
`legitree`**.

## La référence qui fait autorité

**Lis `migration_format.md` en entier avant d'écrire la moindre ligne de SQL.**
Il décrit le fonctionnement réel du code — pas son intention — et porte
19 règles numérotées `R1` à `R19` ainsi que 17 requêtes de contrôle `C1` à `C17`.

Le présent prompt **ne les remplace pas** : il les met en séquence et ajoute ce
que `migration_format.md` ne peut pas savoir, c'est-à-dire comment passer d'un
PowerPoint à un arbre. Quand les deux semblent diverger, c'est
`migration_format.md` qui a raison, parce qu'il a été vérifié en rejouant le
moteur de rendu Angular sur les 21 arbres existants.

Deux rappels, parce qu'ils décident de tout le reste et qu'on les oublie :

- **Les variables sont globales.** `regulatory_vars` n'a pas de colonne `tree`.
  Une variable posée dans deux arbres est **une seule ligne** et **une seule
  question** dans le formulaire. Le catalogue de variables se construit donc
  **avant** le premier arbre, sur l'ensemble des documents (§ étape 3).
- **Le placement n'est pas décoratif.** `posx`/`posy` déterminent si les liens
  se croisent. Un placement au jugé produit des croisements ; l'algorithme de
  `R11` n'en produit aucun. Il se calcule (§ étape 7), il ne s'improvise pas.
- **Tout nœud traversé est recopié dans le document remis à l'utilisateur.** Il
  n'existe pas de nœud « technique » : le libellé d'un nœud de décision se lit
  dans le PDF final, entre deux tableaux d'obligations. Écris-le pour ce
  lecteur-là (§ étape 5, `R18`).

## Avant de commencer : deux périmètres, deux jeux d'outils

Cette chaîne écrit dans un dépôt et lit dans un autre dossier. Les deux ne sont
pas atteints par les mêmes outils, et **aucun des deux ne peut atteindre
l'autre** :

| Périmètre | Contenu | Outils |
|---|---|---|
| **Dépôt `legitree`** (`D:/gitlab/legitree` ou son équivalent) | `migration_format.md`, `backend/init-db/*.sql`, `backend/legitree/migrations/` | outils **natifs** : `Read`, `Write`, `Edit`, `Grep`, `Glob` |
| **Dossier autorisé d'`aiw`** | les PDF / PPTX / DOCX / XLSX qui décrivent les arbres | outils **`aiw`** : `workspace_*`, `pdf_*`, `pptx_*`, `word_*`, `excel_*` |

Vérifie les deux **avant** l'étape 1, dans cet ordre :

1. Appelle `workspace_status`. S'il ne pointe pas sur le dossier des documents
   sources, dis-le et propose `workspace_select` — une fenêtre s'ouvrira sur la
   machine de l'utilisateur. **Ne devine jamais un chemin** : l'outil ne prend
   aucun argument, c'est l'utilisateur qui choisit.
2. Ouvre `migration_format.md` avec l'outil natif `Read`. S'il est introuvable,
   la session n'a pas été lancée dans le dépôt `legitree` : arrête-toi et
   demande-le, plutôt que d'écrire les migrations ailleurs.

Le dossier autorisé ne doit **pas** être le dépôt `legitree` : les documents
sources et le code ne vivent pas au même endroit, et confondre les deux fait
écrire la migration dans le dossier de l'utilisateur.

## Ce qui est remplacé, ce qui ne l'est pas

État actuel de `backend/legitree/migrations/` :

| Migration | Rôle | Sort |
|---|---|---|
| `0001_initial.py` | tables `roles`, `users`, `profil` — l'authentification | **conservée**, c'est la base de la chaîne de dépendances |
| `0002_regulatory_vars.py` → `0005_regulatory_links.py` | quatre `RunPython` qui rejouent chacun un `CREATE TABLE` | remplacées par **une** migration de schéma |
| `0006_regulatory_data_r01r22.py` | purge puis rechargement des 21 arbres depuis les `*_v2.sql` | remplacée par **une** migration de données |

Cible : `0001_initial` → `0002_regulatory_schema` → `0003_regulatory_data`.

**Trois conséquences à annoncer à l'utilisateur avant de supprimer quoi que ce
soit**, et à faire valider :

- Une base **déjà déployée** porte les noms `0002_regulatory_vars` …
  `0006_regulatory_data_r01r22` dans sa table `django_migrations`. Les
  renommer casse l'historique. Le nettoyage se fait à la main :
  ```sql
  DELETE FROM django_migrations
  WHERE app = 'legitree' AND name <> '0001_initial';
  ```
  puis `python manage.py migrate legitree --fake-initial`. Si l'utilisateur ne
  veut pas toucher aux bases existantes, **la solution de repli est de garder la
  numérotation et d'ajouter un `0007`** qui purge et recharge, sur le modèle
  exact de `0006`. Pose la question, ne tranche pas seul.
- La purge efface la colonne `regulatory_nodes.ref`, qui contient les
  vérifications Légifrance accumulées par le bouton « Vérifier les références
  réglementaires ». **Elles seront à relancer** après la migration.
- Les fichiers `backend/init-db/regulatory_{vars,trees,nodes,links}_v2.sql` sont
  les données actuelles. Ne les modifie pas : écris de **nouveaux** fichiers et
  supprime les anciens à la fin, quand les contrôles passent.

---

## Étape 1 — inventorier le dossier autorisé

Avec `workspace_list`, parcours le dossier autorisé et dresse l'inventaire des
documents. Classe-les par **thème réglementaire** (le futur arbre), pas par
format : un même thème peut être décrit par un PowerPoint de synthèse **et** un
PDF réglementaire détaillé, et les deux se complètent.

Écris cet inventaire dans `ai_wrapper/legitree/00-inventaire.md` du dépôt
`legitree`, avec l'outil natif `Write` : une ligne par document, son thème
supposé, son format, et ce qu'on en attend (la logique de décision ? le contenu
des obligations ? les deux ?).

Deux pièges de cette étape :

- **Un fichier n'est pas un arbre.** Un document peut couvrir plusieurs thèmes,
  ou n'être qu'une annexe. C'est le thème réglementaire qui définit l'arbre, pas
  le découpage des fichiers.
- **Ne lance rien avant d'avoir montré l'inventaire à l'utilisateur.** C'est le
  seul moment où il peut dire « celui-là est périmé » ou « il en manque un »,
  et le seul où cela ne coûte rien.

## Étape 2 — lire les sources

Selon le format :

| Format | Outils | À savoir |
|---|---|---|
| `.pptx` | `pptx_inspect` en `structure` puis en `contenu` | lecture seule et locale, aucun coût |
| `.docx` | `word_describe`, `word_outline`, `word_read_body`, `word_read_table` | idem |
| `.xlsx` | `excel_describe` puis `excel_read` | lire en mode `values` **et** `formulas` si des seuils sont calculés |
| `.pdf` | `pdf_status` → `pdf_transcribe` → `pdf_describe` → `pdf_read` | **le document sort de la machine et la transcription est facturée à la page** |

Le PDF mérite trois précautions, toutes écrites dans la docstring de l'outil :

1. Appelle `pdf_status` d'abord : sans clef d'API, rien ne fonctionnera, et
   `pdf_set_key` ouvre la fenêtre de saisie.
2. **Annonce l'appel avant de le faire**, en disant pourquoi. Si le PDF vient
   d'un traitement de texte et porte déjà sa couche texte, la passerelle ne le
   sait pas : elle le transcrira et le facturera quand même. Propose alors le
   paramètre `pages` pour se limiter aux pages utiles.
3. **Cite toujours la confiance renvoyée avec le texte.** Un arbre réglementaire
   bâti sur une transcription à faible score doit être signalé comme tel, pas
   lissé.

## Étape 3 — le catalogue de variables, avant tout arbre

C'est l'étape qui conditionne la cohérence de l'ensemble, et celle qu'on est
tenté de sauter.

Relis **tous** les documents, et liste toutes les questions discriminantes
qu'ils posent : type de bâtiment, catégorie ERP, surface, date de construction,
présence de tel équipement… Puis **fusionne** : deux documents qui demandent
« le type de bâtiment » demandent la **même** variable, avec le **même** `prop`.

Produis `ai_wrapper/legitree/01-variables.md` (outil natif `Write`), un tableau :

| id | name | type | prop | question.name | question.help | thèmes qui l'utilisent | source |
|---|---|---|---|---|---|---|---|

Les contraintes, toutes issues de `migration_format.md` :

- `name` en `snake_case`, sans espace — c'est aussi la **clef d'import CSV** du
  formulaire.
- `type` ∈ `float` · `date` · `list_u` · `list_m`. Il n'y a **pas** de type
  `bool` : un oui/non est une `list_u` de `prop = 'Oui;Non'`.
- `prop` : options séparées par `;`, **jamais de `;` dans un libellé**, pas de
  `;` final, pas de `;;`, pas d'espace en début ou fin d'option. Pour un
  `float`, `prop` vaut `min;max` et n'est qu'indicatif. Pour une `date`,
  `prop` est vide.
- `question` est un **JSON valide** `{"name": "...", "help": "..."}` : `name`
  est la question affichée, `help` l'infobulle. Un JSON invalide fait retomber
  le formulaire sur le `snake_case`.
- Quand un thème peut laisser l'utilisateur dans l'ignorance, prévois une option
  `Non renseigné` **dans le `prop`** — c'est ce qui permettra une branche
  « Se renseigner ». Le jeu actuel contient exactement ce bug : le lien 10012
  teste `Non renseigné` sur une variable dont le `prop` ne l'a jamais contenue,
  et la branche est morte depuis toujours.

**Fais valider ce catalogue par l'utilisateur avant l'étape 4.** Chaque variable
ajoutée après coup oblige à reprendre les arbres déjà écrits ; chaque doublon
non détecté fait poser deux fois la même question dans le formulaire.

## Étape 4 — un arbre par thème : extraire la logique

Pour chaque thème, écris `ai_wrapper/legitree/02-arbre-{thème}.md` avant tout
SQL. Ce fichier décrit l'arbre en clair, et c'est lui qu'on relit :

- **le nœud racine** : la première question du thème ;
- **chaque nœud** : son libellé, son type (question ou conclusion), et pour une
  conclusion le tableau d'obligations avec sa source (document + page ou
  diapositive) ;
- **chaque lien** : `parent → enfant`, la variable testée, l'opérateur, les
  valeurs, et **la phrase du document qui le justifie**.

Les règles de structure, à appliquer pendant l'extraction et non après :

- **Un nœud ne pose qu'une seule question** (`R6`) : tous ses liens sortants
  portent la même variable. Deux critères combinés se modélisent en **chaîne**
  de deux nœuds — il n'existe aucun « ET » dans le moteur, seulement le OU.
- **Toutes les valeurs mènent quelque part** (`R5`) : pour chaque nœud et chaque
  option de son `prop`, il faut soit une branche `dans` explicite, soit une
  branche fourre-tout `dans pas 'la;liste;complète'`. Sinon l'utilisateur voit
  la question et plus rien après. Trois impasses de ce type existent aujourd'hui.
- **Un seul nœud racine par arbre** (`R1`), aucun cycle. Un nœud sans lien
  entrant est affiché **sans condition**, en permanence.
- **Évite les nœuds convergents** (`R12`) : un nœud à plusieurs parents rend le
  tracé non planaire. Duplique la sous-branche partagée. C'est la seule cause
  des 14 croisements résiduels de l'arbre R19 actuel.

### 4.1 Ce qu'un lien peut exprimer

Un lien porte **une variable, un opérateur, une ou plusieurs valeurs**, et rien
d'autre. Le tableau ci-dessous couvre tout ce qui est exprimable ; ce qui n'y
figure pas ne l'est pas.

| Type de variable | Opérateurs admis | `values` | Sens |
|---|---|---|---|
| `list_u` (choix unique) | `dans` · `pas dans` | une option du `prop`, ou plusieurs séparées par `;` | la réponse est / n'est pas dans la liste |
| `list_m` (choix multiple) | `dans` · `pas dans` · `dans pas` | idem | voir 4.2 — les trois diffèrent |
| `float` | `⩽` `<` `=` `>` `⩾` | **un seul nombre** (tout ce qui suit un `;` est ignoré) | comparaison numérique |
| `date` | `⩽ + ` `< + ` `= + ` `> + ` `⩾ + ` et `⩽ - ` `< - ` `= - ` `> - ` `⩾ - ` | **`date;durée`**, ex. `1949-01-01;0000-00-00` | la réponse comparée à (date ± durée) |

Les caractères, à recopier tels quels : `⩽` est **U+2A7D**, `⩾` est **U+2A7E** —
ce ne sont **pas** `≤` (U+2264) ni `≥` (U+2265). Les opérateurs de date portent
**un espace avant ET après le signe, espace final compris** : `'⩾ + '` fonctionne,
`'⩾ +'` ne correspond à aucune branche du moteur et la condition est toujours
fausse.

Deux non-dits importants :

- **`=` sur une variable de liste ne correspond à rien** : la condition serait
  toujours fausse. Une égalité de liste s'écrit `dans 'la_valeur'`.
- **Il n'y a pas de type booléen.** Un oui/non est une `list_u` de
  `prop = 'Oui;Non'`, testée avec `dans 'Oui'`.

### 4.2 `dans`, `pas dans`, `dans pas` — la table de vérité

Pour un lien portant `values = 'A;B'` :

| Réponse de l'utilisateur | `dans` | `pas dans` | `dans pas` |
|---|:--:|:--:|:--:|
| question non répondue | faux | **faux** | faux |
| cases toutes décochées (`''`) | faux | **VRAI** | faux |
| `A` | **VRAI** | faux | faux |
| `C` (hors liste) | faux | **VRAI** | **VRAI** |
| `A;B` | **VRAI** | faux | faux |
| `A;C` | **VRAI** | faux | **VRAI** |
| `C;D` | faux | **VRAI** | **VRAI** |

- `dans` = **au moins une** réponse appartient à la liste ;
- `pas dans` = **aucune** n'y appartient ;
- `dans pas` = **au moins une** n'y appartient pas.

Sur une `list_u`, `pas dans` et `dans pas` sont équivalents. Sur une `list_m`,
non : pour la réponse `A;C`, `pas dans` est faux et `dans pas` est vrai.

**Préfère `dans pas` à `pas dans` sur une `list_m`** : quand l'utilisateur coche
puis décoche tout, la valeur devient `''` et `pas dans` bascule à vrai, ce qui
ouvre une branche que personne n'a demandée.

### 4.3 Plusieurs liens entre deux mêmes nœuds

Plusieurs liens `P → E` forment un **OU** : le moteur active `E` dès qu'un seul
est vrai. Il n'existe aucun ET — un ET s'écrit en **chaîne** de deux nœuds.

Deux fusions ont lieu, et elles n'ont pas la même clef :

| Où | Clef de fusion | Effet |
|---|---|---|
| éditeur admin | `(parent, child, var, function)` | les liens fusionnés ne dessinent **qu'une seule route** ; c'est ce nombre-là qui compte pour `R9` |
| formulaire | `(parent, child, function)` — **sans la variable** | deux liens de variables différentes sont fusionnés et **une condition disparaît** |

D'où la convention à appliquer :

| Ce que tu veux exprimer | Ce que tu écris |
|---|---|
| « catégorie 1, 2, 3 ou 4 » → même conclusion | **quatre liens** `dans '1ère catégorie'`, `dans '2ème catégorie'`, … tous avec la même variable et le même opérateur. L'éditeur n'en dessinera qu'un. |
| « tout sauf L, CTS, REF et PS » | **un seul lien** `dans pas 'L;CTS;REF;PS'`. Jamais quatre liens séparés. |
| « ERP **et** plus de 250 m² » | **deux nœuds en chaîne** : `A --bat_type dans 'ERP'--> N --bat_sdp > '250'--> B` |
| « ERP **ou** IGH » (une seule variable) | deux liens `dans 'ERP'` et `dans 'IGH'`, ou un seul `dans 'ERP;IGH'` — les deux sont équivalents |
| « ERP **ou** surface > 250 m² » (deux variables) | **interdit sur un même nœud** : `R6` impose une variable par nœud. Duplique la branche. |

Trois interdits, tous silencieux :

- **`R7` — jamais deux liens `P → E` de même opérateur et de variables
  différentes.** Le formulaire les fusionne en ignorant la variable ; l'éditeur,
  lui, affiche deux liens corrects. Rien ne signale la perte.
- **Ne jamais éclater une exclusion.** `dans pas 'A'` OU `dans pas 'B'` est vrai
  dans presque tous les cas, alors que `dans pas 'A;B'` ne l'est que pour une
  réponse réellement hors de `{A,B}`.
- **Ne jamais mettre deux variables sur les liens sortants d'un même nœud**
  (`R6`) : le formulaire poserait deux questions simultanées reliées par un OU
  implicite, illisible pour l'utilisateur.

### 4.4 Chaque valeur du `prop` doit mener quelque part

C'est `R5`. Pour chaque nœud de décision, prends le `prop` de sa variable et
vérifie option par option qu'une branche la couvre — soit un `dans` explicite,
soit la branche fourre-tout `dans pas 'liste;complète'`. Une option non couverte
est une impasse : le formulaire affiche la question puis plus rien.

Le jeu actuel en contient trois, dont le nœud 1084 qui n'a pas de branche pour
`IGH` ni pour `Habitation`.

Note enfin, dans `02-arbre-{thème}.md`, la **phrase du document source** qui
justifie chaque lien. C'est ce qui permettra la relecture métier de l'étape 10,
et c'est irrécupérable une fois la source refermée.

## Étape 5 — rédiger le contenu HTML des nœuds

**Le point le plus contre-intuitif de tout ce chantier : il n'existe aucune
notion de nœud « technique ».** `getDiplay()` recopie le `html_element` de
**chaque nœud traversé** dans le document remis à l'utilisateur — les nœuds de
décision comme les feuilles. Lis le § 5bis de `migration_format.md` avant
d'écrire le premier libellé.

Mesuré sur l'arbre R03 actuel, pour un ERP de 1ʳᵉ catégorie de type L :

```
<h1>R03 - Éclairage de sécurité</h1>      ← nom de l'arbre, ajouté automatiquement
<p>R03 - Éclairage de sécurité</p>        ← nœud 1011, décision
<p>ERP - catégorie ERP</p>                ← nœud 1014, décision
<p>ERP 1er groupe - type ERP spécial</p>  ← nœud 1015, décision
<table>…</table>                          ← nœud 1017, la seule ligne utile
```

Trois lignes de plomberie d'éditeur pour un tableau d'obligations. « ERP -
catégorie ERP » ne veut rien dire pour le destinataire.

### 5.1 Nœuds de décision — écrire pour le lecteur du document (`R18`)

Un libellé de nœud de décision est un **intertitre du rapport final**. Écris-le
pour celui qui recevra le PDF, pas pour celui qui construit l'arbre.

| À éviter | À écrire |
|---|---|
| `<p>ERP - catégorie ERP</p>` | `<p>Établissement recevant du public — 1er groupe (catégories 1 à 4)</p>` |
| `<p>Radon - bat_thermal (sans hébergement)</p>` | `<p>Établissement thermal sans partie hébergement</p>` |
| `<p>DPE ERP 1er groupe - Surface > 250 m² ?</p>` | `<p>ERP du 1er groupe de plus de 250 m²</p>` |

Quatre règles, toutes issues de `R18` :

- **un constat, pas une question.** La question est déjà posée dans le
  formulaire par `question.name` de la variable ; la répéter dans le document
  produit un texte qui interroge son lecteur ;
- **aucun nom de variable, aucun code interne**, aucun numéro de nœud, aucune
  abréviation d'éditeur. Le jeu actuel compte 8 nœuds fautifs sur 73, dont un
  qui affiche littéralement `bat_thermal` ;
- **le plus court libellé qui reste vrai est le bon** ;
- **un `<p></p>` vide est légitime** pour un nœud-relais qui n'existe que pour
  respecter `R2` : il ne produit alors aucune ligne parasite. Mais il rend le
  nœud muet dans l'éditeur — n'y recours que faute d'intertitre qui ait du sens.

Pour les conclusions sans obligation, garde les libellés du jeu actuel :
`Non concerné`, `Se renseigner`, `Aucune obligation`. Le lecteur les reconnaît
d'un arbre à l'autre.

### 5.2 Feuilles d'obligations — le tableau canonique (`R19`)

**Uniformise.** Les documents sources auront chacun leur présentation : colonnes
en plus, colonnes en moins, synonymes (« Obligations » pour « Nature des
vérifications », « Intervenant » pour « Nature de l'intervenant »). **Ramène-les
tous à un seul modèle**, et signale dans le rapport final ce que tu as dû plier.

Ce n'est pas une préférence esthétique. Dans l'export CSV, deux tableaux ne
fusionnent que si leurs en-têtes sont **strictement identiques** après
normalisation — laquelle supprime les accents, donc un simple singulier suffit à
les séparer. Le jeu actuel, avec ses 4 variantes, produit **4 tableaux CSV au
lieu d'un** : 41 nœuds d'un côté, 11 + 7 + 2 de l'autre.

L'en-tête canonique, au mot près :

```html
<table border="1" style="border-collapse:collapse;width:100%;font-size:13px">
<thead><tr>
  <th>Point de surveillance</th>
  <th>Nature des vérifications</th>
  <th>Fréquence</th>
  <th>Nature de l'intervenant</th>
  <th>Références réglementaires</th>
</tr></thead>
<tbody>
  <tr><td>…</td><td>…</td><td>…</td><td>…</td><td>…</td></tr>
</tbody>
</table>
```

Comment y ramener une source qui ne s'y prête pas :

| Ce que dit la source | Ce que tu écris |
|---|---|
| une colonne « Obligations » / « Mesures » / « Exigences » | → **Nature des vérifications** |
| une colonne « Intervenant » / « Par qui » / « Opérateur » | → **Nature de l'intervenant** |
| « Périodicité » / « Tous les X ans » | → **Fréquence** |
| « Texte de référence » / « Base légale » | → **Références réglementaires** |
| une colonne supplémentaire (observations, sanctions…) | fusionne-la dans la cellule la plus proche, ou mets-la en ligne `colspan` de pied de tableau |
| une colonne manquante | garde la colonne, laisse la cellule vide |

Contraintes de forme, toutes vérifiables et toutes assorties d'une panne réelle :

| Contrainte | Ce qui casse sinon |
|---|---|
| exactement ces 5 en-têtes | un tableau CSV supplémentaire |
| **au moins une ligne de corps** en plus de l'en-tête | `extract_real_table()` renvoie vide, `downloadCSV()` lève une exception et **l'export CSV entier ne produit plus rien** |
| un seul `<table>` par nœud, non imbriqué | les tableaux imbriqués sont retirés avant lecture des lignes |
| jamais un tableau de 2 lignes à **une seule cellule** | il serait pris pour un « tableau-tag » et son contenu deviendrait une colonne de regroupement |
| `border="1"` et le `style` inline | le front ajoute `class="styled-table"` mais ne fournit ni bordure ni largeur |

Conventions de contenu, à conserver :

- une cellule vide `<td></td>` signifie « idem ligne précédente » — ne répète pas ;
- `colspan` est admis pour une ligne de remarque en pied de tableau ;
- la colonne « Références réglementaires » est **lue par le scan Légifrance** :
  écris les références comme Légifrance les nomme (`Arrêté du 25 juin 1980`,
  `CCH L111-1`, `R123-12`). C'est ce qui décide de la couleur du nœud dans
  l'éditeur ;
- **`<h1>`…`<h6>` ne sont pas du texte** : dans l'export CSV ils deviennent des
  colonnes de regroupement (`tag_1`, `tag_2`…). Le nom de l'arbre occupe déjà
  `tag_1`. N'en ajoute que si tu veux délibérément un second niveau de
  regroupement — jamais pour grossir un titre.

En admin, le contenu s'affiche dans une zone de ~170 px de haut avec ascenseur ;
dans le formulaire il est rendu en pleine largeur. Ne raccourcis pas un tableau
pour qu'il « tienne » : c'est le formulaire qui compte.

## Étape 6 — allouer les identifiants

`R10` et `R14`. L'ordre des `id` de nœuds **est** l'ordre du document produit par
le formulaire : il n'y a aucun tri à l'affichage.

- Numérote les nœuds **dans l'ordre de lecture** : la racine, puis rangée par
  rangée, de gauche à droite.
- Un bloc d'ids par arbre, avec de la marge pour insérer plus tard : nœuds dans
  les `1xxx`, liens dans les `10xxx`, arbres et variables à partir de 1.
- Les ids sont écrits **explicitement** dans les `INSERT`. La séquence `serial`
  est réalignée à la fin de la migration (`R13`), sinon la première création
  depuis l'IHM entrera en collision.

## Étape 7 — calculer le placement

C'est un calcul, pas une esthétique. Un placement au jugé produit des
croisements ; l'algorithme ci-dessous n'en produit aucun. Il a été rejoué sur
les 21 arbres existants : **20 sur 21 passent à zéro défaut**, le seul rétif
étant celui qui viole `R12` (nœuds convergents).

### 7.1 Ce que `posx` et `posy` commandent

Ce sont des **indices de grille**, pas des pixels : le nœud occupe
`left = 350 × posx`, `top = 350 × posy + 50`, en 300 × 300 px. Les colonnes et
rangées vides sont autorisées, elles font simplement du blanc.

Un lien n'est pas une flèche : c'est une **polyligne en trois segments** —
descente sous le parent, traversée horizontale dans la gouttière de 50 px,
descente jusqu'au haut de l'enfant. Il n'y a **aucune tête de flèche** : le sens
se lit uniquement par « le parent est au-dessus ». Un lien qui remonte ou reste
sur la même rangée est illisible, et son segment d'arrivée, de hauteur négative,
disparaît purement et simplement.

Les liens sont dessinés **par-dessus** les nœuds : une verticale qui traverse un
nœud se voit. Le § 3 de `migration_format.md` donne les formules exactes.

### 7.2 L'algorithme, arbre par arbre

1. **`posy` = longueur du plus LONG chemin depuis la racine.** Pas le plus
   court : c'est ce qui garantit qu'un parent est toujours strictement
   au-dessus de tous ses enfants.
2. **Parcours en profondeur, de gauche à droite**, dans l'ordre des liens.
   Chaque **feuille** rencontrée reçoit la colonne libre suivante.
3. **Chaque nœud interne est centré sur ses enfants** :
   `posx = (posx du premier enfant + posx du dernier enfant) // 2`.
4. **Collision dans une rangée → décale d'un cran à droite**, et recommence le
   test.

### 7.3 Exemple complet, déroulé

Racine `A` qui distingue quatre cas ; le cas `D` se subdivise en deux, le cas
`E` en un.

```
rangée 0                  A (col 2)
               ┌──────┬──────┴───┬─────────┐
rangée 1     B (0)  C (1)     D (2)      E (4)
                            ┌───┴───┐       │
rangée 2                  F (2)   G (3)   H (4)
```

Le déroulé, dans l'ordre où l'algorithme décide :

| # | nœud | rôle | calcul | posx | posy |
|---:|---|---|---|---:|---:|
| 1 | B | feuille | 1ʳᵉ colonne libre | 0 | 1 |
| 2 | C | feuille | colonne libre suivante | 1 | 1 |
| 3 | F | feuille | colonne libre suivante | 2 | 2 |
| 4 | G | feuille | colonne libre suivante | 3 | 2 |
| 5 | D | interne | centre de F (2) et G (3) → `(2+3)//2` | **2** | 1 |
| 6 | H | feuille | colonne libre suivante | 4 | 2 |
| 7 | E | interne | centre de H seul | **4** | 1 |
| 8 | A | racine | centre de B (0) et E (4) → `(0+4)//2` | **2** | 0 |

Plages de colonnes occupées : `B={0}`, `C={1}`, `D={2,3}`, `E={4}`. Contiguës,
disjointes, dans l'ordre des parents, et chaque parent est dans la sienne.
Résultat passé au simulateur de rendu : **7 routes, largeur 5 colonnes, zéro
croisement, zéro traversée**.

Remarque : `A`, `D` et `F` partagent la colonne 2. C'est normal et souhaitable —
un enfant unique ou central se place à l'aplomb de son parent, ce qui donne un
lien parfaitement vertical.

### 7.4 Les quatre invariants à contrôler ensuite

Ce sont eux qui suppriment les croisements, pas l'algorithme lui-même. Vérifie-les
explicitement, arbre par arbre :

1. **`child.posy = parent.posy + 1` pour TOUS les liens** (`R2`). Un saut de
   rangée fait descendre une verticale à travers les rangées intermédiaires :
   elle traverse tout nœud placé dans la même colonne. Si un saut est
   structurellement nécessaire, insère un **nœud-relais**.
2. **`(tree, posx, posy)` unique** (`R4`). Une collision déclenche un décalage
   automatique en cascade au chargement, et la mise en page affichée n'est plus
   celle écrite : sur l'arbre R06 actuel, une seule collision déplace huit nœuds.
3. **Plages contiguës, disjointes, ordonnées, parent à l'intérieur.** Les trois
   manières de rater cet invariant ont chacune été mesurées :

   | Anti-motif | Effet |
   |---|---|
   | plages de frères **entrelacées** | croisements (R03 réel : 4) |
   | plages disjointes mais **ordre inversé** par rapport aux parents | croisements (5 mesurés) |
   | plages disjointes et ordonnées mais **parent hors de sa plage** | croisements (4 mesurés) |

4. **Au plus 8 routes par rangée** (`R9`) — une « route » étant un lien **après**
   fusion `(parent, child, var, function)`, donc les 16 liens qui partagent
   parent, enfant, variable et opérateur ne comptent que pour **une**. Au-delà de
   8, les traits horizontaux sont espacés de `25 / nombre` px, soit moins que
   leur épaisseur de 2 px. Une rangée trop chargée se coupe en deux niveaux.

### 7.5 L'ordre des liens compte aussi

Les points de départ et d'arrivée sont répartis sur la largeur des nœuds dans
**l'ordre où les liens sont lus**, lui-même dérivé du `posx` de l'enfant. C'est
ce qui fait qu'un éventail de branches ne se croise pas.

Deux conséquences pratiques :

- **Écris les liens d'un même parent dans l'ordre gauche → droite de leurs
  enfants.** Ce n'est pas obligatoire — le front retrie — mais cela rend le SQL
  relisible et l'ordre des `id` cohérent avec le dessin.
- **Ne laisse aucune collision de position** (`R4`) : le tri des liens est
  calculé sur les `posx` de la base, alors que le dessin utilise les `posx`
  corrigés. Tant qu'il n'y a pas de collision, les deux coïncident. Dès qu'il y
  en a une, ils divergent et des liens se croisent.

Consigne les positions retenues dans `ai_wrapper/legitree/02-arbre-{thème}.md`,
avec une grille en texte comme celle du 7.3 : c'est relisible, et c'est ce qu'on
comparera au rendu réel à l'étape 10.

## Étape 8 — écrire les fichiers SQL

Quatre fichiers dans `backend/init-db/`, avec l'outil natif `Write`, dans cet
ordre de dépendance :

| Fichier | Contenu |
|---|---|
| `regulatory_schema.sql` | les quatre `CREATE SCHEMA` / `CREATE TABLE IF NOT EXISTS`, repris **tels quels** des `regulatory_{vars,trees,nodes,links}.sql` actuels |
| `regulatory_vars_init.sql` | le catalogue de l'étape 3 |
| `regulatory_trees_init.sql` | un `INSERT` par arbre, `(id, name)` |
| `regulatory_nodes_init.sql` | les nœuds, ids croissants, groupés par arbre |
| `regulatory_links_init.sql` | les liens, groupés par arbre |

Le gabarit complet, commenté, est au § 7.1 de `migration_format.md` : **pars de
lui**, ne réinvente pas la forme.

Les colonnes à remplir, et elles seules :

```sql
regulatory_vars  (id, name, type, prop, question)
regulatory_trees (id, name)
regulatory_nodes (id, tree, html_element, posx, posy)
regulatory_links (id, tree, parent, child, var, function, values)
```

Ne remplis **jamais** `parent_id`, `child_id`, `var_id` (colonnes mortes : le
code lit `parent`, `child`, `var`), ni `ref`, `name`, `type`, `value` sur les
nœuds, ni les six colonnes descriptives de `regulatory_trees`.

Deux détails d'écriture qui font échouer la migration :

- **Les apostrophes se doublent** (`l''intervenant`). Le découpeur de la
  migration gère `''` à l'intérieur des littéraux, mais pas les `$$…$$`. Le HTML
  des nœuds en est plein : c'est la première cause d'échec.
- **Encode en UTF-8**, et vérifie les accents des `values` : ils doivent
  correspondre **caractère pour caractère** à une option du `prop` (`R8`). Le
  jeu actuel contient deux liens qui écrivent `Autres Établissements` là où le
  `prop` dit `Autres Etablissements` — la branche ne se déclenche jamais, et
  rien ne le signale.

## Étape 9 — écrire les migrations Django

Dans `backend/legitree/migrations/`, avec l'outil natif `Write` :

- `0002_regulatory_schema.py` — dépend de `0001_initial`, rejoue
  `regulatory_schema.sql` ;
- `0003_regulatory_data.py` — dépend de `0002_regulatory_schema`, purge les
  quatre tables puis rejoue les quatre fichiers de données **dans l'ordre
  vars → trees → nodes → links**, et termine par le `setval` des séquences.

Reprends `_split_statements()` de `0006_regulatory_data_r01r22.py` **tel quel** :
il gère les `''` échappés et retire les commentaires `--` et `/* */` hors
littéraux. Le squelette est au § 7.2 de `migration_format.md`.

Supprime ensuite `0002_regulatory_vars.py` … `0006_regulatory_data_r01r22.py`
et les fichiers `regulatory_*_v2.sql` — **seulement après** que l'étape 10 est
passée, et seulement si l'utilisateur a validé la décision d'historique prise en
tête de ce prompt.

## Étape 10 — contrôler

Trois niveaux, dans l'ordre, et aucun n'est facultatif.

**1. Les requêtes `C1` à `C17`** du § 8 de `migration_format.md`. Toutes doivent
renvoyer **zéro ligne**, sauf `C5b` et `C11` qui sont informatives et `C17` qui
demande une relecture. Trois d'entre elles portent sur le contenu et sont faciles
à oublier : `C15` (en-tête de tableau non canonique), `C16` (tableau sans ligne de
corps) et `C17` (libellé de nœud de décision qui trahit une note d'éditeur).
Ajoute la requête récursive de détection de cycle donnée à la suite. Si aucune base n'est disponible pour les exécuter, dis-le franchement et
reproduis chaque contrôle par lecture des fichiers SQL — mais ne prétends pas
qu'ils sont passés.

**2. Le placement, rejoué.** Écris un petit script de vérification qui relit tes
fichiers SQL et reproduit la géométrie décrite au § 3 de `migration_format.md` :
position des nœuds, tracé en trois segments, décalages `parentHor` /
`parentVert` / `childVert`. Il doit rapporter **zéro croisement** et **zéro
traversée de nœud**. C'est exactement ainsi que les défauts des arbres actuels
ont été mesurés, et c'est le seul contrôle qui atteste la règle `R11`.

**3. La relecture métier, et la relecture du document produit.** Pour chaque
arbre, rejoue à la main deux ou trois parcours typiques. Vérifie deux choses
distinctes :

- que le parcours aboutit à la conclusion attendue par le document source. Le
  moteur ne connaît que le OU : un parcours qui devrait exiger deux conditions
  et n'en exige qu'une est un défaut de modélisation, pas de saisie ;
- **que la suite de `html_element` traversés se lit comme un document.**
  Écris-la à la file, comme le fera `getDiplay()`, et relis-la. Si une ligne ne
  veut rien dire pour le destinataire, c'est un libellé à réécrire (`R18`), pas
  une fatalité.

Livre enfin un `ai_wrapper/legitree/03-rapport.md` : arbres produits, nombre de
nœuds et de liens par arbre, variables du catalogue, résultat des trois niveaux
de contrôle, et — surtout — **la liste des points où les documents sources
étaient ambigus** et ce que tu as tranché.

---

## Les dix pièges, en une page

Ils viennent tous d'un défaut observé dans les données actuelles. Aucun ne
produit d'erreur visible.

| # | Piège | Ce qui se passe |
|---|---|---|
| 1 | Une `values` qui ne correspond pas exactement à une option du `prop` | la branche n'est jamais atteinte, sans le moindre avertissement |
| 2 | Une option du `prop` sans branche correspondante | impasse : la question s'affiche, rien ne suit |
| 3 | Deux nœuds à la même `(posx, posy)` | décalage automatique en cascade : la mise en page affichée n'est plus celle écrite |
| 4 | `child.posy ≠ parent.posy + 1` | verticale qui traverse les nœuds intermédiaires, ou segment de hauteur négative qui disparaît |
| 5 | Une exclusion éclatée en plusieurs liens | la branche fourre-tout devient vraie dans tous les cas |
| 6 | Deux liens mêmes nœuds, même opérateur, variables différentes | le formulaire les fusionne et perd une condition ; l'éditeur, lui, affiche tout correctement |
| 7 | Un opérateur `date` sans espace final, ou sans durée dans `values` | condition toujours fausse |
| 8 | Un libellé de nœud de décision écrit pour l'éditeur | il apparaît tel quel dans le PDF remis à l'utilisateur |
| 9 | Un en-tête de tableau qui varie d'une feuille à l'autre | l'export CSV se scinde en autant de tableaux que de variantes |
| 10 | Un tableau réduit à sa ligne d'en-tête | l'export CSV **entier** lève une exception et ne produit rien |

## Cadence et validations

Les étapes 1 à 7 ne demandent **aucune validation** : elles lisent le dossier
autorisé et écrivent des fichiers de travail dans le dépôt. Seules exceptions,
`pdf_transcribe` (le document sort de la machine, la transcription est facturée)
et `workspace_select`.

Les étapes 8 et 9 écrivent dans le dépôt avec les outils natifs — pas de fenêtre
non plus, mais ce sont elles qui remplacent l'existant. **Marque une pause
avant l'étape 9** : montre à l'utilisateur les fichiers SQL produits et le
rapport de contrôle de l'étape 10 niveaux 1 et 2 **avant** de toucher aux
migrations, jamais après.

Ne traite pas les thèmes en parallèle tant que le catalogue de variables n'est
pas figé. Une fois qu'il l'est, un thème = une chaîne indépendante (étapes 4 à
7), et elles peuvent avancer de front.
