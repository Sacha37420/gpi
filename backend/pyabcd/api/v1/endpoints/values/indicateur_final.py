# -*- coding: utf-8 -*-
"""L'indicateur final d'une méthode de calcul : une seule définition.

C'est le **dernier indicateur de la méthode** dans l'ordre de leur adresse de
cellule (`excel_simple_name`, ex. `sheet_local_visible!L2`). `/v1/valuedatas`
s'en sert pour la vue toutes méthodes (`kind_id = -1`), et la page carte pour
dire ce qu'elle propose dans cette vue : deux définitions finiraient par
désigner deux indicateurs différents pour la même méthode.

L'ordre est celui des chaînes, tel que `/v1/valuedatas` l'a toujours fait. Il
suit celui des colonnes tant qu'elles s'écrivent d'une lettre : au-delà de Z,
`AA2` se range avant `B2`.
"""


def _adresse(indicateur):
    return str(indicateur.get("excel_simple_name") or "")


def indicateurs_dans_l_ordre(indicateurs):
    """Les indicateurs d'une méthode, dans l'ordre qui désigne le final."""
    return sorted((i for i in indicateurs or [] if isinstance(i, dict)), key=_adresse)


def indicateur_final(indicateurs):
    """Le dernier indicateur d'une méthode, ou `None` si elle n'en a pas."""
    ordonnes = indicateurs_dans_l_ordre(indicateurs)
    return ordonnes[-1] if ordonnes else None
