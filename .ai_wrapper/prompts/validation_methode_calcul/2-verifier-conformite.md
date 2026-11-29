# 2 — Vérifier la conformité d'une méthode de calcul

## Ce que cette étape tranche

L'étape 1 a dit que pyabcd saura calculer la méthode. Celle-ci pose l'autre
question : **le résultat sera-t-il de qualité, exploitable et révisable ?**

Rien ici n'est bloquant. Une méthode peut s'écarter d'une convention pour une
raison que le script ne connaît pas, et c'est l'utilisateur qui tranche. Ton
travail est de lui présenter chaque écart de façon qu'il puisse décider — pas
de corriger d'office.

**Ne lance cette étape qu'à `0 erreur` sur l'étape 1.** Un classeur qui ne
calcule pas ne se juge pas sur sa qualité, et beaucoup de remarques seraient
des conséquences des erreurs bloquantes.

## Les deux principes

Presque toutes les règles en découlent, et il vaut mieux les faire comprendre
que réciter la liste.

**Aucun calcul ne lit un champ de saisie brut.** Un champ non renseigné vaut la
chaîne vide, et la chaîne vide fait échouer toute comparaison — donc le calcul
du bâtiment entier (F33). Les calculs partent des valeurs consolidées, qui ne
sont jamais vides : la saisie si elle existe, une valeur de repli sinon. Un
bâtiment mal renseigné produit alors un résultat prudent au lieu d'une panne.
Deux endroits seulement citent l'input brut : la consolidation elle-même, et
les taux de remplissage — puisque c'est précisément l'absence de saisie qu'ils
mesurent.

**Ce qui se règle se cite.** Une constante ou un libellé écrit à l'intérieur
d'une formule n'est ni relisible ni révisable, et disparaît du tableau de bord
de la méthode. Les réglages vivent dans `sheet_data` et sont cités par
référence. C'est aussi ce qui les fait exister comme données aux yeux de
pyabcd, qui ne conserve que ce qu'une formule atteint.

## Comment procéder

Les quatre fichiers sont déjà dans le dossier autorisé si l'étape 1 a été menée.

```
command_run(program="python", args=["verifier_conformite.py", "{classeur}.xlsx"])
```

Mêmes options `--inputs-sheet` et `--indicators-sheet` qu'à l'étape 1. Le
script sort toujours en succès : c'est le nombre de remarques qui compte, pas
le code de retour.

### Restituer

Chaque ligne `[--]` est une remarque. Pour chacune, donne à l'utilisateur de
quoi trancher : ce qui est constaté, ce que ça coûtera à l'usage, et ce que
serait la correction. Puis **demande-lui** — ne corrige pas de toi-même.

Regroupe ce qui se répète : « les douze champs de la colonne P à AA n'ont pas
de valeur de repli » se lit, douze lignes identiques non.

Distingue nettement deux familles, parce qu'elles n'ont pas le même poids :

- celles qui **fausseront le résultat** pour les bâtiments incomplets — lecture
  directe d'un input, repli manquant, absence de taux de remplissage. À
  corriger sauf raison explicite.
- celles qui **coûteront plus tard** — constantes en dur, formules trop longues,
  absence de `Notes`. Légitimes à reporter, à condition que ce soit un choix.

## Les règles conseillées

### La couche de valeurs consolidées

| # | Règle |
|---|---|
| C1 | **Aucun calcul ne lit directement la feuille de saisie.** Tout part des valeurs consolidées, seule couche jamais vide. |
| C2 | Deux exceptions, et deux seulement : la formule de consolidation, et les taux de remplissage. |
| C3 | Une consolidation par input, **à la même lettre de colonne** : `=IF(sheet_Inputs!F2="",sheet_data!$F$2,sheet_Inputs!F2)`. |
| C4 | **Le test porte sur l'input brut, jamais sur la cellule de validation.** Celle-ci n'étant jamais vide, la condition serait toujours vraie et le repli ne s'appliquerait jamais — l'erreur se paie cher parce qu'elle ne se voit pas. |
| C5 | **La valeur de repli n'est jamais la chaîne vide** — elle rendrait le taux de remplissage aveugle — et n'est jamais écrite dans la formule : elle vit dans `sheet_data`, ce qui la rend révisable et la fait exister comme donnée. |
| C6 | Le repli est **la valeur la moins favorable du champ** : celle qui tire l'indicateur vers son pôle défavorable, pour qu'une absence de saisie ne puisse pas flatter le résultat. Pour une énumération, le libellé du niveau correspondant, repris exactement tel que déclaré dans `sheet_Ref`. Selon ce que la méthode produit, ce pôle n'est pas forcément un risque : lire l'échelle avant de choisir. |
| C7 | Aucune branche de consolidation ne peut rendre vide. La dernière branche d'un `IF` imbriqué porte une **valeur**, pas un test. |
| C8 | Une cotation saisie par un expert est bornée à son échelle : `MIN(MAX(sheet_Inputs!G2,1),4)`. |
| C9 | Quand une cotation se déduit de champs bruts, la déduction lit les champs **consolidés** : ils portent déjà leur valeur de repli, donc elle aboutit dans tous les cas. |

### Mesurer le renseignement

| # | Règle |
|---|---|
| C10 | Le taux de remplissage se lit par comparaison, sans retester le vide : `=IF(sheet_Inputs!F2=sheet_Validation!F2,1,0)`. Renseigné, les deux coïncident ; vide, la consolidation vaut le repli et diffère. |
| C11 | Quand deux voies mènent à une cotation — saisie experte ou champs bruts — le taux est le `MAX` des deux, la voie brute valant la proportion de champs renseignés. |
| C12 | La complétude d'un agrégat est la moyenne des complétudes de ses composants **pondérée par les mêmes coefficients que la valeur**, donc citant littéralement les mêmes cellules. Deux jeux de poids différents mesureraient la confiance d'autre chose que ce qui est affiché. |
| C12′ | **`Complétude {X}` mesure la grandeur nommée `{X}`**, au caractère près. C'est cet appariement par le nom qui rend C12 vérifiable : sans lui, rien dans le classeur ne dit quelle colonne mesure quelle autre. Le script apparie les deux et compare leurs pondérations ; une mesure qui ne s'apparie à rien est signalée. Seule la complétude globale, publiée, échappe à la règle — elle mesure l'évaluation entière et n'a pas de jumelle. |
| C13 | La complétude est **une moyenne, jamais une cascade** : un composant neutralisé pèse à hauteur de son poids, il ne disqualifie pas à lui seul l'indicateur qui l'utilise. |
| C14 | Une complétude globale est publiée, et **jamais neutralisée** : sans elle, un utilisateur voyant des indicateurs neutralisés partout ne peut pas savoir s'il lui manque une donnée ou vingt. |

### Indicateurs publiés

| # | Règle |
|---|---|
| C15 | Neutralisation à `-1` en dessous d'un seuil de complétude, **le seuil vivant dans `sheet_data`** : c'est le premier réglage qu'on voudra ajuster après un essai en vraie grandeur. |
| C16 | Le `-1` est un **code, jamais une note** : il ne se convertit pas d'échelle, ne se moyenne pas, n'entre dans aucun calcul. Il n'apparaît donc que dans la feuille publiée, une fois tous les calculs faits — le script signale tout code égaré dans une colonne intermédiaire, où il serait ensuite consommé comme un nombre ordinaire. |
| C17 | Tous les indicateurs publiés sont ramenés sur **une échelle homogène**, les échelles natives restant dans les feuilles intermédiaires. C'est cette échelle qu'attendent les seuils d'affichage : publier une grandeur de 1 à 10 à côté de grandeurs de 1 à 4 la ferait basculer tout entière dans la classe extrême. *Le script ne peut pas le vérifier — relis les conversions toi-même.* |
| C18 | Déclarer le **sens** de chaque grandeur. Sur une échelle où le pôle défavorable est le maximum, une évaluation complète vaut le minimum : la conversion est décroissante, et c'est une source d'erreur classique. |
| C19 | Ne renseigner `seuils:` que si des bornes réelles existent. **Ne pas les inventer.** |
| C20 | Un indicateur textuel est nommé `Conseil …` et reste du texte dans toutes ses branches. |

### Lisibilité et révisabilité

| # | Règle |
|---|---|
| C21 | **Toutes les constantes chiffrées dans `sheet_data`**, citées en référence figée. Sont tolérés les nombres qui appartiennent à la mécanique de la formule — indices, bornes d'échelle — pas ceux qui appartiennent à la méthode. |
| C22 | **Aucun libellé recopié dans une formule** : ce serait une seconde source de vérité, qui dérivera de celle déclarée dans `sheet_Ref`. Seule la chaîne vide est admise, pour tester l'absence de saisie. |
| C23 | Une constante que **personne ne cite** n'est pas conservée comme donnée : pyabcd ne découvre que ce qu'une formule atteint. |
| C24 | **Décomposer plutôt que condenser.** Une feuille intermédiaire accepte autant de colonnes qu'on veut, chaque étape nommée. Une formule longue est fragile et personne ne la relira. |
| C25 | Figer les références à `sheet_data`, et elles seules. Les autres restent relatives, pour qu'une formule étirée vers le bas dans Excel suive la ligne et permette d'éprouver la méthode sur plusieurs bâtiments. |
| C26 | Une feuille `Notes` porte la provenance des tables, les seuils retenus et leur justification, les choix ouverts et les incertitudes. C'est ce qu'on relit six mois plus tard. |
| C27 | Un catalogue littéral ne contient aucune formule. |
| C28 | Le socle administratif ouvre la feuille de saisie — voir `3-construire-methode.md`. Son respect est contrôlé à l'étape 1, où il est bloquant. |

## Ce que le script ne peut pas voir

- **C17**, les conversions d'échelle : il faudrait connaître l'échelle native de
  chaque grandeur, que seule la méthode dit.
- **C6**, si le repli retenu est bien le moins favorable : cela suppose de
  savoir dans quel sens va l'indicateur.
- La **justesse métier** de l'ensemble. Aucune de ces règles ne dit si la
  méthode mesure ce qu'elle prétend mesurer.
