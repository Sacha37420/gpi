"""Controleurs metier : navigateur, Excel, Word, commandes.

Les controleurs ne demandent jamais eux-memes la validation : ils exposent une
methode `plan_*` qui decrit ce qui *serait* fait (avec un apercu), et une methode
d'application. C'est la couche `aiw.tools` qui intercale le portail de validation
entre les deux. Cette separation rend la regle verifiable : aucune ecriture ne
peut exister sans un `plan` correspondant.
"""
