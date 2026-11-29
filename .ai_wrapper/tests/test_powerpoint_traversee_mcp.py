"""**Chaque outil exposé, appelé par le chemin MCP réel, dans chacune de ses formes.**

Exigence de livraison née d'un defaut qu'aucun test ne voyait : `pptx_charte`,
livre au lot 2 et coche vert avec seize tests, **echouait a chaque appel MCP**.
`guarded()` recopie les parametres dans le journal d'audit, qui les serialise en
JSON ; un parametre pydantic ne l'est pas, `json.dumps` levait, et l'erreur
remontait **apres** que le travail avait ete fait. Les deux gestes consolides du
lot 3 sont nes avec le meme defaut : six appels sur six echouaient pendant que
101 tests passaient.

**Pourquoi rien ne le voyait.** Les autres tests appellent soit les modeles
(pydantic en direct), soit le controleur (en direct). Le defaut vit exactement
entre les deux, dans le decorateur qui les relie.

> Un etage qu'aucun test ne traverse est un etage dont on ne sait rien, quel que
> soit le nombre de tests des etages voisins.

D'ou la regle que ce fichier applique, et qui vaut pour tout lot a venir :

> **Chaque outil expose est appele au moins une fois par le chemin MCP reel,
> avec un parametre de chaque forme qu'il accepte.**

« Chaque forme » est la moitie qui compte : `pptx_op` accepte douze operations,
et n'en eprouver qu'une laisserait onze variantes non traversees. Le compte est
donc **verifie contre le catalogue** plutot qu'ecrit a la main, pour qu'une
operation ajoutee sans son appel fasse echouer la suite.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pptx.util import Inches

from aiw.approval.gate import DenyAllGate
from aiw.mcp_compat import ToolError
from aiw.runtime import Runtime
from aiw.server import build_server
from aiw.tools.powerpoint_models import VERS_LE_CONTROLEUR


def _png(chemin: Path) -> Path:
    """Un PNG 1x1 valide, ecrit sans dependance d'image."""
    chemin.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d494844520000000100000001080600000"
            "01f15c4890000000a49444154789c6300010000050001"
            "0d0a2db40000000049454e44ae426082"
        )
    )
    return chemin


@pytest.fixture
def deck(workspace: Path) -> Path:
    """Un deck a deux diapositives, dont une porte un titre et une image."""
    chemin = workspace / "traversee.pptx"
    presentation = Presentation()
    premiere = presentation.slides.add_slide(presentation.slide_layouts[1])
    premiere.shapes.title.text = "Titre temoin"
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(chemin))
    return chemin


@pytest.fixture
def source_figuree(workspace: Path) -> Path:
    """Un second document portant une image, source de `copier_figure`."""
    chemin = workspace / "source.pptx"
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    diapositive.shapes.add_picture(
        str(_png(workspace / "source.png")), Inches(1), Inches(1), Inches(1)
    )
    presentation.save(str(chemin))
    return chemin


async def _appeler(mcp: Any, nom: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Appelle l'outil comme un agent l'appelle, et rend sa charge utile."""
    resultat = await mcp.call_tool(nom, arguments)
    contenu = getattr(resultat, "content", None) or []
    assert contenu, f"{nom}({arguments}) n'a rien rendu"
    texte = getattr(contenu[0], "text", "")
    assert texte, f"{nom} a rendu un contenu vide"
    return json.loads(texte)


# --------------------------------------------------------------- pptx_inspect


@pytest.mark.parametrize(
    "niveau",
    ["structure", "mises_en_page", "contenu", "figures", "trames", "chapitres", "styles_globaux"],
)
async def test_pptx_inspect_repond_a_chaque_niveau(
    runtime: Runtime, deck: Path, niveau: str
) -> None:
    charge = await _appeler(
        build_server(runtime), "pptx_inspect", {"path": deck.name, "niveau": {"niveau": niveau}}
    )
    assert charge["path"] == deck.name


async def test_pptx_inspect_couvre_tout_son_catalogue() -> None:
    """Les niveaux eprouves ci-dessus sont bien **tous** ceux que l'union declare.

    Sans ce controle, un cinquieme niveau ajoute plus tard passerait a travers :
    la parametrisation est ecrite a la main, et une liste ecrite a la main ne
    sait pas qu'elle est devenue incomplete.
    """
    from aiw.tools.powerpoint_models import NiveauDeLecture

    declares = {
        v.model_fields["niveau"].default
        for v in NiveauDeLecture.__args__[0].__args__  # type: ignore[attr-defined]
    }
    eprouves = {
        "structure", "mises_en_page", "contenu", "figures", "trames", "chapitres",
        "styles_globaux",
    }
    assert declares == eprouves, (
        f"niveaux declares mais non eprouves : {sorted(declares - eprouves)} ; "
        f"eprouves mais inconnus : {sorted(eprouves - declares)}"
    )


# -------------------------------------------------------------------- pptx_op


def _operations_a_eprouver(deck: str, source: str, image: str) -> dict[str, dict[str, Any]]:
    """Une charge valide par operation du catalogue.

    L'ordre compte : les operations qui changent les index passent en dernier,
    pour que les precedentes visent encore ce qu'elles croient viser.
    """
    return {
        # Le chapitre s'ouvre avant tout le reste : la regeneration des reperes
        # refuse un deck sans chapitre, et c'est le bon comportement.
        "poser_transition": {"slide_index": 0, "transition": "fondu", "vitesse": "lente"},
        "ouvrir_chapitre": {"slide_index": 0, "titre_du_chapitre": "Ouverture"},
        "regenerer_reperes": {},
        "poser_texte": {"slide_index": 0, "shape_index": 0, "text": "Nouveau"},
        "remplir_emplacement": {
            "slide_index": 0,
            "ph_idx": 1,
            "lines": [{"texte": "Puce", "niveau": 0}],
        },
        "ajouter_bloc_de_texte": {"slide_index": 1, "text": "Bloc"},
        "ecrire_notes": {"slide_index": 0, "text": "Note"},
        "remplacer_texte": {"search": "Nouveau", "replace": "Repris", "match_case": True},
        "ajouter_image": {"slide_index": 1, "image_path": image},
        "ajouter_tableau": {"slide_index": 1, "rows": [["a", "b"], ["c", "d"]]},
        "ajouter_diapositive": {"layout": 1, "title": "Ajoutee", "body": "Corps"},
        "deplacer_diapositive": {"slide_index": 0, "vers": 1},
        "supprimer_diapositive": {"slide_index": 0},
    }


async def test_le_plan_traverse_chacune_de_ses_operations(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    """Toutes les operations du plan, jouees pour de vrai, sur un document reel.

    Depuis le retrait de `pptx_op`, **le plan est l'unique voie d'ecriture** :
    c'est donc par lui qu'elles doivent toutes passer. Chacune est empilee et
    jouee separement, pour que l'echec designe l'operation fautive plutot qu'un
    plan entier.
    """
    mcp = build_server(runtime)
    image = _png(workspace / "figure.png").name
    charges = _operations_a_eprouver(deck.name, "", image)

    for operation, params in charges.items():
        ajout = await _appeler(
            mcp,
            "pptx_plan_add",
            {"path": deck.name, "etapes": [{"operation": operation, **params}]},
        )
        joue = await _appeler(mcp, "pptx_plan_run", {"plan_id": ajout["plan_id"]})
        assert joue.get("ok") is True, f"{operation} a rendu {joue}"
        assert joue["etapes"][0]["operation"] == VERS_LE_CONTROLEUR[operation], (
            f"{operation} a ete route vers {joue['etapes'][0]['operation']!r}"
        )


async def test_pptx_figure_op_traverse_ses_deux_gestes(
    runtime: Runtime, deck: Path, source_figuree: Path
) -> None:
    """Les deux gestes de paquet, qui ne passent **pas** par le plan.

    Ils ouvrent le `.pptx` comme une archive pour y deposer des parties liees ;
    le plan, lui, enchaine des operations sur une presentation chargee en
    memoire. Les melanger obligerait a les reordonner, et le plan garantit
    l'ordre -- d'ou un outil a part plutot qu'une exception dans le plan.
    """
    mcp = build_server(runtime)
    charges = {
        "ajouter_graphique": {
            "slide_index": 1,
            "categories": ["x", "y"],
            "series": [{"nom": "S", "valeurs": [1.0, 2.0]}],
        },
        "copier_figure": {"slide_index": 1, "source": source_figuree.name, "figure": 0},
    }
    for operation, params in charges.items():
        charge = await _appeler(
            mcp,
            "pptx_figure_op",
            {"path": deck.name, "operation": {"operation": operation, **params}},
        )
        assert charge.get("ok") is True, f"{operation} a rendu {charge}"


async def test_les_operations_eprouvees_sont_bien_tout_le_catalogue() -> None:
    """Le garde-fou des deux tests precedents : leurs listes ne doivent rien omettre.

    **Les deux unions reunies** doivent couvrir exactement la table de
    correspondance. Une operation ajoutee a l'une sans charge d'epreuve ici
    ferait echouer ce test, et non passer les precedents en silence.
    """
    du_plan = set(_operations_a_eprouver("d", "s", "i"))
    de_paquet = {"ajouter_graphique", "copier_figure"}
    eprouvees = du_plan | de_paquet
    assert eprouvees == set(VERS_LE_CONTROLEUR), (
        f"operations non eprouvees : {sorted(set(VERS_LE_CONTROLEUR) - eprouvees)} ; "
        f"eprouvees mais inconnues : {sorted(eprouvees - set(VERS_LE_CONTROLEUR))}"
    )
    # Et les deux unions du code doivent dire la meme chose que ces deux listes.
    from aiw.tools.powerpoint_models import OperationDeFigure

    declarees_paquet = {
        v.model_fields["operation"].default
        for v in OperationDeFigure.__args__[0].__args__  # type: ignore[attr-defined]
    }
    assert declarees_paquet == de_paquet


# ---------------------------------------------------------------- pptx_charte


async def test_pptx_charte_traverse_ses_quatre_operations(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    """Les gestes de charte -- les trois premiers n'avaient jamais fonctionne.

    Ce test est la raison d'etre du fichier : il aurait echoue tout au long du
    lot 2, ou seize tests verts affirmaient le contraire.
    """
    mcp = build_server(runtime)
    logo = _png(workspace / "logo.png").name
    charges = [
        {"operation": "fond", "role_de_theme": "accent1"},
        {
            "operation": "logo",
            "image_path": logo,
            "texte_de_remplacement": "Logo de la maison",
            "largeur_pouces": 1.0,
            "deformation_acceptee": True,
        },
        {"operation": "emplacements", "etage": "mise_en_page", "pied": True, "numero": True},
        {"operation": "style_global", "cle": "assertion_evidence"},
    ]
    for params in charges:
        charge = await _appeler(mcp, "pptx_charte", {"path": deck.name, "params": params})
        assert charge.get("ok") is True, f"{params['operation']} a rendu {charge}"


# ------------------------------------------- les cinq outils a parametres simples


async def test_pptx_create_et_templates_traversent(runtime: Runtime, workspace: Path) -> None:
    mcp = build_server(runtime)
    charge = await _appeler(mcp, "pptx_create", {"path": "neuve.pptx", "title": "Titre"})
    assert charge.get("ok") is True
    catalogue = await _appeler(mcp, "pptx_templates", {})
    assert "modeles" in catalogue


async def test_le_cycle_de_modele_traverse(runtime: Runtime, deck: Path) -> None:
    """Capture puis creation : deux outils, et le second consomme le premier."""
    mcp = build_server(runtime)
    capture = await _appeler(
        mcp, "pptx_template_capture", {"source": deck.name, "nom": "maison"}
    )
    assert capture.get("ok") is True
    creation = await _appeler(
        mcp,
        "pptx_create_from_template",
        {"path": "depuis_modele.pptx", "modele": "maison", "titre": "Ouverture"},
    )
    assert creation.get("ok") is True


async def test_pptx_figure_extract_traverse(
    runtime: Runtime, source_figuree: Path, workspace: Path
) -> None:
    mcp = build_server(runtime)
    charge = await _appeler(
        mcp, "pptx_figure_extract", {"path": source_figuree.name, "figures": [0], "dossier": "."}
    )
    assert charge.get("ok") is True


# ------------------------------------------------------------------ le plan


async def test_le_plan_traverse_ses_trois_outils(runtime: Runtime, deck: Path) -> None:
    """`add` puis `show` puis `run`, par le chemin MCP, sur un document reel."""
    mcp = build_server(runtime)
    ajout = await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [
                {"operation": "ecrire_notes", "slide_index": 0, "text": "Note"},
                {"operation": "ajouter_diapositive", "layout": 1, "title": "Ajoutee"},
            ],
        },
    )
    plan_id = ajout["plan_id"]
    assert ajout["etapes"] == 2

    vue = await _appeler(mcp, "pptx_plan_show", {"plan_id": plan_id})
    assert vue["total"] == 2

    joue = await _appeler(mcp, "pptx_plan_run", {"plan_id": plan_id})
    assert joue["ok"] is True
    assert len(joue["etapes"]) == 2


async def test_plan_add_n_ecrit_rien(runtime: Runtime, deck: Path) -> None:
    """L'empilement ne touche pas au fichier -- c'est la moitie de sa raison d'etre."""
    mcp = build_server(runtime)
    avant = deck.read_bytes()
    await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [{"operation": "supprimer_diapositive", "slide_index": 0}],
        },
    )
    assert deck.read_bytes() == avant, "pptx_plan_add a modifie le fichier"


async def test_plan_show_rend_l_effet_et_non_la_liste_des_appels(
    runtime: Runtime, deck: Path
) -> None:
    """**L'exigence qui fait la valeur du plan.**

    `show` remplace les quinze fenetres : ce qu'on y lit est tout ce que
    l'utilisateur verra du travail. « operation set_text sur la diapositive 0 »
    ne vaut rien ; ce qu'il faut est ce que l'etape **change**.
    """
    mcp = build_server(runtime)
    ajout = await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [
                {
                    "operation": "poser_texte",
                    "slide_index": 0,
                    "shape_index": 0,
                    "text": "Intitule remplace",
                }
            ],
        },
    )
    vue = await _appeler(mcp, "pptx_plan_show", {"plan_id": ajout["plan_id"]})
    etape = vue["etapes"][0]
    assert etape["effet"], "l'etape ne rend aucun effet"
    # Le texte pose ET le texte remplace doivent apparaitre : c'est la
    # difference entre « ce que ca fait » et « ce qu'on a demande ».
    lisible = etape["effet"] + json.dumps(etape.get("details", []), ensure_ascii=False)
    assert "Intitule remplace" in lisible
    assert "Titre temoin" in lisible, (
        "l'effet ne montre pas ce qui est remplace : c'est une liste d'appels, "
        "pas un effet"
    )


async def test_une_etape_fautive_est_refusee_a_l_empilement(
    runtime: Runtime, deck: Path
) -> None:
    """Refusee a `add`, pas a mi-parcours : le plan est simule des l'empilement."""
    mcp = build_server(runtime)
    with pytest.raises(Exception) as refus:
        await mcp.call_tool(
            "pptx_plan_add",
            {
                "path": deck.name,
                "etapes": [{"operation": "supprimer_diapositive", "slide_index": 99}],
            },
        )
    assert "99" in str(refus.value) or "hors limites" in str(refus.value)


async def test_un_plan_qui_echoue_en_cours_n_ecrit_rien(
    runtime: Runtime, deck: Path
) -> None:
    """**Tout ou rien** -- la divergence assumee avec l'ancien `map_plan_run`
    (retire depuis, to_do_map_refonte.md §7 lot 6).

    Un plan a moitie joue laisserait le document de l'utilisateur a moitie
    modifie, alors que l'apercu qu'il a valide en decrivait la totalite.
    Appliquer la moitie de ce qui a ete approuve est pire que de ne rien
    appliquer.

    On construit un plan valide a l'empilement, puis on le rend fautif en
    retirant une diapositive entre-temps : la seconde etape vise alors le vide.
    """
    mcp = build_server(runtime)
    controleur = runtime.powerpoint()
    ajout = await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [
                {"operation": "ecrire_notes", "slide_index": 0, "text": "Premiere"},
                {"operation": "ecrire_notes", "slide_index": 1, "text": "Seconde"},
            ],
        },
    )
    # On retire la diapositive 1 : la seconde etape du plan devient invalide.
    apercu = controleur.preview_edit(deck.name, "delete_slide", {"slide_index": 1})
    controleur.apply_edit(apercu)
    temoin = deck.read_bytes()

    # `ToolError` est ce que `guarded()` rend a l'agent : c'est donc l'erreur
    # que le plan doit produire, et non une exception interne qui aurait
    # traverse la plomberie sans etre convertie.
    with pytest.raises(ToolError):
        await mcp.call_tool("pptx_plan_run", {"plan_id": ajout["plan_id"]})
    assert deck.read_bytes() == temoin, (
        "le plan a ecrit alors qu'une de ses etapes a echoue : la garantie "
        "« tout ou rien » n'est pas tenue"
    )


async def test_un_plan_joue_ne_se_rejoue_pas(runtime: Runtime, deck: Path) -> None:
    """Rejouer appliquerait les etapes une seconde fois, en silence."""
    mcp = build_server(runtime)
    ajout = await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [{"operation": "ajouter_diapositive", "layout": 1, "title": "Une"}],
        },
    )
    await _appeler(mcp, "pptx_plan_run", {"plan_id": ajout["plan_id"]})
    with pytest.raises(Exception) as refus:
        await mcp.call_tool("pptx_plan_run", {"plan_id": ajout["plan_id"]})
    assert "deja" in str(refus.value).lower()


class _GateQuiExpire(DenyAllGate):
    """La fenetre s'affiche et personne ne repond."""

    async def request(self, req):  # type: ignore[no-untyped-def]
        from aiw.approval.types import ApprovalDecision

        return ApprovalDecision(approved=False, backend="timeout", expire=True)


@pytest.mark.parametrize(
    ("gate", "code", "garde"),
    [(DenyAllGate(), "approval_denied", False), (_GateQuiExpire(), "approval_expired", True)],
    ids=["refus_explicite", "expiration"],
)
async def test_un_refus_retire_le_plan_une_expiration_le_garde(
    runtime: Runtime, deck: Path, gate, code: str, garde: bool
) -> None:
    """L'utilisateur qui refuse a vu le plan et l'a ecarte ; celui qui n'a pas
    repondu n'a rien decide."""
    mcp = build_server(runtime)
    ajout = await _appeler(
        mcp,
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [{"operation": "ajouter_diapositive", "layout": 1, "title": "Une"}],
        },
    )
    runtime.gate = gate
    with pytest.raises(Exception, match=code):
        await mcp.call_tool("pptx_plan_run", {"plan_id": ajout["plan_id"]})
    assert (ajout["plan_id"] in runtime.powerpoint().plans.identifiants) is garde


# ------------------------------------- le controle qui rend la regle exhaustive


async def test_aucun_outil_pptx_n_echappe_a_la_traversee(runtime: Runtime) -> None:
    """**Tout outil `pptx_*` expose doit etre traverse par ce fichier.**

    C'est ce qui transforme l'exigence de livraison en echec de CI plutot qu'en
    intention. Un outil ajoute sans son appel MCP fait echouer ce test en le
    nommant -- et non le lot suivant, six mois plus tard, sur un document reel.
    """
    outils = await build_server(runtime).list_tools()
    exposes = {o.name for o in outils if o.name.startswith("pptx_")}
    source = Path(__file__).read_text(encoding="utf-8")
    # Un outil est « traverse » s'il apparait comme premier argument d'un appel.
    traverses = {nom for nom in exposes if f'"{nom}"' in source}
    assert traverses == exposes, (
        f"outil(s) expose(s) mais jamais appele(s) par le chemin MCP : "
        f"{sorted(exposes - traverses)}"
    )
    # Garde-fou sur la garde : un releve vide passerait sans rien comparer.
    assert len(exposes) >= 5, f"{len(exposes)} outils releves : le filtre ne voit plus rien."
