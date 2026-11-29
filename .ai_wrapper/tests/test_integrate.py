"""`scripts/integrate.py` : poser la passerelle chez un tiers, et l'en retirer.

Ce que ces tests verrouillent tient en une phrase : **le fichier reste celui de
l'hote**. Une installation qui ecrase un `CLAUDE.md` existant, une mise a jour
qui efface un reglage ajuste a la main, une desinstallation qui emporte un
fichier modifie -- ce sont les trois facons de rendre l'outil inutilisable en
equipe, et elles ne se voient qu'une fois le mal fait.

La plupart des tests travaillent sur une **source factice** plutot que sur ce
depot-ci : c'est plus rapide, et surtout cela verifie la logique et non la forme
actuelle du depot. Un seul test part de la vraie source, pour controler ce que
la charge utile emporte et ce qu'elle laisse.

`integrate.py` ne peut pas etre lance depuis un agent -- la politique des
commandes le refuse par nom. Ces tests sont donc le seul moyen de le verifier
sans un depot d'essai et une session humaine.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CHARGE = Path(__file__).resolve().parents[1]


def _charger():
    chemin = CHARGE / "scripts" / "integrate.py"
    spec = importlib.util.spec_from_file_location("aiw_integrate", chemin)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["aiw_integrate"] = module
    spec.loader.exec_module(module)
    return module


integrate = _charger()


GABARIT_SETTINGS = {
    "enableAllProjectMcpServers": True,
    "enabledMcpjsonServers": ["aiw"],
    "permissions": {"deny": ["Bash"], "allow": ["mcp__aiw"]},
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "Bash|PowerShell|BashOutput|KillShell",
                "hooks": [{"type": "command", "command": '"python" "h/ai_wrapper_block_shell.py"'}],
            },
            {
                "matcher": "Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep",
                "hooks": [{"type": "command", "command": '"python" "h/ai_wrapper_confine_files.py"'}],
            },
        ]
    },
}

REGLES_CLAUDE = """\
# Instructions Claude Code — passerelle `aiw`

> Ce fichier est un modèle : à ne pas recopier tel quel.

## Ce qui est coupé

L'outil `Bash` est refusé.
"""


def _ecrire(chemin: Path, texte: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Une source factice : la structure, pas le volume."""
    racine = tmp_path / "source"
    _ecrire(racine / ".ai_wrapper" / "src" / "aiw" / "__init__.py", "")
    _ecrire(racine / ".ai_wrapper" / "to_do" / "notes.md", "notes internes\n")
    _ecrire(
        racine / ".ai_wrapper" / "scripts" / "templates" / "claude-settings.json",
        json.dumps(GABARIT_SETTINGS),
    )
    _ecrire(racine / ".ai_wrapper" / "scripts" / "extraits" / "readme.md", "## Passerelle aiw\n")
    _ecrire(racine / ".ai_wrapper" / "scripts" / "extraits" / "gitignore.txt", ".aiw/\n.aiw-backups/\n")
    _ecrire(racine / "CLAUDE.md", REGLES_CLAUDE)
    _ecrire(racine / "AGENTS.md", REGLES_CLAUDE)
    _ecrire(racine / ".github" / "copilot-instructions.md", REGLES_CLAUDE)
    _ecrire(racine / ".claude" / "hooks" / "ai_wrapper_block_shell.py", "# hook\n")
    _ecrire(racine / ".claude" / "hooks" / "ai_wrapper_confine_files.py", "# hook\n")

    monkeypatch.setattr(integrate, "SOURCE", racine)
    return racine


#: Un depot hote **qui a deja sa vie** : ses instructions, son README, son
#: .gitignore, et ses propres regles de permission. C'est le cas normal, et
#: c'est celui qu'un mecanisme a reperes a substituer ne couvrirait pas.
@pytest.fixture
def hote(tmp_path: Path) -> Path:
    racine = tmp_path / "hote"
    _ecrire(racine / "CLAUDE.md", "# Mon projet\n\nRegles maison a ne pas perdre.\n")
    _ecrire(racine / "README.md", "# Mon projet\n\nCe que fait ce depot.\n")
    _ecrire(racine / ".gitignore", "node_modules/\n*.log\n")
    _ecrire(
        racine / ".claude" / "settings.json",
        json.dumps({"permissions": {"deny": ["WebSearch"], "allow": ["Read"]}}),
    )
    return racine


def _lire(racine: Path, relatif: str) -> str:
    return (racine / relatif).read_text(encoding="utf-8")


def _manifeste(hote: Path) -> dict:
    return json.loads(_lire(hote, ".ai_wrapper.json"))


# --------------------------------------------------------------------- blocs


def test_le_contenu_de_l_hote_est_conserve(source: Path, hote: Path) -> None:
    """Le test qui compte : on ajoute une region, on ne remplace pas un fichier."""
    assert integrate.installer(hote, mise_a_jour=False) == 0

    claude = _lire(hote, "CLAUDE.md")
    assert "Regles maison a ne pas perdre." in claude
    assert "BEGIN ai_wrapper" in claude
    assert "L'outil `Bash` est refusé." in claude


def test_le_titre_et_la_note_de_modele_ne_sont_pas_injectes(source: Path, hote: Path) -> None:
    """Un second titre de niveau 1 et une consigne d'installation deja executee."""
    integrate.installer(hote, mise_a_jour=False)

    claude = _lire(hote, "CLAUDE.md")
    assert "# Instructions Claude Code" not in claude
    assert "Ce fichier est un modèle" not in claude
    assert claude.count("# Mon projet") == 1


def test_le_bloc_du_gitignore_est_pose_en_tete(source: Path, hote: Path) -> None:
    """Un `.gitignore` se lit de haut en bas ; l'hote attend les siennes d'abord."""
    integrate.installer(hote, mise_a_jour=False)

    lignes = _lire(hote, ".gitignore").splitlines()
    assert "BEGIN ai_wrapper" in lignes[0]
    assert "node_modules/" in lignes


def test_un_fichier_absent_chez_l_hote_recoit_le_bloc_seul(source: Path, hote: Path) -> None:
    (hote / "AGENTS.md").unlink(missing_ok=True)
    integrate.installer(hote, mise_a_jour=False)

    agents = _lire(hote, "AGENTS.md")
    assert agents.startswith("<!--")
    assert "BEGIN ai_wrapper" in agents


def test_reposer_le_bloc_est_idempotent(source: Path, hote: Path) -> None:
    """Deux installations de suite ne doivent pas empiler deux regions."""
    integrate.installer(hote, mise_a_jour=False)
    premier = _lire(hote, "CLAUDE.md")

    integrate.installer(hote, mise_a_jour=True)
    assert _lire(hote, "CLAUDE.md") == premier
    assert premier.count("BEGIN ai_wrapper") == 1


def test_les_sentinelles_se_retrouvent_apres_reformulation(source: Path) -> None:
    """Reformuler la note ne doit pas rendre les blocs deja poses invisibles.

    Sans ce controle, une simple reecriture de commentaire ferait empiler une
    seconde region chez tous les hotes, et la desinstallation n'en retirerait
    aucune. Seuls `BEGIN ai_wrapper` et `END ai_wrapper` sont contractuels.
    """
    bloc = integrate.Bloc("x.md", "y.md", "html", "fin")
    ancien = "avant\n\n<!-- BEGIN ai_wrapper : formule autrement -->\nvieux\n<!-- END ai_wrapper -->\n"

    assert integrate.extraire_bloc(ancien, bloc) == "vieux"
    refait = integrate.poser_bloc(ancien, bloc, "neuf")
    assert refait.count("BEGIN ai_wrapper") == 1
    assert "vieux" not in refait
    assert "avant" in refait


# ----------------------------------------------------------- ce qui est copie


def test_la_charge_utile_est_copiee_sans_les_notes_internes(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)

    assert (hote / ".ai_wrapper" / "src" / "aiw" / "__init__.py").is_file()
    assert (hote / ".ai_wrapper" / "scripts" / "templates" / "claude-settings.json").is_file()
    assert not (hote / ".ai_wrapper" / "to_do").exists()


def test_le_marqueur_d_installation_est_pose(source: Path, hote: Path) -> None:
    """C'est lui qui fait basculer les hooks en mode « installee »."""
    integrate.installer(hote, mise_a_jour=False)
    assert (hote / ".ai_wrapper" / ".installed").is_file()


def test_la_vraie_charge_utile_n_emporte_ni_venv_ni_caches(hote: Path) -> None:
    """Le seul test qui parte de ce depot-ci, pour ce qu'il est le seul a dire."""
    poses = integrate.copier_charge(hote)

    assert any(p.startswith(".ai_wrapper/src/aiw/") for p in poses)
    assert not any("/.venv/" in p or "__pycache__" in p for p in poses)
    assert not any(p.startswith(".ai_wrapper/to_do/") for p in poses)


def test_la_vraie_charge_utile_n_emporte_rien_de_non_suivi(hote: Path) -> None:
    """Un depot de travail porte des sorties d'essai ; l'hote n'en veut aucune.

    Elles ne se distinguaient de la charge utile par aucun motif de nom : c'est
    `git ls-files` qui tranche, et c'est ce que ce test verifie contre l'etat
    reel du depot, seul endroit ou la question se pose.
    """
    if shutil.which("git") is None:
        pytest.skip("git absent de cette machine")
    etat = subprocess.run(
        ["git", "-C", str(integrate.SOURCE), "status", "--porcelain", "-uall", "--", ".ai_wrapper"],
        capture_output=True,
        text=True,
        check=False,
    )
    if etat.returncode != 0:
        pytest.skip("source non versionnee")

    non_suivis = {ligne[3:] for ligne in etat.stdout.splitlines() if ligne.startswith("?? ")}
    assert not (set(integrate.copier_charge(hote)) & non_suivis)


@pytest.fixture
def source_git(source: Path) -> Path:
    """La meme source factice, mais versionnee. L'index suffit : pas de commit."""
    if shutil.which("git") is None:
        pytest.skip("git absent de cette machine")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    return source


def test_un_fichier_non_suivi_ne_part_pas_chez_l_hote(source_git: Path, hote: Path) -> None:
    _ecrire(source_git / ".ai_wrapper" / "tests" / "_scratch_essai.txt", "sortie d'essai\n")

    poses = integrate.copier_charge(hote)

    assert ".ai_wrapper/src/aiw/__init__.py" in poses
    assert not any("_scratch_essai" in p for p in poses)
    assert not (hote / ".ai_wrapper" / "tests" / "_scratch_essai.txt").exists()


def test_un_nom_accentue_suit_la_charge(source: Path, hote: Path) -> None:
    """Sous Windows, la sortie de git etait decodee en cp1252 : le chemin
    devenait illisible, le fichier n'etait pas copie, puis retire en orphelin."""
    if shutil.which("git") is None:
        pytest.skip("git absent de cette machine")
    _ecrire(source / ".ai_wrapper" / "prompts" / "création" / "étape.md", "contenu\n")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)

    poses = integrate.copier_charge(hote)

    assert ".ai_wrapper/prompts/création/étape.md" in poses
    assert (hote / ".ai_wrapper" / "prompts" / "création" / "étape.md").is_file()


def test_une_source_sans_git_retombe_sur_le_disque_et_le_dit(
    source: Path, hote: Path, capsys
) -> None:
    """Une archive decompressee reste installable -- avec la reserve annoncee."""
    _ecrire(source / ".ai_wrapper" / "tests" / "_scratch_essai.txt", "sortie d'essai\n")
    capsys.readouterr()

    poses = integrate.copier_charge(hote)

    assert any("_scratch_essai" in p for p in poses)
    assert "non suivis" in capsys.readouterr().out


# ------------------------------------------------------------------ les cles


def test_les_regles_de_l_hote_survivent_a_la_fusion(source: Path, hote: Path) -> None:
    """On ajoute des cles, on n'impose pas un fichier."""
    integrate.installer(hote, mise_a_jour=False)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "Read" in reglages["permissions"]["allow"]
    assert "WebSearch" in reglages["permissions"]["deny"]


def test_le_refus_du_terminal_est_pose_meme_sur_un_settings_existant(
    source: Path, hote: Path
) -> None:
    """Le cas qui echouait *ouvert* : `configure.py` seul n'aurait rien fait.

    Il ne cree que les fichiers absents -- chez un hote qui a deja son
    `settings.json`, la passerelle se serait installee sans aucune de ses
    regles, et rien ne l'aurait signale.
    """
    integrate.installer(hote, mise_a_jour=False)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "Bash" in reglages["permissions"]["deny"]
    matchers = {e["matcher"] for e in reglages["hooks"]["PreToolUse"]}
    assert len(matchers) == 2


def test_une_seconde_fusion_ne_duplique_rien(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)
    integrate.installer(hote, mise_a_jour=True)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert reglages["permissions"]["deny"].count("Bash") == 1
    assert len(reglages["hooks"]["PreToolUse"]) == 2
    assert reglages["enabledMcpjsonServers"].count("aiw") == 1


def test_le_serveur_mcp_est_active(source: Path, hote: Path) -> None:
    """Sans cette cle, l'agent tourne avec les hooks et sans un seul outil aiw.

    La panne echoue fermee, donc elle ne se voit pas : elle se lit comme « les
    outils aiw n'existent pas », et personne ne remonte de la a une cle absente
    d'un fichier que l'installeur venait d'ecrire.
    """
    integrate.installer(hote, mise_a_jour=False)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "aiw" in reglages["enabledMcpjsonServers"]


def test_l_activation_globale_n_est_pas_imposee_a_un_settings_existant(
    source: Path, hote: Path
) -> None:
    """Elle vaut pour TOUS les serveurs MCP du projet : pas a nous d'en decider."""
    integrate.installer(hote, mise_a_jour=False)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "enableAllProjectMcpServers" not in reglages
    assert "aiw" in reglages["enabledMcpjsonServers"]


def test_l_activation_globale_est_posee_dans_un_fichier_que_nous_creons(
    source: Path, hote: Path
) -> None:
    (hote / ".claude" / "settings.json").unlink()

    integrate.installer(hote, mise_a_jour=False)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert reglages["enableAllProjectMcpServers"] is True


# ------------------------------------------------------------------ manifeste


def test_le_manifeste_recense_les_trois_familles(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)

    manifeste = _manifeste(hote)
    assert manifeste["created"] and manifeste["blocks"] and manifeste["keys"]
    assert all("sha256" in e for e in manifeste["created"])
    assert {b["path"] for b in manifeste["blocks"]} >= {"CLAUDE.md", ".gitignore"}


def test_le_manifeste_vit_a_la_racine_pas_dans_la_charge(source: Path, hote: Path) -> None:
    """Range dans `.ai_wrapper/`, il mourrait avec ce qu'il sert a remplacer."""
    integrate.installer(hote, mise_a_jour=False)
    assert (hote / ".ai_wrapper.json").is_file()
    assert not (hote / ".ai_wrapper" / ".ai_wrapper.json").exists()


# --------------------------------------------------------------------- check


def test_check_passe_apres_installation(source: Path, hote: Path, capsys) -> None:
    integrate.installer(hote, mise_a_jour=False)
    capsys.readouterr()
    assert integrate.verifier(hote) == 0


def test_check_signale_un_fichier_modifie(source: Path, hote: Path, capsys) -> None:
    integrate.installer(hote, mise_a_jour=False)
    _ecrire(hote / ".claude" / "hooks" / "ai_wrapper_block_shell.py", "# touche\n")
    capsys.readouterr()

    assert integrate.verifier(hote) == 1
    assert "modifie" in capsys.readouterr().out


def test_check_signale_un_bloc_retire(source: Path, hote: Path, capsys) -> None:
    integrate.installer(hote, mise_a_jour=False)
    _ecrire(hote / "CLAUDE.md", "# Mon projet\n")
    capsys.readouterr()

    assert integrate.verifier(hote) == 1
    assert "bloc retire" in capsys.readouterr().out


def test_check_sans_installation(hote: Path) -> None:
    assert integrate.verifier(hote) == 1


# --------------------------------------------------------------------- update


def test_update_remplace_un_bloc_retouche_et_le_dit(source: Path, hote: Path, capsys) -> None:
    """Une retouche dans la region ne survit pas a la mise a jour.

    La region appartient a la passerelle ; la garder ferait tourner l'hote sur
    une ancienne version des regles. Le reste du fichier, lui, reste intact.
    """
    integrate.installer(hote, mise_a_jour=False)
    claude = _lire(hote, "CLAUDE.md")
    _ecrire(hote / "CLAUDE.md", claude.replace("L'outil `Bash` est refusé.", "Ajuste a la main."))
    capsys.readouterr()

    integrate.installer(hote, mise_a_jour=True)
    sortie = capsys.readouterr().out

    texte = _lire(hote, "CLAUDE.md")
    assert "Ajuste a la main." not in texte
    assert "L'outil `Bash` est refusé." in texte
    assert "Regles maison a ne pas perdre." in texte
    assert not (hote / "CLAUDE.md.neuf").exists()
    assert "remplace" in sortie
    assert integrate.verifier(hote) == 0


def test_update_remplace_un_fichier_retouche_et_le_dit(source: Path, hote: Path, capsys) -> None:
    """Toute la charge utile repart de la source, retouches comprises."""
    integrate.installer(hote, mise_a_jour=False)
    hook = hote / ".claude" / "hooks" / "ai_wrapper_block_shell.py"
    _ecrire(hook, "# retouche locale\n")
    capsys.readouterr()

    integrate.installer(hote, mise_a_jour=True)
    sortie = capsys.readouterr().out

    assert _lire(hote, ".claude/hooks/ai_wrapper_block_shell.py") == "# hook\n"
    assert ".claude/hooks/ai_wrapper_block_shell.py" in sortie
    assert "remplace" in sortie
    assert integrate.verifier(hote) == 0


def test_update_repose_un_fichier_absent(source: Path, hote: Path) -> None:
    """Le cas d'un clone qui n'a pas recu les hooks : la mise a jour les repose."""
    integrate.installer(hote, mise_a_jour=False)
    (hote / ".claude" / "hooks" / "ai_wrapper_confine_files.py").unlink()

    integrate.installer(hote, mise_a_jour=True)
    assert (hote / ".claude" / "hooks" / "ai_wrapper_confine_files.py").is_file()


def test_update_retire_un_fichier_disparu_de_la_source(source: Path, hote: Path) -> None:
    """La garantie qui manquait : une mise a jour ne fait pas qu'ajouter.

    Un module supprime en amont, un hook renomme, un prompt retire ne doivent
    pas survivre indefiniment chez l'hote. Sans cet elagage, `--update`
    n'accumulerait que du fichier.
    """
    integrate.installer(hote, mise_a_jour=False)
    orphelin = hote / ".ai_wrapper" / "src" / "aiw" / "__init__.py"
    assert orphelin.is_file()

    # La version suivante ne fournit plus ce fichier.
    (source / ".ai_wrapper" / "src" / "aiw" / "__init__.py").unlink()

    integrate.installer(hote, mise_a_jour=True)
    assert not orphelin.exists()
    # Et le manifeste ne le mentionne plus : il ne serait pas retire au retrait.
    assert all(e["path"] != ".ai_wrapper/src/aiw/__init__.py" for e in _manifeste(hote)["created"])


def test_update_retire_aussi_un_orphelin_retouche_et_le_dit(source: Path, hote: Path, capsys) -> None:
    """Disparu de la source : retire meme retouche, pour ne rien laisser d'une
    ancienne version. Le retrait est annonce comme tel."""
    integrate.installer(hote, mise_a_jour=False)
    orphelin = hote / ".ai_wrapper" / "src" / "aiw" / "__init__.py"
    _ecrire(orphelin, "# l'hote a mis quelque chose ici\n")
    (source / ".ai_wrapper" / "src" / "aiw" / "__init__.py").unlink()
    capsys.readouterr()

    integrate.installer(hote, mise_a_jour=True)
    assert not orphelin.exists()
    assert "retouche par l'hote" in capsys.readouterr().out


def test_update_elague_le_dossier_vide_d_un_orphelin(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)
    (source / ".ai_wrapper" / "src" / "aiw" / "__init__.py").unlink()
    (source / ".ai_wrapper" / "src" / "aiw").rmdir()

    integrate.installer(hote, mise_a_jour=True)
    assert not (hote / ".ai_wrapper" / "src" / "aiw").exists()


def test_update_ne_touche_pas_au_venv_de_l_hote(source: Path, hote: Path) -> None:
    """`.venv` n'a jamais ete au manifeste : il n'est jamais candidat a l'elagage."""
    integrate.installer(hote, mise_a_jour=False)
    venv = hote / ".ai_wrapper" / ".venv" / "marqueur"
    _ecrire(venv, "environnement de l'hote\n")

    integrate.installer(hote, mise_a_jour=True)
    assert venv.is_file()


def test_update_exige_une_installation_prealable(source: Path, hote: Path) -> None:
    assert integrate.installer(hote, mise_a_jour=True) == 1


def test_installer_deux_fois_sans_update_est_refuse(source: Path, hote: Path) -> None:
    assert integrate.installer(hote, mise_a_jour=False) == 0
    assert integrate.installer(hote, mise_a_jour=False) == 1


# ------------------------------------------------------------------ uninstall


def test_uninstall_rend_l_hote_a_lui_meme(source: Path, hote: Path) -> None:
    avant = _lire(hote, "CLAUDE.md")
    integrate.installer(hote, mise_a_jour=False)
    assert integrate.desinstaller(hote) == 0

    assert "Regles maison a ne pas perdre." in _lire(hote, "CLAUDE.md")
    assert "BEGIN ai_wrapper" not in _lire(hote, "CLAUDE.md")
    assert _lire(hote, "CLAUDE.md").strip() == avant.strip()
    assert not (hote / ".ai_wrapper").exists()
    assert not (hote / ".ai_wrapper.json").exists()


def test_uninstall_retire_ses_cles_et_laisse_celles_de_l_hote(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)
    integrate.desinstaller(hote)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "Bash" not in reglages["permissions"]["deny"]
    assert "WebSearch" in reglages["permissions"]["deny"]
    assert "Read" in reglages["permissions"]["allow"]
    assert reglages["hooks"]["PreToolUse"] == []


def test_uninstall_conserve_un_fichier_modifie(source: Path, hote: Path, capsys) -> None:
    """Il n'est plus a nous : le supprimer effacerait le travail de quelqu'un."""
    integrate.installer(hote, mise_a_jour=False)
    _ecrire(hote / ".claude" / "hooks" / "ai_wrapper_block_shell.py", "# le mien\n")
    capsys.readouterr()

    integrate.desinstaller(hote)

    assert (hote / ".claude" / "hooks" / "ai_wrapper_block_shell.py").is_file()
    assert "conserve" in capsys.readouterr().out


def test_uninstall_conserve_aussi_un_fichier_modifie_de_la_charge(
    source: Path, hote: Path, capsys
) -> None:
    """Le meme controle, mais SOUS `.ai_wrapper/`, la ou il ne tenait pas.

    Un `rmtree` du dossier de charge utile emportait ce que la boucle venait
    d'epargner : le fichier etait annonce conserve, puis supprime. Le cas
    passait a travers parce que le test precedent porte sur `.claude/hooks/`,
    hors du dossier rase.
    """
    integrate.installer(hote, mise_a_jour=False)
    mien = hote / ".ai_wrapper" / "src" / "aiw" / "__init__.py"
    _ecrire(mien, "# j'ai ajuste quelque chose ici\n")
    capsys.readouterr()

    integrate.desinstaller(hote)

    assert mien.is_file()
    assert mien.read_text(encoding="utf-8") == "# j'ai ajuste quelque chose ici\n"
    assert "conserve" in capsys.readouterr().out


def test_uninstall_conserve_ce_que_l_hote_a_depose_dans_la_charge(
    source: Path, hote: Path
) -> None:
    """Un fichier que l'hote a mis la n'a jamais ete a nous, meme sous ce dossier."""
    integrate.installer(hote, mise_a_jour=False)
    sien = hote / ".ai_wrapper" / "notes_de_l_hote.md"
    _ecrire(sien, "mes notes\n")

    integrate.desinstaller(hote)

    assert sien.is_file()


def test_uninstall_retire_le_venv_et_le_marqueur(source: Path, hote: Path) -> None:
    """Ni l'un ni l'autre n'est au manifeste : ils sont crees, pas copies."""
    integrate.installer(hote, mise_a_jour=False)
    _ecrire(hote / ".ai_wrapper" / ".venv" / "bin" / "python", "faux interpreteur\n")

    integrate.desinstaller(hote)

    assert not (hote / ".ai_wrapper").exists()


def test_uninstall_retire_l_activation_du_serveur(source: Path, hote: Path) -> None:
    integrate.installer(hote, mise_a_jour=False)
    integrate.desinstaller(hote)

    reglages = json.loads(_lire(hote, ".claude/settings.json"))
    assert "aiw" not in reglages.get("enabledMcpjsonServers", [])


def test_uninstall_sans_installation(hote: Path) -> None:
    assert integrate.desinstaller(hote) == 1


# ------------------------------------------------------ ce que git fait voyager


@pytest.fixture
def hote_git(hote: Path) -> Path:
    """L'hote factice, versionne, qui ignore `.claude/` en entier -- le cas de pyabcd."""
    if shutil.which("git") is None:
        pytest.skip("git absent de cette machine")
    _ecrire(hote / ".gitignore", "node_modules/\n.claude/\n")
    subprocess.run(["git", "init", "-q"], cwd=hote, check=True)
    return hote


def test_un_hook_ignore_par_l_hote_est_signale(source: Path, hote_git: Path, capsys) -> None:
    """Ignore, le hook ne suit pas le clone ; sur l'autre machine, Claude Code
    bloque alors tous les outils fichiers. L'installation doit le dire."""
    integrate.installer(hote_git, mise_a_jour=False)
    sortie = capsys.readouterr().out

    assert "IGNORES par git" in sortie
    assert ".claude/hooks/ai_wrapper_block_shell.py" in sortie
    assert "!.claude/hooks/ai_wrapper_*.py" in sortie


def test_les_regles_d_exception_suggerees_suffisent(source: Path, hote_git: Path, capsys) -> None:
    """Les regles que le message propose font effectivement suivre les hooks."""
    _ecrire(
        hote_git / ".gitignore",
        "node_modules/\n.claude/*\n!.claude/hooks/\n.claude/hooks/*\n"
        "!.claude/hooks/ai_wrapper_*.py\n!.claude/commands/\n.claude/commands/*\n"
        "!.claude/commands/ai_wrapper/\n",
    )
    integrate.installer(hote_git, mise_a_jour=False)
    assert "IGNORES par git" not in capsys.readouterr().out


def test_un_fichier_machine_suivi_est_signale(source: Path, hote_git: Path, capsys) -> None:
    _ecrire(hote_git / ".mcp.json", "{}\n")
    _ecrire(hote_git / ".ai_wrapper" / "src" / "ai_wrapper.egg-info" / "PKG-INFO", "x\n")
    subprocess.run(["git", "add", "-f", ".mcp.json", ".ai_wrapper"], cwd=hote_git, check=True)

    integrate.installer(hote_git, mise_a_jour=False)
    sortie = capsys.readouterr().out

    assert "git rm -r --cached" in sortie
    assert ".mcp.json" in sortie
    assert ".ai_wrapper/src/ai_wrapper.egg-info" in sortie
