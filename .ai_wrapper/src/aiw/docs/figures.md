# Figures — une figure n'est pas un résultat

Situer : `figure_status`, `figure_catalog`, `figure_data_describe`.
Fabriquer : `figure_chart`, `figure_flow`, `figure_timeline`.
Lire : `figure_list`, `figure_describe`.
Rendre : `figure_render`.
Sortir : `figure_export`.
Temporaire : `figure_scratch_list`, `figure_scratch_purge`.

Cette famille se comporte comme l'analyse et la cartographie : elle calcule dans
un temporaire qui lui appartient, hors du dossier autorisé, et n'ouvre donc
aucune fenêtre — sauf `figure_export`, seul geste qui écrive chez l'utilisateur.
La divergence à connaître : **son temporaire n'est pas purgé après un export**,
contrairement à un chantier cartographique, retiré du registre dès qu'il est
écrit, parce qu'un jeu de figures se produit en série pour
un même document et qu'exporter la troisième sur douze ne doit pas emporter les
neuf autres. Annonce-le, et appelle `figure_scratch_purge` quand le document est
fini.

> **La règle qui prime sur toutes les autres : une figure n'est pas un résultat,
> et elle dit toujours d'où viennent ses nombres.**

Sa première moitié tient par une absence : le module **ne calcule rien** — ni
tendance, ni lissage, ni moyenne mobile, ni corrélation, ni R². Une courbe
d'ajustement vient d'une étape `regression/regress` d'un plan d'analyse, avec ses
réserves, et entre comme une série de plus. N'essaie pas de contourner : le paquet n'importe ni numpy, ni
pandas, ni scipy, et un test échoue s'il le fait. Sa seconde moitié tient par la
forme des paramètres, décrite plus bas.

**Commence par `figure_status`.** Les trois familles ne dépendent pas des mêmes
choses, et c'est le renseignement principal : logigrammes et frises ne demandent
rien, les graphiques exigent `plotly`, le rendu PNG exige le chromium de
Playwright — qui ne s'installe pas par `pip`. Une famille indisponible ne
condamne pas les autres.

## Les graphiques de données

**`figure_data_describe` avant `figure_chart`**, comme `analysis_describe` avant
un plan d'analyse : il rend les colonnes réelles d'un CSV ou d'un classeur. Sans ce
passage tu demanderas `temperature` là où le fichier porte `T_ext_degC`, et
l'erreur ne se verra qu'au tracé. **Il ne rend pas les valeurs**, et c'est
délibéré : un outil qui les recracherait t'inviterait à les recopier plutôt qu'à
désigner la colonne.

Une série entre par **deux formes, et deux seulement** : `du_fichier`, ou
`litteral` accompagné de `origine: "utilisateur"`. Un littéral sans cette
déclaration est **refusé** — c'est la règle de `extent` en cartographie, appliquée
aux nombres. Ce que tu déclares est compté, affiché dans la fenêtre d'export et
**inscrit sur la figure**.

Trois refus à connaître plutôt qu'à découvrir :

- une **base d'axe non nulle** sur des barres ou des aires demande
  `axes={"y": {"base_non_nulle": true}}`, et la mention s'inscrit alors sur la
  figure. C'est le mensonge graphique le plus courant et le moins visible. Sur
  une courbe, qui se lit par sa pente, tronquer l'axe reste légitime ;
- une **échelle logarithmique** sur des valeurs nulles ou négatives est refusée
  en nommant les séries — les écrêter effacerait justement ce qu'elle sert à
  montrer ;
- au-delà du plafond de points, c'est un **refus avec le compte réel**. Le module
  n'échantillonne pas : agrège en amont.

**Une valeur manquante reste un trou.** La courbe s'interrompt ; elle ne passe ni
par zéro ni par une interpolation, et le compte figure dans le rapport.

## Les logigrammes

**La disposition est calculée, jamais fournie** : il n'existe aucun paramètre de
coordonnée. Placer les boîtes à la main produirait des chevauchements que rien ne
signale, et un schéma illisible ressemble à un schéma lisible tant qu'on ne
l'ouvre pas.

Deux refus structurels : une arête qui **remonte sans porter `retour: true`** —
le cycle est nommé —, et une **branche de décision sans `libelle`**. Le reste est
rapporté sans bloquer, et **se lit** : décision à une seule issue, nœud
inatteignable, nœud sans sortie. Cite aussi `croisements` — le barycentre réduit,
il ne supprime pas.

Quand des **couloirs** sont déclarés, c'est le couloir qui décide de la colonne :
une responsabilité ne se déplace pas pour faire joli. Et si un nœud en porte un,
tous doivent en porter un.

## Les frises chronologiques

**Les dates sont en ISO 8601, et rien d'autre** : `AAAA`, `AAAA-MM`,
`AAAA-MM-JJ`. `1943` reste `1943` — il ne devient pas un 1er janvier. Une date en
clair est refusée en listant les formes acceptées : `03/04` est le 3 avril ici et
le 4 mars ailleurs, et une frise dont les mois sont permutés reste parfaitement
crédible.

**L'axe est proportionnel à la durée, ou il n'est plus un axe du temps.** Quand
les événements se pressent, l'outil le dit plutôt que de comprimer.
`echelle="par_evenement"` reste possible : elle les espace régulièrement, et la
figure porte alors la mention en clair. Cite-la aussi — c'est le même mensonge
qu'un axe tronqué.

`sans_source` compte les événements sans provenance. Ce n'est pas un refus — une
chronologie de projet interne n'a pas de bibliographie — mais **une frise dont ce
compte n'est pas nul ne se présente pas comme sourcée**.

## Rendre, puis sortir

`figure_render` produit le PNG dans le temporaire, sans fenêtre. Le navigateur
employé est **dédié** : sans profil, sans cookie, sans état de session, il ne
navigue vers aucune URL et **toutes ses routes réseau sont interceptées**. Si
`requetes_bloquees` n'est pas vide, la figure a tenté de joindre quelque chose :
dis-le, elle est peut-être incomplète.

Deux renseignements à reprendre plutôt qu'à deviner : `dimensions_pouces` règle
`word_add_image(largeur_pouces=…)` sans tâtonner — une figure calibrée pour du
16/9 posée sur du 4/3 déborde ; et `debordements` passe ici du régime **estimé**
au régime **mesuré**, seul moment où un moteur de rendu existe. Le PNG n'est
**pas reproductible à l'octet** d'une machine à l'autre : la référence d'une
figure reste son SVG ou son JSON.

`figure_export` **groupe** : plusieurs fichiers dans un même appel n'ouvrent
qu'une fenêtre, et quatre fenêtres successives se valident sans être lues. Chaque
format avoue ce qu'il coûte — `.html` pèse ~3,5 Mo avec plotly.js intégré mais
s'ouvre sans réseau, `.png` fige le texte, `.svg` est refusé à l'insertion par
Word et PowerPoint, `.json` n'est pas une image. Chaque fichier part avec son
manifeste de lignée, non désactivable — et le **bloc sources est en plus gravé
dans la figure**, parce qu'un PNG posé dans un diaporama perd son manifeste en
route.

`texte_de_remplacement` est **obligatoire à la création des trois familles de
figures** : sans lui la figure est muette pour un lecteur d'écran et pour
l'export PDF accessible.

**Il ne l'est pas à l'insertion**, et la nuance compte parce que c'est là qu'on
l'oublie. `word_add_image` et `ajouter_image` l'acceptent **vide** — aucun appel
existant ne casse — mais leur aperçu écrit alors en clair **« AUCUN — la figure
sera muette pour un lecteur d'écran et dans un export PDF accessible »**.
Reprends donc celui de la figure tel quel : rien ne t'y oblige, et c'est la
seule occasion de ne pas produire un document muet.

## Ce que cette famille ne remplace pas

**Dans un document Word ou une présentation, un graphique natif est meilleur.**
`word_add_chart` et `pptx_figure_op` en `ajouter_graphique` posent un graphique
dont les données partent avec lui et qui reste modifiable dans Office ; une
image perd les deux.
`figure_catalog` dit, pour chaque type, s'il a un `equivalent_ooxml`. Une image
n'est justifiée que pour un logigramme, une frise, ou un type absent d'OOXML —
et pour le HTML, où elle est chez elle.
