# 3 — Construire une méthode de calcul pour pyabcd

## Objectif

Partir de ce que l'utilisateur décrit — en mots, et éventuellement avec des
fichiers — pour produire **un classeur `.xlsx` complet définissant une méthode
de calcul**, prêt à être importé dans pyabcd, qui passe sans erreur la
vérification de fonctionnement et sans remarque non assumée la vérification de
conformité.

Le classeur visé est celui de **définition de méthode** (`/v1/calculationadd`,
compte administrateur) : il ne contient qu'une seule ligne de formules, que
pyabcd appliquera ensuite à chaque bâtiment avec ses données propres. Ne pas le
confondre avec l'import de données de bâtiments.

## La règle qui gouverne tout le reste

**La forme vient de ce prompt ; le contenu vient de l'utilisateur.**

Les seuils, les pondérations, les critères, les libellés, les valeurs de repli
sont des décisions métier. Tu ne les inventes pas, tu ne les déduis pas d'une
méthode existante, tu ne les complètes pas « pour que ça tourne ». Quand une
information manque, tu la demandes ; si l'utilisateur ne l'a pas, tu la notes
comme choix ouvert dans la feuille `Notes` et tu le lui dis. **Un classeur
complet fondé sur des chiffres inventés est pire qu'un classeur incomplet**,
parce que rien ne signale que les chiffres sont faux.

## Étape 0 — cadrer

Appelle `workspace_status`. Si aucun dossier n'est autorisé, demande à
l'utilisateur d'appeler `workspace_select`.

Puis obtiens de lui, en une seule série de questions plutôt qu'au fil de l'eau :

1. **Ce que la méthode doit produire.** Un ou plusieurs indicateurs, sur quelle
   échelle, dans quel sens — c'est-à-dire de quel côté se trouve le pôle
   défavorable. C'est la question la plus structurante et la plus souvent
   escamotée.
2. **Le nom de la méthode.** Il détermine le nom du fichier, et le nom du
   fichier devient le nom de la méthode dans pyabcd, les `_` devenant des
   espaces. **Si une méthode de ce nom existe déjà dans l'instance, l'import
   remplacera entièrement sa définition** ; un nom différent crée une seconde
   méthode au lieu de mettre à jour la première. Fais trancher explicitement.
3. **Les fichiers dont il dispose** : liste des champs de saisie déjà existants
   dans pyabcd, classeurs de méthodes voisines, grilles, tables de seuils.
   Lis-les avec `excel_describe` puis `excel_read` en mode `formulas` **et**
   `values` — une formule jamais recalculée par Excel apparaît à `null` en mode
   `values`.
4. **Les champs de saisie qu'il veut**, et lesquels sont déjà en usage
   ailleurs.

## Étape 1 — réutiliser les champs existants

Un champ de saisie est identifié dans pyabcd par son nom réduit à ses lettres
ASCII minuscules, tronqué à 50 caractères, **les accents étant supprimés et non
transcrits**. Deux méthodes qui nomment un champ pareil partagent la même
colonne en base : c'est ce qui permet de saisir une fois et de calculer
plusieurs méthodes.

Donc : **quand un champ existe déjà, reprends son libellé au caractère près.**
Un accent oublié crée une colonne parasite, jamais remplie, et le champ sera
saisi deux fois. Inversement, deux libellés qui convergent après réduction
s'écrasent l'un l'autre — méfie-toi des noms longs qui ne diffèrent qu'au-delà
du cinquantième caractère.

La liste de référence s'obtient auprès de l'instance
(`GET /v1/valuedatas?kind_id={id}`) ou du fichier fourni par l'utilisateur. Si
tu n'as ni l'un ni l'autre, dis-le : tu travailleras alors sans garantie de
raccordement, et c'est une information qui doit remonter.

## Étape 2 — concevoir avant d'écrire

Écris d'abord la chaîne de calcul dans un fichier de travail, avec l'outil
natif `Write`, sous `ai_wrapper/creation/` : la liste des champs, les
consolidations, les étapes intermédiaires, les indicateurs publiés, et pour
chaque étape ce dont elle dépend.

Ce détour n'est pas de la bureaucratie. Une fois le classeur commencé, chaque
correction coûte une fenêtre de validation à l'utilisateur ; il est bien moins
cher de découvrir un cycle ou une étape manquante sur ce brouillon.

Vérifie sur ce brouillon quatre choses :

- chaque indicateur publié est atteignable depuis les champs de saisie ;
- aucune étape ne dépend d'elle-même, directement ou en cascade ;
- toute constante chiffrée est identifiée comme telle, avec sa place dans
  `sheet_data` ;
- chaque grandeur porte son échelle native et sa conversion vers l'échelle de
  publication.

## Étape 3 — le socle administratif

**Les quinze champs suivants occupent les colonnes A à O**, dans cet ordre,
avant tout critère propre à la méthode. Ce sont ceux de la méthode
administrative de référence : c'est ce qui rend un bâtiment reconnaissable
d'une méthode à l'autre, et ce que les couches cartographiques attendent.
Reprends les noms et les types **à l'identique**.

| Col. | Nom du champ | Type |
|---|---|---|
| A | `Id_Site` | `str` |
| B | `Id_Batiment` | `str` |
| C | `Id_Section` | `str` |
| D | `Nom établissement` | `str` |
| E | `Usage` | énumération de 41 valeurs, ci-dessous |
| F | `Adresse` | `str` |
| G | `Commune` | `str` |
| H | `Gestionnaire` | `str` |
| I | `_latitude_` | `float` |
| J | `_longitude_` | `float` |
| K | `Année de construction` | `float` |
| L | `Année de rénovation majeure` | `float` |
| M | `Nombre d'occupants` | `float` |
| N | `Surface (SDP en m²)` | `float` |
| O | `Etat d'utilisation` | énumération de 3 valeurs, ci-dessous |

Les soulignés de `_latitude_` et `_longitude_` font partie du nom. Le champ
`photo` de la méthode administrative est volontairement exclu : il n'a d'usage
dans aucune méthode d'analyse.

Si la méthode ne porte pas sur des bâtiments, ce socle n'a pas de sens :
dis-le à l'utilisateur, et lance les vérifications avec `--sans-socle`.

**Les aides sont à écrire par toi** — question en `<strong>`, précision de
saisie en `<i>`, le tout entre `<div class='encadre'>`. Attention : une chaîne
de formule ne peut pas contenir de guillemet double, d'où les apostrophes
simples dans les attributs HTML.

### Les deux énumérations

Le séparateur ne se devine pas, il se déduit : **si le type contient au moins
un `\`, le séparateur est `\`** ; sinon, s'il contient des `/`, c'est `/`.
L'antislash l'emporte toujours, parce qu'une valeur peut contenir une barre
oblique — « Aérogare/Gare » — mais jamais un antislash. Appliquer la règle
inverse sur `Usage` donnerait 5 valeurs au lieu de 41. Pour en écrire un :
sépare par `/`, sauf si l'une de tes valeurs contient elle-même un `/` —
bascule alors sur `\` pour toute la liste.

`Usage` :

```
Ateliers\Associatif\Bibliothèque\Bureau\Caserne\Cinéma\Commerce\Culte\Crèche\Centre de loisirs\Centre de soins\Centre de rééducation\Commissariat\Etablissement hospitalier/Aérogare\Gendarmerie\Gîte\Hôtel\Refuge de montagne\Industrie\Salle de sport\Salle polyvalente\Locaux techniques\Logement individuel\Logement collectif\Musée\Piscine\Restauration\Stockage\Structure d accueil pour les personnes agées/Périscolaire\Gare/handicapées\Théâtre\Vestiaire\Accueil petite enfance/soin\Energie\Enseignement premier degré\Enseignement second degré\Enseignement supérieur\Espace bien-être\Espace loisir\Garage\Garderie
```

`Etat d'utilisation` :

```
occupé\partiellement inoccupé (en rénovation / usage ayant évolué / en attente de décision)\ inoccupé (en travaux, non utilisé, cession imminente, cédé, pas encore occupé)
```

Recopie-les telles quelles, sans corriger ni réordonner. Quelques valeurs
surprennent — « Gare/handicapées » — mais ce sont les valeurs en vigueur :
signale-les dans `Notes` pour que le métier tranche, ne les répare pas de ton
propre chef. Une méthode qui s'écarterait de la liste officielle produirait des
saisies inexploitables.

## Étape 4 — les feuilles

| Feuille | Ligne 1 | Ligne 2 | Contenu |
|---|---|---|---|
| `sheet_Inputs` | noms des champs | **laissée vide** | un champ par colonne |
| `sheet_Ref` | mêmes noms, même ordre | type | ligne 3 : aide HTML |
| `sheet_Validation` | mêmes noms, **même colonne** | valeur consolidée | la valeur retenue pour chaque champ |
| `sheet_data` | libellés et constantes | — | **toutes** les valeurs chiffrées de la méthode |
| `sheet_local_hidden` | noms des étapes intermédiaires | formule | autant de colonnes que nécessaire |
| `sheet_local_visible` | noms des indicateurs publiés | formule | ce que verra l'utilisateur |
| `Notes` | — | — | provenance, justifications, choix ouverts |

Quatre points décident du succès :

- `sheet_Ref` est un **nom imposé**, comme la position de ses lignes. Sa
  correspondance avec `sheet_Inputs` se fait **par position de colonne**, pas
  par nom : un décalage attribue types et aides aux mauvais champs, sans
  erreur visible.
- `sheet_Validation` est un nom imposé lui aussi, et sa contrainte est plus
  stricte : pyabcd apparie chaque cellule à son champ en remplaçant `Inputs`
  par `Validation` dans l'adresse. `sheet_Inputs!C2` devient
  `sheet_Validation!C2` — **la lettre de colonne et le numéro de ligne doivent
  coïncider exactement**.
- La ligne 2 de `sheet_Inputs` reste vide : c'est l'ancre que citent les
  formules de consolidation, et l'adresse où pyabcd injectera la valeur du
  bâtiment.
- `sheet_local_hidden` et `sheet_data` ne sont pas déclarées : pyabcd les
  **découvre** en suivant les références depuis `sheet_local_visible`. Ce
  qu'aucun indicateur n'atteint, directement ou en cascade, est purement
  ignoré.

Crée le classeur avec `excel_create(path="{nom}.xlsx", sheets=["sheet_Inputs"])`,
puis ajoute les autres feuilles avec `excel_sheet(operation="add", ...)`.
**Groupe les écritures : un `excel_write` par feuille**, pas un par cellule —
chaque appel ouvre une fenêtre de validation chez l'utilisateur. Annonce ce que
tu vas écrire avant de le faire.

## Étape 5 — les formules

Les contraintes complètes sont dans `1-verifier-fonctionnement.md` et le script
les vérifie. Les cinq qui reviennent le plus :

- **fonctions évaluables, et elles seules** : `IF` `AND` `OR` `NOT` `SUM` `MIN`
  `MAX` `INT` `SQRT` `POWER` `VLOOKUP` `HLOOKUP` `MEAN` `CONCAT`, et les
  opérateurs `+` `-` `*` `/` `&` `=` `<` `>` `<=` `>=`. Pas de `MOYENNE`, pas
  d'`ARRONDI`, pas de `<>` — écris `NOT(a=b)` ;
- **virgule** entre arguments, **point** en séparateur décimal ;
- **toute référence qualifiée par sa feuille**, et noms de feuille sans espace
  ni accent ;
- **fige `sheet_data`**, et rien d'autre : `sheet_data!$F$4` ;
- **décompose** — une colonne intermédiaire nommée vaut mieux qu'une formule
  qu'on ne relira pas.

### Les trois formes à connaître

**Consolider un champ.** À la colonne de même lettre que l'input :

```
=IF(sheet_Inputs!F2="",sheet_data!$F$2,sheet_Inputs!F2)
```

Le test porte sur l'input brut : la cellule de validation n'étant jamais vide,
la tester elle rendrait le repli inopérant. Le repli vit dans `sheet_data`, et
n'est **jamais** la chaîne vide — ce serait rendre le taux de remplissage
aveugle et propager du vide en aval. Choisis la valeur la moins favorable du
champ, pour qu'une absence de saisie ne puisse pas flatter le résultat.

**Mesurer le renseignement.** Sans retester le vide, par comparaison :

```
=IF(sheet_Inputs!F2=sheet_Validation!F2,1,0)
```

Renseigné, les deux coïncident ; vide, la consolidation vaut le repli et
diffère. C'est le seul endroit, avec la consolidation, qui cite un input brut.

**Publier un indicateur.** Neutralisé sous un seuil de complétude, converti
sur l'échelle de publication, le seuil venant de `sheet_data` :

```
=IF(sheet_local_hidden!Z2>=sheet_data!$A$19,(sheet_local_hidden!Y2-1)/3+1,-1)
```

Le `-1` n'est jamais converti : c'est un code, pas une note. Publie toujours un
indicateur de complétude, et ne le neutralise jamais — sans lui, un utilisateur
voyant `-1` partout ne saurait pas s'il lui manque une donnée ou vingt.

Le nom d'un indicateur peut porter des métadonnées d'affichage, sur des lignes
supplémentaires **dans la même cellule** : `seuils: 1.5, 2.5, 3.5` (exactement
trois bornes croissantes), `sens: direct` ou `sens: indirect`,
`titres: Famille | Sous-famille`. **Ne renseigne `seuils:` que si tu disposes
de bornes réelles.** Enfin, un indicateur dont le nom commence par `Conseil`
est stocké en texte ; tous les autres en nombre, et doivent donc être
numériques dans toutes leurs branches.

## Étape 6 — vérifier, et ne pas conclure trop tôt

Exécute `1-verifier-fonctionnement.md`, corrige, recommence jusqu'à
`0 erreur`. Puis `2-verifier-conformite.md`, et présente chaque remarque à
l'utilisateur pour qu'il tranche.

Un classeur n'est pas fini parce que les scripts se taisent. Avant de le
remettre, relis toi-même ce qu'ils ne peuvent pas voir :

- les conversions d'échelle, en vérifiant l'échelle native de chaque grandeur ;
- le sens de chaque indicateur — sur une échelle où le maximum est le pôle
  défavorable, une évaluation complète vaut le minimum ;
- les coefficients de complétude, qui doivent être ceux de la valeur ;
- que les valeurs de repli sont bien les moins favorables ;
- que rien de ce que tu as écrit ne repose sur un chiffre que personne ne t'a
  donné.

## Remettre

Dis où est le fichier, ce qu'il contient, et **ce qui reste ouvert** — les
choix que l'utilisateur doit trancher, les données qui manquent, les
incertitudes consignées dans `Notes`.

Rappelle enfin que l'import reste manuel : `POST /v1/calculationadd` avec un
compte administrateur, en indiquant `sheet_Inputs` comme feuille de saisie et
`sheet_local_visible` comme feuille d'indicateurs. Tu n'as aucun outil pour le
faire — ne laisse pas croire que la méthode est en ligne.
