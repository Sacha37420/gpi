"""Remontee de signalements vers le depot GitLab de la passerelle.

Neuvieme famille d'outils, et la seule qui parle de la passerelle elle-meme
plutot que du travail de l'utilisateur. Elle existe parce qu'une passerelle qui
se trompe en silence ne se corrige jamais : l'agent est le seul temoin de la
plupart de ses defauts, et il n'avait jusqu'ici aucun endroit ou les deposer.

Trois modules, trois roles nets :

* `catalog` -- la **structure fermee** des signalements. Six categories, des
  champs nommes, obligatoires ou non, bornes en longueur. Rien n'entre en texte
  libre : un signalement qu'on ne trie pas est un signalement qu'on ne lit pas.
* `render` -- l'assemblage du corps markdown, plus le bloc d'environnement et
  l'extrait de journal **expurges**. C'est le seul endroit ou se decide ce qui
  quitte la machine avec le signalement.
* `gitlab` -- le client de l'API. Il ne connait ni le `Runtime`, ni le portail
  de validation, ni MCP : il recoit un corps deja assemble et un jeton deja
  resolu. C'est ce qui rend verifiable en revue qu'aucun signalement ne part
  sans etre passe par la fenetre -- le paquet n'a pas de quoi en ouvrir une.
* `dedup` -- la comparaison des titres, pour reconnaitre un signalement deja
  depose. Elle ne decide rien : elle classe des candidats, et c'est la fenetre
  qui les montre a la personne qui tranche.
"""

from __future__ import annotations

from . import catalog, dedup, gitlab, render

__all__ = ["catalog", "dedup", "gitlab", "render"]
