# 5 — Écrire le classeur `{nom aléa}.xlsx`

## Nature du fichier

Une méthode de calcul, aucune donnée de bâtiment. Chaque grandeur calculée
porte **une unique formule en ligne 2** ; pyabcd en extrait un arbre de
calcul rejoué ensuite par bâtiment. Jamais de ligne d'exemple.

Le nom du fichier devient le nom de la méthode dans pyabcd (`_` → espace) :
nomme-le d'après l'aléa tel qu'il apparaît dans le corpus.

**Ce document ne contient que des contraintes de format.** Toute valeur
métier vient de `methode_{nom aléa}.md`/`saisies_{nom aléa}.md`.

## Deux périmètres

Lis avec `Read` : `methode_{nom aléa}.md`, `saisies_{nom aléa}.md`,
`conseils_{nom aléa}.md`. Écris le classeur dans le dossier autorisé avec les
outils `aiw` (`excel_create`, `excel_write`, `excel_sheet`, `excel_format`,
`excel_read`). Groupe un `excel_write` par feuille, annonce avant d'écrire,
**n'insiste jamais après un refus** (ni un refus `aiw`, ni un blocage d'un
autre mécanisme — même règle : deux essais identiques au plus, puis arrêt et
rapport).

## Les feuilles

| Feuille | Ligne 1 | Ligne 2 | Contenu |
|---|---|---|---|
| `sheet_Inputs` | noms des champs | **vide** | un champ par colonne |
| `sheet_Ref` | mêmes noms, même ordre | type (voir ci-dessous) | ligne 3 : aide HTML |
| `sheet_Validation` | mêmes noms, même colonne | formule de repli | valeur consolidée |
| `sheet_data` | libellés/constantes | — | toutes les valeurs chiffrées |
| `sheet_local_hidden` | calculs intermédiaires | formule | autant de colonnes que nécessaire |
| `sheet_local_visible` | grandeurs publiées | formule | ce que la méthode expose |
| `data_adapt` | catalogue des fiches | — | littéral, aucune formule |
| `Notes` | — | — | documentation de relecture |

`excel_create(path="{nom aléa}.xlsx", sheets=["sheet_Inputs"])`, puis
`excel_sheet` pour les autres.

**`sheet_Ref` s'apparie par position de colonne, pas par nom** : la colonne 5
décrit le champ en colonne 5 de `sheet_Inputs`.

**Ligne 2 de `sheet_Ref` — le type.** `str`/`float` tel quel. Pour une
énumération, **la liste complète de ses valeurs**, séparateur `\` ou `/`
exactement comme `saisies_{nom aléa}.md` l'a écrite — jamais le mot
« énumération » ni « enum ». Vaut aussi pour le socle (`Usage`, `Etat
d'utilisation`).

**`sheet_Validation` s'apparie par adresse** : `sheet_Inputs!C2` devient
`sheet_Validation!C2`, lettre et ligne identiques.

**Ligne 2 de `sheet_Inputs` reste vide** : c'est là que pyabcd injecte la
valeur du bâtiment.

**`sheet_local_hidden` et `sheet_data` ne sont pas déclarées** : pyabcd les
découvre en suivant les références depuis les grandeurs publiées. Une
colonne qu'aucune formule publiée n'atteint est ignorée.

## `sheet_Validation` — le sens unique, règle absolue

**`sheet_Validation` ne cite que `sheet_Inputs` (même ligne), `sheet_data`,
et d'autres colonnes déjà consolidées de `sheet_Validation`. Jamais
`sheet_local_hidden`.** `sheet_local_hidden` se calcule *depuis*
`sheet_Validation` — compléter les entrées est la première étape de la
méthode, avant tout autre calcul ; l'inverse (une déduction dans
`sheet_local_hidden`, relue par `sheet_Validation` comme repli) fait lire une
cellule pas encore calculée. Une déduction volumineuse (moyenne pondérée de
plusieurs critères, cascade) reste une formule unique, aussi longue
soit-elle, dans la cellule de `sheet_Validation` :

```
=IF(sheet_Inputs!F2="",sheet_data!$F$2,sheet_Inputs!F2)

=IF(sheet_Inputs!Z2="",
   (sheet_Validation!C2*sheet_data!$B$10+sheet_Validation!D2*sheet_data!$B$11)/sheet_data!$B$20,
   MIN(MAX(sheet_Inputs!Z2,sheet_data!$B$40),sheet_data!$B$41))
```

Trois pièges de cette forme :
- le test de priorité porte sur `sheet_Inputs!Z2` (la saisie), jamais sur
  `sheet_Validation!Z2` (jamais vide, la condition ne se déclencherait plus) ;
- la déduction cite `sheet_Validation!<autre champ>`, jamais l'input brut de
  cet autre champ ;
- elle ne renvoie jamais de valeur vide — la dernière branche du `IF` porte
  une valeur, pas un test.

Un champ de jugement n'a pas de repli scalaire dans `sheet_data` : son repli
est la déduction elle-même. Ne le fais pas non plus retomber sur une
sentinelle (`0`, `-1`) en aval : la valeur consolidée est toujours une
valeur réelle du domaine.

**Mesure du renseignement** : `=IF(sheet_Inputs!F2=sheet_Validation!F2,1,0)`
— nom imposé `Complétude {X}`, `{X}` = nom exact de la grandeur mesurée.

## Contraintes de formule pyabcd

Référence qualifiée par sa feuille, toujours : `sheet_Inputs!C2`. Une
référence locale imbriquée (`IF(C2="",…)`) se rattache silencieusement à sa
propre feuille — dangereux ; une formule qui **s'y réduit** fait échouer
l'import. Séparateur d'arguments `,`, décimal `.`. Fonctions en majuscules.

**Évaluables** : `IF AND OR NOT SUM MIN MAX INT SQRT POWER VLOOKUP HLOOKUP
CONCAT` + `+ - * / & = < > <= >=`.

**Pièges connus, chacun cause d'un défaut déjà rencontré :**

- `<>` n'est pas évalué → `NOT(a=b)`.
- Non implémentées : `INDEX MATCH FLOOR CEILING ROUND ABS IFERROR TEXTJOIN
  CONCATENATE AVERAGE`. Partie entière : `INT`. **Arrondi à l'entier le plus
  proche (positif) : `INT(x+0,5)`.** Concaténation : `&`.
- `MEAN` écarte les valeurs nulles du calcul, numérateur et dénominateur —
  `MEAN(1,0,1)` rend `1`, pas `0,667`. N'emploie jamais `MEAN` pour une
  mesure de renseignement (suite de 1 et 0) : écris la division.
- `HLOOKUP`/`VLOOKUP` approximatifs ne cherchent pas par intervalles comme
  Excel : des `IF` imbriqués.
- Chaîne littérale entre guillemets doubles, ne peut pas en contenir — d'où
  les apostrophes simples dans le HTML.
- **Division par zéro ignorée** : `7/0` rend `7`. Tout dénominateur calculé
  se garde par un `IF`.
- **Réduction de nom = collision silencieuse.** pyabcd réduit un nom à ses
  lettres ASCII minuscules, **efface accents ET chiffres**, tronque à 50
  caractères. `Risque chaleur 2050` et `Risque chaleur 2100` se réduisent
  tous deux à `risquechaleur` et s'écrasent en silence — un chiffre ne
  distingue jamais deux noms, seul un mot le fait (`proche`/`lointain`).
  Contrôle systématiquement tout nom qui ne se distingue d'un autre que par
  un chiffre, y compris des colonnes intermédiaires de `sheet_local_hidden`
  (ex. `paquet 1`…`7` → `un`…`sept`).
- Une grandeur publiée qui renvoie du texte dans une seule branche bascule
  **toute** sa colonne en texte. Seules les colonnes `Conseil*` sont
  textuelles ; les autres, numériques dans toutes leurs branches.
- `&` lie comme `*`, pas comme `+` dans Excel : parenthèse toute
  concaténation voisine d'une addition.
- Références à `sheet_data` figées (`sheet_data!$F$4`) ; les autres,
  relatives.
- **Un `>=`/`<=` direct sur `sheet_Inputs!X` est rejeté par le
  vérificateur**, même correctement gardé par un test de vide dans la même
  formule (le contrôle est statique, pas sémantique). Pour un test hors
  bornes, utilise `MIN(MAX(x,min),max)=x` plutôt qu'une comparaison directe.
- **Un `SUM` à double préfixe de feuille sur une plage non contiguë** est
  rejeté. Si les termes ne sont pas des cellules contiguës d'une seule
  feuille, additionne-les explicitement (`A2+B2+C2`), pas via `SUM`.

## `sheet_data`

Toutes les valeurs chiffrées, tous les libellés d'énumération — jamais une
valeur en dur dans une formule (seule `""` reste admise, pour tester
l'absence). Alignée colonne par colonne sur `sheet_Inputs` pour les replis ;
blocs suivants avec titre et étiquettes. Une constante que rien ne cite est
perdue ; une étiquette dans la même feuille qu'une donnée survit à un
réexport.

Le statut d'une table (`relevée`/`transposée`/`provisoire`/`arbitraire`)
s'écrit dans l'étiquette du bloc, jamais comme valeur. Un bloc `arbitraire` :
fond rouge `FFC7CE` sur ses cellules de seuil, en plus du mot dans le titre.
Un bloc `provisoire` : fond jaune `FFF2CC`.

Pour un champ énuméré, le repli est un renvoi (`=sheet_data!$B$4`), jamais
une recopie du texte.

## `sheet_local_visible`

- **Échelle 1 à 4**, 4 = défavorable. Conversion affine des bornes natives
  (déclarées par `2-methode.md`) — vérifie-la aux deux bornes.
- **Code `-1`** pour l'inévaluable, jamais converti. C'est ici, et nulle
  part avant, qu'il apparaît — `sheet_local_hidden` ne calcule que des
  nombres réels.
- **La grandeur principale occupe la dernière colonne**, le catalogue de
  conseils juste avant.
- Plusieurs horizons/découpages d'exposition : publie-les **tous**, avec
  leur propre note de risque, noms suffixés par un mot (jamais un chiffre
  seul, cf. pièges de formule). Référence : TRACC +2,7°C, sinon RCP 8.5,
  sinon le seul découpage disponible.
- **Native (dans `sheet_local_hidden`) vs publiée (ici)** : tout calcul
  intermédiaire se fait sur les valeurs natives ; la conversion 1-4
  s'applique en dernier, une seule fois. `sheet_local_visible` ne se relit
  jamais pour calculer autre chose.
- **Risque par défaut** (si le corpus n'a pas de matrice, `provisoire`) :
  ```
  Risque = 1 + 3·RACINE( (E−E_min)/(E_max−E_min) · (V−V_min)/(V_max−V_min) )
  ```
  bornes citées depuis `sheet_data`, jamais en dur. Vérifie que `E_min` est
  la vraie borne basse native (pas 1 par supposition) pour éviter une racine
  négative.
- Neutralisation à `-1` sous un seuil de confiance (`sheet_data`, jamais en
  dur), sauf la complétude elle-même (jamais neutralisée). Un croisement
  sans poids relatif (exception E7) se neutralise sur sa propre mesure de
  renseignement, à poids égaux entre ses deux entrées, jamais en propageant
  le `-1` d'une entrée dans son calcul.

## `data_adapt` et la colonne `Conseil {nom aléa}`

Le nom commence par `Conseil` (sinon traité comme numérique et perdu). HTML
de chaque fiche en cellule, assemblé par concaténation des fiches dont la
condition est vraie ; au-delà d'une dizaine, assemble par paquets dans
`sheet_local_hidden` puis concatène les paquets. Une colonne, autant de
lignes que de fiches retenues, littéral, aucune formule.

## Si tu recours à un script pour produire du contenu répétitif

Un script reste légitime pour calculer une structure qui se répète à
l'identique (l'arbre d'aide à trois niveaux de `sheet_Ref`, l'assemblage HTML
des fiches de `data_adapt`) — c'est le genre de calcul mécanique que
`CLAUDE.md` autorise explicitement. Ce qui ne l'est pas : lui faire porter une
donnée métier (un poids, un seuil, une table de correspondance) sans vérifier
après coup qu'elle y est bien arrivée. Une exécution antérieure a ainsi
produit un classeur où la table de correction ICU, pourtant transcrite en
toutes lettres dans `methode_{nom aléa}.md`, était absente du script de
génération et remplacée en silence par une identité (aucune correction
appliquée) — l'écriture Excel elle-même s'est déroulée normalement, la
fenêtre de validation a montré des cellules réelles, mais leur contenu était
faux depuis le départ : personne, ni le script ni la relecture, n'avait
comparé la sortie à sa source.

**Après toute génération par script, relis un échantillon de ce qu'il a
produit contre le document source** — au minimum chaque table numérique
citée par `methode_{nom aléa}.md`/`saisies_{nom aléa}.md`. Une fenêtre de
validation qui montre la sortie d'un script n'est une vérification que si
quelqu'un — toi ou l'utilisateur — a effectivement comparé cette sortie à sa
source, pas seulement regardé qu'une cellule contient quelque chose.

## Vérification — obligatoire

Scripts dans `.ai_wrapper/prompts/validation_methode_calcul/scripts/` :
`verifier_fonctionnement.py`, `verifier_conformite.py`, `pyabcd_regles.py`,
`pyabcd_qualite.py`. Dépose-les (`workspace_write_text`) si absents du
dossier autorisé ou différents du dépôt.

```
command_run(program="python", args=["verifier_fonctionnement.py", "{nom aléa}.xlsx"])
command_run(program="python", args=["verifier_conformite.py", "{nom aléa}.xlsx"])
```

**Trois conditions, toutes nécessaires** : `verifier_fonctionnement.py` à
**0 erreur** ; chaque remarque de `verifier_conformite.py` tranchée
(corrigée, ou écartée avec motif dans `Notes`) ; les contrôles manuels
ci-dessous faits. Un classeur qui n'y satisfait pas ne se compte pas comme
livré. Un faux positif suspecté se documente, ne se contourne jamais en
déformant le classeur.

**Contrôles manuels**, consignés dans `Notes` : conversion d'échelle aux
deux bornes ; sens de chaque grandeur (4 = défavorable) ; replis les moins
favorables (sauf exception justifiée) ; un cas d'interpolation calculé à la
main s'il y en a une ; provenance — rien ne repose sur un chiffre qu'aucune
étape amont ne fonde.

## Mise en forme

Gras ligne 1 de `sheet_Inputs`, `sheet_local_visible`, `sheet_local_hidden`.
Triplet, fond de cellule, même colonne sur `sheet_Inputs`, `sheet_Ref`,
`sheet_data` : `COTATION` vert `C6EFCE`, `Commentaire` orange `FFD9A0`,
`Alerte` rouge `FFC7CE`.

## Notes — contenu minimal

Nature du fichier ; éléments `choisie` de `2-methode.md` avec alternatives
écartées ; provenance et recette de remplacement de chaque table ; seuils de
neutralisation et justification ; cas de contrôle d'interpolation ; ce que
l'évaluateur doit savoir pour bien saisir ; incertitudes remontées par les
étapes précédentes.
