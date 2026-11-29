"""Resoudre les couleurs d'une charte PowerPoint -- ou dire qu'on ne peut pas.

`office.contraste` sait calculer un rapport entre deux couleurs hexadecimales ;
une diapositive, elle, ne porte presque jamais d'hexadecimal. Son fond dit
`accent1`, son texte `tx1`, et le chemin jusqu'a une couleur passe par deux
tables :

1. **la correspondance du masque** (`p:clrMap`) : `tx1` n'est pas une couleur
   mais un **alias**, le plus souvent de `dk1` -- et d'autre chose dans un
   theme sombre, ou une mise en page peut le surcharger (`p:clrMapOvr`) ;
2. **le jeu de couleurs du theme** (`a:clrScheme`) : `dk1` vaut enfin une
   valeur, `srgbClr` ou `sysClr` avec sa derniere valeur calculee.

**Tout ce qui n'est pas une couleur unie sans modificateur rend `None`** : un
`schemeClr` avec `lumMod`, un degrade, une image. La passerelle ne sait pas
calculer ce qu'Office tire d'une nuance, et un rapport calcule sur une couleur
approchee serait le chiffre rassurant et faux que `contraste` refuse de rendre.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from . import contraste
from .ns import local_name, qn
from .package import OoxmlPackage

#: Alias que `p:clrMap` fait correspondre a un role du theme.
ALIAS: tuple[str, ...] = ("bg1", "tx1", "bg2", "tx2")

#: Correspondance par defaut, celle de tous les masques livres par Office. Elle
#: ne sert **que** si le masque n'a pas de `p:clrMap` -- ce que le schema
#: n'admet pas, d'ou l'origine rendue a cote.
_CORRESPONDANCE_PAR_DEFAUT = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}

_RELATION_THEME = "/relationships/theme"
_RELATION_MISE_EN_PAGE = "/relationships/slideLayout"
_RELATION_MASQUE = "/relationships/slideMaster"


def _cible(pkg: OoxmlPackage, partname: str, suffixe: str) -> str | None:
    for relation in pkg.rels(partname).values():
        if relation.reltype.endswith(suffixe) and relation.partname:
            return relation.partname
    return None


def masque_de(pkg: OoxmlPackage, partname: str) -> str | None:
    """Le masque dont depend une diapositive, une mise en page -- ou lui-meme."""
    racine = local_name(pkg.xml(partname).tag)
    if racine == "sldMaster":
        return partname
    if racine == "sld":
        mise_en_page = _cible(pkg, partname, _RELATION_MISE_EN_PAGE)
        return _cible(pkg, mise_en_page, _RELATION_MASQUE) if mise_en_page else None
    if racine == "sldLayout":
        return _cible(pkg, partname, _RELATION_MASQUE)
    return None


def palette(pkg: OoxmlPackage, masque: str) -> dict[str, str | None]:
    """Le jeu de couleurs du theme d'un masque : role -> `RRGGBB`, ou `None`."""
    theme = _cible(pkg, masque, _RELATION_THEME)
    if theme is None:
        return {}
    jeu = pkg.xml(theme).find(f"{qn('a:themeElements')}/{qn('a:clrScheme')}")
    if jeu is None:
        return {}
    couleurs: dict[str, str | None] = {}
    for noeud in jeu:
        role = local_name(noeud.tag)
        srgb = noeud.find(qn("a:srgbClr"))
        systeme = noeud.find(qn("a:sysClr"))
        if srgb is not None and len(srgb) == 0:
            couleurs[role] = str(srgb.get("val") or "").upper() or None
        elif systeme is not None and systeme.get("lastClr"):
            # `lastClr` : la derniere valeur calculee par Office pour une couleur
            # systeme. C'est ce qui s'affiche sur la machine qui l'a ecrite.
            couleurs[role] = str(systeme.get("lastClr")).upper()
        else:
            couleurs[role] = None
    return couleurs


def correspondance(pkg: OoxmlPackage, partname: str) -> tuple[dict[str, str], str]:
    """La table alias -> role en vigueur sur une partie, et d'ou elle vient.

    Une mise en page ou une diapositive peut surcharger celle du masque
    (`a:overrideClrMapping`) ; `a:masterClrMapping` dit expressement qu'elle
    ne le fait pas.
    """
    racine = pkg.xml(partname)
    surcharge = racine.find(f"{qn('p:clrMapOvr')}/{qn('a:overrideClrMapping')}")
    if surcharge is not None:
        return {alias: str(surcharge.get(alias)) for alias in ALIAS if surcharge.get(alias)}, (
            f"surcharge de {partname.rsplit('/', 1)[-1]}"
        )
    masque = masque_de(pkg, partname)
    if masque is not None:
        table = pkg.xml(masque).find(qn("p:clrMap"))
        if table is not None:
            return {alias: str(table.get(alias)) for alias in ALIAS if table.get(alias)}, (
                f"p:clrMap de {masque.rsplit('/', 1)[-1]}"
            )
    return dict(_CORRESPONDANCE_PAR_DEFAUT), "correspondance par defaut d'Office"


def resoudre(role: str, couleurs: dict[str, str | None], table: dict[str, str]) -> str | None:
    """Un role (`accent1`) ou un alias (`tx1`) vers `RRGGBB`, ou `None`."""
    return couleurs.get(table.get(role, role))


def couleur_d_un_remplissage(noeud: Any) -> tuple[str | None, str | None]:
    """Un `a:solidFill` (ou son parent) : `(role, hexadecimal)`, l'un des deux.

    `(None, None)` des qu'un modificateur s'en mele (`lumMod`, `tint`...) : la
    couleur effective n'est pas calculable ici, et elle ne se devine pas.
    """
    if noeud is None:
        return None, None
    remplissage = noeud if local_name(noeud.tag) == "solidFill" else noeud.find(qn("a:solidFill"))
    if remplissage is None:
        return None, None
    schema = remplissage.find(qn("a:schemeClr"))
    if schema is not None:
        return (None, None) if len(schema) else (str(schema.get("val")), None)
    srgb = remplissage.find(qn("a:srgbClr"))
    if srgb is not None:
        return (None, None) if len(srgb) else (None, str(srgb.get("val")).upper())
    return None, None


def couleur_de_texte(pkg: OoxmlPackage, masque: str, style: str) -> tuple[str | None, str]:
    """La couleur que declare le premier niveau d'un style de texte du masque.

    Rend `(role_ou_hex, origine)`. Un niveau muet laisse le texte en `tx1` --
    c'est le defaut du schema, et l'origine le dit.
    """
    noeud = pkg.xml(masque).find(
        f"{qn('p:txStyles')}/{qn(style)}/{qn('a:lvl1pPr')}/{qn('a:defRPr')}"
    )
    if noeud is None or noeud.find(qn("a:solidFill")) is None:
        return "tx1", f"{style[2:]} muet : texte 1 par defaut"
    role, hexa = couleur_d_un_remplissage(noeud)
    if role is None and hexa is None:
        return None, f"{style[2:]} : couleur avec modificateur, non calculable"
    return (role or f"#{hexa}"), f"{style[2:]} du masque"


def couleur_de_fond(pkg: OoxmlPackage, partname: str) -> tuple[str | None, str]:
    """Le fond qui s'affiche derriere une partie : `(role_ou_hex, origine)`.

    Remonte diapositive -> mise en page -> masque tant qu'aucune ne porte de
    `p:bg`. `p:bgRef` renvoie a un style de fond du theme : on ne le suit que
    s'il est une couleur unie `phClr` sans modificateur -- sinon, c'est un
    degrade ou une image, et on le dit.
    """
    courant: str | None = partname
    for _ in range(3):
        if courant is None:
            break
        csld = pkg.xml(courant).find(qn("p:cSld"))
        fond = csld.find(qn("p:bg")) if csld is not None else None
        if fond is not None:
            return _fond_de(pkg, courant, fond)
        racine = local_name(pkg.xml(courant).tag)
        courant = (
            _cible(pkg, courant, _RELATION_MISE_EN_PAGE)
            if racine == "sld"
            else _cible(pkg, courant, _RELATION_MASQUE)
            if racine == "sldLayout"
            else None
        )
    return None, "aucun fond declare de la diapositive au masque"


def _fond_de(pkg: OoxmlPackage, partname: str, fond: etree._Element) -> tuple[str | None, str]:
    nom = partname.rsplit("/", 1)[-1]
    proprietes = fond.find(qn("p:bgPr"))
    if proprietes is not None:
        role, hexa = couleur_d_un_remplissage(proprietes)
        if role or hexa:
            return (role or f"#{hexa}"), f"fond de {nom}"
        return None, f"fond de {nom} : degrade, image ou couleur nuancee, non calculable"
    reference = fond.find(qn("p:bgRef"))
    if reference is None:
        return None, f"fond de {nom} illisible"
    # `p:bgRef` porte directement la couleur qui remplacera `phClr` dans le style.
    schema = reference.find(qn("a:schemeClr"))
    role = str(schema.get("val")) if schema is not None and not len(schema) else None
    try:
        rang = int(reference.get("idx") or 0) - 1000
    except ValueError:
        rang = 0
    masque = masque_de(pkg, partname)
    theme = _cible(pkg, masque, _RELATION_THEME) if masque else None
    styles = (
        pkg.xml(theme).find(
            f"{qn('a:themeElements')}/{qn('a:fmtScheme')}/{qn('a:bgFillStyleLst')}"
        )
        if theme
        else None
    )
    if role and styles is not None and 1 <= rang <= len(styles):
        style = styles[rang - 1]
        valeur = style.find(qn("a:schemeClr"))
        if (
            local_name(style.tag) == "solidFill"
            and valeur is not None
            and valeur.get("val") == "phClr"
            and not len(valeur)
        ):
            return role, f"style de fond {rang} du theme ({nom})"
    return None, f"fond de {nom} : style de theme {rang} (degrade ou image), non calculable"


#: Les deux textes qu'un fond doit porter lisiblement : les titres et le corps.
STYLES_DE_TEXTE: dict[str, str] = {"titres": "p:titleStyle", "corps": "p:bodyStyle"}

#: Roles proposes quand un fond est refuse. Les alias d'abord : ce sont eux qui
#: suivent un theme sombre.
_ROLES_PROPOSABLES = (
    "bg1", "bg2", "tx1", "tx2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
)


def bilan_de_contraste(
    pkg: OoxmlPackage, partname: str, *, nous_ecrivons: bool
) -> dict[str, Any]:
    """Le contraste du texte des titres et du corps sur le fond d'une partie.

    `nous_ecrivons` porte la borne de `office.contraste` : vrai quand la
    passerelle vient de poser ce fond -- un echec est alors un refus --, faux
    quand elle le constate -- un echec est alors un constat.
    """

    masque = masque_de(pkg, partname)
    if masque is None:
        return {"calculable": False, "motif": "masque introuvable pour cette partie"}
    couleurs = palette(pkg, masque)
    table, origine_table = correspondance(pkg, partname)
    fond, origine_fond = couleur_de_fond(pkg, partname)
    fond_hex = en_hexadecimal(fond, couleurs, table)

    bilan: dict[str, Any] = {
        "fond": fond,
        "fond_hex": f"#{fond_hex}" if fond_hex else None,
        "origine_du_fond": origine_fond,
        "correspondance": origine_table,
        "textes": {},
    }
    textes_hex: list[str] = []
    for cle, style in STYLES_DE_TEXTE.items():
        texte, origine = couleur_de_texte(pkg, masque, style)
        texte_hex = en_hexadecimal(texte, couleurs, table)
        verdict = contraste.evaluer(
            f"#{texte_hex}" if texte_hex else "",
            f"#{fond_hex}" if fond_hex else "",
            nous_ecrivons=nous_ecrivons,
        )
        bilan["textes"][cle] = {
            "couleur": texte,
            "couleur_hex": f"#{texte_hex}" if texte_hex else None,
            "origine": origine,
            **verdict.to_dict(),
        }
        if texte_hex:
            textes_hex.append(texte_hex)
    bilan["refuse"] = any(t["refuse"] for t in bilan["textes"].values())
    if bilan["refuse"] and textes_hex:
        bilan["roles_qui_passeraient"] = _roles_lisibles(textes_hex, couleurs, table)
    return bilan


def _roles_lisibles(
    textes_hex: list[str], couleurs: dict[str, str | None], table: dict[str, str]
) -> list[str]:
    """Les roles de fond sur lesquels **tous** les textes passent le seuil."""
    retenus: list[tuple[float, str]] = []
    for role in _ROLES_PROPOSABLES:
        fond = resoudre(role, couleurs, table)
        if not fond:
            continue
        rapports = [contraste.rapport_de_contraste(f"#{t}", f"#{fond}") for t in textes_hex]
        if all(r is not None and r >= contraste.SEUIL_APPLIQUE for r in rapports):
            retenus.append((min(r for r in rapports if r is not None), role))
    return [
        f"{role} ({contraste.affiche(rapport):.2f}:1)"
        for rapport, role in sorted(retenus, reverse=True)
    ]


def en_hexadecimal(
    valeur: str | None, couleurs: dict[str, str | None], table: dict[str, str]
) -> str | None:
    """`accent1` / `tx1` / `#RRGGBB` -> `RRGGBB`, ou `None`."""
    if not valeur:
        return None
    if valeur.startswith("#"):
        return valeur[1:]
    return resoudre(valeur, couleurs, table)


__all__ = [
    "ALIAS",
    "STYLES_DE_TEXTE",
    "bilan_de_contraste",
    "correspondance",
    "couleur_de_fond",
    "couleur_de_texte",
    "couleur_d_un_remplissage",
    "en_hexadecimal",
    "masque_de",
    "palette",
    "resoudre",
]
