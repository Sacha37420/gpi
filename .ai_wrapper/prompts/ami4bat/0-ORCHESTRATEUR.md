# AMI+4 — orchestrateur

## Le principe, en une phrase

**Chaque règle qui a une chance d'être mal comprise est posée avec un exemple
concret, pas seulement une explication.** Des exécutions antérieures de cette
chaîne ont buté, indépendamment les unes des autres, sur les mêmes zones
grises. C'est le texte qui doit être assez contraignant pour ne plus le
permettre.

## Le principe de fond : la méthode se dérive, elle ne se dicte pas

Une version antérieure de cette chaîne prescrivait la méthode d'avance :
« la sensibilité *est* une moyenne pondérée de cotations 1-4 », « le bonus
de bonne utilisation *est* +1 ou +2 ». Plusieurs de ces affirmations se sont
révélées fausses à l'exécution — la grille réelle avait changé, le nombre de
critères n'était plus le même. **Aucun document de cette chaîne n'affirme ce
que le corpus contient** : ils posent des exigences de format et de sortie,
jamais de contenu.

- **Cloisonnement description / conception.** L'étape qui lit le corpus
  (`1-corpus.md`) ne conçoit rien ; l'étape qui conçoit (`2-methode.md`) ne
  rouvre pas le corpus, sauf pour vérifier un fait déjà écrit. C'est ce qui
  empêche un a priori de contaminer la lecture des faits.
- **La provenance de chaque élément se porte explicitement** : `transcrite`
  (lue dans le corpus), `dérivée` (déduite, avec l'hypothèse), `choisie`
  (aucun fondement, à arbitrer). Ce triplet suffit ; ne le double pas avec un
  autre vocabulaire à quatre états pour les correspondances numériques —
  utilise-le partout, y compris pour une table de conversion.

## Le déroulé

| Ordre | Document | Produit |
|---|---|---|
| 1 | `1-corpus.md` | `ami4/sans-a-priori/corpus_{aléa}.md` |
| 2 | `2-methode.md` | `ami4/sans-a-priori/methode_{aléa}.md` |
| 3 | `3-saisies.md` | `ami4/sans-a-priori/saisies_{aléa}.md` |
| 4 | `4-conseils.md` | `ami4/sans-a-priori/conseils_{aléa}.md` |
| 5 | `5-classeur.md` | `{nom aléa}.xlsx` dans le dossier autorisé |

`1-corpus.md` fusionne inventaire et description : lire et rapporter, sans
concevoir, ne justifiait pas deux étapes distinctes à synchroniser. Il se
fait **une fois par aléa**, pas une fois pour tout le corpus : le corpus
entier n'a jamais besoin d'être relu si un seul aléa est visé.

Le dossier de livraison (`ami4/sans-a-priori/`) garde son nom, qui reste
descriptif de l'approche (dérivée du corpus, pas dictée) même s'il n'existe
plus de variante concurrente à ce nom. S'il contient déjà des artefacts
d'une génération antérieure de cette chaîne, sous d'anciens noms
(`corpus.md` partagé, `description_{aléa}.md` séparé de `methode_{aléa}.md`,
ou `exp_{aléa}.md`/`inputs_{aléa}.md`/`advice_{aléa}.md` de la chaîne qui
dictait la méthode) : ce sont des versions passées. Ne les prends jamais
comme base : régénère `1-corpus.md` à `5-classeur.md` intégralement pour
l'aléa concerné.

## Cloisonnement des entrées, table de référence

| Étape | Lit | N'ouvre jamais |
|---|---|---|
| 1 (corpus) | le dossier autorisé (outils `aiw`) | les étapes suivantes n'existent pas encore |
| 2 (méthode) | `corpus_{aléa}.md`, rien d'autre | le dossier autorisé (sauf vérification ponctuelle d'un fait déjà écrit, journalisée) |
| 3 (saisies) | `methode_{aléa}.md` | `corpus_{aléa}.md` sauf pour retrouver un libellé exact déjà cité par 2 |
| 4 (conseils) | `methode_{aléa}.md`, `saisies_{aléa}.md`, + le recueil d'actions du dossier autorisé (lecture) | le corpus au-delà du recueil |
| 5 (classeur) | `methode_{aléa}.md`, `saisies_{aléa}.md`, `conseils_{aléa}.md` | le corpus, le dossier autorisé au-delà de l'écriture du classeur |

Un aléa = un sous-agent, cloisonné, qui ne voit jamais les fichiers d'un
autre aléa. Un classeur déjà produit peut servir de modèle de **forme**
(agencement, mise en gras) — jamais de méthode, de pondération ou de seuil.

## Cadence de validation

Étapes 1 à 4 : aucune fenêtre, elles écrivent dans le dépôt. Étape 5 :
plusieurs fenêtres par feuille, dans le dossier autorisé, **séquentielle,
un aléa à la fois** — le parallélisme y rendrait inutilisable l'autorisation
« ne plus me demander », qui vaut pour un fichier précis.

Une fenêtre restée sans réponse vaut refus. Un refus est définitif : la
chaîne s'arrête sans écrire à moitié, dit où elle en était, et attend.

## Restitution

Pour chaque classeur : le résultat des deux vérificateurs (0 erreur
obligatoire sur `verifier_fonctionnement.py`, chaque remarque de
`verifier_conformite.py` tranchée), les éléments `choisie`, ce qui n'a pas pu
être lu, et tout défaut de **ces documents-ci** rencontré en les appliquant.

`aiw` n'a aucun outil d'upload : l'import dans pyabcd est une action
manuelle de l'utilisateur, hors du périmètre de cette chaîne.
