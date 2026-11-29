"""
Expliquer un échec — calcul d'indicateurs, puis import de fichier.

Deux usages, un même principe : **l'entrée est structurée et produite par
nous**, la sortie est de la prose destinée à un humain, et rien n'est écrit en
base. Ce sont les deux cas où un modèle de langue apporte le plus pour le
risque le plus faible : il ne cherche aucune information, il met en français
ce qu'on lui donne et le hiérarchise.

| Module | Ce qu'il explique | Entrée déjà existante |
| --- | --- | --- |
| [calcul.py](calcul.py) | pourquoi des indicateurs n'ont pas pu être calculés | `calculation_errors_get` + `Excel/error_dependencies.py` |
| [imports.py](imports.py) | un lot d'erreurs d'import, groupé par cause | `Excel/excel_import_errors.ExcelImportError` et les autres surfaces |

**Les deux espaces sont fermés.** Un nom de champ, un nom d'indicateur, un
indice d'erreur : tout ce que le modèle désigne vient d'une liste que nous lui
avons fournie, et les énumérations des schémas sont **fabriquées à chaque
appel** à partir de cette liste. `json_guard` refuse donc mécaniquement ce qui
n'en fait pas partie, et une vérification locale reprend le contrôle après
coup — parce que le drapeau `strict` d'Albert vaut `false` par défaut.

**Ce que le modèle ne fait jamais ici.** Il ne propose aucune valeur à mettre
dans un champ, même en exemple : le champ décrit un bâtiment réel qu'il ne
connaît pas. Il ne corrige aucun fichier. Il ne calcule aucun chiffre : tout
nombre de sa prose est recopié des décomptes fournis, et
`grounding.numbers_in` le vérifie — une phrase qui porte un nombre inédit est
**écartée avec son motif** plutôt que livrée.

**Une panne n'est pas une absence.** Chaque fonction rend un rapport portant
`appel_effectue` : faux signifie « le modèle n'a pas été interrogé » (rien à
expliquer, ou espace d'action vide), et `erreur` dit alors pourquoi. Un
rapport vide et un rapport non obtenu ne doivent jamais se confondre à
l'écran.

Rien ici ne touche la base ni ne lit de réglage Django : les deux modules sont
des fonctions pures au-dessus de la couche Albert, exercées par
[test_diagnostic.py](test_diagnostic.py) sans base ni réseau. Les endpoints
qui les alimentent vivent dans `endpoints/albert/`.
"""
