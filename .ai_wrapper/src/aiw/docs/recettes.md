# Recettes

Un plan d'analyse, un chantier cartographique ou un plan PowerPoint est une
**déclaration** : sources, étapes, sortie. Tant qu'elle ne vivait qu'en mémoire
du serveur, refaire le même travail demandait de repasser par un agent. Une
**recette** est cette déclaration, écrite dans le dossier autorisé au moment où
l'utilisateur valide l'écriture. Il la rejoue ensuite **sans agent**, en ligne de
commande, sous la même fenêtre de validation.

Deux outils seulement : `recette_lister` et `recette_rejouer`. L'enregistrement,
lui, n'a pas d'outil : il fait partie de `analysis_plan_executer`,
`map_chantier_executer` et `pptx_plan_run`.

## Quand une recette est écrite

À chaque exécution **validée** d'un plan des trois familles, dans le même geste
que le résultat. La fenêtre de validation le dit, sur une ligne « Recette » :
le fichier, et s'il en remplace un (l'ancien est alors sauvegardé dans
`.aiw-backups/`). Un refus de l'utilisateur n'écrit ni le résultat ni la
recette.

- Nom : `recettes/<nom de la sortie>.<famille>.recette.json` — un rapport
  `bilan.html` donne `recettes/bilan.analyse.recette.json`. La famille est dans
  le nom : un rapport et une carte du même nom ne s'écrasent pas.
- Réponse de l'outil : `recette.chemin`, `recette.enregistree` et la commande
  `recette.rejouer` à donner à l'utilisateur.
- **Un échec d'enregistrement ne défait pas le travail.** Disque plein, fichier
  verrouillé : le résultat est écrit, `recette.enregistree` vaut `false`, et
  `recette.erreur` dit pourquoi. Dis-le à l'utilisateur tel quel : sans recette,
  le refaire demandera un agent.

L'utilisateur peut couper l'enregistrement (`recettes.enregistrer: false`) ou
changer le dossier (`recettes.dossier`, **relatif au dossier autorisé**) dans
`~/.aiw/config.json`. `workspace_status` rend ces deux réglages.

## Tous les chemins sont relatifs au dossier autorisé

C'est ce qui rend une recette rejouable après un déplacement du dossier ou sur
une autre machine.

- À l'enregistrement, **chaque chemin est ramené au relatif** : un chemin
  absolu que tu as passé et qui tombait dans le dossier autorisé y est écrit
  sous sa forme relative, avec des `/`.
- À la lecture, une recette qui porte un chemin absolu, un `..`, un `~` ou une
  URL est **refusée avant tout calcul**, avec l'endroit fautif
  (`sources[0].chemin`, `sortie.chemin`...).
- Le chemin de la recette elle-même, les sources remplacées et la sortie
  remplacée se donnent aussi en relatif. Un chemin absolu est refusé, même s'il
  désigne un fichier du dossier.

## Rejouer

`recette_rejouer(chemin, sources?, sortie?)` — et, pour l'utilisateur,
`aiw recette rejouer <chemin> [--source NOM=CHEMIN]... [--sortie CHEMIN]`.

Rejouer n'est **pas** réécrire un résultat mis de côté : le plan est
**reconstruit** depuis la déclaration. Les sources sont relues, chaque étape est
recalculée, puis le résultat est soumis à **une** fenêtre, la même que celle de
l'outil d'exécution de la famille. Elle dit en plus quelle recette est rejouée
et ce qui a changé dans les sources depuis l'enregistrement.

- **Sur d'autres données** : `sources={"releves": "donnees/avril.csv"}`. Les
  noms remplaçables sont ceux que rend `recette_lister`. Un nom inconnu est
  refusé en listant les noms valides.
- **Ailleurs** : `sortie="rapports/avril.html"`, de même extension que la
  sortie d'origine — le format produit ne change pas au rejeu.
- Le rejeu **n'écrit pas de nouvelle recette** et ne modifie pas celle-ci.
- Un plan PowerPoint est resimulé contre le document **tel qu'il est
  maintenant** : une étape qui vise une diapositive disparue est refusée avant
  la fenêtre, et rien n'est écrit.

**Avant de refaire de mémoire un travail que l'utilisateur dit avoir déjà
fait**, appelle `recette_lister`. S'il existe une recette, rejoue-la plutôt que
de réécrire le plan. Un plan réécrit dérive de celui qui a été validé, et la
recette est justement là pour l'éviter. Le contourner est un
`pipeline_contourne` (documentation `signalement`).

## Erreurs

Toutes arrivent en `[recette_error] message`, et le message dit laquelle :

- **fichier** — introuvable, hors du dossier, nom qui ne finit pas par
  `.recette.json`, plus de 2 Mo, pas en UTF-8, JSON invalide (ligne et colonne
  données) ;
- **forme** — `format` ou `version` inattendus, famille inconnue, clé manquante
  ou inconnue dans la déclaration, chemin absolu ;
- **paramètres** — source inconnue, sortie d'une autre extension ;
- **reconstruction** — le plan ne se reconstruit plus. Le message porte alors
  le code et le texte de la famille (`[analysis_error] ...`,
  `[mapping_error] ...`, `[document_error] ...`) : colonne renommée, source
  absente, diapositive disparue. C'est la cause à rapporter, pas le code
  `recette_error`.

Les trois refus de validation restent distincts : `approval_denied`,
`approval_expired` et `approval_unavailable` (documentation `validation`). Un
plan construit pour un rejeu et qui n'a pas abouti est toujours abandonné :
rejouer de nouveau reconstruit tout.

En ligne de commande, `aiw recette rejouer` sort avec un code distinct :

| Code | Ce qui s'est passé |
| --- | --- |
| 0 | écrit |
| 1 | refusé dans la fenêtre |
| 2 | erreur de recette ou de calcul (message affiché) |
| 3 | fenêtre expirée sans réponse |
| 4 | aucune fenêtre n'a pu s'afficher (`aiw doctor`) |
| 5 | erreur inattendue pendant l'écriture : vérifier le fichier de sortie |

Chaque rejeu en ligne de commande est journalisé (`cli:recette_rejouer` dans
`aiw audit`).

## Ce que les recettes ne couvrent pas

- **Les figures, Word, Excel, les commandes** : ce sont des gestes unitaires,
  pas des plans. Seules les trois familles à plan s'enregistrent.
- **L'enchaînement de plusieurs familles** (analyse, puis figures, puis
  PowerPoint) : une recette = un plan. Rejoue-les dans l'ordre, une fenêtre
  chacune.
- **Les travaux antérieurs à cette version** : ils n'ont pas de recette. Leurs
  arguments figurent dans le journal (`audit_tail`), mais aucun outil ne les
  convertit.
