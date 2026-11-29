"""Lecture de fichiers texte : pagination et fichiers lourds.

Le decoupage en blocs est ce qui permet de lire un gros fichier sans le charger
en memoire. Les tests forcent une taille de bloc minuscule pour que les cas de
bordure -- caractere multi-octets a cheval sur deux blocs, fenetre commencant au
milieu d'un bloc -- soient reellement exerces sans ecrire un fichier de 300 Ko.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.runtime import Runtime
from aiw.server import build_server
from aiw.tools import workspace_tools
from aiw.tools.workspace_tools import _read_text_window


@pytest.fixture
def petits_blocs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace_tools, "_CHUNK_BYTES", 3)


def test_fenetre_complete(workspace: Path) -> None:
    cible = workspace / "notes.txt"
    texte, total, binaire = _read_text_window(cible, 0, 40000)
    assert (texte, total, binaire) == ("bonjour", 7, False)


def test_pagination_reconstitue_le_texte(workspace: Path, petits_blocs: None) -> None:
    attendu = "".join(f"ligne {i}\n" for i in range(200))
    cible = workspace / "gros.txt"
    # `newline="\n"` : sans lui, Windows ecrit "\r\n" et le fichier compte un
    # caractere de plus par ligne que le texte attendu. Le test comparerait alors
    # la pagination a un texte que le fichier ne contient pas.
    cible.write_text(attendu, encoding="utf-8", newline="\n")

    morceaux: list[str] = []
    offset = 0
    while True:
        texte, total, _ = _read_text_window(cible, offset, 17)
        assert total == len(attendu)  # exact des le premier appel
        if not texte:
            break
        morceaux.append(texte)
        offset += len(texte)

    assert "".join(morceaux) == attendu


def test_caractere_multioctet_a_cheval_sur_deux_blocs(
    workspace: Path, petits_blocs: None
) -> None:
    """Chaque caractere fait 2 octets et le bloc en fait 3 : aucun n'est aligne."""
    attendu = "éàüéàüéàü"
    cible = workspace / "accents.txt"
    cible.write_text(attendu, encoding="utf-8")

    texte, total, _ = _read_text_window(cible, 0, 40000)
    assert texte == attendu
    assert total == len(attendu)  # caracteres, pas octets

    milieu, _, _ = _read_text_window(cible, 3, 3)
    assert milieu == attendu[3:6]


def test_offset_au_dela_de_la_fin(workspace: Path) -> None:
    texte, total, _ = _read_text_window(workspace / "notes.txt", 99, 40000)
    assert texte == ""
    assert total == 7


def test_binaire_signale(workspace: Path) -> None:
    cible = workspace / "image.bin"
    cible.write_bytes(b"\x89PNG\x00\x00suite")
    texte, total, binaire = _read_text_window(cible, 0, 40000)
    assert binaire is True
    assert (texte, total) == ("", 0)


async def test_l_outil_expose_offset(runtime: Runtime) -> None:
    """Sans ce parametre expose dans le schema, l'agent ne peut pas paginer."""
    server = build_server(runtime)
    outil = next(t for t in await server.list_tools() if t.name == "workspace_read_text")
    # Le SDK MCP 2.0 a renomme `inputSchema` en `input_schema`. Le paquet supporte
    # les deux generations (voir `aiw.mcp_compat`) : le test aussi.
    schema = getattr(outil, "input_schema", None)
    if schema is None:
        schema = outil.inputSchema
    proprietes = schema["properties"]
    assert "offset" in proprietes
    assert proprietes["offset"].get("default") == 0
    assert "next_offset" in (outil.description or "")
