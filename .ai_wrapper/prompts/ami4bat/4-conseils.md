# 4 — Rédiger les conseils de `{nom aléa}`

## Objectif

Produire les fiches de recommandation et leur condition d'affichage.

Lis `methode_{nom aléa}.md`, `saisies_{nom aléa}.md`, et le recueil
d'actions du dossier autorisé (outils `aiw`, lecture seule — vérifie le
chemin réel avec `workspace_list` avant d'ouvrir, ne fais pas confiance à un
chemin cité par une étape antérieure si le dossier a pu être réorganisé).
Écris avec `Write`/`Edit`, en
`ai_wrapper/sans-a-priori/conseils_{nom aléa}.md`. Aucune fenêtre de
validation.

**Ne compose jamais le fichier en un seul appel** : en-tête, puis un `Edit`
par fiche ou petit groupe de 2-3.

## D'où viennent les fiches

Si un recueil existe : ne retiens que ce qu'il rattache explicitement à cet
aléa. Ne corrige jamais un rattachement (ni pour ajouter une action
pertinente non cochée, ni pour enlever une action cochée mais douteuse) —
signale les deux cas en Incertitudes. Ne lisse jamais une réserve du recueil.

À défaut de recueil : déduis des éléments de la méthode dont un état dégradé
appelle une action concrète. Dis, fiche par fiche, source ou déduction.

## Le contenu, une exigence pas un gabarit

Un lecteur doit pouvoir décider s'il entreprend l'action sans autre
document : au minimum ce qu'elle est, ce qu'elle apporte, sa famille.
N'invente jamais une valeur pour remplir une rubrique que la source ne
donne pas — omets-la.

HTML, attributs entre apostrophes simples (les guillemets doubles délimitent
les chaînes dans les formules du classeur) :

```html
<div class='fiche-conseil technique'>
<h3>1 - Intitulé de l'action</h3>
<p class='thematique'>Famille</p>
<p class='description'>Ce qu'elle apporte, en une phrase</p>
<ul><li><strong>Rubrique :</strong> valeur</li></ul>
</div>
```

## La condition d'affichage

Toujours sur la **valeur consolidée** (celle que `saisies_{nom aléa}.md` a
définie), jamais sur la saisie brute.

**Cas le plus fréquent, à traiter en premier réflexe : le recueil ne relie
l'action à l'aléa que par une case cochée, sans nommer de critère.** Ne
force pas une lecture du texte de l'action pour lui inventer un critère
qu'elle ne cite pas. Pose alors : `{grandeur principale} ≠ {code
inévaluable}`, marquée `choisie` — la fiche s'affiche dès qu'un jugement
existe sur le bâtiment pour cet aléa. Documente ce choix une fois, pas fiche
par fiche.

**Si un critère précis correspond littéralement au texte de l'action**
(même formulation, même dispositif nommé), pose la condition sur ce critère
plutôt que sur la règle par défaut — mais seulement si la correspondance est
littérale, jamais par proximité thématique supposée.

Signale les conditions que beaucoup de fiches partagent : un bloc de fiches
qui apparaît et disparaît ensemble est un fait à connaître, pas à masquer.

## Livrable

Par fiche : numéro, intitulé, rubriques renseignées, HTML complet,
condition exacte, élément dont elle découle et sa provenance. Section
**Incertitudes** : rattachements douteux non corrigés, fiches déduites,
éléments non couverts, conditions difficiles à exprimer.
