# Word — lecture libre, écriture validée

Situer : `word_describe`, `word_outline`, `word_styles`, `word_sections`,
`word_figures`, `word_templates`.
Lire : `word_read_body`, `word_read_table`, `word_read`.
Écrire du contenu : `word_create`, `word_copy`, `word_append_paragraph`,
`word_insert_paragraph`, `word_replace_paragraph`, `word_delete_paragraph`,
`word_add_heading`, `word_add_table`, `word_set_cell`, `word_copy_table_row`,
`word_add_image`, `word_add_chart`, `word_figure_copy`, `word_replace_text`.
Écrire de la mise en forme : `word_style_define`, `word_format`,
`word_page_setup`, `word_header_footer`, `word_template_capture`,
`word_create_from_template`, `word_template_apply`.
Sortir : `word_figure_extract`.

**Sur un document long, commence par `word_outline`.** Le plan situe le contenu
sans le lire : quelques dizaines de lignes pour un rapport qui en compte des
milliers. Il rend aussi les comptes — mots, paragraphes, tableaux, sauts de page
— qui disent par quel bout prendre la suite.

**Deux numérotations coexistent, et les confondre fait insérer au mauvais
endroit.** `bloc` situe dans le corps **tableaux compris** — c'est le plan.
`index_paragraphe` est celui qu'attendent `word_insert_paragraph` et
`word_replace_paragraph`, et il ignore les tableaux. Les deux changent après
toute insertion ; `index_tableau` est le seul qui n'en bouge pas, ce qui fait de
`word_read_table` la seule lecture réutilisable après une modification.

**`word_read` rend deux listes séparées et ne dit pas où les tableaux
s'intercalent.** C'est `word_read_body` qui rend le corps dans son ordre réel, et
c'est lui qu'il faut dès qu'un tableau sépare deux sections. `word_read` reste
utile sur un document court.

**Un document dont tout le contenu vit dans un tableau** — un CV, une fiche — ne
se lit pas par index de paragraphe : `word_describe` le signale en comparant les
deux comptes, et `word_read_table` est alors le seul chemin. Il a son propre
défilement, contrairement à `word_read`, dont le `table_start` s'applique à tous
les tableaux à la fois.

**Les cellules fusionnées se comptent et se disent.** Une fusion horizontale
répète la cellule sur chaque colonne couverte : écris dans celle de la **première
colonne**. Une fusion verticale la répète sur chaque ligne : écris dans celle de
la **première ligne**. `word_read_table` distingue les deux dans ses `warnings`.

## La mise en forme se pose sur les styles, pas sur les paragraphes

`word_style_define` crée ou modifie un style nommé ; `word_format` applique une
mise en forme directe à un paragraphe. **Le premier se maintient, le second
fige.** Modifier un style change tout ce qui le porte, y compris ce qui sera
écrit après, et un changement de charte se fait alors en un geste. Un document
dont chaque paragraphe porte sa taille en dur ne se remet plus à la charte — et
c'est exactement ce que produit un agent qui ne dispose que de `word_format`.
Appliquer un `style` nommé avec `word_format` est en revanche sans réserve.

`word_styles` est à lire avant toute mise en forme. Pour chaque style, deux vues
côte à côte : `defini`, ce que ce style déclare lui-même, et `effectif`, ce qui
s'applique après remontée de `base_sur` jusqu'aux valeurs par défaut du document.
Citer `effectif` seul ferait croire qu'un style porte des valeurs qu'il hérite ;
citer `defini` seul ferait croire qu'il n'en porte aucune.

Le catalogue est **filtré par défaut**, et ce n'est pas une troncature : un
document Word déclare typiquement 160 styles dont la plupart n'apparaissent même
pas dans son interface. Le filtre retient ce qui est employé, ce qui figure dans
la galerie et ce que ce document a créé, puis dit combien il en écarte. Pour un
style précis et complet, redemande avec son `nom`.

**Une couleur de thème ne se réécrit pas.** `effectif` peut rendre
`couleur_du_theme: accent1` avec une nuance ; la passerelle ne sait pas calculer
ce qu'Office en tire, et l'écrire de mémoire donnerait un ton différent du reste
du document. Donne une valeur hexadécimale, ou laisse le style hériter.

`niveau_plan` (0 à 8) est ce qui fait apparaître un style dans `word_outline` :
un style nommé « Chapitre » sans niveau de plan reste invisible au plan.

## Mise en page, en-têtes et pieds

`word_sections` rend, pour chaque section, son format, son orientation, ses
marges, ses colonnes, sa numérotation de page et le contenu de ses **six**
emplacements d'en-tête et de pied. `herite_de_la_section_precedente` est le
renseignement à lire : tant qu'il est vrai, écrire dans cette section modifierait
aussi la précédente. L'écriture rompt ce lien et le dit.

**Les jetons produisent de vrais champs Word**, que Word met à jour lui-même :
`{PAGE}`, `{PAGES}`, `{DATE}`, `{FICHIER}`, `{TITRE}`, `{CHEMIN}`. Écrire « 1 » à
la place de `{PAGE}` donnerait « 1 » sur les deux cents pages.

Les trois zones — gauche, centre, droite — se posent sur des taquets calculés
depuis les marges réelles de la section : elles suivent un passage en paysage, ce
que des espaces ne feraient pas. Les taquets hérités du style sont explicitement
effacés, sans quoi une zone droite s'arrêterait au taquet centré du style.

**Deux emplacements sont conditionnés par un réglage**, et écrire dedans sans lui
produirait du contenu présent dans le fichier et invisible à l'écran :
`en_tete_premiere_page` exige `premiere_page_differente` (réglage de section) ;
`en_tete_pages_paires` exige `pages_paires_differentes`, qui vaut pour **tout le
document**. Les deux se posent avec `word_page_setup`, et le refus les nomme.

**Un en-tête de charte contient un logo ou un tableau, pas du texte.**
`word_header_footer` refuse de le réécrire tant qu'on ne le lui demande pas
explicitement, et dit ce qui serait perdu. Pour ne changer que l'intitulé,
`word_replace_text` traverse les en-têtes et les pieds sans toucher au reste.

## Figures : la passerelle déplace celles d'Office, fabrique les images, et prépare celles qu'on lui donne

`word_figures` inventorie tout ce que le document affiche et qui n'est pas du
texte — images, graphiques, SmartArt, modèles 3D, objets embarqués — **y compris
dans les en-têtes, les pieds et les notes**, où vit d'ordinaire le logo d'une
charte. L'inventaire part des relations du document, pas de son XML : il est donc
exhaustif, même pour une figure que la passerelle ne sait pas interpréter. Une
figure marquée `localisee: false` reste extractible sans être copiable.

`word_add_chart` insère un **vrai graphique**, pas une image : ses données
partent avec lui dans un classeur embarqué, et il reste modifiable dans Word. Une
série plus courte que les catégories est refusée — Office compléterait par du
vide, et la courbe s'arrêterait au milieu sans que rien ne le dise.

`word_figure_copy` reprend une figure d'un autre document, **à l'identique**, y
compris depuis un `.pptx`. C'est le seul chemin pour un SmartArt, un modèle 3D ou
un SVG : ces figures tiennent dans plusieurs parties liées par des identifiants
propres à la version d'Office qui les a écrites, et les reconstituer produirait
un document que Word ouvre en supprimant la figure, sans message.

`word_add_image` accepte `.png`, `.jpg`, `.jpeg`, `.gif`, `.bmp`, `.tif`,
`.tiff`, `.emf` et `.wmf`. Un métafichier `.emf` ou `.wmf` exige **largeur et
hauteur** : ses dimensions ne sont pas lisibles ici, et les deviner reviendrait à
les inventer. Un `.svg`, un `.webp` ou un `.heic` est refusé à l'insertion —
convertis-les en PNG. `office_capabilities` donne la liste complète de ce qui est
possible et de ce qui ne l'est pas, avec la raison.

**L'image que tu insères, tu peux la fabriquer** — c'est ce que change la famille
`figure_*` : un graphique, un logigramme ou une frise sortent en `.png` par
`figure_render` puis `figure_export`, avec leurs dimensions en pouces pour régler
`largeur_pouces` sans deviner. Ce qui ne se fabrique toujours pas, c'est une
figure **native** OOXML — SmartArt, objet OLE, SVG : celles-là se déplacent.

**Et l'image qu'on te donne, tu peux la préparer** — c'est ce qu'ajoute
`office_image_op`, transverse aux trois formats. Quatre gestes : `convertir`
(un WebP ou un AVIF qu'Office refuse devient un PNG), `rogner`,
`redimensionner`, et `cadrer`, qui rogne **au centre** jusqu'à un rapport pour
un fond de diapositive.

**Le fichier source ne bouge jamais** : chaque opération écrit un nouveau
fichier. Un rognage est irréversible, et une image est souvent la seule copie
que l'utilisateur possède.

**L'aperçu dit ce que l'opération coûte** — transparence aplatie en JPEG,
pourcentage d'image écarté par un cadrage, déformation d'un redimensionnement à
deux dimensions. Rien de cela ne lève d'erreur : ce sont des résultats valides
et faux, et l'aperçu est la seule occasion de les refuser. Le HEIC n'est **pas**
lisible, et il n'y a **aucune vectorisation** — Office refuse le SVG à
l'insertion, produire du SVG pour l'y mettre ne servirait à rien.

Renseigne toujours `texte_de_remplacement` : sans lui, la figure est muette pour
un lecteur d'écran et pour l'export PDF accessible.

## Modèles : la charte vient d'un document, jamais d'une description

`word_template_capture` prend la **couche de style** d'un document source —
styles, thème, numérotations, mise en page, en-têtes et pieds, logos compris — et
jamais son texte. Une charte graphique ne se redécrit pas : elle existe déjà dans
les documents de la maison.

`word_create_from_template` produit un document neuf déjà à la charte. À
préférer à `word_create` dès qu'un modèle existe.

`word_template_apply` repose la couche de style sur un document **qui a déjà son
texte**. C'est le geste le plus utile et le plus dangereux : un paragraphe dont le
style est absent du modèle **retombe silencieusement sur Normal**, et le document
ressort aplati sans qu'aucune erreur n'ait été levée. Le dialogue affiche le
**taux de recouvrement** et nomme les styles manquants — cite ce taux à
l'utilisateur avant de proposer l'opération, c'est le seul chiffre qui dise si
elle va réussir.

`word_copy` reste le chemin quand il faut un duplicata complet, texte compris.

## Ce qui n'est pas pris en charge, et pourquoi

Aucun identifiant OOXML n'est écrit sans avoir été lu dans un fichier réel ou
dans une bibliothèque installée. Un URI d'extension approché ne provoque aucune
erreur : Office ouvre le document en supprimant l'élément concerné, sans message.
`office_capabilities` rend la liste de ce qui est refusé pour cette raison —
insertion d'un SVG, d'un modèle 3D, d'un SmartArt, d'un objet OLE — et rappelle
que ces figures restent **inventoriables, extractibles et copiables**, puisque ce
sont précisément les gestes qui ne fabriquent rien.
