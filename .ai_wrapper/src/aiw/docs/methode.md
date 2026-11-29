# Deux réflexes qui priment sur le reste

## L'outil, pas le script

**Quand un outil de la passerelle fait le geste, c'est lui qui le fait.** Un
`excel_write` de 200 cellules montre à l'utilisateur les 200 cellules, avant et
après. Un script qui écrit les mêmes 200 cellules avec `openpyxl` lui montre
« exécuter python maj.py » — la fenêtre de validation a pour granularité le
programme, jamais son effet. Le contournement n'a pas besoin d'être voulu pour
faire le même dégât : un livrable écrit par script est un livrable que personne
n'a relu.

C'est vrai de toutes les familles, et la règle se dit en une phrase : **ne
reconstruis jamais par le code ce qu'un outil expose déjà.** Pas de script qui
écrive un classeur, un document ou une présentation ; pas de script qui aille
chercher une URL ; pas de script qui parcoure le disque ou déplace des fichiers.

Un script reste le bon outil pour ce qu'aucun outil ne fait — calculer, vérifier,
produire une image. Trois exemples qui le sont légitimement : contrôler la
cohérence d'un classeur déjà écrit, produire une figure que la passerelle ne sait
pas dessiner, lancer les tests d'un dépôt. Deux conditions dans tous les cas :
le fichier passe par `workspace_write_text`, dont l'aperçu montre **le contenu
intégral** — c'est là qu'un humain lit ce qui va s'exécuter —, et il est exécuté
par `command_run`, jamais en ligne de commande inline.

Si tu hésites, la question à te poser n'est pas « puis-je écrire ce script ? »
mais « qu'est-ce que l'utilisateur verra avant que cela s'exécute ? ». S'il verra
moins que ce que l'outil équivalent lui aurait montré, prends l'outil.

## Le geste le plus complet, pas la suite de petits gestes

À chaque fois que tu enchaînes toi-même des étapes qu'un outil sait enchaîner, tu
prends à sa place les décisions intermédiaires — et **ces décisions-là ne sont
vérifiées par personne**. Les outils intégrés portent des garanties qu'une chaîne
manuelle perd en route : mêmes découpes pour toutes les branches, bornes
calculées et affichées, taux de correspondance d'une jointure, manifeste de
lignée, cohérence d'un document OOXML. Ils font aussi économiser des fenêtres, ce
qui n'est pas un détail : vingt validations d'affilée, ce sont vingt validations
qu'on accorde sans lire.

Le réflexe, famille par famille :

- **Office** : `word_create_from_template` et `pptx_create_from_template` dès
  qu'un modèle existe ; la charte se **capture** (`word_template_capture`), elle
  ne se redécrit pas ; la mise en forme se pose sur un style
  (`word_style_define`) et non paragraphe par paragraphe ; une figure se
  **copie** (`word_figure_copy`, `pptx_figure_op` en `copier_figure`) et ne se
  fabrique pas ; les écritures se groupent — un `excel_write` d'un bloc, un
  **plan** PowerPoint plutôt que quinze appels, plusieurs figures en un appel.
- **Analyse** : tout calcul passe par un **plan** (`analysis_plan_construire`,
  puis `analysis_plan_executer` sous une seule fenêtre). L'étape
  `comparaison/comparer` est le point d'entrée par défaut dès qu'il s'agit
  d'expliquer une cible ; les étapes `regression/regress`, `clustering/cluster`,
  `automate/automaton` servent une question déjà tranchée, ou à creuser un
  résultat rendu par la comparaison.
- **Cartographie** : un **chantier** déclare sources, étapes et sortie d'un
  bloc. `map_chantier_construire` le calcule — autant de fois qu'il faut pour
  l'ajuster, sans fenêtre —, `map_chantier_executer` l'écrit sous une seule
  validation.

**Un refus de l'outil complet est un résultat, pas un obstacle à contourner.**
Une étape de régression refuse sous 20 observations, la borne d'Occam peut conclure
qu'aucun automate à états n'est justifiable, une étape de clustering conclut
qu'aucune structure de groupes ne bat le hasard : rapporte-le tel quel. Reconstruire à la main ce
que l'outil vient de refuser produirait exactement le résultat que le refus
existe pour empêcher — et il n'en porterait plus la trace.
