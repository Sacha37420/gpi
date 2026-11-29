"""Lignee d'une figure : d'ou viennent ses nombres, et ce que l'agent a ecrit.

C'est la moitie visible de la regle qui prime sur toutes les autres. Une figure
porte trois natures de contenu, et les confondre est precisement ce qu'il faut
empecher :

* ce qui a ete **lu** dans un fichier de l'utilisateur -- il peut le verifier ;
* ce que l'agent a **saisi** comme valeurs, en le declarant -- l'utilisateur doit
  le voir avant de valider, et le lecteur de la figure apres ;
* ce que l'agent a **redige** -- titres, libelles de logigramme, descriptions
  d'evenements. C'est du texte, il est assume comme tel.

Le bloc sources d'une figure est rempli d'ici, et il n'est pas desactivable. Une
figure sans sa provenance est l'objet que ce module existe pour empecher : un
PNG credible, pose dans un diaporama, dont plus rien ne dit d'ou sortent ses
nombres.

**Volontairement plus simple que `mapping/lineage.py`.** Une couche traverse dix
operations et doit pouvoir se rejouer ; une figure a une source, une etape et
des litteraux. Reprendre le modele cartographique tel quel aurait demande de le
tordre des deux cotes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..errors import FigureError

#: Natures de source, telles qu'elles s'affichent dans le bloc de la figure.
SOURCE_FICHIER = "fichier"
SOURCE_LITTERALE = "saisie"
SOURCE_REDACTION = "redaction"

_LIBELLES = {
    SOURCE_FICHIER: "Source",
    SOURCE_LITTERALE: "Valeurs saisies par l'agent",
    SOURCE_REDACTION: "Contenu redige par l'agent",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Lineage:
    """Ce qu'une figure doit pouvoir dire d'elle-meme."""

    sources: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    literals: list[dict[str, Any]] = field(default_factory=list)

    # ------------------------------------------------------------------ ecriture

    def add_source(
        self, kind: str, reference: str, *, detail: str = "", read_at: str = ""
    ) -> None:
        self.sources.append(
            {
                "kind": kind,
                "reference": reference,
                "detail": detail,
                "read_at": read_at or now_iso(),
            }
        )

    def add_step(self, outil: str, *, parametres: dict[str, Any], rapport: Any = None) -> None:
        self.steps.append(
            {
                "outil": outil,
                "parametres": parametres,
                "rapport": rapport,
                "at": now_iso(),
            }
        )

    def add_literal(self, quoi: str, valeur: Any, *, origine: str) -> None:
        """Enregistre une valeur ecrite par l'agent.

        `origine` n'a qu'une valeur admise du cote des nombres --
        `"utilisateur"`, c'est-a-dire « l'utilisateur me les a donnees » -- et
        c'est `data.py` qui l'impose. Ici, on enregistre : le refus se prononce
        en amont, pour que le message parle de la serie et non de la lignee.
        """
        self.literals.append({"quoi": quoi, "valeur": valeur, "origine": origine})

    # -------------------------------------------------------------------- lecture

    def to_dict(self) -> dict[str, Any]:
        return {
            "sources": list(self.sources),
            "steps": list(self.steps),
            "literals": list(self.literals),
        }

    @classmethod
    def from_dict(cls, data: Any) -> Lineage:
        if not isinstance(data, dict):
            return cls()
        return cls(
            sources=list(data.get("sources") or []),
            steps=list(data.get("steps") or []),
            literals=list(data.get("literals") or []),
        )

    @property
    def nombre_de_litteraux(self) -> int:
        return len(self.literals)


def literal_summary(lineage: Lineage) -> dict[str, Any]:
    """Les valeurs ecrites par l'agent, comptees et rendues lisibles.

    Affichees telles quelles dans la fenetre d'export : l'utilisateur voit noir
    sur blanc ce que le modele a ecrit de sa main, et decide en connaissance de
    cause.
    """
    entrees = [
        f"{litteral['quoi']} = {_abreger(litteral['valeur'])} (origine : {litteral['origine']})"
        for litteral in lineage.literals
    ]
    return {"count": len(entrees), "entries": entrees}


def _abreger(valeur: Any, limite: int = 90) -> str:
    """Valeur rendue lisible dans une fenetre, sans jamais mentir sur sa taille."""
    if isinstance(valeur, (list, tuple)):
        rendu = ", ".join(str(v) for v in valeur)
        if len(rendu) > limite:
            return f"[{rendu[:limite]}...] ({len(valeur)} valeurs)"
        return f"[{rendu}]"
    rendu = str(valeur)
    return rendu if len(rendu) <= limite else f"{rendu[:limite]}..."


def sources_block(lineage: Lineage) -> list[str]:
    """Les lignes gravees en bas de la figure. **Jamais vide.**

    Un PNG pose dans un diaporama perd son manifeste en route : ces lignes-la
    sont la seule provenance qui voyage avec l'image. Quand rien n'a ete lu,
    elles le disent -- c'est plus honnete que le silence, pas moins.
    """
    lignes: list[str] = []
    for source in lineage.sources:
        libelle = _LIBELLES.get(str(source.get("kind")), "Source")
        reference = source.get("reference") or "(non precisee)"
        detail = source.get("detail")
        lignes.append(f"{libelle} : {reference}{f' — {detail}' if detail else ''}")

    if lineage.literals:
        lignes.append(
            f"{lineage.nombre_de_litteraux} valeur(s) saisie(s) par l'agent, "
            "declaree(s) par l'utilisateur."
        )
    if not lignes:
        lignes.append("Aucune source de donnees : contenu integralement redige par l'agent.")
    return lignes


def check_exportable(lineage: Lineage, figure_id: str) -> None:
    """Verrou d'export : une figure sans lignee ne sort pas.

    Le cas ne devrait pas se produire -- toute fabrique en pose une -- mais c'est
    exactement pourquoi le controle existe : une figure arrivee la sans lignee
    signale un chemin d'ecriture qui a contourne les fabriques, et c'est ce
    chemin-la qu'il ne faut pas laisser deposer un fichier chez l'utilisateur.
    """
    if not lineage.sources and not lineage.literals and not lineage.steps:
        raise FigureError(
            f"La figure '{figure_id}' n'a aucune lignee : ni source, ni valeur declaree, "
            "ni etape. Elle n'est pas exportable. Refais-la par la fabrique qui "
            "correspond a sa famille (figure_chart, figure_flow, figure_timeline)."
        )


__all__ = [
    "SOURCE_FICHIER",
    "SOURCE_LITTERALE",
    "SOURCE_REDACTION",
    "Lineage",
    "check_exportable",
    "literal_summary",
    "now_iso",
    "sources_block",
]
