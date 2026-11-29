"""`.ai_wrapper/scripts/find_python.py` : la recherche de l'interpreteur d'installation.

Ce que ces tests verrouillent tient en une phrase : **le classement, et ce qui
est ecarte**. Le reste du script -- les motifs de chemins, le registre, conda --
depend de la machine et ne se teste pas ici ; une erreur y produit au pire un
candidat de moins, visible dans le tableau.

Le classement, lui, echoue en silence. Retenir un interpreteur sans tkinter
donne une installation qui s'annonce reussie et une passerelle inutilisable :
la fenetre de selection du dossier autorise ne s'ouvre pas, donc aucun fichier
n'est lisible et aucune commande n'est executable. C'est exactement la panne que
la regle "tkinter d'abord, version ensuite" existe pour eviter, et c'est ce que
`test_tkinter_prime_sur_la_version` verifie.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

#: La charge utile de la passerelle : `.ai_wrapper/`, ou vivent `src/`,
#: `tests/` et `scripts/`.
CHARGE = Path(__file__).resolve().parents[1]


def _charger():
    """Charge le script, qui n'est pas un module importable.

    Meme raison que pour `configure.py` : il vit hors du paquet parce qu'il
    tourne **avant** l'installation, avec la seule bibliotheque standard, et
    parfois avec un interpreteur trop vieux pour le projet.
    """
    chemin = CHARGE / "scripts" / "find_python.py"
    spec = importlib.util.spec_from_file_location("aiw_find_python", chemin)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["aiw_find_python"] = module
    spec.loader.exec_module(module)
    return module


fp = _charger()


def fiche(chemin="/usr/bin/python3", version=(3, 12, 0), **reglages):
    """Une fiche deja sondee, pour tester le jugement et le classement."""
    f = fp.Fiche(chemin, reglages.pop("origine", "PATH"), reglages.pop("rang", fp.RANG_ORDINAIRE))
    f.version = version
    f.venv = reglages.pop("venv", True)
    f.ensurepip = reglages.pop("ensurepip", True)
    f.tkinter = reglages.pop("tkinter", True)
    f.ssl = reglages.pop("ssl", True)
    f.dans_venv = reglages.pop("dans_venv", False)
    f.implementation = reglages.pop("implementation", "cpython")
    assert not reglages, reglages
    return f


# --------------------------------------------------------------------- jugement


def test_version_trop_ancienne_est_ecartee():
    juge = fp.juger(fiche(version=(3, 9, 18)), (3, 10))
    assert juge.refus == "version < 3.10"


def test_version_exacte_du_plancher_passe():
    assert fp.juger(fiche(version=(3, 10, 0)), (3, 10)).refus is None


def test_venv_absent_est_ecarte():
    assert fp.juger(fiche(venv=False), (3, 10)).refus == "module venv absent"


def test_ensurepip_absent_nomme_le_paquet_debian():
    """La panne la plus frequente sous Debian, et la plus obscure sans ce message.

    `python3 -m venv` echoue *apres* avoir cree le dossier : sans cette
    verification, l'installation s'arrete sur une trace, et le paquet a
    installer n'apparait nulle part.
    """
    refus = fp.juger(fiche(ensurepip=False), (3, 10)).refus
    assert "ensurepip" in refus
    assert "python3-venv" in refus


def test_ssl_absent_est_ecarte():
    assert "ssl" in fp.juger(fiche(ssl=False), (3, 10)).refus


def test_implementation_non_cpython_est_ecartee():
    assert "pypy" in fp.juger(fiche(implementation="pypy"), (3, 10)).refus


def test_un_refus_de_sondage_nest_pas_ecrase():
    """Un interpreteur muet reste muet : `juger` ne requalifie pas la panne."""
    f = fiche(version=())
    f.refus = "aucune reponse en 25 s"
    assert fp.juger(f, (3, 10)).refus == "aucune reponse en 25 s"


# -------------------------------------------------------------------- classement


def test_tkinter_prime_sur_la_version():
    """La regle du depot : sans tkinter, la passerelle ne sert a rien.

    Un 3.13 sans tkinter et un 3.10 avec : c'est le 3.10 qui est retenu. Le
    contraire donnerait une installation reussie et un dossier autorise
    impossible a choisir.
    """
    sans = fiche("/a/python3", version=(3, 13, 1), tkinter=False)
    avec = fiche("/b/python3", version=(3, 10, 4), tkinter=True)
    assert [f.chemin for f in fp.classer([sans, avec])] == ["/b/python3", "/a/python3"]


def test_a_tkinter_egal_la_version_la_plus_recente_gagne():
    vieux = fiche("/a/python3", version=(3, 10, 4))
    recent = fiche("/b/python3", version=(3, 12, 7))
    assert fp.classer([vieux, recent])[0].chemin == "/b/python3"


def test_a_version_egale_lordinaire_passe_avant_lapplication():
    """Le Python de QGIS marche, mais on ne casse pas QGIS pour installer ceci."""
    qgis = fiche("/q/python3", rang=fp.RANG_APPLICATION, origine="QGIS")
    conda = fiche("/c/python3", rang=fp.RANG_GERE, origine="conda (base)")
    normal = fiche("/n/python3", rang=fp.RANG_ORDINAIRE)
    ordre = [f.chemin for f in fp.classer([qgis, conda, normal])]
    assert ordre == ["/n/python3", "/c/python3", "/q/python3"]


def test_hors_environnement_virtuel_avant_dedans():
    dedans = fiche("/a/python3", dans_venv=True)
    dehors = fiche("/b/python3", dans_venv=False)
    assert fp.classer([dedans, dehors])[0].chemin == "/b/python3"


def test_les_ecartes_ne_sont_pas_classes():
    bon = fiche("/b/python3")
    mauvais = fp.juger(fiche("/m/python3", version=(2, 7, 18)), (3, 10))
    assert [f.chemin for f in fp.classer([mauvais, bon])] == ["/b/python3"]


def test_classement_stable_a_egalite_parfaite():
    """Deux executions sur la meme machine doivent rendre le meme interpreteur."""
    a = fiche("/z/python3")
    b = fiche("/a/python3")
    assert fp.classer([a, b])[0].chemin == fp.classer([b, a])[0].chemin


# ------------------------------------------------------------------- AIW_PYTHON


def test_aiw_python_passe_devant_le_meilleur():
    """Un choix explicite ne se discute pas : c'est le seul moyen de designer
    un interpreteur que la recherche ne connait pas."""
    meilleur = fiche("/b/python3", version=(3, 13, 0))
    impose = fiche("/a/python3", version=(3, 10, 0))
    classe = fp.classer([meilleur, impose])
    assert [f.chemin for f in fp.impose(classe, "/a/python3")] == ["/a/python3", "/b/python3"]


def test_aiw_python_inutilisable_ne_remonte_pas():
    """Ecarte, il reste ecarte -- et l'installation continue avec un autre."""
    bon = fiche("/b/python3")
    classe = fp.classer([bon])
    assert [f.chemin for f in fp.impose(classe, "/absent/python3")] == ["/b/python3"]


def test_sans_aiw_python_le_classement_est_intact():
    classe = fp.classer([fiche("/b/python3"), fiche("/a/python3")])
    assert fp.impose(classe, None) == classe


# ----------------------------------------------------------------- enumerations


LANCEUR_MODERNE = """\
 -V:3.13 *        C:\\Users\\x\\AppData\\Local\\Programs\\Python\\Python313\\python.exe
 -V:3.10          C:\\Python310\\python.exe
"""

LANCEUR_ANCIEN = """\
Installed Pythons found by py Launcher for Windows
 -3.9-64         C:\\Python39\\python.exe
 -3.8-32         C:\\Python38-32\\python.exe
"""


def test_lecture_du_lanceur_py_moderne():
    assert fp.lire_lanceur_py(LANCEUR_MODERNE) == [
        r"C:\Users\x\AppData\Local\Programs\Python\Python313\python.exe",
        r"C:\Python310\python.exe",
    ]


def test_lecture_du_lanceur_py_ancien():
    """L'en-tete n'est pas une ligne de resultat : elle ne commence pas par un tiret."""
    assert fp.lire_lanceur_py(LANCEUR_ANCIEN) == [
        r"C:\Python39\python.exe",
        r"C:\Python38-32\python.exe",
    ]


def test_lecture_du_lanceur_py_vide():
    assert fp.lire_lanceur_py("") == []


def test_lecture_des_environnements_conda():
    texte = '{"envs": ["/opt/conda", "/opt/conda/envs/geo"]}'
    assert fp.lire_conda_envs(texte) == ["/opt/conda", "/opt/conda/envs/geo"]


def test_conda_illisible_ne_leve_pas():
    """conda ecrit parfois un avertissement avant son JSON : on n'en fait rien."""
    assert fp.lire_conda_envs("warning: ...") == []


# ------------------------------------------------------------------- filtrage


def _faux_python(dossier: Path, nom: str) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / nom
    cible.write_text("", encoding="utf-8")
    return cible


def test_seuls_les_noms_dinterpreteur_sont_retenus(tmp_path):
    trouves = {}
    for nom in ("python.exe", "python3", "python3.12", "pythonw.exe", "python3-config", "note.txt"):
        fp._ajouter(trouves, str(_faux_python(tmp_path, nom)), "test", 0)
    retenus = sorted(os.path.basename(f.chemin) for f in trouves.values())
    assert retenus == ["python.exe", "python3", "python3.12"]


def test_le_raccourci_du_microsoft_store_est_ecarte(tmp_path):
    """Il ouvre la boutique au lieu de lancer Python : il repondrait par un silence."""
    trouves = {}
    fp._ajouter(trouves, str(_faux_python(tmp_path / "WindowsApps", "python.exe")), "test", 0)
    assert trouves == {}


def test_un_chemin_absent_est_ignore(tmp_path):
    trouves = {}
    fp._ajouter(trouves, str(tmp_path / "nulle-part" / "python3"), "test", 0)
    assert trouves == {}


def test_le_meme_interpreteur_nest_ajoute_quune_fois(tmp_path):
    trouves = {}
    chemin = str(_faux_python(tmp_path, "python3"))
    fp._ajouter(trouves, chemin, "PATH", 0)
    fp._ajouter(trouves, chemin, "conda (base)", 1)
    assert len(trouves) == 1
    assert next(iter(trouves.values())).origine == "PATH"


def test_le_venv_du_depot_est_exclu(tmp_path, monkeypatch):
    """Sinon la deuxieme execution s'installerait a partir de sa propre sortie."""
    sous_venv = tmp_path / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    _faux_python(sous_venv, "python.exe" if os.name == "nt" else "python3")
    monkeypatch.setenv("PATH", str(sous_venv))
    monkeypatch.delenv("AIW_PYTHON", raising=False)
    # Interroger conda coute jusqu'a une minute et ne dit rien sur ce test.
    monkeypatch.setattr(fp, "_conda", lambda trouves: None)
    chemins = [f.chemin for f in fp.enumerer(str(tmp_path))]
    assert not any(".venv" in c for c in chemins)


# --------------------------------------------------------------------- sondage


def test_sondage_de_linterpreteur_courant():
    """La sonde tourne pour de vrai : c'est le seul test qui verifie son texte.

    Elle est ecrite en syntaxe Python 2 a dessein -- un `python.exe` d'OSGeo4W
    en 2.7 doit repondre "je suis en 2.7" et etre ecarte pour cette raison,
    plutot que de passer pour muet sur une `SyntaxError`.
    """
    resultat = fp.sonder(fp.Fiche(sys.executable, "test", 0))
    assert resultat.refus is None
    assert resultat.version[:2] == sys.version_info[:2]
    assert resultat.venv is True
    assert resultat.dans_venv == (sys.prefix != sys.base_prefix)


def test_sondage_dun_binaire_qui_nest_pas_python(tmp_path):
    faux = tmp_path / ("python.exe" if os.name == "nt" else "python3")
    faux.write_text("ceci n'est pas un interpreteur", encoding="utf-8")
    faux.chmod(0o755)
    assert fp.sonder(fp.Fiche(str(faux), "test", 0)).refus is not None


@pytest.mark.skipif(os.name != "nt", reason="chemins Windows")
def test_les_motifs_windows_sont_developpables():
    """Aucun motif ne doit lever, meme quand la variable n'existe pas."""
    for motif, _origine, _rang in fp.MOTIFS_WINDOWS:
        assert os.path.expandvars(motif)
