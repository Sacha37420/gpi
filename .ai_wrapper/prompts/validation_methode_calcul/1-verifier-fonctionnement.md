# 1 — Vérifier qu'une méthode de calcul fonctionnera sur pyabcd

## Ce que cette étape tranche

Une seule question, technique : **pyabcd saura-t-il lire ce classeur, le
stocker, et calculer ses indicateurs ?** Pas si la méthode est bonne — c'est
l'objet de `2-verifier-conformite.md`, à passer ensuite.

La réponse n'a rien d'évident, parce que pyabcd n'est pas Excel. Il analyse les
formules avec son propre parseur, puis les évalue avec son propre interpréteur,
tous deux nettement plus étroits qu'Excel. **Une formule qu'Excel calcule très
bien peut faire rejeter le classeur entier à l'import, ou rendre un résultat
faux sans aucun message.** C'est cette seconde catégorie qui justifie l'étape :
un classeur qui « marche dans Excel » ne prouve rien.

Le classeur visé est celui de **définition de méthode**, importé par
`POST /v1/calculationadd` avec un compte administrateur. Ne pas le confondre
avec l'import de données de bâtiments (`/v1/bataddxlsx`), qui n'a aucune règle
en commun.

## Comment procéder

### Étape 1 — installer les scripts dans le dossier autorisé

Appelle `workspace_status`. Si aucun dossier n'est autorisé, demande à
l'utilisateur d'appeler `workspace_select` : tu ne peux pas proposer le chemin.

Quatre fichiers doivent se trouver **côte à côte** dans le dossier autorisé :

| Fichier | Rôle |
|---|---|
| `pyabcd_regles.py` | ce que pyabcd sait faire, rejoué fidèlement |
| `pyabcd_qualite.py` | les règles de qualité — étape 2 |
| `verifier_fonctionnement.py` | la vérification bloquante — cette étape |
| `verifier_conformite.py` | la vérification de qualité — étape 2 |

Ils vivent dans le dépôt, sous `prompts/validation_methode_calcul/scripts/`.
Lis-les avec l'outil natif `Read`, puis écris-les dans le dossier autorisé avec
`workspace_write_text`. Chacun tient sous la limite de 20 000 caractères de cet
outil : une fenêtre de validation par fichier, quatre en tout. Annonce-le à
l'utilisateur avant de commencer, sinon quatre fenêtres surgissent sans
contexte.

Si les fichiers y sont déjà et que le dépôt n'a pas bougé, passe cette étape.

### Étape 2 — exécuter

```
command_run(program="python", args=["verifier_fonctionnement.py", "{classeur}.xlsx"])
```

Trois options si le classeur s'écarte des conventions de nommage :

- `--inputs-sheet {nom}` — défaut `sheet_Inputs` ;
- `--indicators-sheet {nom}` — défaut `sheet_local_visible` ;
- `--sans-socle` — si la méthode ne porte pas sur des bâtiments.

Un refus de `command_run` s'explique en appelant `command_policy` plutôt qu'en
tâtonnant.

### Étape 3 — restituer

Le script sort deux catégories, et elles ne se traitent pas pareil :

- `[!!]` **erreur** — le classeur sera rejeté, ou calculera faux. À corriger,
  sans exception.
- `[--]` **avertissement** — quelque chose sera ignoré en silence. Souvent
  légitime (les consolidations du socle administratif ne servent aucun calcul,
  c'est normal), parfois révélateur d'un oubli. À lire, pas à corriger
  mécaniquement.

**Ne recopie pas la sortie brute.** Beaucoup d'utilisateurs de cette chaîne ne
connaissent ni Excel en profondeur ni pyabcd. Pour chaque erreur, dis en une
phrase ce qui ne va pas, ce que ça produirait, et la correction exacte —
cellule et formule de remplacement. Groupe les erreurs identiques répétées sur
plusieurs cellules.

Propose ensuite d'appliquer les corrections avec `excel_write`, en groupant :
un appel par feuille, pas un par cellule.

Reprends du début tant qu'il reste une erreur. Ne passe à l'étape 2 qu'à
`0 erreur`.

---

## Les règles vérifiées

Le script couvre l'essentiel, mais pas tout : la fin de section liste ce qu'il
ne peut pas voir et que tu dois contrôler toi-même en relisant le classeur.

### Fichier et import

| # | Règle |
|---|---|
| F1 | Extension `.xlsx` ou `.xls`. |
| F2 | **Le nom du fichier devient le nom de la méthode** dans pyabcd, les `_` devenant des espaces. `Ilot_de_chaleur.xlsx` crée la méthode « Ilot de chaleur ». |
| F3 | Si une méthode de ce nom existe déjà, **sa définition est entièrement remplacée**. Renommer le fichier ne met pas à jour : ça crée une seconde méthode. À signaler à l'utilisateur avant tout import. |
| F4 | Ligne d'en-tête = ligne 1, formules et ancres en ligne 2. `sheet_Ref` lit ses types en ligne 2 et ses aides en ligne 3, quoi qu'il arrive. |
| F5 | Les noms des feuilles de saisie et d'indicateurs sont saisis à la main au moment de l'upload : les rappeler à l'utilisateur. |

### Feuilles et disposition

| # | Règle |
|---|---|
| F6 | `sheet_Ref` est un **nom imposé en dur**. Ligne 2 = type, ligne 3 = aide. |
| F7 | L'appariement `sheet_Inputs` ↔ `sheet_Ref` se fait **par position de colonne**, jamais par nom : un décalage attribue types et aides aux mauvais champs, sans erreur. |
| F8 | La lecture des en-têtes s'arrête à la **première cellule vide** de la ligne 1. Aucun trou de colonne : tout ce qui suit est perdu silencieusement. |
| F9 | Ligne 2 de `sheet_Inputs` = **ancre vide**. C'est l'adresse où pyabcd injecte la valeur du bâtiment. |
| F10 | Chaque indicateur déclaré en ligne 1 porte une formule en ligne 2. |
| F11 | Le nom de la feuille de saisie **doit contenir `Input`**, sinon le mécanisme de valeur consolidée ne fonctionne pas. |
| F12 | Les valeurs consolidées vivent dans `sheet_Validation` (ou `sheet_Validations`, `sheet_Default`, `sheet_Defaults` — ces quatre noms et pas d'autres), **à la même lettre de colonne et la même ligne** que l'input. pyabcd les apparie par substitution de chaîne sur l'adresse : un décalage rompt l'appariement en silence. |
| F13 | N'en utiliser **qu'une seule** : deux feuilles de consolidation écrivent au même endroit et s'écrasent. |
| F14 | Les feuilles intermédiaires ne sont pas déclarées : pyabcd les **découvre** en suivant les références depuis les indicateurs. Une colonne qu'aucun indicateur n'atteint, directement ou en cascade, est purement ignorée. |
| F15 | Chaîne de dépendances plafonnée à 100 niveaux. |

### Syntaxe — un manquement fait rejeter le classeur entier

| # | Règle |
|---|---|
| F16 | **Noms de feuille : lettres, chiffres et soulignés uniquement.** Ni espace, ni accent, ni tiret. `'Matrice risque'!A1` n'est pas reconnu. |
| F17 | **Séparateur d'arguments : la virgule.** Jamais le point-virgule. |
| F18 | **Séparateur décimal : le point.** `0,33` est lu comme deux arguments — d'où des erreurs d'arité en cascade. |
| F19 | **Noms de fonction en MAJUSCULES, sans point.** `If(...)` échoue ; toutes les fonctions françaises à point (`NB.SI`, `ARRONDI.SUP`, `SI.CONDITIONS`) échouent. |
| F20 | **`^` et `%` n'existent pas.** Écrire `POWER(x,2)` et `/100`. |
| F21 | Une chaîne littérale est délimitée par `"` et **ne peut pas en contenir**. Pas d'échappement. C'est pourquoi le HTML des aides utilise des apostrophes simples. |
| F22 | **Ni plage nommée, ni référence 3D, ni référence externe.** |
| F23 | Une formule réduite à une **référence locale seule** (`=A1`) fait planter l'import. |
| F24 | Une référence locale **imbriquée dans une fonction** est rattachée à la feuille courante et fonctionne — mais la convention reste de toujours qualifier, et F23 explique pourquoi. |
| F25 | Le `$` est sans effet côté pyabcd. Il ne sert qu'à étirer les formules dans Excel pour éprouver la méthode. |

### Fonctions réellement évaluables

C'est une **liste blanche fermée**. Tout le reste lève « Fonction X à
implémenter » au moment du calcul — donc après un import réussi, ce qui rend la
panne difficile à rattacher à sa cause.

> **F26 — Autorisé :** `IF` `AND` `OR` `NOT` `SUM` `MIN` `MAX` `INT` `SQRT`
> `POWER` `VLOOKUP` `HLOOKUP` `CONCAT`, les opérateurs
> `+` `-` `*` `/` `&` `=` `<` `>` `<=` `>=`, et les alias français que le
> parseur traduit : `SI` `ET` `OU` `NON` `SOMME` `ENT` `RACINE` `PUISSANCE`
> `RECHERCHEV` `RECHERCHEH`.

| # | Piège |
|---|---|
| F27 | **`<>` est reconnu par le parseur mais jamais évalué** : la formule casse au calcul. Écrire `NOT(a=b)`. |
| F28 | **`AVERAGE` / `MOYENNE` ne fonctionne pas.** Le parseur traduit `MOYENNE` en `AVERAGE`, que le moteur ignore. Écrire la division explicitement. Conséquence : **un classeur exporté depuis pyabcd puis réimporté tel quel ne recalcule plus**, l'export réécrivant `MEAN` en `AVERAGE`. |
| F29 | **`XLOOKUP` est présent dans le code mais jamais branché** : il échoue malgré les apparences. |
| F30 | Non implémentés : `ROUND` `ROUNDUP` `ROUNDDOWN` `FLOOR` `CEILING` `ABS` `MOD` `INDEX` `MATCH` `OFFSET` `CHOOSE` `IFERROR` `IFS` `COUNTIF` `SUMIF` `TEXTJOIN` `CONCATENATE`, toutes les fonctions texte et toutes les fonctions date. |

### Divergences de sémantique — ça calcule, mais faux

La catégorie la plus dangereuse : aucun message, un résultat crédible, et faux.

| # | Divergence |
|---|---|
| F31 | **Une division par zéro est ignorée** : le moteur saute le diviseur nul, si bien que `10/0` rend `10`. Tout dénominateur calculé se garde par un `IF` explicite. |
| F32 | **`MEAN` s'évalue, mais n'est pas une moyenne** : il écarte les valeurs nulles du numérateur **et** du dénominateur, si bien que `MEAN(1,0,1)` rend `1` au lieu de `0.667`. Un taux de remplissage étant une suite de `1` et de `0`, le moyenner ainsi annoncerait une évaluation complète sur un bâtiment à moitié vide. **Le vérificateur le refuse** — écrire la division. |
| F33 | **`<` `>` `<=` `>=` lèvent une exception sur du texte non numérique, y compris sur la chaîne vide** — ils ne rendent pas « faux ». Un champ non saisi vaut la chaîne vide : le comparer directement fait échouer le calcul du bâtiment entier. C'est la justification de toute la couche de valeurs consolidées. |
| F34 | `=` est laxiste : insensible à la casse, `vide` et `absent` sont égaux, et `"3" = 3` est vrai. |
| F35 | **`INT` tronque vers zéro** là où Excel arrondit vers le bas : `INT(-2.5)` rend −2 et non −3. Sur une chaîne, il lève. |
| F36 | **`VLOOKUP` ignore son quatrième argument** : toujours en correspondance exacte, et il **lève une exception** si rien n'est trouvé au lieu de rendre `#N/A`. Aucune recherche par intervalles n'est possible — utiliser des `IF` imbriqués. |
| F37 | `HLOOKUP` en approximatif retient la première colonne satisfaisante sans exiger de tableau trié : son résultat n'est pas celui d'Excel. |
| F38 | **`&` a une priorité trop forte** : il est traité au niveau de `*`, alors qu'Excel le place après `+`. `="x"&B1+C1` ne donne pas le même résultat. Parenthéser toute concaténation. |
| F39 | **Un `IF` ne protège pas d'une dépendance manquante** : le moteur exige que *toutes* les cellules citées soient résolues avant d'évaluer quoi que ce soit. Les deux branches doivent être calculables, y compris celle qui ne sera pas prise. |

### Dépendances et base de données

| # | Règle |
|---|---|
| F40 | Aucune dépendance circulaire. |
| F41 | Un input déclaré mais absent de la table du groupe n'est pas injecté : **tout ce qui en dépend n'est jamais calculé**. |
| F42 | **Unicité après simplification.** pyabcd réduit chaque nom à ses lettres ASCII minuscules, tronquées à 50 caractères — les accents sont **supprimés**, pas transcrits. Deux noms qui convergent partagent la même colonne en base et s'écrasent. Le risque est réel sur les libellés longs du type `Cotation Évacuation des eaux pluviales à la parcelle`. |
| F43 | **Le préfixe décide du type** : un indicateur dont le nom simplifié commence par `conseil` est stocké en texte, tous les autres en nombre. |
| F44 | Corollaire : un indicateur numérique qui rend du texte dans **une seule** de ses branches convertit la colonne entière en texte, pour tous les bâtiments, et les seuils d'affichage cessent de fonctionner. |
| F45 | Types admis en ligne 2 de `sheet_Ref` : `str`, `float`, ou une énumération `valeur1/valeur2/valeur3` — avec `\` comme séparateur si une valeur contient elle-même un `/`. |
| F46 | Métadonnées d'affichage d'un indicateur, sur des lignes supplémentaires **dans la même cellule** que son nom : `seuils: 1.5, 2.5, 3.5` (**exactement trois bornes**, croissantes), `sens: direct` ou `sens: indirect`, `titres: A \| B`. Mal formées, elles sont ignorées sans message. |

## Ce que le script ne peut pas voir

À contrôler toi-même en relisant le classeur, et à signaler à l'utilisateur :

- **F35** — les cas où `INT` reçoit une valeur négative. Aucune analyse
  statique ne le détermine : il faut lire l'intention de la formule.
- **F39** — qu'aucune branche de `IF` ne dépende d'une cellule qui pourrait
  n'être jamais calculée. Le script détecte les cycles, pas les impasses.
- **F41** — la présence des colonnes côté base : cela demande un accès à
  l'instance pyabcd, que tu n'as pas.
- **F3** — si une méthode du même nom existe déjà dans l'instance. À demander à
  l'utilisateur avant l'import, la réponse décidant entre mise à jour et
  création d'un doublon.
- La **justesse métier** des seuils, des pondérations et des libellés. Le script
  vérifie qu'une formule s'exécute, jamais qu'elle dit ce qu'on voulait dire.

## Pour finir

L'import lui-même reste une action manuelle : `POST /v1/calculationadd` avec un
compte administrateur, en indiquant le nom de la feuille de saisie et celui de
la feuille d'indicateurs. Tu n'as aucun outil pour le faire — dis-le clairement
plutôt que de laisser croire que la méthode est en ligne.
