# Fabrication de PDF — le document se construit ici et ne sort jamais

`pdfdoc_status`, `pdfdoc_capabilities`.

**Deux familles PDF, deux promesses opposées, et il faut les distinguer avant
d'appeler.** `pdf_*` **transmet** un document à un service qui facture à la
page. `pdfdoc_*` **fabrique** un document, entièrement sur la machine, et rien
n'en sort. Un préfixe distinct plutôt qu'un seul, précisément pour qu'on ne
confonde pas deux choses contraires.

> **Un PDF fabriqué ici ne fait rien d'autre que s'afficher et se remplir.**
>
> **Et il ne fait que ce que les lecteurs courants savent tous rendre.**

La première ferme le canal de sortie : un PDF interactif est un programme autant
qu'un document — le format porte du JavaScript, des actions au chargement et une
action « soumettre ce formulaire à cette adresse ». Une passerelle qui écrirait
cela produirait, sous la forme la plus anodine qui soit, le canal de sortie que
`web_fetch` refuse d'être en restant `GET` seul, et la fenêtre de validation n'y
montrerait qu'un formulaire. Aucun outil n'a de paramètre par lequel du code ou
une adresse de soumission pourrait entrer, et un test relit les **octets
produits** pour le vérifier — le seul niveau où la garantie vaille.

La seconde ferme la fonctionnalité qui marche chez son auteur et nulle part
ailleurs. **`pdfdoc_capabilities` est l'outil le plus important de cette
famille** : il porte la matrice de portabilité, et sans lui tu promets un PDF
interactif puis découvres après coup ce que le lecteur du destinataire en fait.
Trois verdicts, et trois seulement — **socle** (les trois moteurs la rendent),
**dégradé annoncé** (rendue par certains, ignorée sans dommage par les autres),
**écartée** (elle casse quelque part, ou n'a pas de repli). Chaque capacité
écartée porte **son motif** : un refus dont on ignore la raison se représente
trois mois plus tard.

**La colonne Acrobat est documentaire, sans exception.** Il ne s'automatise pas
ici. Un verdict `socle` signifie « vérifié à la source sur PDFium et PDF.js,
**présumé** sur Acrobat » — ne le présente jamais autrement. Et il y a trois
moteurs mais **quatre applications** : Edge partage PDFium avec Chrome sans
partager sa visionneuse, et la moitié des lignes dépend de l'application.

**Ce qui n'est pas livré, et qui l'est dit avec sa raison** — `pdfdoc_capabilities`
en donne la liste : les permissions de document (Firefox les ignore par défaut,
les présenter comme une protection serait un mensonge), les calques (Chrome n'a
aucune interface pour les basculer, donc c'est du contenu caché), le champ de
signature, le bouton poussoir, XFA, tout JavaScript, toute action sortante.

**Le balisage accessible n'est pas produit par cette famille**, et l'identifiant
PDF/UA n'est **jamais posé** — les validateurs ne vérifient que la présence et
la syntaxe de cette déclaration, jamais qu'elle est tenue. Pour une diffusion
soumise au RGAA, son critère 13.3 offre trois sorties équivalentes, dont **une
version HTML accessible du même contenu** : c'est le chemin à proposer, et la
passerelle sait déjà composer cette page.

**Les seuils de contraste appliqués ne sont pas sourcés à une norme du PDF.**
WCAG vise le web, PDF/UA ne porte aucune règle de couleur. Le module refuse sur
un seuil emprunté, et il le dit. Le refus porte sur ce que le module écrit
lui-même ; une couleur venue d'ailleurs est rendue en constat.

`pdfdoc_status` répond **même quand rien n'est installé**, et donne alors la
commande exacte : c'est son rôle, et il ne refuse jamais faute de dépendances.
