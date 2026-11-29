"""
Le template sur lequel travaille un agent de paramétrage, pendant un tour.

Deux lectures, et la différence compte :

- `template_initial` : ce que l'éditeur affichait à l'envoi du message,
  modifications non enregistrées comprises (la base seulement s'il n'a rien
  transmis). C'est la référence des diffs rendus au panneau : une proposition
  dit ce qu'elle change par rapport à ce que l'utilisateur a sous les yeux ;
- `template_en_cours` : la dernière proposition du tour, sinon l'initial. C'est
  ce dont part le geste suivant, pour que plusieurs propositions d'un même tour
  s'enchaînent au lieu de s'écraser.
"""

import json

from ..display import agent as agent_template

#: Colonne de `usergroup` qui porte chaque template.
COLONNES = {
    agent_template.CARTE: "template",
    agent_template.TABLEAU: "globaltemplate",
    agent_template.PAGE_CARTE: "maptemplate",
    # L'organisation des formulaires n'est pas un template d'affichage, mais elle
    # vit dans `usergroup` et s'édite de la même façon (`agents.formulaires`).
    "formulaires": "formtemplate",
}


def objet(brut):
    """Un template relu : un objet non vide, ou `None`."""
    if isinstance(brut, str) and brut:
        try:
            brut = json.loads(brut)
        except ValueError:
            return None
    return brut if isinstance(brut, dict) and brut else None


def template_initial(tour, type_template):
    candidat = (tour.contexte or {}).get("template")
    if candidat is None:
        candidat = (tour.group_row or {}).get(COLONNES[type_template])
    return objet(candidat)


def template_en_cours(tour, type_template):
    if "template" in tour.memoire:
        return tour.memoire["template"]
    return template_initial(tour, type_template)
