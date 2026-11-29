"""La documentation de la passerelle : une source, deux chemins, trois prompts courts.

Ce que ces tests tiennent :

- chaque documentation du catalogue existe, et l'outil `docs` rend **le meme
  texte** que la Resource -- sans quoi deux clients liraient deux regles ;
- l'outil repond sans dossier autorise : la documentation se lit avant qu'un
  perimetre soit choisi ;
- les trois fichiers d'agent restent un **socle** : ils nomment chaque
  documentation et le chemin de repli, et ne regrossissent pas. Un prompt qui
  redecrit une famille est une seconde version, qui divergera ;
- chaque outil expose est documente quelque part : un outil qu'aucune
  documentation ne nomme ne sera jamais appele a bon escient.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw import resources
from aiw.config import Config
from aiw.runtime import Runtime
from aiw.server import build_server

RACINE = Path(aiw.__file__).resolve().parents[3]
PROMPTS = {
    "CLAUDE.md": "mcp__aiw__docs",
    "AGENTS.md": "aiw_docs",
    ".github/copilot-instructions.md": "`docs`",
}

#: Au-dela, un prompt recommence a porter le detail d'une famille.
PLAFOND_DE_LIGNES = 200


async def _appeler(runtime: Runtime, **arguments: Any) -> dict[str, Any]:
    resultat = await build_server(runtime).call_tool("docs", arguments)
    contenu = getattr(resultat, "content", None) or resultat[0]  # type: ignore[index]
    return json.loads(contenu[0].text)


def test_chaque_documentation_du_catalogue_existe() -> None:
    for slug in resources.SLUGS:
        texte = resources.contenu(slug)
        assert texte.startswith("# "), f"{slug}.md doit s'ouvrir sur un titre"
        assert len(texte) > 500, f"{slug}.md est presque vide"
    fichiers = {p.stem for p in resources.DOSSIER.glob("*.md")}
    assert fichiers == set(resources.SLUGS), "un document hors catalogue, ou l'inverse"


def test_le_paquet_declare_ses_documentations() -> None:
    """Sans `package-data`, une installation non editable perdrait la doc."""
    pyproject = (RACINE / ".ai_wrapper" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'aiw = ["docs/*.md"]' in pyproject


async def test_le_sommaire_liste_toutes_les_documentations(runtime: Runtime) -> None:
    sommaire = await _appeler(runtime)
    assert [d["famille"] for d in sommaire["documentations"]] == list(resources.SLUGS)
    assert all(d["role"] for d in sommaire["documentations"])


async def test_l_outil_rend_le_meme_texte_que_la_resource(runtime: Runtime) -> None:
    serveur = build_server(runtime)
    for slug in ("excel", "powerpoint", "validation"):
        lu = await serveur.read_resource(f"aiw://docs/{slug}")
        texte_resource = next(iter(lu)).content  # type: ignore[union-attr]
        rendu = await _appeler(runtime, famille=slug)
        assert rendu["contenu"] == texte_resource


async def test_une_partie_rend_une_seule_section(runtime: Runtime) -> None:
    rendu = await _appeler(runtime, famille="powerpoint", partie="charte")
    assert rendu["contenu"].startswith("## La charte se pose sur le masque")
    assert "## Les trames" not in rendu["contenu"]
    assert "La charte se pose sur le masque, pas sur trente diapositives" in rendu["sections"]


async def test_la_recherche_de_partie_ignore_accents_et_casse(runtime: Runtime) -> None:
    rendu = await _appeler(runtime, famille="navigateur", partie="CONTROLE DELEGUE")
    assert "Le contrôle délégué" in rendu["contenu"].splitlines()[0]


async def test_une_partie_inconnue_liste_les_sections(runtime: Runtime) -> None:
    with pytest.raises(Exception, match="Sections disponibles") as refus:
        await build_server(runtime).call_tool(
            "docs", {"famille": "excel", "partie": "inexistante"}
        )
    assert "doc_error" in str(refus.value)


async def test_une_famille_inconnue_est_refusee_par_le_schema(runtime: Runtime) -> None:
    with pytest.raises(Exception, match="astrologie|famille"):
        await build_server(runtime).call_tool("docs", {"famille": "astrologie"})


async def test_la_documentation_se_lit_sans_dossier_autorise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "aiw-home" / "config.json"))
    runtime = Runtime(config=Config())
    assert not runtime.workspace_selected
    rendu = await _appeler(runtime, famille="perimetre")
    assert "workspace_select" in rendu["contenu"]


@pytest.mark.parametrize(("fichier", "outil"), list(PROMPTS.items()))
def test_chaque_prompt_est_un_socle_qui_renvoie_a_la_documentation(
    fichier: str, outil: str
) -> None:
    texte = (RACINE / fichier).read_text(encoding="utf-8")
    assert len(texte.splitlines()) <= PLAFOND_DE_LIGNES, (
        f"{fichier} depasse {PLAFOND_DE_LIGNES} lignes : le detail d'une famille "
        "s'ecrit dans .ai_wrapper/src/aiw/docs/, pas dans un prompt."
    )
    assert "aiw://docs/" in texte, "le chemin par Resource doit etre dit"
    assert outil in texte, f"le repli par l'outil ({outil}) doit etre dit"
    for slug in resources.SLUGS:
        assert f"`{slug}`" in texte, f"{fichier} ne nomme pas la documentation `{slug}`"


def test_les_trois_prompts_portent_les_memes_sections() -> None:
    """Parite : ils divergent par le prefixe et les hooks, pas par le plan."""
    plans = {}
    for fichier in PROMPTS:
        texte = (RACINE / fichier).read_text(encoding="utf-8")
        plans[fichier] = [
            ligne for ligne in texte.splitlines()
            if ligne.startswith("## ") and ligne != "## Développer ce dépôt"
        ]
    references = plans["CLAUDE.md"]
    for fichier, plan in plans.items():
        assert plan == references, f"{fichier} : {plan} au lieu de {references}"


async def test_chaque_outil_expose_est_documente(runtime: Runtime) -> None:
    """Un outil qu'aucune documentation ne nomme ne sera pas appele a bon escient."""
    documentation = "\n".join(resources.contenu(slug) for slug in resources.SLUGS)
    exposes = {t.name for t in await build_server(runtime).list_tools()}
    absents = sorted(
        nom for nom in exposes if not re.search(rf"\b{re.escape(nom)}\b", documentation)
    )
    assert not absents, f"outils exposes sans documentation : {absents}"
