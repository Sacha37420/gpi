"""
Enrichissement automatique du parc depuis les référentiels publics.

Remplace les quatre endpoints `get_batiment_*_unit` et `batrnbfromsite`, dont
l'usage depuis la page d'enrichissement faisait un appel backend par couple
(bâtiment × champ) — jusqu'à neuf appels externes à chaque fois pour le DPE —
sans jamais noter la fiabilité d'un appariement ni distinguer une panne d'un
« rien trouvé ». Voir
`.doc/documentation_technique/05-enrichissement-automatique.md` pour l'analyse
de l'existant et la conception.

Deux parcours, quatre phases, une seule porte d'écriture :

- `orchestrator` enchaîne les phases et rend un **rapport** ;
- `sources` interroge Adresse, RNB, BDNB et DPE — et ne décide de rien ;
- `matching` porte le modèle de fiabilité : méthode, score, et surtout
  **maille** de ce que la source décrit ;
- `reference` sérialise les données externes en une fiche de texte vérifiable ;
- `judging` demande à Albert les deux seuls jugements utiles — cohérence de
  typologie, arbitrage entre sources discordantes ;
- `prefill` pré-complète par interprétation, en deux temps et par paquets ;
- `writeguard` est **la seule chose qui écrit une valeur**.

Deux invariants à ne pas casser :

1. **Seules les phases Adresse et RNB écrivent directement**, parce qu'elles
   produisent de la structure — lignes de bâtiment, coordonnées — et non des
   valeurs de méthode. Toute valeur d'input passe par `WriteGuard`.
2. **Une panne n'est jamais silencieuse.** Chaque source rend `(donnees,
   erreur)` où `erreur is None` signifie « l'appel a abouti », y compris s'il
   n'a rien trouvé. Le rapport compte les deux séparément.
"""
