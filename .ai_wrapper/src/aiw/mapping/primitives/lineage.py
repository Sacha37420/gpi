"""Lignee d'une couche : d'ou vient la matiere, ce qu'on lui a fait, ce qu'on y a ecrit.

Une carte est convaincante par construction : elle a l'air juste avant meme
d'etre lue. C'est ce qui rend la lignee indispensable et non decorative -- elle
est la seule chose qui permette, plus tard et par un tiers, de dire d'ou vient
chaque nombre affiche.

Trois registres, tenus separement parce qu'ils ne se relisent pas de la meme
facon :

* **`sources`** -- la matiere. Un fichier de l'utilisateur ou un flux identifie,
  avec sa date de lecture, son empreinte et, pour un flux, sa licence. C'est ce
  que le bloc sources de la carte et le manifeste d'export citeront.
* **`steps`** -- ce qui a ete fait a cette matiere, dans l'ordre, avec les
  parametres reellement appliques. C'est ce qui rend une couche rejouable.
* **`literals`** -- **ce que le modele a ecrit de sa main.** Une constante, un
  seuil manuel, un CRS declare : tout ce qui n'a pas ete lu quelque part figure
  la, avec l'origine dont il se reclame, et sera compte dans la fenetre
  d'export. C'est le registre le plus court et le plus important.

Une couche dont l'un de ces registres est incomplet **n'est pas exportable**
(`check_exportable`). C'est le verrou de dernier recours : celui qui rattrape
les autres si l'un d'eux a fui.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ...errors import LayerError, MappingError

#: Natures de matiere admises. `operation` designe une couche nee d'autres
#: couches : sa lignee reprend celle de ses parents, elle n'en invente pas.
SOURCE_KINDS: tuple[str, ...] = ("fichier", "flux", "operation")

#: Origines dont une constante peut se reclamer. `utilisateur` : la valeur a ete
#: donnee par l'utilisateur et sera affichee a la validation. `litteral` : le
#: modele l'a ecrite lui-meme, et elle sera comptee et montree telle quelle.
#: Il n'y a pas de troisieme cas -- « evident », « standard » ou « connu » sont
#: precisement les mots derriere lesquels une valeur inventee se glisse.
LITERAL_ORIGINS: tuple[str, ...] = ("utilisateur", "litteral")

_ORIGIN_HINT = (
    "Une constante entre dans une carte en disant d'ou elle vient : "
    '{"valeur": ..., "origine": "utilisateur"} quand l\'utilisateur te l\'a donnee. '
    "Si tu ne l'as ni lue ni recue, ne l'ecris pas : demande-la."
)


def now_iso() -> str:
    """Horodatage UTC a la seconde, tel qu'il figure dans la lignee."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Lineage:
    """Les trois registres d'une couche, plus le trajet de son CRS."""

    sources: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    literals: list[dict[str, Any]] = field(default_factory=list)
    #: `natif`, `travail`, et comment on est passe de l'un a l'autre. Pour un
    #: raster, le nombre de reechantillonnages y sera compte : chaque passage
    #: coute de l'information, et le compte est la seule facon de le voir.
    crs: dict[str, Any] = field(default_factory=dict)

    # ---------------------------------------------------------------- ecriture

    def add_file_source(
        self,
        *,
        display_path: str,
        file_format: str,
        digest: str,
        size_bytes: int,
        native_crs: str | None,
        note: str = "",
    ) -> dict[str, Any]:
        """Un fichier du dossier autorise, lu et jamais modifie."""
        entree = {
            "kind": "fichier",
            "reference": display_path,
            "format": file_format,
            "digest": digest,
            "size_bytes": int(size_bytes),
            "crs_natif": native_crs,
            "licence": "fichier de l'utilisateur",
            "read_at": now_iso(),
            "note": note,
        }
        self.sources.append(entree)
        return entree

    def add_step(self, operation: str, **parametres: Any) -> dict[str, Any]:
        """Une etape, avec les parametres reellement appliques -- pas ceux demandes.

        La nuance compte : un plafond rabote, une methode retenue par defaut ou
        une tolerance arrondie doivent figurer telles qu'elles ont agi, sinon la
        lignee decrit une execution qui n'a pas eu lieu.
        """
        etape = {"operation": operation, "at": now_iso(), "parametres": dict(parametres)}
        self.steps.append(etape)
        return etape

    def add_literal(
        self, *, champ: str, valeur: Any, origine: str, etape: str
    ) -> dict[str, Any]:
        """Enregistre une constante et l'origine dont elle se reclame."""
        if origine not in LITERAL_ORIGINS:
            raise MappingError(
                f"Origine inconnue pour '{champ}' : {origine!r}. Attendu : "
                f"{', '.join(LITERAL_ORIGINS)}.",
                hint=_ORIGIN_HINT,
            )
        entree = {"champ": champ, "valeur": valeur, "origine": origine, "etape": etape}
        self.literals.append(entree)
        return entree

    def set_crs(self, *, natif: str | None, travail: str, methode: str) -> None:
        """Trajet du CRS : d'ou la donnee vient, ou elle est, comment elle y est allee."""
        self.crs = {"natif": natif, "travail": travail, "methode": methode}

    # ---------------------------------------------------------------- lecture

    def to_dict(self) -> dict[str, Any]:
        """Lignee telle qu'elle est ecrite au `.meta.json` de la couche.

        Les lecteurs de ce module -- `missing_pieces`, `literal_summary`,
        `check_exportable` -- acceptent indifferemment cet objet ou le
        dictionnaire relu du disque : la lignee d'une couche deja ecrite se
        controle exactement comme celle qu'on vient de batir.
        """
        return {
            "sources": self.sources,
            "steps": self.steps,
            "literals": self.literals,
            "crs": self.crs,
        }


def literal_summary(lineage: Any) -> dict[str, Any]:
    """Ce que le modele a ecrit de sa main, tel que la fenetre d'export l'affiche."""
    brut = lineage.to_dict() if isinstance(lineage, Lineage) else (lineage or {})
    literals = list(brut.get("literals") or [])
    return {
        "count": len(literals),
        "entries": [
            f"{entree.get('etape', '?')} / {entree.get('champ', '?')} = "
            f"{entree.get('valeur')!r} (origine : {entree.get('origine', '?')})"
            for entree in literals
        ],
    }


def missing_pieces(lineage: Any) -> list[str]:
    """Ce qui manque a une lignee pour qu'une couche soit defendable devant un tiers.

    Volontairement severe : c'est le dernier verrou avant l'export, et il ne
    sert a rien s'il ne se declenche que sur les cas grossiers.
    """
    brut = lineage.to_dict() if isinstance(lineage, Lineage) else (lineage or {})
    manques: list[str] = []

    sources = list(brut.get("sources") or [])
    if not sources:
        manques.append("aucune source : la couche ne se rattache a aucune matiere identifiee")
    for index, source in enumerate(sources):
        prefixe = f"source #{index + 1}"
        if source.get("kind") not in SOURCE_KINDS:
            manques.append(f"{prefixe} : nature inconnue ({source.get('kind')!r})")
        if not str(source.get("reference") or "").strip():
            manques.append(f"{prefixe} : sans reference (chemin affiche ou source_id)")
        if not str(source.get("read_at") or "").strip():
            manques.append(f"{prefixe} : sans date de lecture")
        if not str(source.get("licence") or "").strip():
            manques.append(f"{prefixe} : sans licence")

    for index, etape in enumerate(list(brut.get("steps") or [])):
        if not str(etape.get("operation") or "").strip():
            manques.append(f"etape #{index + 1} : sans nom d'operation")

    for index, litteral in enumerate(list(brut.get("literals") or [])):
        if litteral.get("origine") not in LITERAL_ORIGINS:
            manques.append(
                f"litteral #{index + 1} ({litteral.get('champ', '?')}) : origine absente "
                "ou inconnue"
            )

    crs = dict(brut.get("crs") or {})
    if not str(crs.get("travail") or "").strip():
        manques.append("CRS de travail absent de la lignee")
    if not str(crs.get("methode") or "").strip():
        manques.append("le trajet du CRS n'est pas dit (lecture directe, reprojection...)")

    return manques


def check_exportable(lineage: Any, *, layer_id: str) -> None:
    """Refuse l'export d'une couche a lignee incomplete (interdit n10).

    C'est le verrou de dernier recours, celui qui rattrape les autres si l'un
    d'eux a fui : une couche dont on ne sait pas dire d'ou elle vient ne doit
    pas pouvoir arriver chez l'utilisateur sous la forme d'une carte.
    """
    manques = missing_pieces(lineage)
    if not manques:
        return
    raise LayerError(
        f"La couche '{layer_id}' n'est pas exportable : sa tracabilite est incomplete. "
        + " ; ".join(manques)
        + ".",
        hint=(
            "Une carte sans lignee n'est pas defendable devant un tiers. Recharge la couche "
            "depuis sa source plutot que de completer la lignee a la main."
        ),
    )


def read_declared(
    raw: Any,
    *,
    champ: str,
    etape: str,
    cle: str = "valeur",
    quoi: str,
    origines: tuple[str, ...] = ("utilisateur",),
) -> tuple[Any, dict[str, Any]]:
    """Lit une valeur qui doit dire d'ou elle vient, et la rend avec son litteral.

    Forme attendue : `{"<cle>": <valeur>, "origine": "utilisateur"}`. Une valeur
    nue est refusee -- pas par pedanterie, mais parce que la forme est le seul
    endroit ou la question « qui a decide ce nombre ? » se pose encore. Une fois
    la valeur entree dans le calcul, plus rien ne la distingue d'une mesure.
    """
    if not isinstance(raw, dict):
        raise MappingError(
            f"{quoi} doit etre declare avec son origine : "
            f'{{"{cle}": ..., "origine": "utilisateur"}}. Recu : {raw!r}.',
            hint=_ORIGIN_HINT,
        )
    if cle not in raw:
        raise MappingError(
            f"{quoi} : la cle '{cle}' manque dans {raw!r}.", hint=_ORIGIN_HINT
        )
    origine = str(raw.get("origine") or "").strip()
    if origine not in origines:
        raise MappingError(
            f"{quoi} : origine {raw.get('origine')!r} refusee. Attendu : "
            f"{', '.join(origines)}. Cette valeur n'a pas ete lue dans la donnee, donc "
            "quelqu'un l'a decidee -- dis qui.",
            hint=_ORIGIN_HINT,
        )
    litteral = {"champ": champ, "valeur": raw[cle], "origine": origine, "etape": etape}
    return raw[cle], litteral


__all__ = [
    "LITERAL_ORIGINS",
    "SOURCE_KINDS",
    "Lineage",
    "check_exportable",
    "literal_summary",
    "missing_pieces",
    "now_iso",
    "read_declared",
]
