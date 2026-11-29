"""Transcription de documents PDF : le calcul, sans le portail ni le Runtime.

Ce paquet ne connait ni le serveur MCP, ni le portail de validation, ni le
`Runtime`. Il recoit des octets deja lus par le controleur, une clef deja
resolue, et des chemins deja rendus par un gardien. C'est ce qui rend verifiable
en revue qu'aucun document ne part sans fenetre : le paquet n'a pas de quoi en
ouvrir une, ni de quoi lire un fichier de lui-meme.

**Bibliotheque standard uniquement.** Cette famille n'est pas un extra : elle ne
lit pas le PDF localement, elle le transmet. C'est le service distant qui sait le
lire, et c'est pourquoi aucune bibliotheque PDF n'apparait ici -- pas de pypdf,
pas de PyMuPDF, rien a installer, rien a mettre a jour.

La consequence a connaitre : **un PDF qui porte deja sa couche texte est
transcrit comme un scan**, et facture comme tel. La passerelle ne fait pas la
difference parce qu'elle ne regarde pas le document. C'est un choix assume --
une seule voie, dont le cout est visible -- et non un oubli.
"""

from __future__ import annotations

from .mistral import OcrOptions, OcrPage, OcrResult, transcribe
from .scratch import PDF_ORIGIN, RUN_ID_PATTERN, RunInfo, ScratchSpace, validate_run_id

#: Extensions acceptees par la famille. Le service sait lire des images, mais la
#: passerelle s'en tient au PDF : une image se decrit deja avec le navigateur, et
#: elargir le format elargirait ce qui sort de la machine sans que personne l'ait
#: demande.
PDF_SUFFIXES: tuple[str, ...] = (".pdf",)

__all__ = [
    "PDF_ORIGIN",
    "PDF_SUFFIXES",
    "RUN_ID_PATTERN",
    "OcrOptions",
    "OcrPage",
    "OcrResult",
    "RunInfo",
    "ScratchSpace",
    "transcribe",
    "validate_run_id",
]
