# 1 — Lire le corpus de `{nom aléa}`

## Objectif

Rapporter ce que le corpus contient pour cet aléa. **Tu ne conçois rien** :
pas de méthode, pas d'échelle, pas de pondération. Une autre étape lira ce
document et ne verra rien d'autre du corpus.

## Outils

Lecture seule : `workspace_status`, `workspace_list`, `excel_describe`,
`excel_read` (en `values` **et** `formulas`), `excel_find`, `word_describe`,
`word_read`, `pptx_inspect` (niveaux `structure` puis `contenu`). Aucune
écriture dans le dossier autorisé, aucune fenêtre de validation.

Écris ton livrable avec `Write`, en
`ai_wrapper/sans-a-priori/corpus_{nom aléa}.md`.

## Règle absolue : transcription intégrale, jamais un résumé

**Pour la grille de sensibilité de cet aléa : recopie le texte complet de
chaque cellule de niveau, pour chaque critère, sans exception.** Pas
d'exemple, pas de « chaque cellule donne le texte qui caractérise ce
niveau » — le texte lui-même, mot pour mot, pour les 4 niveaux × N critères.

C'est la règle la plus violée par une génération antérieure de cette
chaîne : résumer « chaque cellule donne un texte » au lieu de le recopier a
produit, deux étapes plus loin, des champs de saisie qui ne portaient que
l'échelle abstraite « 1 = non sensible » à « 4 = très sensible » au lieu
d'une vraie donnée bâtimentaire — alors que le texte réel décrivait des
états concrets (« grande verrière sans protection », « absence de vitrages
horizontaux »...). Une cellule vide se dit vide ; une cellule renseignée se
recopie en entier.

## `5-Livrables_definitifs` prime, et se feuillette en entier

Explore-le en profondeur avant tout autre dossier. Pour chaque classeur qui
s'y trouve, n'arrête jamais l'exploration aux onglets dont le nom semble
suffire (`Inputs`, `Méthode`, `Solution`...) : appelle `excel_describe` pour
obtenir la liste complète des feuilles, et lis chacune d'elles avec
`excel_read`. Un classeur nommé « NDC », « Note de calcul » ou équivalent est
souvent l'implémentation déjà validée de la méthode — poids réels, tables de
correspondance, formule de consolidation — quand les grilles textuelles n'en
donnent que la description littéraire.

Une génération antérieure de cette chaîne s'est arrêtée aux feuilles d'entrée
et de documentation d'un tel classeur (aléa Chaleur, `ABCD_NDC_Risque_
CHALEUR.xlsm`), puis a reconstruit à partir de notes de réunion et de la
grille textuelle une méthode plausible mais différente — alors que les
pondérations, les tables de correspondance et la formule de consolidation
réelles existaient déjà, calculées et validées, dans des feuilles jamais
ouvertes (`Validation`, `local_data`, `Data`, `Completude`...). Un poids, un
seuil ou une correspondance déjà présents dans un tel classeur sont
`transcrits`, jamais `dérivés` ni `choisis` — l'étape 2 ne peut faire ce
tri correctement que si l'étape 1 les lui a rapportés.

## Le rapport méthodologique est le cœur de la méthode, où qu'il se trouve

**Quand un rapport méthodologique complet existe, il définit le cœur de la
méthode et prime sur tout le reste, y compris sur `5-Livrables_definitifs`.**
Ce n'est pas un candidat parmi d'autres à faire arbitrer par la provenance :
ce qu'il affirme se transcrit tel quel, sans alternative à chercher. Le reste
du corpus — grilles, classeurs, comptes-rendus de réunion, quel que soit leur
dossier — sert à combler ce que le rapport laisse ouvert et à préciser une
méthode de calcul qu'il décrit sans en donner la formule exacte. C'est
seulement entre ces sources secondaires que `5-Livrables_definitifs` tranche
par défaut en cas de conflit (`2-methode.md`) — jamais entre elles et le
rapport.

**Son classement (définitif ou en cours) ne dit rien de son autorité.** Un
document qui se présente comme un index (« Documents utiles », sommaire de
ressources) nomme parfois un tel rapport, ou un « guide méthodologique »,
sans qu'il soit rangé au même endroit — parfois même pas dans
`5-Livrables_definitifs` du tout, mais dans un dossier « en cours ». **Dès
qu'un document cite par son nom un rapport ou un guide que tu n'as pas encore
rencontré, cherche-le dans tout le dossier autorisé** (`workspace_list` à la
racine, puis dossier par dossier) avant de conclure à son absence — ne
t'arrête pas au dossier où la citation a été trouvée.

Une génération antérieure de cette chaîne a conclu « cherché, non trouvé »
pour un tel rapport après avoir regardé uniquement autour du document qui le
citait. Le rapport existait ailleurs dans le dossier autorisé
(`4-Travaux_en_cours/Rapport/`, sur l'aléa Chaleur) : sans lui, l'indicateur
d'îlot de chaleur urbain (ICU) est resté un chiffre 1-8 saisi à l'aveugle par
l'évaluateur, alors que ce rapport en donne la définition et deux méthodes de
détermination complètes (croisement LCZ × Mapuce, formule de Oke) — aucun
autre document consulté ne le faisait.

**Plusieurs versions d'un même rapport ne sont pas équivalentes.** Retiens la
plus récente qui s'ouvre sans erreur — compare `core_properties.modified`
rendu par `word_describe`, et vérifie qu'un fichier marqué « (Réparé) » n'est
pas simplement la correction d'une version plus ancienne devenue illisible,
auquel cas c'est lui le plus récent malgré un nom qui semble secondaire. Les
autres versions suivent la règle générale des doublons : signalées avec leur
date, jamais arbitrées ici, jamais traitées comme une source de poids égal.

Un rapport de cette nature mérite une lecture complète (`word_outline`
d'abord vu sa taille probable, puis `word_read_body` section par section)
avant tout autre document. **Marque explicitement dans le corpus tout fait
qui en provient**, distinctement d'une grille ou d'un classeur (ex.
« transcrite, Rapport méthodo v.2026-07-31 §2.2 ») — c'est ce marquage qui
permet à `2-methode.md` de le traiter comme le cœur de la méthode plutôt que
comme un candidat de plus.

## Ce qu'il faut rapporter

1. **La grille de sensibilité, si elle existe** : colonnes (libellé exact),
   niveaux (texte intégral, cf. ci-dessus), pondérations et leur en-tête
   exact, regroupements/fonctions, cellules vides. Formules de total : donne
   ce qu'elles citent réellement, signale si ça contredit l'en-tête.
2. **Les grandeurs mesurables de l'aléa** (exposition, indicateur climatique,
   cartographie) : nom exact, définition, unité, amplitude, découpages
   temporels/scénarios, où c'est écrit. Toute table de correspondance
   trouvée : transcris-la intégralement (en-têtes + cellules).
3. **Les règles de croisement** (deux grandeurs → une troisième) : transcris
   avec en-têtes, amplitude, légende, emplacement. Ne rattache pas une table
   à un aléa auquel elle ne se déclare pas explicitement liée.
4. **Le recueil d'actions/recommandations** : structure, colonnes, mécanisme
   de rattachement à un aléa, nombre d'entrées concernées. Ne rédige aucune
   fiche ici.
5. **Valeurs de référence/typiques/par défaut**, pour n'importe quel champ du
   bâtiment (pas seulement propres à l'aléa) : valeur, unité, ce à quoi ça se
   rapporte, où c'est écrit. Si une valeur dépend d'une autre déjà relevée,
   dis-le explicitement (dépendance, pas deux faits séparés).
6. **Documents de contexte** (CR, notes, présentations) : date, objet, ce
   qu'ils tranchent ou non. Deux documents contradictoires : donne les deux
   dates, ne choisis pas.
7. **Doublons et versions concurrentes**, avec leurs dates si lisibles —
   signalés, jamais arbitrés ici.
8. **Ce qui manque** : cherché sans trouver (dis quoi et où), illisible (dis
   pourquoi), présent mais vide/inachevé.

## Vocabulaire neutre

N'importe pas de catégorie que le corpus n'emploie pas lui-même : écris
« grandeur », « règle de composition », « règle de croisement » plutôt que
« score », « moyenne pondérée », « matrice de risque ». Si la source emploie
elle-même un de ces mots, cite-la entre guillemets.

## Chaque affirmation porte sa source

Fichier, feuille, cellule ou paragraphe. Une affirmation sans source est un
défaut, sauf si tu la marques explicitement comme ton observation.

## Le dossier autorisé peut avoir changé depuis la dernière fois

S'il existe un inventaire antérieur du même dossier et qu'un chemin ou un
contenu ne correspond plus, **signale l'écart et travaille sur le contenu
réel** — ne recopie jamais un chemin ou une structure périmés. Une grille qui
a changé de nombre de critères depuis une exécution antérieure n'est pas une
anomalie à corriger silencieusement : c'est un fait à transcrire tel qu'il
est aujourd'hui, avec une note qui dit ce qui a changé.

## Test négatif

Termine par **« Ce qui invaliderait cette lecture »** : quel fait, s'il était
vrai, la rendrait fausse — et si tu es allé vérifier.
