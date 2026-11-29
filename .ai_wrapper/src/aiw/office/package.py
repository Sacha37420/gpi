"""Acces direct a l'emballage OPC d'un fichier Office, sans python-docx ni python-pptx.

Un `.docx`, un `.pptx` et un `.xlsx` sont le meme objet : une archive ZIP de
*parties* nommees, un catalogue de types (`[Content_Types].xml`) et un graphe de
*relations* (`_rels/*.rels`). Les deux bibliotheques de haut niveau n'exposent
qu'une fraction de ce graphe -- ni theme, ni numerotation, ni SmartArt, ni modele
3D, ni objet embarque. Ce module ouvre l'autre moitie.

**Pourquoi copier plutot que fabriquer.** Une figure Office moderne n'est pas un
element isole : un graphique tient dans quatre parties liees, un SmartArt dans
cinq, un modele 3D dans un media plus une extension DrawingML dont l'URI depend
de la version d'Office qui l'a ecrit. Fabriquer ces URI de memoire produit un
fichier que Word ouvre « en reparant », c'est-a-dire en supprimant la figure sans
rien dire. `copy_part_graph` ne fabrique rien : il recopie le sous-graphe reel
d'un document existant, en renommant ce qui entrerait en collision.

Ce module ne connait ni le dossier autorise ni le portail de validation. Il est
appele par les controleurs, qui eux les connaissent : un chemin n'arrive ici
qu'apres etre passe par le `resolve()` d'un gardien.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from lxml import etree

from ..errors import DocumentError
from .ns import (
    NS,
    RT_OFFICE_DOCUMENT,
    WRITABLE_MEDIA_CONTENT_TYPES,
    qn,
)

#: Au-dela, un document n'est plus manipulable en memoire sans risquer de faire
#: tomber le serveur. Le refus dit la taille reelle : c'est un renseignement,
#: pas une fatalite.
MAX_PACKAGE_BYTES = 400 * 1024 * 1024

#: Le plafond qui compte vraiment. Un `.docx` est une archive, et le XML d'un
#: corps de rapport se comprime enormement : des facteurs de 22 a 45 ont ete
#: mesures sur des documents ordinaires, et 223 sur un XML tres repetitif. Un
#: plafond pose sur le fichier compresse n'est donc pas un plafond memoire :
#: 400 Mo de zip peuvent representer plusieurs dizaines de gigaoctets une fois
#: decompresses. Celui-ci porte sur ce que le paquet occupera reellement.
MAX_EXPANDED_BYTES = 1024 * 1024 * 1024

_CONTENT_TYPES = "[Content_Types].xml"
_RID_RE = re.compile(r"^rId(\d+)$")


@dataclass(frozen=True)
class Relationship:
    """Une entree de `_rels/<partie>.rels`."""

    id: str
    reltype: str
    target: str
    mode: str = "Internal"
    #: Nom absolu de la partie visee, `None` pour une cible externe.
    partname: str | None = None

    @property
    def external(self) -> bool:
        return self.mode == "External"


class OoxmlPackage:
    """Un fichier Office ouvert au niveau des parties.

    L'archive est chargee entierement en memoire : les modifications ne touchent
    le disque qu'au `save()`, ce qui permet au controleur de calculer un apercu
    sans jamais ecrire -- meme discipline que partout ailleurs dans la
    passerelle.
    """

    def __init__(self, parts: dict[str, bytes], order: list[str] | None = None) -> None:
        self.parts = parts
        #: Ordre d'origine des entrees, conserve pour que deux enregistrements
        #: successifs d'un document non modifie produisent le meme fichier.
        self._order = order or list(parts)
        self._rels_cache: dict[str, dict[str, Relationship]] = {}

    # ------------------------------------------------------------------ ouverture

    @classmethod
    def open(cls, path: Path | str) -> OoxmlPackage:
        source = Path(path)
        size = source.stat().st_size
        if size > MAX_PACKAGE_BYTES:
            raise DocumentError(
                f"Document trop volumineux pour etre ouvert au niveau des parties : "
                f"{size / 1e6:.1f} Mo, plafond {MAX_PACKAGE_BYTES / 1e6:.0f} Mo. "
                "Les outils de lecture et d'ecriture ordinaires restent utilisables ; "
                "seuls l'inventaire des figures et la copie de figures passent par ici."
            )
        try:
            with zipfile.ZipFile(source) as archive:
                _check_expanded_size(archive.infolist(), source.name)
                order = [info.filename for info in archive.infolist()]
                parts = {name: archive.read(name) for name in order}
        except zipfile.BadZipFile as exc:
            raise DocumentError(
                f"{source.name} n'est pas une archive Office valide : {exc}. "
                "Un fichier .doc ou .ppt (ancien format binaire) renomme en .docx "
                "produit exactement cette erreur."
            ) from exc
        except OSError as exc:
            raise DocumentError(f"Lecture impossible ({source.name}) : {exc}") from exc
        if _CONTENT_TYPES not in parts:
            raise DocumentError(
                f"{source.name} ne contient pas de catalogue [Content_Types].xml : "
                "ce n'est pas un fichier Office."
            )
        return cls(parts, order)

    @classmethod
    def from_bytes(cls, data: bytes) -> OoxmlPackage:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            _check_expanded_size(archive.infolist(), "(paquet en memoire)")
            order = [info.filename for info in archive.infolist()]
            parts = {name: archive.read(name) for name in order}
        return cls(parts, order)

    # ---------------------------------------------------------------- ecriture

    def to_bytes(self) -> bytes:
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            # Le catalogue en tete : certaines visionneuses le lisent en flux.
            archive.writestr(_CONTENT_TYPES, self.parts[_CONTENT_TYPES])
            written = {_CONTENT_TYPES}
            for name in self._order:
                if name in written or name not in self.parts:
                    continue
                archive.writestr(name, self.parts[name])
                written.add(name)
            for name in self.parts:
                if name not in written:
                    archive.writestr(name, self.parts[name])
        return buffer.getvalue()

    def save(self, path: Path | str) -> None:
        Path(path).write_bytes(self.to_bytes())

    # ------------------------------------------------------------------- parties

    def has(self, partname: str) -> bool:
        return partname.lstrip("/") in self.parts

    def read(self, partname: str) -> bytes:
        key = partname.lstrip("/")
        try:
            return self.parts[key]
        except KeyError as exc:
            raise DocumentError(f"Partie absente du document : {partname}") from exc

    def xml(self, partname: str) -> etree._Element:
        try:
            return etree.fromstring(self.read(partname))
        except etree.XMLSyntaxError as exc:
            raise DocumentError(f"XML illisible dans {partname} : {exc}") from exc

    def set_xml(self, partname: str, element: etree._Element) -> None:
        self.write(
            partname,
            etree.tostring(
                element, xml_declaration=True, encoding="UTF-8", standalone=True
            ),
        )

    def write(self, partname: str, data: bytes) -> None:
        key = partname.lstrip("/")
        if key not in self.parts:
            self._order.append(key)
        self.parts[key] = data

    def remove(self, partname: str) -> None:
        key = partname.lstrip("/")
        self.parts.pop(key, None)
        self.parts.pop(_rels_partname(key), None)
        self._rels_cache.pop(key, None)

    def partnames(self) -> list[str]:
        return [n for n in self.parts if not n.endswith(".rels") and n != _CONTENT_TYPES]

    # -------------------------------------------------------------- types de contenu

    def content_type_kind(self, partname: str) -> tuple[str, str]:
        """`('override'|'default'|'absent', type MIME)` pour une partie.

        Savoir *comment* le type est declare compte autant que sa valeur : une
        copie doit reproduire la meme forme de declaration, sinon elle change le
        type de toutes les autres parties de meme extension.
        """
        key = "/" + partname.lstrip("/")
        overrides, defaults = self._content_types()
        if key in overrides:
            return "override", overrides[key]
        suffix = posixpath.splitext(key)[1].lstrip(".").lower()
        if suffix in defaults:
            return "default", defaults[suffix]
        return "absent", ""

    def content_type(self, partname: str) -> str:
        """Type MIME declare pour une partie, via `Override` puis `Default`."""
        key = "/" + partname.lstrip("/")
        overrides, defaults = self._content_types()
        if key in overrides:
            return overrides[key]
        suffix = posixpath.splitext(key)[1].lstrip(".").lower()
        return defaults.get(suffix, "")

    def _content_types(self) -> tuple[dict[str, str], dict[str, str]]:
        root = self.xml(_CONTENT_TYPES)
        overrides = {
            str(node.get("PartName")): str(node.get("ContentType"))
            for node in root.findall(qn("ct:Override"))
        }
        defaults = {
            str(node.get("Extension")).lower(): str(node.get("ContentType"))
            for node in root.findall(qn("ct:Default"))
        }
        return overrides, defaults

    def _default_for(self, extension: str) -> str:
        """Type declare par `Default` pour une extension, ou chaine vide."""
        _overrides, defaults = self._content_types()
        return defaults.get(extension.lstrip(".").lower(), "")

    def ensure_default(self, extension: str, content_type: str | None = None) -> None:
        """Declare une extension dans le catalogue si elle y manque.

        Un media ajoute sans son `Default` produit un fichier que Word ouvre en
        signalant une erreur : c'est le premier oubli quand on ajoute un format
        d'image que le document ne contenait pas encore.
        """
        ext = extension.lstrip(".").lower()
        mime = content_type or WRITABLE_MEDIA_CONTENT_TYPES.get(f".{ext}")
        if not mime:
            raise DocumentError(
                f"Type MIME inconnu pour l'extension .{ext}. La passerelle ne devine "
                "pas un type de contenu : il produirait un fichier illisible."
            )
        root = self.xml(_CONTENT_TYPES)
        for node in root.findall(qn("ct:Default")):
            if str(node.get("Extension")).lower() == ext:
                return
        node = etree.SubElement(root, qn("ct:Default"))
        node.set("Extension", ext)
        node.set("ContentType", mime)
        # Les `Default` precedent les `Override` dans un catalogue conforme.
        root.remove(node)
        insert_at = len(root.findall(qn("ct:Default")))
        root.insert(insert_at, node)
        self.set_xml(_CONTENT_TYPES, root)

    def ensure_override(self, partname: str, content_type: str) -> None:
        key = "/" + partname.lstrip("/")
        root = self.xml(_CONTENT_TYPES)
        for node in root.findall(qn("ct:Override")):
            if str(node.get("PartName")) == key:
                node.set("ContentType", content_type)
                self.set_xml(_CONTENT_TYPES, root)
                return
        node = etree.SubElement(root, qn("ct:Override"))
        node.set("PartName", key)
        node.set("ContentType", content_type)
        self.set_xml(_CONTENT_TYPES, root)

    # ------------------------------------------------------------------- relations

    def rels(self, partname: str = "") -> dict[str, Relationship]:
        """Relations portees par une partie. `''` designe celles du paquet."""
        key = partname.lstrip("/")
        if key in self._rels_cache:
            return self._rels_cache[key]
        rels_name = _rels_partname(key)
        result: dict[str, Relationship] = {}
        if rels_name in self.parts:
            base = posixpath.dirname(key)
            root = self.xml(rels_name)
            for node in root.findall(qn("pr:Relationship")):
                rid = str(node.get("Id"))
                target = str(node.get("Target"))
                mode = str(node.get("TargetMode") or "Internal")
                absolute = None
                if mode != "External":
                    absolute = posixpath.normpath(posixpath.join(base, target)).lstrip("/")
                result[rid] = Relationship(
                    id=rid,
                    reltype=str(node.get("Type")),
                    target=target,
                    mode=mode,
                    partname=absolute,
                )
        self._rels_cache[key] = result
        return result

    def _write_rels(self, partname: str, rels: dict[str, Relationship]) -> None:
        key = partname.lstrip("/")
        root = etree.Element(qn("pr:Relationships"), nsmap={None: NS["pr"]})
        base = posixpath.dirname(key)
        for rel in rels.values():
            node = etree.SubElement(root, qn("pr:Relationship"))
            node.set("Id", rel.id)
            node.set("Type", rel.reltype)
            node.set("Target", rel.target if rel.external else _relative(rel.partname or "", base))
            if rel.external:
                node.set("TargetMode", "External")
        self.set_xml(_rels_partname(key), root)
        self._rels_cache[key] = rels

    def add_rel(
        self, source: str, reltype: str, target_partname: str, *, external: bool = False
    ) -> str:
        """Ajoute une relation et renvoie son `rId`, unique dans la partie source."""
        rels = dict(self.rels(source))
        rid = _next_rid(rels)
        rels[rid] = Relationship(
            id=rid,
            reltype=reltype,
            target=target_partname,
            mode="External" if external else "Internal",
            partname=None if external else target_partname.lstrip("/"),
        )
        self._write_rels(source, rels)
        return rid

    def main_partname(self) -> str:
        """Partie principale du document, telle que le paquet la designe.

        `word/document.xml` et `ppt/presentation.xml` sont les cas courants, mais
        ce ne sont que des conventions : un document produit par un autre outil
        peut les nommer autrement, et la relation du paquet fait foi.
        """
        for rel in self.rels().values():
            if rel.reltype == RT_OFFICE_DOCUMENT and rel.partname:
                return rel.partname
        raise DocumentError(
            "Ce paquet ne declare aucune partie principale : il n'est pas exploitable."
        )

    # --------------------------------------------------------------------- copie

    def unique_partname(self, folder: str, stem: str, suffix: str) -> str:
        """`media/image` + `.png` -> `word/media/image7.png`, libre dans ce paquet."""
        index = 1
        while True:
            candidate = f"{folder.rstrip('/')}/{stem}{index}{suffix}"
            if candidate not in self.parts:
                return candidate
            index += 1

    def copy_part_graph(
        self,
        source_package: OoxmlPackage,
        source_partname: str,
        *,
        root: str,
        seen: dict[str, str] | None = None,
    ) -> str:
        """Recopie une partie **et tout ce qu'elle reference**, recursivement.

        Renvoie le nom que la partie porte dans ce paquet-ci. `seen` evite qu'un
        graphe cyclique -- un SmartArt dont la mise en forme renvoie a ses
        donnees -- ne parte en recursion infinie, et garantit qu'une partie
        partagee par deux figures n'est copiee qu'une fois.

        Les relations de la copie sont reecrites vers les copies : c'est ce
        passage qui distingue une figure fonctionnelle d'une figure qui pointe
        vers une partie du document d'origine, absente ici.

        `root` est le dossier principal du paquet cible (`word`, `ppt`, `xl`).
        Le sous-dossier, lui, est repris de la source : un graphique venu de
        `ppt/charts/` atterrit dans `word/charts/` et non parmi les images.
        Ce n'est pas cosmetique -- c'est la ou Word et PowerPoint vont le
        chercher quand on rouvre le document pour l'editer.
        """
        seen = {} if seen is None else seen
        key = source_partname.lstrip("/")
        if key in seen:
            return seen[key]

        stem, suffix = _split_numbered_stem(posixpath.basename(key))
        subfolder = posixpath.basename(posixpath.dirname(key)) or "media"
        target = self.unique_partname(f"{root.rstrip('/')}/{subfolder}", stem, suffix)
        seen[key] = target
        self.write(target, source_package.read(key))

        # Le type de contenu est **repris de la source**, jamais deduit de
        # l'extension : c'est ce qui permet de copier un SVG ou un modele 3D sans
        # rien affirmer sur leur type MIME. Et il est repris *de la meme facon* --
        # `Default` si la source le declarait ainsi, `Override` sinon : reclasser
        # un `Default` en `Override` marche pour une partie mais casse les autres
        # medias de meme extension deja presents.
        kind, content_type = source_package.content_type_kind(key)
        if not content_type:
            raise DocumentError(
                f"La partie {key} du document source ne declare aucun type de contenu. "
                "La copier produirait un fichier qu'Office refuse d'ouvrir, et la "
                "passerelle ne devine pas un type MIME."
            )
        if kind == "default" and suffix:
            # Une extension deja declaree dans la cible avec un **autre** type ne
            # peut pas etre redeclaree : un `.bin` vaut `printerSettings` de
            # PowerPoint d'un cote et de Word de l'autre. Dans ce cas seulement,
            # on bascule sur un `Override`, qui l'emporte sur le `Default` et ne
            # touche pas aux autres parties de meme extension.
            actuel = self._default_for(suffix)
            if actuel and actuel != content_type:
                self.ensure_override(target, content_type)
            else:
                self.ensure_default(suffix, content_type)
        else:
            self.ensure_override(target, content_type)

        child_rels = source_package.rels(key)
        if child_rels:
            copied: dict[str, Relationship] = {}
            for rid, rel in child_rels.items():
                if rel.external or not rel.partname:
                    copied[rid] = rel
                    continue
                child_target = self.copy_part_graph(
                    source_package, rel.partname, root=root, seen=seen
                )
                copied[rid] = Relationship(
                    id=rid,
                    reltype=rel.reltype,
                    target=child_target,
                    partname=child_target,
                )
            self._write_rels(target, copied)
        return target


# --------------------------------------------------------------------------- aides


def _check_expanded_size(entries: list[zipfile.ZipInfo], nom: str) -> None:
    """Refuse **avant de lire** un paquet dont le contenu decompresse est hors norme.

    L'en-tete du zip declare la taille de chaque entree : le controle ne coute
    rien et n'ouvre aucun flux. Refuser apres avoir decompresse serait refuser
    apres avoir consomme la memoire qu'on voulait economiser.
    """
    total = sum(info.file_size for info in entries)
    if total <= MAX_EXPANDED_BYTES:
        return
    compresse = sum(info.compress_size for info in entries)
    raise DocumentError(
        f"{nom} occuperait {total / 1e6:.0f} Mo une fois decompresse "
        f"(plafond {MAX_EXPANDED_BYTES / 1e6:.0f} Mo), pour "
        f"{compresse / 1e6:.1f} Mo d'archive -- un facteur "
        f"{total / max(compresse, 1):.0f}. L'ouvrir au niveau des parties "
        "epuiserait la memoire du serveur. Les outils de lecture et d'ecriture "
        "ordinaires restent utilisables."
    )


def _rels_partname(partname: str) -> str:
    if not partname:
        return "_rels/.rels"
    folder, name = posixpath.split(partname)
    return posixpath.join(folder, "_rels", f"{name}.rels") if folder else f"_rels/{name}.rels"


def _relative(partname: str, base: str) -> str:
    """Cible d'une relation, ecrite relativement au dossier de la partie source."""
    if not base:
        return partname
    parts = partname.split("/")
    base_parts = base.split("/")
    common = 0
    while common < min(len(parts), len(base_parts)) and parts[common] == base_parts[common]:
        common += 1
    return "/".join([".."] * (len(base_parts) - common) + parts[common:])


def _next_rid(rels: dict[str, Relationship]) -> str:
    used = {int(m.group(1)) for rid in rels if (m := _RID_RE.match(rid))}
    return f"rId{max(used) + 1 if used else 1}"


def _split_numbered_stem(filename: str) -> tuple[str, str]:
    """`'image12.png'` -> `('image', '.png')`, pour renumeroter sans collision."""
    stem, suffix = posixpath.splitext(filename)
    return re.sub(r"\d+$", "", stem) or "part", suffix


__all__ = [
    "MAX_PACKAGE_BYTES",
    "OoxmlPackage",
    "Relationship",
]
