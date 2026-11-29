"""`scripts/configure.py` : inscription des chemins locaux.

Ce script n'ecrit pas du code, il ecrit les chemins **dont depend le
confinement**. Une erreur ici ne se voit nulle part ailleurs : un hook dont
l'interpreteur n'existe pas echoue au lancement, et un hook qui echoue au
lancement **ne bloque rien**. Le confinement des outils fichiers serait alors
silencieusement absent, sans le moindre message.

Les `allowlist` de Vibe ont deja subi exactement cette panne : le depot a ete
deplace de `D:` vers `C:` en laissant les chemins figes, et rien ne l'a signale.
Ce sont ces deux cas -- le chemin qui rote et l'idempotence -- que les tests
ci-dessous verrouillent.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

#: La charge utile de la passerelle : `.ai_wrapper/`, ou vivent `src/`,
#: `tests/` et `scripts/`. C'est ce qu'un depot invite recoit en entier.
CHARGE = Path(__file__).resolve().parents[1]

#: La racine du depot, un cran au-dessus. Les dossiers imposes par un outil
#: tiers (`.claude/`, `.vscode/`, `.vibe/`) et `.gitignore` y vivent : ils ne
#: peuvent pas descendre dans la charge utile sans cesser d'etre lus.
DEPOT = CHARGE.parent


def _charger():
    """Charge `scripts/configure.py`, qui n'est pas un module importable.

    Le script vit hors du paquet a dessein : il doit tourner **avant**
    l'installation, avec la seule bibliotheque standard.
    """
    chemin = CHARGE / "scripts" / "configure.py"
    spec = importlib.util.spec_from_file_location("aiw_configure", chemin)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["aiw_configure"] = module
    spec.loader.exec_module(module)
    return module


configure = _charger()


CONFIG_TOML = """\
disabled_tools = ["bash"]

[[mcp_servers]]
name = "aiw"
transport = "stdio"
command = "/ancien/python"
args = ["-m", "aiw"]

[tools.aiw_workspace_status]
permission = "always"

[tools.read_file]
allowlist = [
    'D:\\ancien\\depot',
    'D:\\ancien\\depot\\*',
    'D:\\ancien\\depot\\**',
]

[tools.write_file]
allowlist = [
    'D:\\ancien\\depot',
]

[tools.edit]
allowlist = []

[tools.grep]
allowlist = [
    'D:\\ancien\\depot\\**',
]
"""

HOOKS_TOML = """\
[[hooks]]
name = "aiw_block_shell"
type = "pre_tool"
match = "bash"
strict = true
command = "\\"python\\" \\"/ancien/block_shell.py\\""
timeout = 15.0

[[hooks]]
name = "aiw_confine_files"
type = "pre_tool"
match = "re:^(read_file|write_file|edit|grep)$"
strict = true
command = "\\"python\\" \\"/ancien/confine_files.py\\" \\"/ancien/projet\\""
timeout = 15.0
"""


@pytest.fixture
def depot(tmp_path: Path) -> Path:
    """Un faux depot avec les deux fichiers TOML de Vibe."""
    racine = tmp_path / "depot"
    (racine / ".vibe" / "hooks").mkdir(parents=True)
    (racine / ".vibe" / "config.toml").write_text(CONFIG_TOML, encoding="utf-8")
    (racine / ".vibe" / "hooks.toml").write_text(HOOKS_TOML, encoding="utf-8")
    for nom in ("ai_wrapper_block_shell.py", "ai_wrapper_confine_files.py"):
        (racine / ".vibe" / "hooks" / nom).write_text("", encoding="utf-8")
    return racine


def _config(depot: Path) -> str:
    return (depot / ".vibe" / "config.toml").read_text(encoding="utf-8")


def _commandes(texte: str) -> list[str]:
    """Valeurs `command` d'un fichier TOML, echappements defaits.

    Une commande y est une chaine TOML *basique* : les guillemets qu'elle
    contient -- et il y en a, chaque chemin est quote -- s'y ecrivent `\\"`.
    Comparer a la forme brute reviendrait a chercher une chaine qui ne peut pas
    s'y trouver.

    On decode plutot que de recomposer la forme echappee attendue : un test qui
    rejouerait le `json.dumps` du script le validerait par lui-meme, et
    laisserait passer un double echappement.
    """
    return [
        json.loads(f'"{valeur}"')
        for valeur in re.findall(r'^command = "(.*)"$', texte, re.M)
    ]


# ------------------------------------------------------------------ allowlist


def test_les_allowlist_recoivent_le_chemin_du_projet(depot: Path) -> None:
    """Le defaut historique : quatre blocs figes sur un ancien emplacement."""
    configure.configure_vibe(depot, "/nouveau/python")

    texte = _config(depot)
    attendu = os.path.realpath(depot)
    assert "ancien" not in texte
    assert texte.count(f"'{attendu}',") == 4
    assert texte.count(f"'{attendu}{os.sep}*',") == 4
    assert texte.count(f"'{attendu}{os.sep}**',") == 4


def test_un_allowlist_vide_est_rempli(depot: Path) -> None:
    """`allowlist = []` n'auto-approuve rien : c'est un bloc a corriger aussi."""
    configure.configure_vibe(depot, "/nouveau/python")
    assert "allowlist = []" not in _config(depot)


def test_les_chemins_sont_ecrits_en_chaines_litterales(depot: Path) -> None:
    """Apostrophes simples : un antislash Windows n'y est pas un echappement.

    En chaine basique, `C:\\Users\\...` porterait des sequences d'echappement
    invalides, et le fichier ne se relirait plus.
    """
    configure.configure_vibe(depot, "/nouveau/python")

    entrees = [
        ligne.strip()
        for ligne in _config(depot).splitlines()
        if os.path.realpath(depot) in ligne
    ]
    assert len(entrees) == 12
    for entree in entrees:
        assert entree.startswith("'")
        assert entree.endswith("',")


def test_un_chemin_a_apostrophe_est_refuse() -> None:
    """Aucune chaine TOML ne sait porter ce chemin : refuser vaut mieux que mentir."""
    with pytest.raises(SystemExit) as exc:
        configure._allowlist_literal("/home/o'brien/depot")
    assert "apostrophe" in str(exc.value)


# ----------------------------------------------------- une seule ecriture


def test_le_serveur_et_les_allowlist_sont_corriges_ensemble(depot: Path) -> None:
    """Deux reglages dans un fichier, une seule lecture et une seule ecriture."""
    changes = configure.configure_vibe(depot, "/nouveau/python")

    texte = _config(depot)
    assert changes.count(".vibe/config.toml") == 1
    assert 'command = "/nouveau/python"' in texte
    assert os.path.realpath(depot) in texte


def test_le_reste_du_fichier_est_intact(depot: Path) -> None:
    configure.configure_vibe(depot, "/nouveau/python")
    texte = _config(depot)
    assert 'disabled_tools = ["bash"]' in texte
    assert "[tools.aiw_workspace_status]" in texte
    assert texte.count('permission = "always"') == 1


# ------------------------------------------------------------- idempotence


def test_relancer_ne_change_plus_rien(depot: Path) -> None:
    """Le script se relance apres chaque deplacement du depot : il doit converger."""
    configure.configure_vibe(depot, "/nouveau/python")
    premier = _config(depot)

    assert configure.configure_vibe(depot, "/nouveau/python") == []
    assert _config(depot) == premier


def test_check_signale_un_allowlist_perime(depot: Path) -> None:
    """Sans ce controle, `--check` aurait declare l'installation a jour."""
    besoin = configure._pending(depot, "/nouveau/python")
    assert ".vibe/config.toml" in besoin

    configure.configure_vibe(depot, "/nouveau/python")
    assert ".vibe/config.toml" not in configure._pending(depot, "/nouveau/python")


# ------------------------------------------------------------------ hooks


def test_les_hooks_recoivent_interpreteur_script_et_projet(depot: Path) -> None:
    """Le chemin du projet est passe en argument, pas deduit du `cwd` de session."""
    configure.configure_vibe(depot, "/nouveau/python")

    texte = (depot / ".vibe" / "hooks.toml").read_text(encoding="utf-8")
    projet = Path(os.path.realpath(depot)).as_posix()
    assert "/ancien/" not in texte

    commandes = _commandes(texte)
    assert f'"/nouveau/python" "{projet}/.vibe/hooks/ai_wrapper_block_shell.py"' in commandes
    assert (
        f'"/nouveau/python" "{projet}/.vibe/hooks/ai_wrapper_confine_files.py" "{projet}"'
        in commandes
    )


def test_un_depot_sans_vibe_ne_fait_rien(tmp_path: Path) -> None:
    """Le script sert aussi des projets qui n'ont pas branche Vibe.

    `_pending` continue de signaler les fichiers des autres clients -- ils
    seraient crees, et c'est bien ce qu'un `--check` doit dire. Ce qu'on verifie
    ici est qu'il ne reclame rien de `.vibe/` : sans ces fichiers, il n'y a rien
    a y corriger, et `configure_vibe` n'ecrit rien.
    """
    racine = tmp_path / "nu"
    racine.mkdir()
    assert configure.configure_vibe(racine, "/nouveau/python") == []

    besoin = configure._pending(racine, "/nouveau/python")
    assert ".vibe/config.toml" not in besoin
    assert ".vibe/hooks.toml" not in besoin


# ------------------------- propagation des outils vers une installation en place


def test_un_outil_absent_du_fichier_est_ajoute() -> None:
    """Sans cela, une famille livree apres l'installation reste sur « ask ».

    `seed_from_templates` saute un fichier existant, et les deux reecritures de
    chemins ne touchent qu'au `command` et aux `allowlist` : aucun chemin ne
    propageait une nouvelle famille vers une installation deja en place.
    L'outil fonctionnait, mais demandait une confirmation a chaque appel sans
    que rien ne le signale. C'est arrive a `analysis_*`, puis `office_*`, puis
    `figure_*` et `issue_*` -- 54 outils absents d'un `.vibe/config.toml` reel.
    """
    texte, ajoutes = configure._ajouter_outils_manquants(
        CONFIG_TOML, ["aiw_workspace_status", "aiw_figure_chart", "aiw_issue_report"]
    )
    assert ajoutes == ["aiw_figure_chart", "aiw_issue_report"]
    assert '[tools.aiw_figure_chart]\npermission = "always"' in texte
    assert '[tools.aiw_issue_report]\npermission = "always"' in texte


def test_une_table_presente_n_est_jamais_reecrite() -> None:
    """Un `permission` pose a la main survit : on ne comble que le vide.

    Le gabarit ne sait rien d'un `"ask"` choisi deliberement sur un outil
    precis. Un script qui reposerait la politique du gabarit sur chaque table
    l'effacerait sans le dire.
    """
    depart = CONFIG_TOML.replace(
        '[tools.aiw_workspace_status]\npermission = "always"',
        '[tools.aiw_workspace_status]\npermission = "ask"',
    )
    texte, ajoutes = configure._ajouter_outils_manquants(depart, ["aiw_workspace_status"])
    assert ajoutes == []
    assert texte == depart


def test_l_ajout_des_outils_est_idempotent() -> None:
    """Le script se relance sans rien accumuler -- meme regle que les chemins."""
    attendus = ["aiw_workspace_status", "aiw_figure_chart"]
    une_fois, ajoutes = configure._ajouter_outils_manquants(CONFIG_TOML, attendus)
    assert ajoutes == ["aiw_figure_chart"]
    deux_fois, encore = configure._ajouter_outils_manquants(une_fois, attendus)
    assert encore == []
    assert deux_fois == une_fois


def test_les_outils_natifs_ne_recoivent_jamais_de_permission() -> None:
    """`read_file` et consorts portent un `allowlist`, jamais un `permission`.

    Leur ecrire `permission = "always"` **auto-approuverait** l'outil natif --
    l'inverse exact du confinement que leur bloc `allowlist` cherche a poser.
    Le cas n'est pas theorique : les deux listes se ressemblent, et rien dans le
    nom d'un outil ne dit de quelle famille il releve.
    """
    texte, ajoutes = configure._ajouter_outils_manquants(
        CONFIG_TOML, ["read_file", "write_file", "edit", "grep"]
    )
    assert ajoutes == []
    assert texte == CONFIG_TOML


def test_les_outils_ajoutes_restent_avant_le_bloc_natif() -> None:
    """La liste `aiw` reste d'un seul tenant, le bloc natif ferme le fichier.

    TOML se moque de l'ordre des tables ; la relecture humaine, non. Un outil
    ajoute apres les `allowlist` ferait chercher la liste `aiw` a deux endroits.
    """
    avec_marqueur = CONFIG_TOML.replace(
        "[tools.read_file]", configure._EXPERIMENTAL_MARKER + "\n\n[tools.read_file]"
    )
    texte, _ = configure._ajouter_outils_manquants(avec_marqueur, ["aiw_figure_chart"])
    assert texte.index("[tools.aiw_figure_chart]") < texte.index(configure._EXPERIMENTAL_MARKER)


def test_recompleter_une_installation_perimee_ne_cree_aucun_doublon() -> None:
    """Une table TOML en double rend le fichier illisible -- donc la politique
    Vibe entierement inerte, `disabled_tools` et declaration du serveur compris,
    sans que rien ne le signale. C'est le mode de panne le plus couteux du
    fichier, et il est deja arrive en l'editant a deux mains.

    On rejoue le cas reel plutot qu'un cas d'ecole : le gabarit ampute de
    `figure_*` et `issue_*`, c'est-a-dire l'etat exact d'un poste installe avant
    ces deux familles, puis recomplete.
    """
    complet = _lire_gabarit("vibe-config.toml")
    ampute = re.sub(
        r'^\[tools\.aiw_(?:figure|issue)_[a-z_]+\]\npermission = "always"\n\n',
        "",
        complet,
        flags=re.M,
    )
    restants = configure._TOOL_TABLE.findall(ampute)
    attendus = configure.outils_du_gabarit(DEPOT)
    assert len(restants) < len(attendus), "l'amputation n'a rien retire, le test ne mesure rien"

    recomplete, ajoutes = configure._ajouter_outils_manquants(ampute, attendus)
    assert sorted(ajoutes) == sorted(set(attendus) - set(restants))

    tables = configure._TOOL_TABLE.findall(recomplete)
    assert len(tables) == len(set(tables)), "table dupliquee : le fichier ne se lit plus"
    assert set(tables) == set(attendus)


def test_le_gabarit_est_la_source_des_outils_attendus() -> None:
    """La liste vient du gabarit, que `test_ce_depot_declare_tous_les_outils_aiw`
    tient deja exhaustif. Deux listes a maintenir, c'est une de trop."""
    noms = configure.outils_du_gabarit(DEPOT)
    assert len(noms) > 100
    assert all(nom.startswith("aiw_") for nom in noms)
    assert "aiw_figure_chart" in noms and "aiw_issue_report" in noms


# --------------------------------------------- coherence avec ce depot-ci


def test_ce_depot_declare_tous_les_outils_aiw() -> None:
    """Un outil absent de `.vibe/config.toml` retombe sur « ask » sans le dire.

    C'est arrive a la famille `analysis_*`, livree apres la redaction du
    fichier : douze outils demandaient une confirmation Vibe a chaque appel,
    sans que rien ne le signale. Ce test transforme cet oubli en echec.

    **Le motif part du nom enregistre, pas d'une liste de familles.** La version
    precedente enumerait les prefixes connus (`workspace|excel|word|...`), au
    motif qu'une famille ajoutee devait se declarer ici aussi. L'effet etait
    l'inverse de l'intention : une famille absente du motif n'etait pas signalee,
    elle etait invisible. La famille `figure_*` est passee exactement par la.
    `@guarded(runtime, "<nom>")` est la ligne qui enregistre l'outil aupres du
    serveur MCP : s'y adosser rend le controle exhaustif par construction.
    """
    declares = set(
        re.findall(r"^\[tools\.aiw_([a-z_]+)\]", _lire_config_du_depot(), re.M)
    )
    exposes = set()
    for chemin in (CHARGE / "src" / "aiw" / "tools").glob("*_tools.py"):
        exposes |= set(
            re.findall(
                r'@guarded\(runtime, "([a-z_0-9]+)"\)',
                chemin.read_text(encoding="utf-8"),
                re.M,
            )
        )
    # Garde-fou sur le motif lui-meme : un regex casse ne rendrait rien, et le
    # test passerait en ne comparant que des ensembles vides. Le seuil est
    # volontairement bas -- il detecte un motif mort, pas un inventaire change.
    assert len(exposes) > 100, (
        f"{len(exposes)} outils detectes : le motif ne voit plus les "
        "enregistrements, il ne mesure donc plus rien."
    )

    manquants = sorted(exposes - declares)
    assert not manquants, (
        f"{len(manquants)} outil(s) absents de .vibe/config.toml : "
        f"{', '.join(manquants)}"
    )


def test_ce_depot_ne_declare_pas_de_hook_mort() -> None:
    """Un hook laisse en place apres un diagnostic finit par etre rebranche."""
    noms = set(re.findall(r'^name = "([^"]+)"', _lire_gabarit("vibe-hooks.toml"), re.M))
    assert noms == {"aiw_block_shell", "aiw_confine_files"}


def test_chaque_fichier_genere_a_son_gabarit() -> None:
    """Sans gabarit, un clone neuf n'aurait aucune politique de securite.

    Ces cinq fichiers ne sont pas versionnes : ils portent des chemins absolus
    propres a la machine. C'est leur gabarit qui suit le clone, et `configure.py`
    qui les recree. Un gabarit manquant ne se verrait qu'au premier clone, chez
    quelqu'un d'autre, sous la forme d'une passerelle sans regles.
    """
    for relatif, gabarit in configure.SEEDS:
        chemin = CHARGE / "scripts" / "templates" / gabarit
        assert chemin.is_file(), f"gabarit absent pour {relatif} : {gabarit}"


def test_les_fichiers_generes_sont_ignores_par_git() -> None:
    """Les versionner ferait voyager le poste de quelqu'un d'autre.

    C'est la panne qu'a connue ce depot, deplace de D: vers C: en laissant les
    allowlist figees sur l'ancien emplacement, sans que rien ne le signale.
    """
    ignores = (DEPOT / ".gitignore").read_text(encoding="utf-8")
    for relatif, _ in configure.SEEDS:
        assert relatif in ignores, f"{relatif} n'est pas dans .gitignore"


def test_un_fichier_absent_est_recree_depuis_son_gabarit(tmp_path: Path) -> None:
    """Le premier lancement apres un clone : rien n'existe encore."""
    racine = tmp_path / "clone"
    (racine / ".ai_wrapper" / "scripts" / "templates").mkdir(parents=True)
    (racine / ".ai_wrapper" / "scripts" / "templates" / "vibe-hooks.toml").write_text(
        HOOKS_TOML, encoding="utf-8"
    )

    assert configure.missing_files(racine) == [".vibe/hooks.toml"]
    assert configure.seed_from_templates(racine) == [".vibe/hooks.toml"]
    assert (racine / ".vibe" / "hooks.toml").read_text(encoding="utf-8") == HOOKS_TOML


def test_un_fichier_present_n_est_jamais_ecrase(tmp_path: Path) -> None:
    """Il porte peut-etre des reglages ajoutes a la main, dont le gabarit ne sait rien."""
    racine = tmp_path / "clone"
    (racine / ".ai_wrapper" / "scripts" / "templates").mkdir(parents=True)
    (racine / ".ai_wrapper" / "scripts" / "templates" / "vibe-hooks.toml").write_text(
        HOOKS_TOML, encoding="utf-8"
    )
    (racine / ".vibe").mkdir(parents=True)
    (racine / ".vibe" / "hooks.toml").write_text("# a moi\n", encoding="utf-8")

    assert configure.seed_from_templates(racine) == []
    assert (racine / ".vibe" / "hooks.toml").read_text(encoding="utf-8") == "# a moi\n"


def _lire_config_du_depot() -> str:
    """Le gabarit, et non le fichier genere.

    Depuis que `.vibe/config.toml` est hors du depot, c'est le gabarit qui porte
    la politique et qui suit le clone. Lire le fichier genere ferait passer le
    controle sur une machine ou il existe, et le manquer sur un clone neuf --
    c'est-a-dire exactement la ou il servirait.
    """
    return _lire_gabarit("vibe-config.toml")


def _lire_gabarit(nom: str) -> str:
    return (CHARGE / "scripts" / "templates" / nom).read_text(encoding="utf-8")


# ------------------------------------------- le nom du script, pas que l'interpreteur
#
# `configure_hooks` ne corrigeait que l'interpreteur : il reparait un `.venv`
# deplace, pas un hook **renomme**. La difference n'est pas academique -- quand
# le script declare n'existe plus, Python sort avec le code 2, et 2 est le code
# qui bloque un appel. Le hook echoue donc *ferme* et l'agent perd d'un coup
# `Read`, `Write`, `Edit`, `Glob` et `Grep`. C'est arrive pendant le renommage
# de la passerelle, et il a fallu reparer `settings.json` a la main -- un
# correctif que personne d'autre n'aurait su reproduire.


def _hooks(matcher: str, script: str, python: str = "/ancien/python") -> dict:
    return {
        "matcher": matcher,
        "hooks": [{"type": "command", "command": f'"{python}" "{script}"', "timeout": 15}],
    }


_M_SHELL = "Bash|PowerShell|BashOutput|KillShell"
_M_FICHIERS = "Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep"
_PREFIXE = "${CLAUDE_PROJECT_DIR}/.claude/hooks"


@pytest.fixture
def depot_claude(tmp_path: Path) -> Path:
    """Un depot dont le `settings.json` porte les **anciens** noms de scripts."""
    racine = tmp_path / "depot-claude"
    (racine / ".claude").mkdir(parents=True)
    (racine / ".ai_wrapper" / "scripts" / "templates").mkdir(parents=True)

    perime = {
        "hooks": {
            "PreToolUse": [
                _hooks(_M_SHELL, f"{_PREFIXE}/block_shell.py"),
                _hooks(_M_FICHIERS, f"{_PREFIXE}/confine_files.py"),
            ]
        }
    }
    gabarit = {
        "hooks": {
            "PreToolUse": [
                _hooks(_M_SHELL, f"{_PREFIXE}/ai_wrapper_block_shell.py", "python"),
                _hooks(_M_FICHIERS, f"{_PREFIXE}/ai_wrapper_confine_files.py", "python"),
            ]
        }
    }
    (racine / ".claude" / "settings.json").write_text(json.dumps(perime), encoding="utf-8")
    (racine / ".ai_wrapper" / "scripts" / "templates" / "claude-settings.json").write_text(
        json.dumps(gabarit), encoding="utf-8"
    )
    return racine


def _commandes_claude(depot: Path) -> list[str]:
    data = json.loads((depot / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return [h["command"] for e in data["hooks"]["PreToolUse"] for h in e["hooks"]]


def test_un_hook_renomme_est_corrige(depot_claude: Path) -> None:
    """Le nom canonique vient du gabarit, pas du fichier a reparer."""
    assert configure.configure_hooks(depot_claude, "/nouveau/python") == [".claude/settings.json"]

    commandes = _commandes_claude(depot_claude)
    assert all('"/nouveau/python"' in c for c in commandes)
    assert any("ai_wrapper_block_shell.py" in c for c in commandes)
    assert any("ai_wrapper_confine_files.py" in c for c in commandes)
    assert not any(re.search(r'/(block_shell|confine_files)\.py', c) for c in commandes)


def test_check_signale_un_hook_renomme(depot_claude: Path) -> None:
    """Sans ce controle, `--check` declarerait l'installation a jour."""
    assert ".claude/settings.json" in configure._pending(depot_claude, "/nouveau/python")

    configure.configure_hooks(depot_claude, "/nouveau/python")
    assert ".claude/settings.json" not in configure._pending(depot_claude, "/nouveau/python")


def test_relancer_ne_change_plus_les_hooks(depot_claude: Path) -> None:
    configure.configure_hooks(depot_claude, "/nouveau/python")
    avant = _commandes_claude(depot_claude)

    assert configure.configure_hooks(depot_claude, "/nouveau/python") == []
    assert _commandes_claude(depot_claude) == avant


def test_un_hook_inconnu_du_gabarit_garde_son_chemin(depot_claude: Path) -> None:
    """On ne reecrit que ce qu'on connait.

    Un depot invite peut avoir ses propres hooks `PreToolUse`. Leur imposer un
    chemin lu dans notre gabarit les casserait, et l'installation se serait
    annoncee reussie.
    """
    reglages = json.loads((depot_claude / ".claude" / "settings.json").read_text(encoding="utf-8"))
    reglages["hooks"]["PreToolUse"].append(
        _hooks("Task", "${CLAUDE_PROJECT_DIR}/.claude/hooks/a_eux.py")
    )
    (depot_claude / ".claude" / "settings.json").write_text(json.dumps(reglages), encoding="utf-8")

    configure.configure_hooks(depot_claude, "/nouveau/python")
    commandes = _commandes_claude(depot_claude)

    # Son interpreteur est corrige -- c'est le service rendu -- mais son script
    # reste le sien.
    assert f'"/nouveau/python" "{_PREFIXE}/a_eux.py"' in commandes


def test_le_gabarit_de_ce_depot_declare_des_hooks_qui_existent() -> None:
    """Le controle qui aurait attrape la panne du renommage.

    Un script declare sous un nom qui n'existe plus ne se voit nulle part
    ailleurs : ni au demarrage, ni dans `--check` avant ce correctif. Il se
    decouvre a la premiere lecture de fichier refusee, sans message utile.
    """
    attendus = configure.scripts_du_gabarit(DEPOT)
    assert attendus, "le gabarit ne declare aucun hook"

    for matcher, chemin in attendus.items():
        relatif = chemin.replace("${CLAUDE_PROJECT_DIR}/", "")
        assert (DEPOT / relatif).is_file(), f"hook declare pour {matcher!r} mais absent : {relatif}"


def test_un_script_de_hook_absent_est_signale(depot_claude: Path) -> None:
    """Le cas d'un clone dont le `.gitignore` a retenu `.claude/hooks/` : la
    configuration est complete, et chaque outil fichier est refuse."""
    configure.configure_hooks(depot_claude, "/nouveau/python")

    manquants = configure.hooks_manquants(depot_claude)
    assert ".claude/hooks/ai_wrapper_block_shell.py" in manquants
    assert ".claude/hooks/ai_wrapper_confine_files.py" in manquants


def test_des_scripts_presents_ne_sont_pas_signales(depot_claude: Path) -> None:
    configure.configure_hooks(depot_claude, "/nouveau/python")
    for nom in ("ai_wrapper_block_shell.py", "ai_wrapper_confine_files.py"):
        (depot_claude / ".claude" / "hooks").mkdir(exist_ok=True)
        (depot_claude / ".claude" / "hooks" / nom).write_text("# hook\n", encoding="utf-8")

    assert configure.hooks_manquants(depot_claude) == []


def test_un_hook_vibe_absent_est_signale(depot: Path) -> None:
    """`.vibe/hooks.toml` present, script absent : meme panne cote Vibe."""
    assert configure.hooks_manquants(depot) == []
    (depot / ".vibe" / "hooks" / "ai_wrapper_block_shell.py").unlink()

    manquants = configure.hooks_manquants(depot)
    assert ".vibe/hooks/ai_wrapper_block_shell.py" in manquants
