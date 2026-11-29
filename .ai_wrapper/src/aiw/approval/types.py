"""Structures echangees entre les outils et le portail de validation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

#: Familles d'actions, telles qu'affichees a l'utilisateur.
KIND_BROWSER = "navigateur"
KIND_WEB = "web"
KIND_EXCEL = "excel"
KIND_WORD = "word"
KIND_POWERPOINT = "powerpoint"
KIND_COMMAND = "commande"
KIND_TEXT = "fichier"
KIND_PDF = "pdf"
KIND_MAPPING = "cartographie"
KIND_ISSUE = "signalement"
KIND_GRAPHICS = "figure"


@dataclass
class ApprovalRequest:
    """Ce que l'utilisateur voit avant de decider.

    `body` porte l'apercu detaille (diff de cellules, contenu d'un paragraphe,
    ligne de commande complete). C'est lui qui rend la validation informee
    plutot que reflexe : sans apercu, cliquer "Approuver" ne veut rien dire.
    """

    kind: str
    action: str
    details: list[tuple[str, str]] = field(default_factory=list)
    body: str | None = None
    #: Disposition d'un graphe déjà calculée (voir `aiw.mapping.
    #: chantier_graphe.graphe_depuis_structure`) -- noeuds et arêtes déjà
    #: positionnés, jamais une image. `None` pour toute famille qui n'a pas de
    #: graphe a montrer (Excel, Word...). Le texte de `body` reste dans tous
    #: les cas la seule description qui fasse foi (arbitrage n°4, §4.3) :
    #: ce champ n'est qu'une aide que `dialog_proc` peut choisir d'ignorer.
    graphe: dict[str, Any] | None = None
    #: "normal" | "eleve" -- un risque eleve interdit la portee "session".
    risk: str = "normal"
    #: Clef de memorisation "pour la session". `None` = jamais memorisable.
    session_key: str | None = None
    #: Faux pour un geste que l'**autovalidation** ne doit jamais couvrir (voir
    #: `gate.lire_autovalidation`). C'est un cran de plus que `session_key=None` :
    #: celui-ci refuse la case "ne plus me demander" dans une fenetre que
    #: l'utilisateur a sous les yeux ; celui-la refuse un reglage pose des heures
    #: plus tot, alors que personne ne regarde. Seule la transcription PDF le
    #: porte aujourd'hui -- c'est le seul outil qui fasse quitter la machine a un
    #: document de l'utilisateur, et il est facture a la page.
    autovalidable: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def to_payload(
        self,
        *,
        timeout_seconds: int,
        allow_session: bool,
        session_minutes: int = 10,
        session_choices: list[int] | None = None,
    ) -> dict[str, Any]:
        return {
            "mode": "approval",
            "id": self.id,
            "kind": self.kind,
            "action": self.action,
            "details": [list(d) for d in self.details],
            "body": self.body or "",
            "graphe": self.graphe,
            "risk": self.risk,
            "timeout_seconds": timeout_seconds,
            "allow_session": allow_session and self.session_key is not None and self.risk != "eleve",
            #: Duree preselectionnee et durees proposees pour une autorisation
            #: memorisee. Un backend qui ne sait pas afficher de selecteur
            #: renvoie simplement scope="session" sans `session_minutes`, et le
            #: portail retombe sur la duree par defaut.
            "session_minutes": session_minutes,
            "session_choices": list(session_choices or [session_minutes]),
        }

    def log_params(self) -> dict[str, Any]:
        return {"kind": self.kind, "action": self.action, "details": dict(self.details)}


@dataclass
class ApprovalDecision:
    approved: bool
    #: "once" | "session" | "cached"
    scope: str = "once"
    backend: str = "?"
    reason: str = ""
    elapsed_ms: int = 0
    #: Refus par expiration du delai : la fenetre s'est affichee, personne n'a
    #: repondu. Ce n'est pas une decision de l'utilisateur, et un appelant qui
    #: garde de quoi retenter (un plan construit) doit pouvoir le distinguer
    #: d'un clic sur « Refuser ».
    expire: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "scope": self.scope,
            "backend": self.backend,
            "reason": self.reason,
            "elapsed_ms": self.elapsed_ms,
            "expire": self.expire,
        }
