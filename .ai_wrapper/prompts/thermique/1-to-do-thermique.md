# Thermique du bâti — orchestrateur

Chaîne d'exemple pour le module d'analyse d'`aiw`. Elle part d'un dossier
contenant des relevés de température — un fichier, ou une série mois par mois —
et va jusqu'à un rapport qui dit **ce que la dynamique thermique de chaque pièce
doit aux caractéristiques de son enveloppe**.

**L'utilisateur ne fait qu'une chose : choisir le dossier de travail**
(`workspace_select`). Tout le reste — inventaire, appariement des sondes,
consolidation, analyses, rapport — se fait par la passerelle, et les seules
fenêtres de validation qui s'ouvrent sont annoncées d'avance (§ *La cadence*).

## Ce que la chaîne cherche

Une enveloppe se comporte comme un filtre passe-bas entre la température
extérieure et la température intérieure. Deux grandeurs en résument la
dynamique, et elles se mesurent :

- **la constante de temps `τ`** — ce que met la pièce à suivre l'extérieur.
  C'est `R·C` : l'isolation et l'inertie y entrent ensemble ;
- **l'amortissement à 24 h** — le rapport d'amplitude entre l'oscillation
  journalière extérieure et intérieure — et le **déphasage** qui l'accompagne.

La question posée est donc : `τ`, l'amortissement et le déphasage de chaque
pièce s'expliquent-ils par les paramètres d'enveloppe relevés dans le dossier
(isolation, inertie, matériaux, orientation, surface…) ?

C'est une question à deux niveaux, et la chaîne les sépare :

| Niveau | Une ligne = | Ce qu'on y calcule |
|---|---|---|
| **série temporelle** | un pas de temps | la fonction de transfert `T_ext → T_int`, pièce par pièce |
| **parc** | une pièce | la régression des descripteurs sur les paramètres d'enveloppe |

Le second niveau est celui qui répond à la question ; le premier ne fait que
fabriquer ses colonnes.

## Le déroulé

| Ordre | Prompt | Produit |
|---|---|---|
| 0 | [`1.0-inventorier-les-series.md`](1.0-inventorier-les-series.md) | `thermique/inventaire.md` |
| 1 | [`1.1-apparier-les-sondes.md`](1.1-apparier-les-sondes.md) | `thermique/appariement.md` |
| 2 | [`1.2-consolider-et-segmenter.md`](1.2-consolider-et-segmenter.md) | **la désignation de la période d'étude**, puis `analyse_thermique/*.csv` chez l'utilisateur et `thermique/segments.md` |
| 3 | [`1.3-relever-les-parametres.md`](1.3-relever-les-parametres.md) | `thermique/parametres.md` |
| 4 | [`1.4-analyser-chaque-piece.md`](1.4-analyser-chaque-piece.md) | `analyse_thermique/pieces.csv`, `thermique/descripteurs.md` |
| 5 | [`1.5-analyser-le-parc.md`](1.5-analyser-le-parc.md) | `thermique/parc.md` |
| 6 | [`1.6-restituer.md`](1.6-restituer.md) | le rapport HTML chez l'utilisateur |

Les étapes 0 à 3 sont faites **une fois**. L'étape 4 est faite **une fois par
pièce**. Les étapes 5 et 6, une fois.

L'étape 3 ne dépend pas des étapes 1 et 2 : lance-la en parallèle si tu veux,
elle lit d'autres fichiers.

## Deux périmètres, à ne jamais confondre

Les livrables intermédiaires (`thermique/*.md`) sont des fichiers de travail :
ils s'écrivent avec les **outils natifs** (`Write`, `Read`, `Edit`), dans
`ai_wrapper/thermique/`. Les relevés, les fichiers consolidés et le rapport
final vivent dans le **dossier autorisé d'`aiw`**, atteint uniquement par la
passerelle (`workspace_list`, `workspace_read_text`, `workspace_write_text`,
`excel_*`, `word_*`, `command_run`, `analysis_*`).

Les outils natifs ne sortent pas du dépôt, les outils `aiw` n'y entrent pas.
Un refus t'indiquera lequel des deux tu viens de franchir.

## Quatre choses qui ne s'inventent pas

**Un paramètre d'enveloppe absent reste absent.** Isolation, inertie,
matériaux, année de construction, épaisseur de mur : ils viennent d'un fichier
du dossier, ou ils n'existent pas. Une valeur « typique pour ce type de
bâtiment » est indiscernable d'une valeur relevée une fois recopiée dans un
tableau, et c'est elle qui portera la conclusion. Une colonne sans source est
une colonne qui n'est pas écrite, et l'étape 5 déclare alors que le modèle qui
en dépendait n'est pas applicable — ce qui est un résultat.

**L'appariement d'une sonde intérieure à une sonde extérieure se déclare.**
Un nom de fichier, une colonne de métadonnées, une feuille de correspondance :
oui. Une déduction par corrélation : c'est une **proposition**, elle est
étiquetée comme telle et soumise à l'utilisateur avant d'être employée (§1.1).

**Un trou dans l'enregistrement ne se rebouche pas.** Le module interpole les
trous isolés — au plus 3 points consécutifs et 1 % du signal — et **refuse**
au-delà. Ce refus est un garde-fou, pas une panne : la réponse est de découper
en segments continus (§1.2), pas de chercher un réglage qui le lève.

**Le régime de fonctionnement ne se lit pas dans les températures.** Chauffage
en marche, climatisation en marche, évolution libre : cela se sait par un état
mesuré, un calendrier déclaré ou l'utilisateur — jamais par un seuil sur
`T_int`, jamais par « les jours où l'intérieur suit bien l'extérieur ». Ce
dernier filtre porte sur la réponse du système, c'est-à-dire sur ce que la
chaîne cherche à établir : il garantit de trouver un bon couplage sur
n'importe quel bâtiment, chauffé compris (§1.2).

## Ce qui bloquera, et comment le dire

Trois seuils décideront de ce que la chaîne peut rendre. Annonce-les à
l'utilisateur **dès la fin de l'étape 0**, quand tu sais combien de pièces et
combien de jours tu as :

1. **Moins de 20 pièces** → la régression refuse, et la comparaison avec : le
   plan du parc ne se construit pas. Le niveau « parc » se réduit alors au
   tableau des descripteurs, décrit
   et commenté, sans modèle. Dis-le, ne cherche pas à contourner en découpant
   les pièces en sous-périodes : ce seraient des lignes corrélées, et le modèle
   décrirait l'échantillon.
2. **Moins de trois semaines continues** → la fonction de transfert n'a pas
   assez de segments et bascule sur la division directe, sans cohérence, donc
   sans fiabilité chiffrable (§1.4).
3. **Aucune période en évolution libre** → le rapport `T_int/T_ext` décrit la
   régulation du chauffage, pas l'enveloppe (§1.2, § *Désigner la période
   d'étude*). Et si la période d'étude se réduit aux intersaisons, chaque
   fenêtre doit encore faire 18 jours d'un seul tenant — sur certains dossiers,
   ce n'est pas le cas.

Ces trois cas se rapportent, ils ne se rattrapent pas.

## La seule question qui sera posée à l'utilisateur

La promesse de départ tient — choisir le dossier suffit — mais **une décision ne
peut pas être prise sans lui** : sur quelle période porte l'étude.

Elle se pose à l'étape 2, une fois l'inventaire fait, quand tu peux lui montrer
des nombres de jours en face de chaque option : tout le dossier, hors saison de
chauffe, ou les seules intersaisons. `H(f)` ne décrit l'enveloppe que sur les
périodes où rien ne pilote l'intérieur ; garder la chauffe mesure un thermostat,
et mélanger chauffe et clim mesure un régime moyen qui n'existe nulle part.

**La réponse prend la forme d'un ensemble fermé** — une liste de fenêtres
retenues, pas une liste de périodes retirées. La différence n'est pas de style :
ce qui est analysé après un retrait, c'est « tout le reste », y compris ce que
personne n'a pensé à retirer — un mois où la sonde a bougé, une fermeture, une
année qui traînait dans le dossier. Une période d'étude, elle, ne contient que
ce qui a été nommé, et se relit d'un coup d'œil contre les segments produits.
C'est la règle que le module cartographique applique à l'espace, transposée au
temps.

Si le dossier déclare lui-même le régime — un état de chaudière, un calendrier
d'exploitation — la question ne se pose pas : le script en **dérive** la liste
des fenêtres, l'imprime, et c'est la liste imprimée qui fait foi. Sans réponse
de l'utilisateur, le défaut est **une fenêtre unique couvrant tout le dossier**,
écrite comme telle, et la cohérence dira ce qu'elle a à dire.

Ce qui ne se fait dans aucun cas : déduire la période des températures
elles-mêmes. §1.2 dit pourquoi, et c'est la faute la plus coûteuse de la
chaîne — elle garantit de trouver un bon couplage sur n'importe quel bâtiment.

## La cadence

Les étapes 0, 1, 3 et 5 n'ouvrent **aucune fenêtre** : elles lisent le dossier
autorisé et écrivent dans le dépôt ; l'exploration (`analysis_prepare`,
`analysis_describe`) travaille dans un temporaire du module, et la construction
d'un plan d'analyse calcule en mémoire.

**Quatre fenêtres pour toute la chaîne**, et chacune s'annonce avant l'appel :

| # | Geste | Étape | Ce que l'utilisateur voit |
|---|---|---|---|
| 1 | `workspace_write_text` du script de consolidation | 2 | le script Python **en entier** |
| 2 | `command_run(program="python", …)` | 2 | le programme et ses arguments |
| 3 | `workspace_write_text` du tableau par pièce | 4 | le CSV en entier |
| 4 | `analysis_plan_executer` du plan du parc — les deux questions de §1.5 dans un seul rapport | 6 | le chemin, la taille, et le texte du plan |

Plus une par pièce, **seulement si l'utilisateur veut les figures** de fonction
de transfert (§1.6) — demande-le avant d'en ouvrir vingt.

C'est peu, et c'est voulu : le calcul se fait sans rien écrire chez
l'utilisateur, et seul ce qui atterrit chez lui se valide.
La fenêtre n°1 est la plus importante des quatre — c'est l'aperçu du script qui
porte le contrôle, parce que `command_run` ne montrera ensuite qu'un nom de
programme (§1.2).

Groupe : une écriture de fichier vaut mieux que dix. Un refus est définitif —
explique ce que tu voulais faire et attends, ne relance pas la même action
autrement.

## Restitution

À la fin, donne dans cet ordre :

1. **ce qui a été mesuré** : combien de pièces, combien de jours retenus sur
   combien de jours fournis, quelles sondes extérieures ;
2. **le modèle retenu au niveau parc**, avec sa métrique nommée et son écart à
   la référence triviale — repris de `motif`, pas paraphrasé ;
3. **ce qui a été écarté et pourquoi** : pièces sans paramètre, périodes sans
   cohérence, branches non applicables ;
4. **les paramètres qu'aucune source ne fournissait** — c'est la liste la plus
   utile du lot, parce que c'est celle qui dit quoi aller chercher.

Le chemin du rapport se donne, il ne s'ouvre pas : l'utilisateur ouvre s'il
veut.
