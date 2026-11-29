# PowerPoint — lecture libre, écriture validée

Lire : `pptx_inspect`, `pptx_templates`.
Écrire : `pptx_plan_add`, `pptx_plan_show`, `pptx_plan_run` — **l'unique voie**.
À part : `pptx_figure_op`, `pptx_charte`, `pptx_create`,
`pptx_create_from_template`, `pptx_template_capture`.
Sortir : `pptx_figure_extract`.

## Le plan est l'unique voie d'écriture

**Il n'existe pas de geste d'écriture immédiat, et c'est délibéré.** Quinze
appels unitaires ouvriraient quinze fenêtres, et quinze fenêtres d'affilée se
valident sans être lues — un défaut aussi réel qu'un débordement de texte, et
moins visible, puisque chaque fenêtre prise isolément était correcte. Le plan en
ouvre **une**.

**La parité avec la cartographie est ce qui a tranché.** On avait d'abord gardé
un geste unitaire pour ressembler à l'ancien `map_op` — mais `map_op`
**n'ouvrait aucune fenêtre**, puisqu'il n'écrivait que dans le temporaire du
module. Son analogue ici n'est donc pas un geste d'écriture : c'est
`pptx_inspect`, qui explore sans rien écrire. `pptx_inspect` pour explorer,
`pptx_plan_*` pour produire.

**Une retouche unique coûte deux appels** — `plan_add` puis `plan_run` — pour une
seule fenêtre. C'est le prix assumé de n'avoir qu'une grammaire d'écriture.

- `pptx_plan_add` empile les étapes et **n'écrit rien**. Le plan est **simulé**
  à l'empilement : une étape qui viserait une diapositive inexistante est
  refusée là, pas à mi-parcours ;
- `pptx_plan_show` rend **ce que le plan change**, étape par étape — pas la
  liste des appels. C'est ce texte qui remplace les quinze fenêtres, donc
  montre-le à l'utilisateur avant de jouer ;
- `pptx_plan_run` joue tout, **en une seule validation**. Un plan joué ne se
  rejoue pas sous son `plan_id` ; un plan **refusé** par l'utilisateur non plus
  — il est retiré, et le reprendre demande un nouveau `pptx_plan_add`. Une
  fenêtre expirée (`approval_expired`) le laisse en place. Le plan joué est
  enregistré en **recette** (`recettes/<présentation>.powerpoint.recette.json`),
  que l'utilisateur rejoue sans agent par `aiw recette rejouer`. Le plan est
  alors resimulé contre le document tel qu'il est devenu. Documentation
  `recettes`.

**Trois différences avec l'ancien `map_plan_*`, retiré depuis au profit du
chantier, et chacune a sa raison.** La fenêtre de `pptx_plan_run` s'ouvre
**toujours** — celle de `map_plan_run` ne s'ouvrait que si une étape faisait
entrer une valeur non lue, parce que `map_op` n'écrivait que dans un
temporaire ; ici chaque étape écrit dans le document de l'utilisateur. Le plan
est **tout ou rien** : une étape en échec laisse le document **intact**, là où
l'ancien plan cartographique conservait ce qui avait abouti — appliquer la moitié de ce qui a
été approuvé serait pire que de ne rien appliquer. Et `show` rend l'**effet**
plutôt que les paramètres, parce qu'il est la seule description que l'utilisateur
aura du travail.

`show` et `run` simulent par le même chemin : ce que l'un affiche est ce que
l'autre exécutera.

## Les trames : une intention de contenu, apparié au modèle réel

`pptx_inspect(niveau='trames')` rend un **catalogue fermé de huit trames** —
`ouverture`, `section`, `contenu`, `comparaison`, `image_legendee`, `citation`,
`tableau`, `fin` — **confronté aux mises en page du fichier ouvert**, avec les
`idx` à employer. Une trame déclare ce qu'elle réclame, une mise en page ce
qu'elle porte, et l'appariement dit lesquelles peuvent l'accueillir. C'est le
critère de **capacité** qui tranche, jamais le nom : une mise en page appelée
« Comparaison » qui n'offre qu'un corps ne porte pas la trame `comparaison`.

**Deux choses que l'appariement ne prouve pas, et qu'il dit lui-même.** Une
trame « compatible » a un emplacement pour chacun de ses besoins ; cela ne dit
rien de sa **taille**, de sa position ni de sa police — c'est le budget de texte
qui répond, séparément. Et surtout : **la vérification s'exerce sur ce que
python-pptx rapporte**. Un modèle maison dont les espaces réservés ont été
renommés ou clonés à la main peut rendre « aucune mise en page compatible » alors
qu'il convient parfaitement à l'œil. C'est un **faux négatif**, il se dit, et il
ne se contourne pas en relâchant le critère — ce qui produirait des faux positifs
silencieux, bien pires.

## Le mouvement : une transition, et trois absences mesurées

`poser_transition` est **le seul geste de mouvement**, dans un catalogue fermé
de cinq entrées — `aucune`, `fondu`, `fondu_par_le_noir`, `pousser`, `balayer` —
et trois vitesses. Les seize autres transitions d'ECMA-376 sont des effets de
diaporama de 1998 ; un livrable d'établissement public n'en a pas l'usage.

**L'aperçu montre la décision, pas l'apparence.** Une transition ne se voit qu'à
la projection : ce qui se valide, c'est l'effet choisi, sa vitesse, et le fait
qu'on avance au clic.

**Trois choses n'existent pas, et ce sont des résultats, pas des oublis :**

- **l'avance automatique.** Elle se poserait par `p:transition/@advTm`, dont
  l'**unité n'est sourçable nulle part** — ni dans le code installé, ni dans
  aucune présentation disponible. Écrire une durée reviendrait à parier entre
  secondes et millisecondes : un facteur 1000 qui ne lève aucune erreur et ne se
  voit qu'à la projection, devant la salle. **Donc pas de `pecha_kucha` non
  plus** : il *est* l'avance automatique, et un Pecha Kucha qui n'avance pas seul
  n'en est pas un ;
- **les constructions de paragraphe.** Elles se **prélèvent** dans un fichier
  réel — l'animation vit dans `p:tnLst`, dont les nœuds portent des `presetID`
  opaques. Aucune présentation disponible ne porte de `p:bldP`, donc le catalogue
  est livré vide ;
- **les animations d'objet.** Écartées par arbitrage, et le motif n'est pas le
  risque OOXML : ce qui distingue « Zoom » de « Fondu » est *uniquement*
  l'apparence. Ce qui ne se montre pas ne se valide pas.

`office_capabilities` rend les trois avec leur raison.

## Les chapitres et le repère d'avancement

**Un chapitre de la passerelle n'est pas une section PowerPoint.** Il
n'apparaît pas dans le volet Sections et ne s'y transformera pas — la passerelle
ne sait pas écrire `p14:sectionLst`, dont l'élément n'est attesté nulle part.
`pptx_inspect(niveau='chapitres')` **lit néanmoins les vraies sections** quand le
fichier en porte, et dit explicitement que les deux découpages ne se
correspondent pas.

`ouvrir_chapitre` marque une diapositive comme ouvrant un chapitre.
**La marque est posée sur la diapositive**, pas dans une table d'index : elle la
suit quand le deck est réordonné ou complété, donc le découpage reste juste sans
qu'on le refasse.

`regenerer_reperes` refait **tous** les fils d'Ariane, jamais une retouche — une
retouche laisserait les diapositives qu'on croit inchangées porter un fil calculé
d'un autre état.

**Le périmé se détecte et se dit.** Chaque fil porte l'empreinte de l'état dont
il a été calculé ; la lecture recalcule et compare. L'empreinte inclut le
**nombre total de diapositives**, sans quoi une insertion en fin de deck ne
changerait aucun libellé et passerait pour « à jour ». Une lecture qui trouve un
repère périmé le signale et dit quoi faire — elle ne le répare pas, parce que
réparer serait une écriture, et une écriture se valide.

**Il n'existe aucun champ « nombre total de diapositives » en OOXML** — seulement
`slidenum`. Un compteur « 4 / 12 » aurait donc un 12 figé, faux dès la première
insertion. C'est une limite du format, pas un choix : le fil d'Ariane et la barre
se régénèrent en entier, le compteur n'existe pas.

**Réserve qui voyage avec le livrable** : le découpage repose sur des noms de
forme. Leur survie à un aller-retour **python-pptx** est vérifiée ; leur survie à
un aller-retour **PowerPoint** ne l'est pas — elle ne se teste pas sans
PowerPoint. La réponse de l'outil le dit.

## Deux gestes portent le reste de la famille

**`pptx_inspect` lit à sept niveaux** — `structure`, `mises_en_page`, `contenu`,
`figures`, `trames`, `chapitres`, `styles_globaux` — et **le plan écrit par
opération nommée** :
`ajouter_diapositive`, `supprimer_diapositive`, `deplacer_diapositive`,
`poser_texte`, `remplir_emplacement`, `ajouter_bloc_de_texte`, `ecrire_notes`,
`remplacer_texte`, `ajouter_image`, `ajouter_tableau`, `ouvrir_chapitre`,
`regenerer_reperes`, `poser_transition`.

**Deux gestes restent hors du plan** — `ajouter_graphique` et `copier_figure`,
dans `pptx_figure_op`. Ils travaillent au niveau du **paquet OOXML** et non de la
présentation chargée en mémoire : ils ouvrent le `.pptx` comme une archive pour y
déposer des parties liées. Les mêler au plan obligerait à les réordonner, et le
plan garantit l'ordre — **on ne casse pas cette garantie pour absorber deux
gestes**.

**Le catalogue est fermé dans le schéma, et c'est ce qui rend la fusion
acceptable.** Une opération inconnue, une valeur hors bornes, un paramètre
obligatoire absent ou un champ non prévu sont refusés **avant** que l'outil ne
s'exécute — donc avant toute fenêtre, sur un document encore fermé. Un geste
compact obtenu en retirant le schéma aurait rendu le meilleur score aux deux
compteurs en supprimant exactement ces refus ; c'est le gain qui coûte le plus
cher, et une garde de CI le refuse.

**La mémorisation « ne plus me demander » porte sur ce fichier ET cette
opération.** Accorder un remplacement de texte n'accorde pas une pose de
graphique. C'est la fusion de douze gestes sous un nom qui rend la condition
nécessaire : une clef réduite au chemin accorderait onze gestes que personne
n'a lus.

**Commence par `pptx_inspect(niveau='mises_en_page')`, pas par `structure`.** Le
second ne donne que des noms de mise en page ; le premier dit ce qu'on peut y
écrire. Une diapositive hérite presque tout de sa mise en page — position,
taille, police, puces — et python-pptx ne résout pas cet héritage : un espace
réservé vide n'a aucune de ces valeurs en propre.

**Et il rend le budget de texte de chaque emplacement** — combien de lignes et
de signes il accepte — avec le **régime** qui l'a calculé : `exact` quand la
police est lisible sur la machine, `estime` sinon, avec son incertitude. C'est
ce qui permet d'écrire la bonne longueur du premier coup au lieu d'écrire,
d'être refusé, et de raccourcir au jugé. Un budget `indisponible` n'est pas une
panne : c'est une géométrie non résolvable, et il dit par où passer. **Aucun
nombre de signes n'est rendu dans ce cas** — un budget sans géométrie serait un
chiffre sans source.

Le corps se lit **dans l'héritage de chaque emplacement**, et `corps_origine`
dit où : un titre prend celui de `titleStyle`, une mise en page qui impose son
propre corps gagne sur le masque. La police est celle du thème — des titres
pour un titre, du corps ailleurs — cherchée sur la machine ; **aucune police de
remplacement n'est jamais mesurée à sa place**. Absente, le régime passe en
`estime`, qui **surestime** les largeurs.

**Le plan mesure ce qu'il écrit.** Chaque étape qui pose du texte —
`ajouter_diapositive`, `poser_texte`, `remplir_emplacement`,
`ajouter_bloc_de_texte` — est mesurée dans la simulation, espacements entre
puces et interligne du masque compris. Ce qui déborde revient **dans la
réponse de `pptx_plan_add`**, sous `debordements` : lignes posées contre lignes
tenables, régime, incertitude, et ce que le dépassement produira (texte hors du
cadre, forme qui grandit, texte réduit à la prochaine édition). **C'est un
constat, jamais un refus** — en régime `estime`, refuser interdirait d'écrire
ce qui tient peut-être. Mais c'est le moment de raccourcir : un nouveau plan ne
coûte rien, une fenêtre validée sur un texte qui déborde coûte une
diapositive ratée. La fenêtre les affiche de toute façon.

## La charte se pose sur le masque, pas sur trente diapositives

`pptx_charte` porte quatre gestes : le **fond**, le **logo**, la **visibilité
des emplacements** de pied, date, en-tête et numéro, et le **style global**.

**`etage` vaut `masque` par défaut, et ce n'est pas une commodité.** Ce qui est
posé en haut se maintient et suit les diapositives à venir ; ce qui est posé en
bas fige. Un deck dont chaque diapositive porte son fond ne se remet plus à la
charte, et il faut le corriger autant de fois qu'il a de diapositives. Poser sur
une diapositive reste possible — c'est parfois voulu — mais l'aperçu le dit.

**Le fond se pose par un rôle de thème** (`accent1`, `bg1`…), jamais par une
valeur hexadécimale : une couleur de thème suit la charte, une valeur figée ne
la suit plus, et la passerelle ne sait pas calculer ce qu'Office tire d'un
`accent1` avec nuance.

**Le logo est une image du masque, pas un espace réservé de pied** — un
`ph type="ftr"` ne reçoit que du texte. `texte_de_remplacement` est obligatoire,
et un logo hors de son rapport est **refusé** en nommant les deux rapports et la
dimension corrigée. Un logo étiré est le défaut de charte le plus visible et le
moins signalé.

**La visibilité des emplacements est une propriété de la mise en page ou du
masque**, jamais d'une diapositive : le schéma ne l'y admet pas. Et l'absence de
réglage signifie **visible**, pas masqué — on n'écrit donc ce réglage que pour
masquer. Écrire dans un emplacement masqué produirait du contenu présent dans le
fichier et **invisible à l'écran** ; ce refus nomme l'attribut à changer.

**Le contraste se calcule** — c'est de l'arithmétique, aucun rendu n'est
nécessaire — et son refus est **borné** : il porte sur ce que la passerelle écrit
elle-même. Un fond posé par `pptx_charte` sur lequel les titres ou le corps
tombent sous **4,5:1** est refusé **avant la fenêtre**, et le refus nomme les
rôles de thème sur lesquels les deux textes passeraient. Ce qui vient d'un thème
ou d'un modèle qu'elle n'a pas choisi — le fond qu'on retrouve en retirant le
sien, celui que `pptx_inspect(niveau='mises_en_page')` lit sur chaque masque —
est rendu **en constat**, avec le rapport obtenu et les deux couleurs. Une
couleur de thème avec nuance, un dégradé ou un fond en image rendent « non
calculable » — jamais un nombre, qui serait rassurant et faux. Les rapports
sont **tronqués**, jamais arrondis : 4,4995 s'affiche 4,49, pas 4,50 à côté
d'un seuil qu'il ne passe pas. 4,5:1 est plus sévère que WCAG pour du texte de
18 points et plus (3:1) : c'est une position prise pour la projection, et
`office_capabilities` la déclare comme telle.

**Le style global choisit l'échelle, pas le thème.** `pptx_charte` en
`style_global` pose sur le masque l'échelle typographique d'un style d'un
catalogue fermé — `institutionnel`, `assertion_evidence`, `dix_vingt_trente`,
`atelier` — : corps du titre et des quatre niveaux de puce, **en proportion de
la hauteur de diapositive**, planchers compris (30 points pour
`dix_vingt_trente`). `pptx_inspect(niveau='styles_globaux')` rend le catalogue
calculé pour ce deck, les styles écartés avec leur raison, et l'échelle que
chaque masque porte. Trois choses à savoir :

- **seul le corps change** : couleurs et polices restent celles du thème ;
- **l'aperçu nomme ce qui ne suivra pas** : une mise en page qui impose son
  propre corps, une diapositive dont le texte porte sa taille en dur ;
- **aucune marque cachée n'est écrite** : le style se **reconnaît** dans les
  corps du masque (`style_reconnu`). Retoucher un corps à la main fait perdre
  la reconnaissance — ce qui est juste, le deck n'est plus à cette échelle.

Les règles non chiffrables d'un style — une figure par diapositive, une phrase
complète en titre — sont rendues dans l'aperçu : c'est à toi de les tenir.

**Un espace réservé se désigne par son `idx`, jamais par son rang d'affichage.**
Un index de forme change dès qu'on ajoute quoi que ce soit à la diapositive ; un
`idx` ne bouge pas. `remplir_emplacement` prend l'`idx` et pose en outre les
**niveaux de puce** : écrire un corps par bloc de texte met tout au premier rang,
alors que la hiérarchie est ce qui fait un corps de diapositive.

`corps_disponibles` liste les `idx` qui acceptent du texte. Ce renseignement n'est
pas décoratif : une mise en page « Deux contenus » en a deux, et le second est
inatteignable sans lui ; une mise en page « Image avec légende » porte sa légende
en `idx=2`, l'`idx=1` étant l'espace réservé à l'image.

`index_global` dit quelles mises en page `ajouter_diapositive` peut atteindre :
il ne voit que celles du **premier** masque. Sur une présentation à deux masques,
la moitié des mises en page n'a pas d'index global, et c'est ce qu'il faut dire
plutôt qu'un numéro faux.

**La lecture descend dans les groupes.** Une forme imbriquée porte un chemin
(`"2.1"`) et non un entier : c'est du même coup le signal qu'elle n'est pas
atteignable par `poser_texte`, qui prend un index entier. Passe alors par
`remplacer_texte`, qui traverse les groupes **et les notes**.

`poser_texte` remplace tout le texte d'une forme : la mise en forme interne du
bloc (gras ou italique partiels) est perdue. Pour placer du texte là où la mise
en page n'offre rien, `ajouter_bloc_de_texte`, positionné en pouces.

`deplacer_diapositive` réordonne : le dialogue montre l'ordre des titres avant et
après. Les index de toutes les diapositives situées entre les deux positions
changent — relis avec `pptx_inspect` avant d'enchaîner.

**Les figures suivent les mêmes règles que côté Word.**
`pptx_inspect(niveau='figures')` inventorie tout, masques et mises en page
compris — une figure portée par un masque apparaît sur toutes les diapositives
qui en dépendent, et la modifier change alors toute la présentation.
`ajouter_graphique` insère un graphique natif dont les données restent
modifiables. `copier_figure` reprend une figure d'un autre document, y compris
d'un `.docx` : une figure de rapport entre telle quelle dans une diapositive.

`ajouter_tableau` pose un tableau avec le style intégré par défaut de PowerPoint,
**pas celui du modèle** : python-pptx ne sait pas choisir un style de tableau, et
le dialogue le signale plutôt que de laisser découvrir l'écart.

**Un modèle PowerPoint garde les masques, pas les diapositives.**
`pptx_template_capture` reprend les masques, les mises en page, le thème, la
taille de diapositive et les images de masque d'une présentation source ;
`pptx_create_from_template` en fait naître une nouvelle.

Il n'existe **volontairement pas** d'équivalent de `word_template_apply` côté
PowerPoint. Rattacher des diapositives existantes à d'autres mises en page
déplace et redimensionne leurs espaces réservés sans qu'aucune valeur du fichier
ne change : la perte est invisible dans le document, donc invalidable dans une
fenêtre de validation. Le chemin honnête est de repartir du modèle et de recopier
le contenu.
