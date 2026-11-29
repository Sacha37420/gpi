"""`office_image_op` : la source ne bouge pas, et l'apercu dit ce que ca coute.

Deux garanties portent ce module, et les tests d'ici ne verifient presque rien
d'autre :

1. **le fichier source n'est jamais modifie.** Un rognage est irreversible et
   une image est souvent la seule copie que l'utilisateur possede : ecrire en
   place transformerait une erreur de cadrage en perte de donnee ;
2. **l'apercu annonce les pertes.** Transparence aplatie, pourcentage d'image
   ecarte, deformation : rien de tout cela ne leve d'erreur. Ce sont des
   resultats **valides et faux**, et l'apercu est la seule occasion de les
   refuser.

La traversee MCP est ici plutot que dans le fichier PowerPoint parce que l'outil
est transverse -- mais elle obeit a la meme regle : **un outil enregistre et
jamais appele est un outil dont on ne sait rien**, ce que `pptx_charte` a montre
au lot 2.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from aiw.errors import AiwError, DocumentError
from aiw.office import images as images_module
from aiw.runtime import Runtime
from aiw.server import build_server


@pytest.fixture
def photo(workspace: Path) -> Path:
    """Une image opaque 400x200 -- donc en 2:1, ni 16/9 ni 4/3."""
    chemin = workspace / "photo.png"
    Image.new("RGB", (400, 200), (30, 90, 160)).save(chemin)
    return chemin


@pytest.fixture
def transparente(workspace: Path) -> Path:
    chemin = workspace / "logo.png"
    Image.new("RGBA", (120, 120), (255, 0, 0, 128)).save(chemin)
    return chemin


@pytest.fixture
def ctrl(runtime: Runtime):
    return runtime.images()


def _ecrire(ctrl, operation: str, params: dict):
    apercu = ctrl.preview_image_op(operation, params)
    return apercu, ctrl.apply_image_op(apercu)


# --------------------------------------- 1. la source ne bouge jamais


def test_la_source_n_est_pas_modifiee(ctrl, photo: Path, workspace: Path) -> None:
    temoin = photo.read_bytes()
    _ecrire(
        ctrl,
        "cadrer",
        {"image_source": photo.name, "destination": "fond.png", "rapport": "16:9"},
    )
    assert photo.read_bytes() == temoin, "le fichier source a ete modifie"
    assert (workspace / "fond.png").exists()


def test_ecrire_sur_la_source_est_refuse(ctrl, photo: Path) -> None:
    """Le refus nomme la raison, il ne dit pas seulement « non »."""
    with pytest.raises(DocumentError) as refus:
        ctrl.preview_image_op(
            "convertir", {"image_source": photo.name, "destination": photo.name}
        )
    assert "n'ecrit jamais en place" in refus.value.message


def test_l_apercu_n_ecrit_rien(ctrl, photo: Path, workspace: Path) -> None:
    """La simulation passe par un tampon memoire, pas par un fichier temporaire.

    Poser des octets sur le disque pour un apercu que l'utilisateur n'a pas
    encore approuve serait deja une ecriture.
    """
    ctrl.preview_image_op(
        "convertir", {"image_source": photo.name, "destination": "sortie.jpg"}
    )
    assert not (workspace / "sortie.jpg").exists()


# ------------------------------------------- 2. l'apercu dit les pertes


def test_la_transparence_perdue_est_annoncee(ctrl, transparente: Path) -> None:
    apercu = ctrl.preview_image_op(
        "convertir", {"image_source": transparente.name, "destination": "plat.jpg"}
    )
    assert "transparence sera perdue" in apercu.body
    assert "compression avec perte" in apercu.body


def test_le_cadrage_dit_quel_pourcentage_il_ecarte(ctrl, photo: Path) -> None:
    """Une image 2:1 cadree en 16/9 perd une bande : le chiffre doit etre la."""
    apercu = ctrl.preview_image_op(
        "cadrer",
        {"image_source": photo.name, "destination": "fond.png", "rapport": "16:9"},
    )
    assert "% de l'image ecartee" in apercu.body
    assert "rognage **centre**" in apercu.body
    assert "emploie `rogner`" in apercu.body


def test_une_deformation_est_annoncee(ctrl, photo: Path) -> None:
    """Deux dimensions imposees deforment : c'est valide, et c'est faux."""
    apercu = ctrl.preview_image_op(
        "redimensionner",
        {
            "image_source": photo.name,
            "destination": "etiree.png",
            "largeur_px": 400,
            "hauteur_px": 400,
        },
    )
    assert "l'image est deformee" in apercu.body


def test_une_seule_dimension_conserve_le_rapport(ctrl, photo: Path, workspace: Path) -> None:
    """Le contre-exemple : sans lui, le test precedent passerait sur tout."""
    apercu, resultat = _ecrire(
        ctrl,
        "redimensionner",
        {"image_source": photo.name, "destination": "petite.png", "largeur_px": 200},
    )
    assert "deformee" not in apercu.body
    assert resultat["apres"] == {"largeur_px": 200, "hauteur_px": 100, "format": "PNG"}


def test_l_apercu_annonce_les_memes_dimensions_que_l_ecriture(
    ctrl, photo: Path
) -> None:
    """**Apercu et ecriture empruntent le meme chemin.**

    Une description calculee a cote de l'execution derive tot ou tard : c'est le
    defaut que `plan_show` a corrige au lot 3, et il se reproduirait ici sous
    une autre forme.
    """
    params = {"image_source": photo.name, "destination": "fond.png", "rapport": "4:3"}
    apercu = ctrl.preview_image_op("cadrer", params)
    resultat = ctrl.apply_image_op(apercu)
    annonce = f"{resultat['apres']['largeur_px']}x{resultat['apres']['hauteur_px']} px"
    assert annonce in dict(apercu.details)["Dimensions"]


# --------------------------------------------- les refus qui protegent


def test_un_format_de_sortie_qu_office_refuse_est_refuse_en_listant(
    ctrl, photo: Path
) -> None:
    """On ne propose pas un format qu'Office rejetterait, meme si Pillow sait l'ecrire.

    Le refus vient du **gardien de chemins**, donc plus tot que la table de
    formats de ce module -- et c'est mieux ainsi : il tombe avant qu'aucune
    image n'ait ete ouverte. Le test s'adosse au comportement reel plutot qu'a
    celui que j'avais suppose, et verifie ce qui compte : que le refus **liste
    les extensions acceptees** au lieu de dire seulement « non ».
    """
    with pytest.raises(AiwError) as refus:
        ctrl.preview_image_op(
            "convertir", {"image_source": photo.name, "destination": "sortie.webp"}
        )
    message = refus.value.message
    assert ".webp" in message
    assert ".png" in message, "le refus ne dit pas ce qui est accepte"


def test_la_table_de_formats_refuse_aussi_en_listant() -> None:
    """La seconde barriere, atteinte quand l'extension passe le gardien.

    Les deux existent, et ce n'est pas une redondance : le gardien borne ce que
    l'outil a le droit d'ecrire, la table borne ce qu'Office saura relire.
    """
    with pytest.raises(DocumentError) as refus:
        images_module.format_de_sortie(Path("sortie.psd"))
    assert "non prise en charge" in refus.value.message
    assert "png" in refus.value.message


def test_un_rognage_hors_de_l_image_est_refuse(ctrl, photo: Path) -> None:
    """Aucun pixel n'est invente : on refuse plutot que de completer."""
    with pytest.raises(DocumentError) as refus:
        ctrl.preview_image_op(
            "rogner",
            {
                "image_source": photo.name,
                "destination": "coupe.png",
                "largeur_px": 999,
                "hauteur_px": 100,
            },
        )
    assert "sort de l'image" in refus.value.message


def test_le_webp_est_lisible_meme_s_il_n_est_pas_ecrivable(
    ctrl, workspace: Path
) -> None:
    """C'est toute la raison d'etre de `convertir` : lire ce qu'Office refuse."""
    source = workspace / "moderne.webp"
    Image.new("RGB", (64, 32), (10, 10, 10)).save(source, "WEBP")
    _, resultat = _ecrire(
        ctrl,
        "convertir",
        {"image_source": source.name, "destination": "classique.png"},
    )
    assert resultat["avant"]["format"] == "WEBP"
    assert resultat["apres"]["format"] == "PNG"


def test_le_piege_emf_est_enonce_comme_une_limite() -> None:
    """**Non observe sur un EMF reel**, et le texte doit le dire.

    Les deux tables sont verifiables : Pillow n'a pas de lecteur EMF et mappe
    `.emf` sur `WMF` ; `ext_map` de python-pptx ignore EMF. C'est un
    **mecanisme etabli**, pas une observation -- aucun `.emf` n'etait
    disponible, et en fabriquer un ne prouverait rien sur ceux que produisent
    les applications.
    """
    assert "non observe sur un emf reel" in images_module.PIEGE_EMF.lower()
    from PIL import Image as PilImage

    PilImage.init()
    assert PilImage.EXTENSION[".emf"] == "WMF"
    assert "EMF" not in PilImage.OPEN


# ------------------------------------------------- la traversee MCP


async def test_office_image_op_traverse_chacune_de_ses_operations(
    runtime: Runtime, photo: Path
) -> None:
    """Les quatre operations, appelees **comme un agent les appelle**.

    Sans ce test, l'outil serait dans l'etat exact de `pptx_charte` au lot 2 :
    enregistre, jamais appele, et casse sans que rien ne le dise.
    """
    mcp = build_server(runtime)
    appels = [
        {"operation": "convertir", "image_source": photo.name, "destination": "a.jpg"},
        {
            "operation": "rogner",
            "image_source": photo.name,
            "destination": "b.png",
            "largeur_px": 100,
            "hauteur_px": 50,
        },
        {
            "operation": "redimensionner",
            "image_source": photo.name,
            "destination": "c.png",
            "largeur_px": 80,
        },
        {
            "operation": "cadrer",
            "image_source": photo.name,
            "destination": "d.png",
            "rapport": "4:3",
        },
    ]
    for arguments in appels:
        resultat = await mcp.call_tool("office_image_op", {"operation": arguments})
        contenu = getattr(resultat, "content", None) or []
        assert contenu, f"{arguments['operation']} n'a rien rendu"
        charge = json.loads(getattr(contenu[0], "text", "{}"))
        assert charge["ok"] is True
        assert charge["source_modifiee"] is False


async def test_les_operations_eprouvees_sont_tout_le_catalogue() -> None:
    """Une operation ajoutee sans son appel MCP fait echouer la suite."""
    from aiw.tools.image_tools import OperationDImage

    declarees = {
        v.model_fields["operation"].default
        for v in OperationDImage.__args__[0].__args__  # type: ignore[attr-defined]
    }
    assert declarees == {"convertir", "rogner", "redimensionner", "cadrer"}


async def test_l_outil_est_declare_dans_la_configuration() -> None:
    """L'oubli entre l'enregistrement et la declaration -- il a eu lieu ici.

    Un outil absent de `.vibe/config.toml` retombe sur « ask » **sans le dire**.
    """
    racine = Path(__file__).resolve().parents[2]
    for relatif in (".vibe/config.toml", ".ai_wrapper/scripts/templates/vibe-config.toml"):
        texte = (racine / relatif).read_text(encoding="utf-8")
        assert "[tools.aiw_office_image_op]" in texte, f"non declare dans {relatif}"
