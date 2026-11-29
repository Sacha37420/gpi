# 2 — Concevoir la méthode de `{nom aléa}`

## Objectif

À partir de **`corpus_{nom aléa}.md`, et rien d'autre**, décider ce qui
s'évalue, à partir de quoi, comment ça se compose, et quoi publier. Rien
n'est dicté ; le résultat doit satisfaire les exigences ci-dessous et porter
sa provenance.

Exception unique au cloisonnement : vérifier un fait déjà écrit dont dépend
une décision structurante — journalise-la (quelle cellule, pourquoi, ce que
tu as trouvé) dans une section « Vérifications ». Une vérification qui
révèle une lacune de `corpus_{nom aléa}.md` se signale, ne se comble pas en
silence.

Écris avec `Write`, en `ai_wrapper/sans-a-priori/methode_{nom aléa}.md`.
Aucune fenêtre de validation.

## Les exigences (imposées, pas des observations)

- **E1 — jamais d'échec sur une donnée manquante.**
- **E2 — distinguer le défavorable de l'inconnu.** La mesure du
  renseignement d'une grandeur porte exactement sur ce qui entre dans cette
  grandeur : mêmes termes, mêmes poids.
- **E3 — l'évaluateur peut imposer son jugement**, sans tout renseigner
  d'autre.
- **E4 — échelle publiée commune** (1 à 4, `5-classeur.md` en donne la forme).
- **E5 — tout paramètre chiffré se corrige en un seul endroit.**
- **E6 — rien que le corpus ne fonde.** Pas de grandeur non mesurable
  publiée, pas de croisement inventé.
- **E7 — une lacune locale dégrade la confiance à proportion de son poids,
  n'efface pas le résultat.** Exception unique : un croisement sans poids
  relatif (pas une moyenne) devient inévaluable dès qu'une entrée l'est.
- **E8 — le code d'inévaluable n'entre jamais dans un calcul arithmétique.**
  Dis où il apparaît pour la première fois.

## Ce que tu conçois

1. **Ce que la méthode publie** : combien de grandeurs, laquelle est
   principale — justifié par `corpus_{nom aléa}.md`.
2. **La composition des critères d'une grille** : pondérations, formule,
   regroupements. Si plusieurs versions concurrentes existent, dis ce que
   chacune donne et pourquoi tu en retiens une.
3. **Le traitement de chaque grandeur mesurable** : entre-t-elle, sous
   quelle forme. Sans correspondance fournie, trois recours, dans cet
   ordre :
   - `transposée` — une correspondance d'ailleurs, hypothèse énoncée ;
   - `provisoire` — une proposition, seulement si nom, unité et amplitude
     de la grandeur sont documentés ; marquée pour être remplacée ;
   - `arbitraire` — dernier recours, quand même l'amplitude manque : une
     échelle de repère 0–100 qui ne vise aucune distribution réelle.

   **Interdit** : estimer une distribution qu'on n'a pas en la faisant
   ressembler à une vraie — c'est indiscernable d'une vraie après coup, ce
   qui rend `arbitraire` préférable en cas de doute. Une correspondance
   manquante se comble ; une grandeur elle-même absente du corpus ne se
   publie pas.

   Déclare toujours l'amplitude native (borne basse, borne haute) avant
   conversion — ne suppose jamais que la borne basse vaut 1.
4. **La combinaison de deux grandeurs** : seulement si le corpus la fonde,
   sauf la **note de risque**, qui est une exigence de sortie et se publie
   toujours — si la matrice manque, dis-le, `5-classeur.md` posera la forme
   par défaut.
5. **Les règles particulières** (court-circuits, ajustements).

## Le rapport méthodologique n'est pas un candidat, c'est le socle

Quand `corpus_{nom aléa}.md` rapporte un fait marqué comme provenant du
rapport méthodologique (sa version la plus récente — voir `1-corpus.md`) :
ce fait **n'entre pas** dans la discipline « au moins deux candidats »
ci-dessous. Il n'est pas à comparer à une grille ou à un classeur qui dirait
autre chose — il **est** la décision, strictement, y compris s'il contredit
un document de `5-Livrables_definitifs`. Provenance : `transcrite`, comme
n'importe quel fait relevé, mais sans alternative écartée à nommer : il n'y
en a pas à chercher.

Le reste du corpus — grilles, classeurs, comptes-rendus, quel que soit leur
dossier — sert à combler ce que le rapport laisse ouvert (une grandeur qu'il
mentionne sans en donner le barème, par exemple), et à préciser une méthode
de calcul là où il donne le principe mais pas la formule exacte telle
qu'implémentée. **C'est seulement sur ce reste** que s'applique la discipline
qui suit, `5-Livrables_definitifs` compris.

## Deux disciplines

**Au moins deux candidats par décision structurante**, ce qui les distingue,
le motif du choix. `5-Livrables_definitifs` (ou son équivalent, le dossier
« validé/définitif ») tranche par défaut quand il porte l'un des candidats —
motif : la provenance elle-même. Nomme quand même le candidat écarté.

**Provenance sur chaque élément et chaque valeur chiffrée** : `transcrite`
(lue, avec sa source), `dérivée` (déduite, avec l'hypothèse), `choisie`
(aucun fondement — avec les alternatives écartées). Pas d'autre vocabulaire :
une correspondance `relevée` du corpus est une `transcrite` comme une autre,
ne crée pas une quatrième catégorie pour elle.

## Test négatif

Termine par « Ce qui invaliderait cette méthode » (dis ce que tu as vérifié)
et une section **Incertitudes** — c'est elle qui permet de compter les
`choisie` d'un coup d'œil.
