# Excel — lecture libre, écriture validée

Lecture : `excel_describe`, `excel_read`, `excel_find`.
Écriture : `excel_create`, `excel_write`, `excel_append_rows`, `excel_sheet`,
`excel_format`, `excel_extend_formula`.

**Lis avant d'écrire.** L'utilisateur voit un tableau `cellule | avant | après`
avant de valider ; il n'est juste que si tu as compris la structure existante
(`excel_describe` pour les noms de feuilles, `excel_read` pour les valeurs).

`excel_read` en mode `values` renvoie la dernière valeur *calculée par Excel*.
Une formule qu'Excel n'a jamais recalculée apparaît à `null` : relis alors en
mode `formulas`. Ça vaut aussi pour tout fichier écrit uniquement par ces
outils — openpyxl n'exécute aucune formule, donc sans qu'un vrai Excel l'ait
ouvert et recalculé, les cellules de formule restent vides en lecture.

Un classeur contenant des graphiques ou des images est signalé par
`excel_describe`. Préviens l'utilisateur : l'enregistrement peut les perdre.

`excel_extend_formula` reproduit une ligne de formules vers le bas sur
plusieurs lignes, en incrémentant les références relatives et en laissant
intactes celles figées par `$` — utile pour éprouver une méthode de calcul
sur un jeu de lignes de test, jamais pour un classeur livrable qui doit
garder une seule ligne de formule.
