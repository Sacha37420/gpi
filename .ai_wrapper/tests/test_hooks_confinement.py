"""Les deux hooks `ai_wrapper_confine_files.py` : le contrat, pas les fonctions.

Ces scripts sont lances **par un autre programme** -- Claude Code ou Vibe -- qui
leur passe un evenement JSON sur stdin et lit leur sortie. Les tester en
important leurs fonctions validerait la logique et manquerait le contrat : c'est
la forme de la sortie et le code de retour qui decident si un appel passe ou
non. On les execute donc reellement, comme leur hote le fait.

Deux perimetres imbriques y sont verifies :

* le premier, historique -- rien hors du dossier du projet ;
* le second, ajoute ici -- **rien n'ecrit sur la politique de securite
  elle-meme**, et seulement dans une passerelle *installee*. Dans le depot ou
  elle se developpe, modifier les hooks est le travail : le marqueur
  `.ai_wrapper/.installed` est ce qui distingue les deux cas, et les deux
  branches sont testees. Sans ce second test, le refus resterait dormant ici,
  ou le marqueur n'existe pas -- et un garde-fou jamais exerce est un garde-fou
  dont on decouvre les defauts chez quelqu'un d'autre.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

CHARGE = Path(__file__).resolve().parents[1]
DEPOT = CHARGE.parent

HOOK_CLAUDE = DEPOT / ".claude" / "hooks" / "ai_wrapper_confine_files.py"
HOOK_VIBE = DEPOT / ".vibe" / "hooks" / "ai_wrapper_confine_files.py"


def _projet(tmp_path: Path, *, installee: bool) -> Path:
    """Un faux depot, avec ou sans le marqueur d'installation."""
    racine = tmp_path / "projet"
    (racine / ".claude" / "hooks").mkdir(parents=True)
    (racine / ".ai_wrapper" / "src").mkdir(parents=True)
    (racine / "app").mkdir()
    if installee:
        (racine / ".ai_wrapper" / ".installed").write_text("", encoding="utf-8")
    return racine


def _appeler(hook: Path, event: dict, racine: Path, *, via_argv: bool) -> str:
    """Lance le hook comme son hote le fait. Rend stdout."""
    argv = [sys.executable, str(hook)]
    env = None
    if via_argv:
        argv.append(str(racine))
    else:
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(racine)}
    acheve = subprocess.run(
        argv,
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert acheve.returncode == 0, acheve.stderr
    return acheve.stdout.strip()


def _decision(sortie: str) -> dict | None:
    """La decision rendue, ou None si le hook a laisse passer."""
    if not sortie:
        return None
    return json.loads(sortie)


def _refus(sortie: str) -> str:
    """Le motif du refus. Echoue si le hook a laisse passer."""
    decision = _decision(sortie)
    assert decision is not None, "le hook a laisse passer alors qu'il devait refuser"
    # Les deux hotes n'ont pas le meme schema de sortie : Claude Code imbrique
    # sa decision, Vibe la met a plat. On accepte les deux, et on echoue si
    # aucune ne dit `deny` -- une sortie mal formee ne bloque rien chez l'hote.
    interne = decision.get("hookSpecificOutput", decision)
    assert interne.get("permissionDecision") == "deny" or decision.get("decision") == "deny"
    return interne.get("permissionDecisionReason") or decision.get("reason") or ""


# ------------------------------------------------------- le perimetre du projet


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Read", False), (HOOK_VIBE, "read_file", True)],
)
def test_un_chemin_hors_du_projet_est_refuse(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool
) -> None:
    """Le perimetre historique. Garde-fou de non-regression."""
    racine = _projet(tmp_path, installee=False)
    dehors = tmp_path / "ailleurs" / "secret.txt"

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(dehors)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert "hors du dossier du projet" in _refus(sortie)


# --------------------------------------------- la politique ne se reecrit pas


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Write", False), (HOOK_VIBE, "write_file", True)],
)
@pytest.mark.parametrize(
    "cible",
    [".claude/settings.json", ".claude/hooks/ai_wrapper_confine_files.py", ".ai_wrapper/src/x.py"],
)
def test_ecrire_sur_la_politique_est_refuse_une_fois_installee(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool, cible: str
) -> None:
    """Le cas qui compte : l'agent ne reecrit pas le garde-fou qui le gouverne."""
    racine = _projet(tmp_path, installee=True)

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(racine / cible)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert "politique de securite" in _refus(sortie)


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Write", False), (HOOK_VIBE, "write_file", True)],
)
def test_sans_marqueur_la_politique_reste_modifiable(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool
) -> None:
    """Le depot ou la passerelle se developpe : y modifier les hooks est le travail.

    C'est l'autre moitie du reglage, et elle merite son test : un refus pose
    des deux cotes rendrait ce depot-ci intravaillable, ce qui se decouvrirait
    a la premiere modification de hook -- donc trop tard.
    """
    racine = _projet(tmp_path, installee=False)

    sortie = _appeler(
        hook,
        {
            "tool_name": outil,
            "tool_input": {"file_path": str(racine / ".claude" / "settings.json")},
            "cwd": str(racine),
        },
        racine,
        via_argv=via_argv,
    )
    assert _decision(sortie) is None


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Read", False), (HOOK_VIBE, "read_file", True)],
)
def test_la_lecture_de_la_politique_reste_ouverte(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool
) -> None:
    """Repondre a « qu'est-ce qui est en vigueur ici ? » doit rester possible.

    Un garde-fou qu'on ne peut pas lire ne se verifie pas, et un agent qui ne
    peut pas citer la regle qu'il applique la paraphrase de memoire.
    """
    racine = _projet(tmp_path, installee=True)

    sortie = _appeler(
        hook,
        {
            "tool_name": outil,
            "tool_input": {"file_path": str(racine / ".claude" / "settings.json")},
            "cwd": str(racine),
        },
        racine,
        via_argv=via_argv,
    )
    assert _decision(sortie) is None


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Write", False), (HOOK_VIBE, "write_file", True)],
)
def test_le_reste_du_projet_reste_ecrivable(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool
) -> None:
    """Le refus est etroit : il ne doit pas geler le depot invite."""
    racine = _projet(tmp_path, installee=True)

    sortie = _appeler(
        hook,
        {
            "tool_name": outil,
            "tool_input": {"file_path": str(racine / "app" / "main.py")},
            "cwd": str(racine),
        },
        racine,
        via_argv=via_argv,
    )
    assert _decision(sortie) is None


# ------------------------------------------------------ les secrets ne s'ouvrent pas


#: Les deux conventions dotenv, plus un `.env` qui n'est pas a la racine : c'est
#: le cas qu'une liste de chemins manquerait, et la raison pour laquelle ce
#: refus-ci compare des **noms**.
SECRETS = [".env", ".env.local", ".env.production", "prod.env", "services/api/.env"]


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Read", False), (HOOK_VIBE, "read_file", True)],
)
@pytest.mark.parametrize("cible", SECRETS)
def test_un_porteur_de_secrets_est_refuse_en_lecture(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool, cible: str
) -> None:
    """Le cas qui distingue ce refus du precedent : **la lecture** est bloquee.

    Pour `POLICY_PATHS`, lire est utile et sans danger. Ici c'est l'inverse : un
    jeton lu est un jeton parti dans le contexte du modele, et rien ne l'en
    retire ensuite. Le marqueur d'installation est volontairement absent --
    `installee=False` -- pour verifier que ce refus-la ne s'y adosse pas.
    """
    racine = _projet(tmp_path, installee=False)

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(racine / cible)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert "porte des secrets" in _refus(sortie)


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Write", False), (HOOK_VIBE, "write_file", True)],
)
@pytest.mark.parametrize("cible", SECRETS)
def test_un_porteur_de_secrets_est_refuse_en_ecriture(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool, cible: str
) -> None:
    """La moitie solide du refus : l'agent ne depose pas sa propre dispense.

    C'est ce qui ferme la boucle d'auto-elevation -- un `.env` ecrivable par
    l'agent et relu au demarrage serait une autorisation qu'il s'accorde
    lui-meme.
    """
    racine = _projet(tmp_path, installee=False)

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(racine / cible)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert "porte des secrets" in _refus(sortie)


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Read", False), (HOOK_VIBE, "read_file", True)],
)
@pytest.mark.parametrize("cible", ["environnement.py", ".environment", "env/reglages.toml"])
def test_le_refus_des_secrets_ne_deborde_pas(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool, cible: str
) -> None:
    """La borne du motif, qui merite son test autant que le motif lui-meme.

    Un refus greedy sur tout ce qui contient « env » gelerait des fichiers
    ordinaires, et se decouvrirait chez un utilisateur au milieu d'une tache.
    """
    racine = _projet(tmp_path, installee=False)

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(racine / cible)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert _decision(sortie) is None


@pytest.mark.parametrize(
    ("hook", "outil", "via_argv"),
    [(HOOK_CLAUDE, "Read", False), (HOOK_VIBE, "read_file", True)],
)
def test_un_lien_ne_sert_pas_a_renommer_un_secret(
    tmp_path: Path, hook: Path, outil: str, via_argv: bool
) -> None:
    """Le nom demande et le nom resolu sont eprouves tous les deux.

    Sans le controle du nom **resolu**, il suffirait de poser un lien
    `anodin.txt` sur le `.env` pour le lire. Le lien est cree dans le projet :
    le confinement ne s'y oppose pas, seul le motif des secrets le peut.
    """
    racine = _projet(tmp_path, installee=False)
    (racine / ".env").write_text("CLEF=valeur\n", encoding="utf-8")
    lien = racine / "anodin.txt"
    try:
        lien.symlink_to(racine / ".env")
    except (OSError, NotImplementedError):  # Windows sans privilege de lien
        pytest.skip("les liens symboliques ne sont pas disponibles ici")

    sortie = _appeler(
        hook,
        {"tool_name": outil, "tool_input": {"file_path": str(lien)}, "cwd": str(racine)},
        racine,
        via_argv=via_argv,
    )
    assert "porte des secrets" in _refus(sortie)


# ------------------------------------------------ les deux hooks ne divergent pas


def test_les_deux_hooks_protegent_la_meme_liste() -> None:
    """Une divergence serait un trou par le cote le plus permissif.

    Les deux gouvernent le meme depot : il suffirait que l'un oublie `.vibe/`
    pour qu'un agent passe par cet hote-la. Le controle porte sur le texte
    source plutot que sur un import, parce que ces scripts n'ont pas vocation a
    etre importables -- ils tournent sans l'environnement du projet.
    """

    def _liste(chemin: Path) -> list[str]:
        texte = chemin.read_text(encoding="utf-8")
        trouve = re.search(r"^POLICY_PATHS = \((.*?)\)$", texte, re.M | re.S)
        assert trouve, f"POLICY_PATHS introuvable dans {chemin}"
        return sorted(re.findall(r'"([^"]+)"', trouve.group(1)))

    assert _liste(HOOK_CLAUDE) == _liste(HOOK_VIBE)


def test_les_deux_hooks_reconnaissent_le_meme_secret() -> None:
    """Meme raisonnement que ci-dessus, pour le motif des secrets.

    Les tests de comportement passent deja sur les deux hooks ; celui-ci attrape
    le cas ou l'un serait elargi -- un suffixe de plus -- sans l'autre, ce qui
    laisserait un hote servir ce que l'autre refuse.
    """

    def _motif(chemin: Path) -> str:
        texte = chemin.read_text(encoding="utf-8")
        trouve = re.search(r'^SECRET_SUFFIX = "([^"]+)"$', texte, re.M)
        assert trouve, f"SECRET_SUFFIX introuvable dans {chemin}"
        return trouve.group(1)

    assert _motif(HOOK_CLAUDE) == _motif(HOOK_VIBE)
