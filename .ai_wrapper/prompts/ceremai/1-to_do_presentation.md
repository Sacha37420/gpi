# L'IA au Cerema — orchestrateur

Chaîne de production de **deux présentations PowerPoint** sur l'usage de l'IA au
Cerema : un niveau *découverte* de 30 minutes, un niveau *avancé* de 2 heures.
Elle part d'un dossier contenant le corpus documentaire du Cerema et va jusqu'à
deux `.pptx` illustrés dont **chaque affirmation se rattache à son origine**.

**L'utilisateur décide de quatre choses, et de quatre seulement** : le dossier de
travail (`workspace_select`), le support graphique des deux decks (§1.3), les
réponses à un lot unique de questions groupées (§1.2), et les trois plans
détaillés. Tout le reste passe par la passerelle, et chaque fenêtre de validation
est annoncée d'avance (§ *La cadence*).

## Ce que la chaîne cherche

Une présentation institutionnelle est reprise, citée et rediffusée. Une date de
norme fausse, un chiffre d'empreinte carbone plausible mais inventé, un nom
d'outil interne approximatif y survivent des mois — et ils survivent d'autant
mieux qu'ils sont vraisemblables.

Tu es donc soumis, en produisant ces diapos, exactement à la règle que la
famille `map_*` de ce dépôt impose au modèle qu'elle outille :

> **tu désignes ta matière, tu ne la fabriques pas.**

Ce n'est pas une précaution de style. C'est la spécification du livrable : deux
présentations *entièrement adossées au corpus*, dont un relecteur peut remonter
n'importe quelle ligne jusqu'à un fichier ou une URL datée.

## Le déroulé

| Ordre | Prompt | Produit |
|---|---|---|
| 1 | [`1.1-get-cerema-ai-policy.md`](1.1-get-cerema-ai-policy.md) | `ceremai/doctrine.md` |
| 2 | [`1.2-get-cerema-ai-basic-tools.md`](1.2-get-cerema-ai-basic-tools.md) | `ceremai/outils.md`, `ceremai/questions.md` — **arrêt n°1** |
| 3 | [`1.3-get_pres_templates.md`](1.3-get_pres_templates.md) | `ceremai/modele.md`, `ceremai/figures/` (visuels extraits) |
| 4 | [`1.4-presentation_decouverte.md`](1.4-presentation_decouverte.md) | `ceremai/plan-decouverte.md` — **arrêt n°2** — puis `presentation-decouverte.pptx` |
| 5 | [`1.5-presentation_avancee.md`](1.5-presentation_avancee.md) | `ceremai/plan-avancee.md` — **arrêt n°2** — puis `presentation-avancee.pptx`, sections a-c |
| 6 | [`1.6-presentation_aiw.md`](1.6-presentation_aiw.md) | `ceremai/plan-aiw.md` — **arrêt n°2** — puis la suite du **même** `.pptx`, sections d-g |
| 7 | [`1.7-figures.md`](1.7-figures.md) | `ceremai/figures/*.png`, puis les images posées sur les deux decks |

Les étapes 1 à 3 établissent la **matière** et ne décident de rien. Les étapes 4
à 6 décident et écrivent. L'étape 7 illustre.

L'étape 3 ne dépend ni de 1 ni de 2 : elle lit d'autres fichiers, lance-la en
parallèle si tu veux.

**1.5 et 1.6 écrivent dans le même fichier.** Il n'y a que deux présentations :
1.6 n'est pas un troisième deck, c'est la fin du deck avancé — la partie
`ai_wrapper`, qui pèse à elle seule la moitié des diapos et méritait son propre
plan.

## Les deux périmètres, et pourquoi tout va dans un seul

Tes outils fichiers natifs (`Read`, `Write`, `Edit`, `Glob`, `Grep`) sont
confinés à **ce dépôt** ; les outils `aiw` au **dossier autorisé**. Ce sont deux
périmètres distincts, et un refus t'indiquera lequel tu viens de franchir.

Ici, **tout le travail vit dans le dossier autorisé** : les fichiers de travail
(`ceremai/*.md`), les figures, les scripts, les deux `.pptx`. Le dépôt ne
contient que les prompts que tu lis.

Ce choix a un prix, et il faut le connaître avant la première étape : chaque
fichier de travail est un `workspace_write_text`, donc **une fenêtre de
validation**. En contrepartie, l'utilisateur voit passer l'intégralité de ce que
tu établis — la doctrine que tu as retenue, l'inventaire que tu as dressé, les
plans que tu proposes — dans la fenêtre elle-même, et non seulement dans le fil
de la conversation.

Deux conséquences pratiques :

- **`workspace_write_text` refuse au-delà de 20 000 caractères**, et il refuse
  plutôt que de tronquer : approuver un texte qu'on n'a pas vu en entier ne veut
  rien dire. Un plan de 60 diapos avec ses puces réelles dépasse ce seuil. Découpe
  alors en plusieurs fichiers numérotés (`plan-aiw-1.md`, `plan-aiw-2.md`) plutôt
  qu'en résumant : c'est le contenu réel des diapos qui se valide, pas son idée ;
- l'extension `.png` est refusée à cet outil. Les figures naissent d'un script
  exécuté par `command_run`, jamais d'une écriture texte.

## L'origine de chaque affirmation

Trois origines sont admises, et **une seule est silencieuse** :

| Origine | Statut | Ce que tu dois en faire |
|---|---|---|
| **Le corpus** — un document du dossier autorisé | Matière de référence. | Régime normal. Note le fichier, et la page ou la section, dans le plan. |
| **Une page vérifiée** — `browser_navigate` ou `web_fetch` | Admise pour ce que le corpus ne couvre pas : dates de normes, versions, chiffres publics. | **Cite l'URL et la date de consultation**, dans le plan et dans la diapo « Sources ». |
| **Ta propre connaissance** | Admise pour l'explication d'un concept, jamais pour un fait daté, chiffré ou nominatif. | Ce qu'est une transformée de Fourier, ce qu'est MCP : rédige. Un chiffre, une date, une version, un nom d'outil interne : **vérifie ou demande**. |

Ce qui n'est **jamais** admis, quelle que soit la vraisemblance :

1. un **nom d'outil, de service ou d'application interne au Cerema** que tu n'as
   pas lu dans le corpus ou vu à l'écran ;
2. une **URL** que tu n'as ni reçue de l'utilisateur ni lue dans une page ouverte
   par le navigateur validé ;
3. un **chiffre** — consommation énergétique, litres d'eau, tonnes de CO₂, part
   d'agents utilisateurs, coût — sans sa source et son année ;
4. une **date d'entrée en vigueur** ou un **numéro d'article** de texte
   réglementaire non vérifiés ;
5. une **capacité d'`aiw`** non annoncée par `workspace_status`,
   `analysis_status`, `map_status` ou `pdf_status` **au moment où tu écris**.

Le cinquième point n'est pas théorique, et c'est le plus facile à enfreindre de
bonne foi : ce dépôt bouge vite, et **sa propre documentation est en retard sur
lui**. À la dernière relecture, le `README.md` annonçait « six familles » à un
endroit et « sept » à un autre, quand la passerelle en expose neuf ; et
[`.ai_wrapper/to_do/to_do_map.md`](../../to_do/to_do_map.md) décrivait comme à faire un
rendu cartographique déjà livré. Un fichier `.ai_wrapper/to_do/` est un prompt de
construction, **pas un état des lieux**. Le compte, la liste et les limites se
demandent aux outils de diagnostic, jamais à un fichier — pas même à celui-ci.

Chaque présentation se termine par une **diapo « Sources »** listant les
documents du corpus utilisés et les URL consultées avec leur date. Elle n'est pas
optionnelle.

## Les contraintes réelles des outils

Elles viennent des outils, pas d'un choix de style. Les ignorer condamne à
refaire.

| Contrainte | Conséquence sur ta façon de travailler |
|---|---|
| L'opération `ajouter_diapositive` **ajoute toujours en fin de fichier**. Il n'existe ni insertion, ni déplacement. | Le déroulé complet se fige **avant** la première diapo écrite. C'est la raison d'être de l'arrêt n°2. |
| L'opération `ajouter_image` prend un **`slide_index` explicite**, et ajouter une diapo n'en décale aucune. | Les figures se posent **après**, sur un deck complet (§1.7). Ce qui décalerait tout, c'est `supprimer_diapositive` : elle est interdite après l'écriture. |
| **L'écriture passe par un plan** : `pptx_plan_add` empile les étapes, `pptx_plan_show` les rend lisibles, `pptx_plan_run` les joue — **une seule fenêtre pour tout le plan**. | Une présentation de 60 diapos, c'est un plan et une fenêtre, pas soixante. Ce que l'utilisateur relit n'est plus une suite d'aperçus, c'est `pptx_plan_show` : montre-le-lui **avant** `pptx_plan_run`. |
| `pptx_plan_add` **simule chaque étape dès l'empilement**, et `pptx_plan_run` est **tout ou rien**. | Une étape qui viserait une diapo inexistante est refusée à l'empilement, pas à mi-parcours ; et un échec n'écrit rien du tout. Il n'y a jamais d'écriture partielle à rattraper : on corrige l'étape fautive et on rejoue le plan. |
| `ajouter_graphique` et `copier_figure` **ne passent pas par le plan** : elles vivent dans `pptx_figure_op`, qui garde la forme d'un appel immédiat. | Ces deux gestes travaillent au niveau du paquet OOXML et non de la présentation chargée en mémoire ; les mêler au plan obligerait à les réordonner, et le plan garantit l'ordre. La chaîne ne s'en sert pas : ses figures sont des `.png` posés par `ajouter_image`. |
| **Il n'existe aucun outil pour les notes du présentateur.** | Tout ce qui doit être dit tient sur les diapos. C'est un choix assumé de l'utilisateur : pas de support Word compagnon. |
| `ajouter_image` n'accepte qu'un chemin **du dossier autorisé**, en `.png`, `.jpg`, `.bmp`, `.gif`, `.tiff`, positionné en pouces. | Les figures existent sous forme de fichiers avant d'être posées. |
| `command_run` n'a **pas de shell** et refuse tout chemin hors du dossier autorisé. | Pas d'enchaînement, pas de redirection, pas de `python -c`. Un script s'écrit avec `workspace_write_text` puis s'exécute. |
| `workspace_read_text` est **paginé**. | Tant que `next_offset` n'est pas `null`, il reste du texte. Un document lu à moitié est la façon la plus discrète de passer à côté de la doctrine. |

## La cadence

Annonce chaque fenêtre avant l'appel, et groupe ce qui peut l'être.

| Étape | Gestes validés | Ce que l'utilisateur voit |
|---|---|---|
| 1.1 | 1 écriture | `ceremai/doctrine.md` en entier |
| 1.2 | 2 écritures | `ceremai/outils.md`, `ceremai/questions.md` |
| 1.3 | 1 écriture + 1 commande | le script d'extraction en entier, puis son exécution |
| 1.4 | 1-2 écritures, puis **un plan d'écriture** | le plan détaillé, puis `pptx_plan_show` : 15 à 20 diapos en une fenêtre |
| 1.5 | 1-2 écritures, puis **un plan d'écriture** | le plan détaillé, puis `pptx_plan_show` : 25 à 30 diapos en une fenêtre |
| 1.6 | 2-4 écritures, puis **un plan d'écriture** | le plan détaillé (découpé si besoin), puis `pptx_plan_show` : 30 à 40 diapos en une fenêtre |
| 1.7 | 1 essai + n scripts + 1 commande + **un plan d'écriture par deck** | l'essai `kaleido`, un `.py` par figure, un seul lancement, puis `pptx_plan_show` : toutes les poses d'images d'un deck en une fenêtre |

Les lectures — `workspace_read_text`, `excel_read`, `word_read`, `pptx_inspect`
quel que soit son niveau — n'ouvrent **aucune** fenêtre. Lis autant que tu veux.

Avant d'exécuter un plan d'écriture, **montre `pptx_plan_show`** : il dit, étape
par étape, ce que chacune change, et c'est désormais la seule chose que
l'utilisateur relit — la fenêtre de `pptx_plan_run` est unique et couvre tout le
plan. Dis avec lui le fichier visé et le nombre d'étapes. S'il coche « ne plus me
demander », l'autorisation porte sur **ce fichier-là** et le plan suivant sur le
même deck passera sans fenêtre : raison de plus pour que `pptx_plan_show` ait été
lu.

**Un refus est définitif.** N'y reviens pas par un autre chemin : explique ce que
tu voulais faire, pourquoi, et attends.

Si une page du corpus n'est joignable qu'en se connectant, ne saisis jamais
l'identifiant avec `browser_type` — demande à l'utilisateur de le taper lui-même
dans la fenêtre du navigateur.

## Les points d'arrêt

| # | Quand | Ce que tu attends |
|---|---|---|
| **1** | Fin de 1.2 | Les réponses de l'utilisateur à tes questions **groupées** — BoxAI, organisation, trous du corpus. Tu ne poses pas tes questions au fil de l'eau. |
| **2** | Fin du plan de 1.4, de 1.5 et de 1.6 | Son accord explicite sur le déroulé, diapo par diapo. Un plan corrigé est **réécrit et resoumis**, il ne se corrige pas à la marge dans la conversation. |
| **3** | Avant chaque `pptx_plan_run` | Qu'il ait relu le `pptx_plan_show` du plan : les étapes, leur ordre, le fichier visé. |

S'y ajoutent les arrêts conditionnels : bibliothèque d'extraction absente
(§1.3), `kaleido` absent (§1.7). La règle y est la même — **dire, proposer,
attendre** ; jamais choisir seul un repli qui ne se verra pas. Un jeu de figures
à deux styles se voit immédiatement à la projection.

## La recette

La production n'est finie que quand tout ceci est vrai, et tu le vérifies
toi-même avant de rendre la main :

- **`pptx_inspect` en `contenu` sur chaque présentation finie**, comparé au plan
  validé : même nombre de diapos, mêmes titres, même ordre. Tout écart est
  **signalé**, pas corrigé en douce ;
- **aucune figure manquante** : chaque identifiant de la colonne « Figure » du
  plan correspond à un `.png` réellement posé, et aucun emplacement réservé ne
  reste vide ;
- **aucune affirmation orpheline** : chaque chiffre, chaque date, chaque nom
  propre est rattaché à une ligne de la colonne « Origine » d'un plan, et figure
  dans la diapo « Sources » de son deck ;
- **les figures se rejouent** : relancer `construire_tout.py` régénère le même
  jeu de `.png` sans intervention ;
- **le volume tient** : 15 à 20 diapos pour le découverte, 50 à 70 pour l'avancé.
  Un dépassement se signale et s'explique, il ne se subit pas ;
- **les diapos de rattrapage du niveau avancé sont repérables** à leur titre ;
- **rien n'a été écrit hors des emplacements convenus à l'étape 1.1.**

## Restitution

À la fin, donne dans cet ordre :

1. **ce qui a été produit** : deux chemins, deux comptes de diapos, un compte de
   figures ;
2. **ce qui vient d'où** : combien de diapos adossées au corpus, combien à une
   page vérifiée, combien à ta seule connaissance — et pour ces dernières, qu'il
   s'agit bien d'explications de concepts et d'aucun fait daté ou chiffré ;
3. **ce qui n'a pas pu être établi** : les questions restées sans réponse et ce
   que tu as écrit à la place. C'est la liste la plus utile du lot, parce que
   c'est celle que le présentateur doit relire avant de projeter ;
4. **ce que tu as dû annoncer comme non vérifié** sur une diapo.

Les chemins se donnent, les fichiers ne s'ouvrent pas : l'utilisateur ouvre s'il
veut.
