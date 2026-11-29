"""Les trois gardes de la famille PowerPoint, plus les deux criteres de livraison.

Ces tests sont ecrits **avant** le module qu'ils gouvernent, et c'est le point :
une garde ajoutee apres coup se calibre sur ce qui existe deja, donc ne refuse
rien. Chacune transforme une consigne en echec de CI.

Elles ne se ressemblent pas :

- la **n1** lit les schemas JSON reellement enregistres sur l'instance FastMCP,
  pas le code source. C'est l'ajout « juste pour depanner » qui doit echouer, et
  un ajout pareil ne passe pas toujours par le motif qu'un grep attendrait ;
- la **n2** verifie qu'aucun identifiant d'effet n'est ecrit sans le fichier dont
  il a ete extrait. Elle porte sur un catalogue **livre vide** : elle ne garde
  rien aujourd'hui et gardera tout le jour ou la premiere entree arrivera ;
- la **n3** repasse par `office/verify.py` apres ecriture. Aucune erreur n'est
  toleree ; les reserves sont autorisees **et listees nommement**, parce qu'une
  reserve qu'on ne nomme pas est une reserve qu'on cessera de lire.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.util import Emu

from aiw.office import provenance
from aiw.office.mouvement import (
    CATALOGUE_CONSTRUCTIONS,
    CATALOGUE_TRANSITIONS,
    VITESSES,
)
from aiw.office.verify import verify_file
from aiw.runtime import Runtime
from aiw.server import build_server
from aiw.tools._common import document_session_key

# --------------------------------------------------- garde n1 : la forme des outils

#: Noms de parametres par lesquels du XML, un identifiant opaque ou une
#: structure brute entrerait dans un outil. Chacun est une porte par laquelle
#: **tous** les refus du module s'effondrent d'un coup : un agent qui peut
#: fournir `xml` n'a plus besoin du catalogue, et un agent qui peut fournir
#: `uri` n'a plus besoin du registre de provenance.
PARAMETRES_INTERDITS = frozenset(
    {"xml", "ooxml", "raw", "effect_id", "preset_id", "prst", "uri", "xml_brut"}
)


#: Les outils `pptx_*` qui ne prennent **aucun** parametre, par conception. Leur
#: schema n'a donc pas de `properties`, et ce n'est pas un defaut de lecture.
SANS_PARAMETRE = frozenset({"pptx_templates"})

#: Le source des outils, lu une fois. `@guarded(runtime, "<nom>")` est la ligne
#: qui enregistre un outil aupres du serveur MCP : s'y adosser rend le controle
#: exhaustif par construction, plutot que par un nombre a maintenir.
_SOURCE_DES_OUTILS = Path(__file__).resolve().parents[1] / "src" / "aiw" / "tools"


def _noms_enregistres_dans_le_source() -> set[str]:
    """Les noms `pptx_*` que le source pretend enregistrer."""
    noms: set[str] = set()
    for chemin in _SOURCE_DES_OUTILS.glob("*_tools.py"):
        noms |= set(
            re.findall(
                r'@guarded\(runtime, "(pptx_[a-z_0-9]+)"\)',
                chemin.read_text(encoding="utf-8"),
            )
        )
    # Le motif lui-meme peut mourir : un regex casse rendrait un ensemble vide,
    # et la comparaison passerait en ne comparant rien du tout.
    assert noms, "le motif ne voit plus aucun enregistrement dans le source."
    return noms


def _schemas_pptx(runtime: Runtime) -> dict[str, dict[str, Any]]:
    """Les schemas d'entree des outils `pptx_*`, tels que l'instance les expose."""
    import anyio

    async def _lire() -> list[Any]:
        return await build_server(runtime).list_tools()

    outils = anyio.run(_lire)
    # `input_schema`, en serpent, et non `inputSchema`. Le modele du SDK porte
    # un `alias_generator=to_camel` : la forme camel est l'alias de
    # serialisation, l'attribut Python garde le nom en serpent. Un
    # `getattr(outil, "inputSchema", {})` ne leve pas -- il rend un dictionnaire
    # vide, et la garde passe alors en n'inspectant rien. C'est arrive ici.
    schemas = {
        outil.name: (getattr(outil, "input_schema", None) or {})
        for outil in outils
        if outil.name.startswith("pptx_")
    }
    # Garde-fou sur la garde elle-meme, a **trois** etages. Chacun a ete ajoute
    # apres qu'un etage plus haut se soit revele insuffisant, et c'est la lecon
    # generale : une garde d'introspection peut passer en n'ayant rien regarde,
    # a n'importe quel etage de l'acces.
    #
    #   1. voir des outils         -- un filtre de prefixe qui ne correspond a
    #                                 rien parcourt une liste vide et passe ;
    #   2. voir leurs schemas      -- `getattr` sur un attribut inexistant rend
    #                                 le defaut sans lever (c'est arrive ici) ;
    #   3. voir leurs proprietes   -- une boucle sur zero champ ne compare rien
    #                                 et passe, meme quand les deux premiers
    #                                 etages sont bons.
    #
    # **L'etage 1 ne porte plus de nombre ecrit a la main.** Il en portait un --
    # « au moins 10 » -- calibre quand la famille comptait vingt-deux outils. La
    # consolidation du lot 3 l'a ramenee a huit, et la garde a echoue sur un
    # changement parfaitement legitime. Abaisser le seuil aurait affaibli la
    # garde pour faire passer le lot ; le comparer au **source** la renforce :
    # elle attrape desormais aussi l'inverse, un outil ecrit mais jamais
    # enregistre, que le seuil ne voyait pas.
    enregistres = _noms_enregistres_dans_le_source()
    assert schemas.keys() == enregistres, (
        "l'instance et le source ne declarent pas les memes outils pptx_* -- "
        f"absents de l'instance : {sorted(enregistres - schemas.keys())} ; "
        f"absents du source : {sorted(schemas.keys() - enregistres)}"
    )
    assert schemas, "aucun outil pptx_* : le releve ne mesure rien."
    # L'etage 2 nomme ses exceptions au lieu de tolerer un quota. Un outil sans
    # propriete est soit un outil sans parametre -- il y en a un, et il est cite
    # ici --, soit un schema qu'on vient de lire de travers. Un seuil chiffre
    # confondait les deux.
    muets = {n for n, s in schemas.items() if not (s.get("properties") or {})}
    assert muets <= SANS_PARAMETRE, (
        f"schema(s) pptx_* sans propriete et non prevu(s) : {sorted(muets - SANS_PARAMETRE)}. "
        "Soit l'attribut lu est le mauvais, soit un outil a perdu son schema."
    )
    total_proprietes = sum(
        len(sous.get("properties") or {})
        for schema in schemas.values()
        for sous in _sous_schemas(schema)
    )
    assert total_proprietes >= 40, (
        f"{total_proprietes} propriete(s) parcourue(s) au total : les boucles de "
        "la garde ne traversent presque rien, donc ne refusent presque rien."
    )
    return schemas


def _sous_schemas(noeud: Any) -> list[dict[str, Any]]:
    """Tous les sous-schemas d'un schema JSON, `$defs` et `oneOf` compris."""
    trouves: list[dict[str, Any]] = []
    if isinstance(noeud, dict):
        trouves.append(noeud)
        for valeur in noeud.values():
            trouves.extend(_sous_schemas(valeur))
    elif isinstance(noeud, list):
        for element in noeud:
            trouves.extend(_sous_schemas(element))
    return trouves


def test_aucun_outil_pptx_n_expose_de_parametre_brut(runtime: Runtime) -> None:
    """Garde n1, premiere moitie : pas de XML ni d'identifiant opaque en entree.

    Le controle porte sur les schemas **enregistres**, et non sur le source :
    un outil ajoute par un chemin detourne serait invisible a un grep et visible
    ici.
    """
    fautifs: list[str] = []
    for nom, schema in _schemas_pptx(runtime).items():
        for sous in _sous_schemas(schema):
            for parametre in (sous.get("properties") or {}):
                if parametre.lower() in PARAMETRES_INTERDITS:
                    fautifs.append(f"{nom}.{parametre}")
    assert not fautifs, (
        "ces parametres laisseraient un agent fournir du XML ou un identifiant "
        f"qu'aucune source n'a donne -> {sorted(set(fautifs))}"
    )


def test_aucun_outil_pptx_n_accepte_de_dictionnaire_libre(runtime: Runtime) -> None:
    """Garde n1, seconde moitie : la compacite ne se paie pas en refus perdus.

    Un outil a operation nommee est legitime -- c'est meme la bonne reponse au
    cout de contexte. Ce qui ne l'est pas, c'est d'obtenir sa compacite en
    retirant le schema : un `dict[str, Any]` rend le meilleur score aux deux
    compteurs (outils **et** caracteres) en supprimant toutes les verifications
    d'avant-appel. C'est le gain qui coute le plus cher.

    Un objet est donc acceptable s'il decrit ce qu'il accepte : `properties`,
    ou un `oneOf`/`$ref` qui le fera. Un objet muet, non.
    """
    fautifs: list[str] = []
    for nom, schema in _schemas_pptx(runtime).items():
        for sous in _sous_schemas(schema):
            if sous.get("additionalProperties") is True:
                fautifs.append(f"{nom} : additionalProperties=true")
            if sous.get("type") != "object":
                continue
            contraint = any(
                cle in sous for cle in ("properties", "oneOf", "anyOf", "allOf", "$ref")
            )
            if not contraint:
                fautifs.append(f"{nom} : objet sans schema")
    assert not fautifs, (
        "un parametre qui accepte n'importe quelle structure fait tomber tous les "
        f"refus du module -> {sorted(set(fautifs))}"
    )


# ------------------------------------------- garde n2 : le catalogue et sa provenance

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def test_toute_construction_du_catalogue_porte_son_fichier_de_reference() -> None:
    """Garde n2 : un geste capture nomme le fichier dont il a ete extrait.

    Le catalogue est livre **vide**, et ce test passe donc aujourd'hui sans rien
    garder. Ce n'est pas une faiblesse : c'est le seul moment ou on peut ecrire
    la garde sans la calibrer sur une entree existante. La premiere entree
    ajoutee sans provenance echouera ici.
    """
    fautifs: list[str] = []
    for cle, construction in CATALOGUE_CONSTRUCTIONS.items():
        source = construction.source
        if not _SHA256.match(source.empreinte_source or ""):
            fautifs.append(f"{cle} : empreinte_source n'est pas un sha256")
        if not source.fichier_source:
            fautifs.append(f"{cle} : aucun fichier_source")
        if "/" in source.fichier_source or "\\" in source.fichier_source:
            fautifs.append(f"{cle} : fichier_source porte un chemin machine")
        if source.diapositive < 0:
            fautifs.append(f"{cle} : diapositive negative")
        if not construction.rendu.strip():
            fautifs.append(f"{cle} : aucune phrase de rendu")
        if construction.relations:
            fautifs.append(f"{cle} : emporte une relation ({construction.relations})")
    assert not fautifs, (
        "une entree de catalogue sans provenance re-verifiable est un identifiant "
        f"ecrit de memoire -> {fautifs}"
    )


def test_toute_transition_du_catalogue_est_ecrivable_de_plein_droit() -> None:
    """La borne de l'exception ECMA-376, appliquee au catalogue.

    C'est le critere de livraison pose avec l'exception : elle vaut pour un
    element dont le nom, le type et le domaine des attributs sont lisibles dans
    ECMA-376, et **jamais** pour une extension. Une entree `p14:flash` ajoutee
    plus tard echouerait ici, ce qui est exactement l'effet recherche.
    """
    fautifs = [
        f"{cle} -> {t.element}"
        for cle, t in CATALOGUE_TRANSITIONS.items()
        if t.element is not None and not t.element.startswith(("p:", "a:"))
    ]
    assert not fautifs, (
        "une transition d'extension ne se construit pas, elle se copie -> " f"{fautifs}"
    )
    assert all(t.rendu.strip() for t in CATALOGUE_TRANSITIONS.values()), (
        "une entree qui ne se rend pas en clair ne peut pas etre validee, donc "
        "n'a pas sa place au catalogue"
    )


def test_les_espaces_d_extension_ne_sont_jamais_ecrivables() -> None:
    """La borne elle-meme, testee sur la regle plutot que sur ses usages."""
    for uri in provenance.EXTENSIONS_NON_ECRITES:
        assert not provenance.ecriture_autorisee(uri), (
            f"{uri} est un espace d'extension : ses elements se copient, "
            "ils ne se construisent pas"
        )
    assert provenance.ecriture_autorisee(
        "http://schemas.openxmlformats.org/presentationml/2006/main"
    ), "l'exception ECMA-376 doit rester ouverte, sans quoi le catalogue est vide"


def test_les_vitesses_sont_celles_du_schema() -> None:
    """Trois valeurs, lues dans `p:ST_TransitionSpeed`. Une quatrieme serait inventee."""
    assert VITESSES == ("slow", "med", "fast")


# ------------------------------------ garde n3 : integrite apres toute suite d'ecritures

#: Reserves tolerees, **nommees une par une**. Une reserve non listee fait
#: echouer le test : c'est ce qui empeche la liste de grossir sans qu'on le
#: decide. Aucune erreur n'est toleree, quelle qu'elle soit.
RESERVES_ATTENDUES: frozenset[str] = frozenset()


def _desordonner(source: Path, cible: Path) -> Path:
    """Deplace `p:bg` apres `p:spTree` dans la premiere diapositive.

    C'est le desordre exact qui traversait `office_verify` en rendant zero
    manquement, et que python-pptx relit sans broncher.
    """
    import shutil
    import zipfile

    from lxml import etree

    from aiw.office.ns import qn

    shutil.copy(source, cible)
    with zipfile.ZipFile(cible) as archive:
        parties = {nom: archive.read(nom) for nom in archive.namelist()}

    racine = etree.fromstring(parties["ppt/slides/slide1.xml"])
    csld = racine.find(qn("p:cSld"))
    fond = csld.find(qn("p:bg"))
    if fond is None:
        fond = etree.SubElement(csld, qn("p:bg"))
        proprietes = etree.SubElement(fond, qn("p:bgPr"))
        remplissage = etree.SubElement(proprietes, qn("a:solidFill"))
        etree.SubElement(remplissage, qn("a:schemeClr")).set("val", "accent1")
        etree.SubElement(proprietes, qn("a:effectLst"))
    csld.remove(fond)
    csld.append(fond)  # l'`append` naif : exactement le geste a interdire
    parties["ppt/slides/slide1.xml"] = etree.tostring(racine, xml_declaration=True)

    with zipfile.ZipFile(cible, "w", zipfile.ZIP_DEFLATED) as archive:
        for nom, octets in parties.items():
            archive.writestr(nom, octets)
    return cible


def test_un_ordre_presentationml_faux_est_une_erreur(tmp_path: Path) -> None:
    """**Le fait central du lot.**

    Avant l'ouverture de `_check_child_order` a PresentationML, ce fichier
    rendait **zero manquement** : le controle d'ordre s'enfermait dans les
    parties `/word/`. Le defaut n'etait visible nulle part ailleurs non plus --
    python-pptx relit un `p:bg` mal place sans broncher et rend la bonne couleur.
    Le seul temoin possible etait PowerPoint, qui repare en silence.

    Ce test echoue sur le code d'avant, et c'est ce qui le rend utile.
    """
    propre = tmp_path / "propre.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(propre))
    assert not [
        i
        for i in verify_file(propre).get("erreurs", [])
        if i.get("code") == "enfant_mal_place"
    ], "un fichier sain ne doit pas etre signale"

    casse = _desordonner(propre, tmp_path / "desordre.pptx")
    rapport = verify_file(casse, reopen=False)
    mal_places = [
        i for i in rapport.get("erreurs", []) if i.get("code") == "enfant_mal_place"
    ]
    assert mal_places, "un `p:bg` pose apres `p:spTree` doit etre une erreur"
    assert not rapport["conforme"]
    assert "cSld" in " ".join(i.get("message", "") for i in mal_places)


def test_le_desordre_reste_invisible_a_la_relecture(tmp_path: Path) -> None:
    """Pourquoi ce controle est le seul temoin possible.

    Si la relecture suffisait a reveler le defaut, le controle serait un luxe.
    Elle ne suffit pas : le fond mal place se relit exactement comme un fond
    bien place.
    """
    propre = tmp_path / "propre.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(propre))
    casse = _desordonner(propre, tmp_path / "desordre.pptx")

    relu = Presentation(str(casse))
    assert relu.slides[0].background.fill.type is not None, (
        "python-pptx relit le fond sans rien signaler : c'est bien pourquoi le "
        "controle d'ordre est necessaire"
    )


# ------------------------------------- l'apercu rend autre chose que du texte


def test_un_fond_produit_une_ligne_d_apercu() -> None:
    """Sans cela, poser un fond afficherait « Aucune modification visible ».

    C'est le defaut que le §8.1 designe comme redhibitoire : la moitie des
    gestes de ce lot se valideraient sans etre lus.
    """
    from aiw.controllers.powerpoint import _deck_lines

    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    avant = _deck_lines(presentation)

    diapositive.background.fill.solid()
    diapositive.background.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
    apres = _deck_lines(presentation)

    assert apres != avant, "poser un fond doit se voir dans l'apercu"
    ajoutees = [ligne for ligne in apres if ligne not in avant]
    assert any("fond" in ligne for ligne in ajoutees)


def test_une_couleur_de_theme_est_rendue_par_son_role() -> None:
    """Jamais par l'hexadecimal qu'Office en tire.

    La passerelle ne sait pas calculer ce qu'une nuance produit ; afficher une
    valeur hexadecimale laisserait croire qu'elle la connait.
    """
    from aiw.controllers.powerpoint import _deck_lines

    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    diapositive.background.fill.solid()
    diapositive.background.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_2

    ligne = next(ligne for ligne in _deck_lines(presentation) if "fond" in ligne)
    assert "theme:accent2" in ligne
    assert "#" not in ligne, "une couleur de theme ne se rend pas en hexadecimal"


def test_un_champ_ne_se_lit_pas_comme_du_texte() -> None:
    """Un « 4 » ecrit en dur et un vrai champ doivent etre discernables.

    `text_frame.text` rend la valeur **en cache** d'un `a:fld` : les deux
    s'affichaient « 4 » dans la fenetre, ce qui vidait de son controle la regle
    « le numero s'ecrit avec le champ, jamais en clair ».
    """
    from lxml import etree

    from aiw.controllers.powerpoint import _deck_lines
    from aiw.office.ns import qn

    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[5])
    cadre = diapositive.shapes.title.text_frame
    paragraphe = cadre._txBody.find(qn("a:p"))

    champ = etree.SubElement(paragraphe, qn("a:fld"))
    champ.set("id", "{11111111-2222-3333-4444-555555555555}")
    champ.set("type", "slidenum")
    etree.SubElement(champ, qn("a:t")).text = "4"

    lignes = _deck_lines(presentation)
    assert any("{champ:slidenum}" in ligne for ligne in lignes)
    assert not any(ligne.endswith("] 4") for ligne in lignes), (
        "la valeur en cache d'un champ ne doit pas se lire comme du texte litteral"
    )


def test_la_taille_de_diapositive_figure_dans_l_apercu() -> None:
    """Un passage de 4/3 en 16/9 ne change aucun texte, et doit se voir."""
    from aiw.controllers.powerpoint import _deck_lines

    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[6])
    avant = _deck_lines(presentation)
    presentation.slide_width = Emu(12192000)
    assert _deck_lines(presentation) != avant


def test_une_presentation_ecrite_reste_conforme(tmp_path: Path) -> None:
    """Garde n3 : ce que la passerelle ecrit, `office_verify` le relit sans erreur.

    Un document OOXML incoherent ne leve aucune erreur a l'ecriture -- c'est
    l'application qui supprime en silence a l'ouverture. Ce test est le seul
    endroit ou ce defaut peut etre attrape avant l'utilisateur.
    """
    cible = tmp_path / "essai.pptx"
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[1])
    diapositive.shapes.title.text = "Trois leviers"
    presentation.save(str(cible))

    rapport = verify_file(cible)
    erreurs = [i for i in rapport.get("manquements", []) if i.get("gravite") == "erreur"]
    assert not erreurs, f"document non conforme : {erreurs}"

    reserves = {
        i.get("code")
        for i in rapport.get("manquements", [])
        if i.get("gravite") == "reserve"
    }
    inattendues = reserves - RESERVES_ATTENDUES
    assert not inattendues, (
        "reserves non declarees dans le test : une reserve qu'on ne nomme pas est "
        f"une reserve qu'on cessera de lire -> {sorted(inattendues)}"
    )


# ------------------------------------- critere de livraison : la portee de memorisation


class _ApercuFactice:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload


def test_la_memorisation_distingue_les_operations() -> None:
    """Critere de livraison, et non recommandation.

    Tant qu'un geste = un outil, le nom de l'outil distinguait les ecritures dans
    ce que l'utilisateur croyait accorder. Des que plusieurs gestes passent par un
    meme outil, une clef reduite au chemin ferait couvrir par « ne plus me
    demander pour ce fichier » aussi bien une correction de faute de frappe que la
    pose d'un fond de masque. L'autorisation s'elargirait **en silence**.
    """
    fond = _ApercuFactice({"path": "/w/deck.pptx", "operation": "fond", "params": {}})
    texte = _ApercuFactice({"path": "/w/deck.pptx", "operation": "set_text", "params": {}})
    assert document_session_key(fond) != document_session_key(texte), (
        "deux gestes de nature differente sur un meme fichier partagent la meme "
        "portee memorisee : l'autorisation s'elargit sans que rien ne le signale"
    )


def test_la_memorisation_tient_pour_un_geste_repete() -> None:
    """Le pendant : deleguer un geste repete sur un document doit rester possible."""
    a = _ApercuFactice({"path": "/w/deck.pptx", "operation": "set_text", "params": {"i": 1}})
    b = _ApercuFactice({"path": "/w/deck.pptx", "operation": "set_text", "params": {"i": 2}})
    assert document_session_key(a) == document_session_key(b)


def test_un_apercu_sans_operation_garde_le_chemin_seul() -> None:
    """Creation, copie, capture : ces gestes sont deja leur propre operation."""
    creation = _ApercuFactice({"path": "/w/neuf.pptx", "title": "Titre"})
    assert document_session_key(creation) == "/w/neuf.pptx"


def test_un_apercu_sans_chemin_n_est_pas_memorisable() -> None:
    assert document_session_key(_ApercuFactice({})) is None


@pytest.mark.parametrize("cle", sorted(CATALOGUE_TRANSITIONS))
def test_chaque_transition_se_rend_en_clair(cle: str) -> None:
    """Ce qui ne se rend pas ne se valide pas : c'est le critere qui exclut
    structurellement les trajectoires et le minutage complexe."""
    rendu = CATALOGUE_TRANSITIONS[cle].rendu
    assert rendu and "<" not in rendu and "spid" not in rendu
