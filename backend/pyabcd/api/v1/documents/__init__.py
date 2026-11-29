"""
Extraction de données depuis des documents — socle indépendant du fournisseur.

Ce paquet porte ce qui ne dépend d'aucune API d'inférence : quels champs sont
proposés à une extraction (`fields`), comment on rattache un résultat à un
bâtiment du parc (`matching`), comment on découpe un document qui parle de
plusieurs bâtiments (`splitting`), et la chaîne de vérification qui décide
ce qui mérite d'être proposé à la saisie (`extraction`).

**Pourquoi ce paquet existe.** La famille `endpoints/mistral/` mêlait les deux :
l'appel à l'API et la logique métier. Reprendre l'extraction sur Albert
aurait dupliqué la résolution de bâtiment — or le dépôt porte déjà deux
implémentations indépendantes de Levenshtein (`api_dpe_tertiaire.py` et
`mistral_pdf_process.py`, duplication relevée par `test_mistral_pure.py`), et
une troisième aurait été de trop. `matching` est donc l'unique implémentation,
et `endpoints/mistral/mistral_pdf_process.py` l'importe désormais sous ses
anciens noms privés.

La résolution de bâtiment et le repli flou **ne doivent rien à l'IA** : ils
sont déterministes et relisibles, et c'est à ce titre qu'ils décident à quel
bâtiment une extraction s'applique.
"""
