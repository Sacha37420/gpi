#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trouve tous les interpreteurs Python de la machine et retient le meilleur.

    python .ai_wrapper/scripts/find_python.py            # -> le chemin retenu sur stdout
    python .ai_wrapper/scripts/find_python.py --list     # -> le tableau seul, rien de retenu
    python .ai_wrapper/scripts/find_python.py --json     # -> tout ce qui a ete sonde

Pourquoi un script separe plutot que la recherche dans `install.bat` : sur une
machine d'entreprise, `python` n'est presque jamais dans le PATH, et les
interpreteurs utilisables sont ceux qu'une application a installes pour son
compte -- QGIS, OSGeo4W, Anaconda, Spyder, ArcGIS Pro, WinPython, uv, pyenv. Les
enumerer, les interroger un par un, les classer et expliquer les ecartes tient en
quelques dizaines de lignes ici, et en plusieurs centaines illisibles en batch.

Les scripts d'installation ne cherchent donc plus qu'**un** interpreteur, le
premier venu, pour lancer ce fichier. C'est lui qui trouve ensuite le bon, meme
si celui qui l'execute est trop vieux pour le projet.

Deux consequences sur l'ecriture de ce fichier :

* il ne depend que de la bibliotheque standard, comme `configure.py` : il tourne
  avant toute installation ;
* il evite les f-chaines, les annotations et les arguments par mot-clef seul,
  pour rester **analysable** par un Python 2. Un interpreteur d'amorce trop
  vieux rend alors un message clair au lieu d'une `SyntaxError` sans contexte --
  et OSGeo4W en traine encore.

stdout ne porte que le resultat -- le chemin retenu, ou le JSON. Tout le reste,
tableau compris, part sur stderr : c'est ce qui permet a `install.bat` de
capturer la reponse pendant que l'utilisateur lit le detail.
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

try:
    from concurrent.futures import ThreadPoolExecutor
except ImportError:  # pragma: no cover - Python sans concurrent.futures
    ThreadPoolExecutor = None

#: Doit rester aligne sur `requires-python` de `pyproject.toml`. Le SDK MCP ne
#: publie aucune version en-dessous : ce n'est pas une preference de ce depot.
MIN_DEFAUT = (3, 10)

#: Une sonde par candidat, plutot que de deduire la version du nom du fichier.
#: `python3.12` peut etre un lien vers autre chose, et un `python.exe` ne dit
#: rien du tout. Executee avec `-E -s` : ni PYTHONPATH ni site-packages
#: utilisateur, pour que `tkinter` et `venv` repondent sur l'installation elle-
#: meme et non sur ce que l'environnement courant y ajoute.
#:
#: Volontairement en syntaxe Python 2 : un `python.exe` d'OSGeo4W en 2.7 doit
#: repondre "je suis en 2.7" et etre ecarte pour cette raison, pas planter sur
#: une f-chaine et passer pour muet.
_SONDE = (
    "import json, sys\n"
    "d = {}\n"
    "d['version'] = list(sys.version_info[:3])\n"
    "d['executable'] = sys.executable\n"
    "d['prefix'] = sys.prefix\n"
    "d['base_prefix'] = getattr(sys, 'base_prefix', sys.prefix)\n"
    "try:\n"
    "    d['implementation'] = sys.implementation.name\n"
    "except Exception:\n"
    "    d['implementation'] = 'python2'\n"
    "for nom in ('venv', 'ensurepip', 'tkinter', 'ssl'):\n"
    "    try:\n"
    "        __import__(nom)\n"
    "        d[nom] = True\n"
    "    except Exception:\n"
    "        d[nom] = False\n"
    "sys.stdout.write(json.dumps(d))\n"
)

#: Un interpreteur injoignable en 25 s est un interpreteur casse. Le cas se voit
#: avec une installation conda posee sur un lecteur reseau deconnecte : sans
#: borne, la recherche s'arrete la, sans rien dire.
DELAI_SONDE = 25

#: Noms de fichiers acceptes : `python`, `python3`, `python3.12`, et leurs `.exe`.
#: Ecarte `pythonw.exe` (sans console, la sortie de la sonde se perdrait),
#: `python3-config`, `python3.12-gdb.py`.
_NOM_INTERPRETEUR = re.compile(r"^python(\d(\.\d+)?)?(\.exe)?$", re.IGNORECASE)

# --------------------------------------------------------------------- origines
#
# Le rang d'origine ne sert qu'a departager deux interpreteurs de meme version et
# de meme equipement. Il traduit un seul jugement : une installation Python
# ordinaire se met a jour et se reinstalle sans consequence, celle que porte une
# application se casse en cassant l'application.

RANG_ORDINAIRE = 0  # python.org, PATH, lanceur py, registre
RANG_GERE = 1  # conda, uv, pyenv, WinPython : geres par un outil
RANG_APPLICATION = 2  # QGIS, OSGeo4W, ArcGIS Pro, Spyder : propriete d'un logiciel

#: (motif de chemin, origine affichee, rang). Les variables `%NOM%` sont
#: developpees avant le glob ; une variable inconnue laisse le motif intact,
#: donc sans correspondance, ce qui est le comportement voulu.
MOTIFS_WINDOWS = (
    (r"%LOCALAPPDATA%\Programs\Python\Python3*\python.exe", "python.org (utilisateur)", RANG_ORDINAIRE),
    (r"%PROGRAMFILES%\Python3*\python.exe", "python.org (machine)", RANG_ORDINAIRE),
    (r"C:\Python3*\python.exe", "python.org", RANG_ORDINAIRE),
    # conda : la base, puis les environnements. Les deux emplacements par
    # utilisateur et les deux emplacements par machine sont couverts, parce
    # qu'aucun n'est majoritaire.
    (r"%USERPROFILE%\anaconda3\python.exe", "conda (base)", RANG_GERE),
    (r"%USERPROFILE%\miniconda3\python.exe", "conda (base)", RANG_GERE),
    (r"%USERPROFILE%\miniforge3\python.exe", "conda (base)", RANG_GERE),
    (r"%USERPROFILE%\mambaforge\python.exe", "conda (base)", RANG_GERE),
    (r"%USERPROFILE%\anaconda3\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%USERPROFILE%\miniconda3\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%USERPROFILE%\miniforge3\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%USERPROFILE%\mambaforge\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%LOCALAPPDATA%\miniforge3\python.exe", "conda (base)", RANG_GERE),
    (r"%LOCALAPPDATA%\miniforge3\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%LOCALAPPDATA%\Continuum\anaconda3\python.exe", "conda (base)", RANG_GERE),
    (r"%PROGRAMDATA%\Anaconda3\python.exe", "conda (base)", RANG_GERE),
    (r"%PROGRAMDATA%\Miniconda3\python.exe", "conda (base)", RANG_GERE),
    (r"%PROGRAMDATA%\miniforge3\python.exe", "conda (base)", RANG_GERE),
    (r"%PROGRAMDATA%\Anaconda3\envs\*\python.exe", "conda (env)", RANG_GERE),
    (r"%PROGRAMDATA%\Miniconda3\envs\*\python.exe", "conda (env)", RANG_GERE),
    # QGIS : l'installateur autonome et OSGeo4W ne rangent pas au meme endroit,
    # et le meme poste porte souvent les deux.
    (r"%PROGRAMFILES%\QGIS *\bin\python*.exe", "QGIS", RANG_APPLICATION),
    (r"%PROGRAMFILES%\QGIS *\apps\Python3*\python*.exe", "QGIS", RANG_APPLICATION),
    (r"C:\OSGeo4W\bin\python*.exe", "OSGeo4W", RANG_APPLICATION),
    (r"C:\OSGeo4W\apps\Python3*\python*.exe", "OSGeo4W", RANG_APPLICATION),
    (r"C:\OSGeo4W64\bin\python*.exe", "OSGeo4W", RANG_APPLICATION),
    (r"C:\OSGeo4W64\apps\Python3*\python*.exe", "OSGeo4W", RANG_APPLICATION),
    # Spyder autonome embarque son propre environnement conda.
    (r"%LOCALAPPDATA%\Programs\Spyder\Python\python.exe", "Spyder", RANG_APPLICATION),
    (r"%LOCALAPPDATA%\Programs\Spyder\python.exe", "Spyder", RANG_APPLICATION),
    (r"%PROGRAMFILES%\Spyder\Python\python.exe", "Spyder", RANG_APPLICATION),
    (r"%PROGRAMFILES%\ArcGIS\Pro\bin\Python\envs\*\python.exe", "ArcGIS Pro", RANG_APPLICATION),
    # WinPython : portable, donc n'importe ou. Les racines usuelles seulement.
    (r"%USERPROFILE%\WPy*\python*\python.exe", "WinPython", RANG_GERE),
    (r"C:\WPy*\python*\python.exe", "WinPython", RANG_GERE),
    (r"%LOCALAPPDATA%\WPy*\python*\python.exe", "WinPython", RANG_GERE),
    (r"%LOCALAPPDATA%\uv\python\*\python.exe", "uv", RANG_GERE),
    (r"%APPDATA%\uv\python\*\python.exe", "uv", RANG_GERE),
    (r"%USERPROFILE%\.pyenv\pyenv-win\versions\*\python.exe", "pyenv-win", RANG_GERE),
)

MOTIFS_POSIX = (
    ("/usr/bin/python3*", "systeme", RANG_ORDINAIRE),
    ("/usr/local/bin/python3*", "/usr/local", RANG_ORDINAIRE),
    ("/opt/homebrew/bin/python3*", "Homebrew", RANG_ORDINAIRE),
    ("/usr/local/opt/python*/bin/python3*", "Homebrew", RANG_ORDINAIRE),
    ("~/.pyenv/versions/*/bin/python3", "pyenv", RANG_GERE),
    ("~/.local/share/uv/python/*/bin/python3", "uv", RANG_GERE),
    ("~/anaconda3/bin/python3", "conda (base)", RANG_GERE),
    ("~/miniconda3/bin/python3", "conda (base)", RANG_GERE),
    ("~/miniforge3/bin/python3", "conda (base)", RANG_GERE),
    ("~/mambaforge/bin/python3", "conda (base)", RANG_GERE),
    ("~/anaconda3/envs/*/bin/python3", "conda (env)", RANG_GERE),
    ("~/miniconda3/envs/*/bin/python3", "conda (env)", RANG_GERE),
    ("~/miniforge3/envs/*/bin/python3", "conda (env)", RANG_GERE),
    ("/opt/conda/bin/python3", "conda (base)", RANG_GERE),
    ("/opt/conda/envs/*/bin/python3", "conda (env)", RANG_GERE),
    ("/Applications/QGIS*.app/Contents/MacOS/bin/python3*", "QGIS", RANG_APPLICATION),
    ("/Applications/Spyder.app/Contents/Resources/bin/python3", "Spyder", RANG_APPLICATION),
    (
        "/Library/Frameworks/Python.framework/Versions/*/bin/python3",
        "python.org",
        RANG_ORDINAIRE,
    ),
)


class Fiche(object):
    """Un interpreteur, tel qu'il a repondu a la sonde.

    Classe ordinaire et non `dataclass` : ce fichier doit rester lisible par un
    Python 3.6, ou `dataclasses` n'existe pas encore.
    """

    def __init__(self, chemin, origine, rang):
        self.chemin = chemin
        self.origine = origine
        self.rang = rang
        self.version = None  # tuple (3, 12, 7), ou None si la sonde a echoue
        self.venv = False
        self.ensurepip = False
        self.tkinter = False
        self.ssl = False
        self.dans_venv = False
        self.implementation = None
        self.refus = None  # raison de l'ecart, en clair

    @property
    def version_texte(self):
        if not self.version:
            return "-"
        return ".".join(str(n) for n in self.version)

    def en_dict(self):
        return {
            "chemin": self.chemin,
            "origine": self.origine,
            "version": self.version_texte,
            "venv": self.venv,
            "ensurepip": self.ensurepip,
            "tkinter": self.tkinter,
            "ssl": self.ssl,
            "dans_venv": self.dans_venv,
            "implementation": self.implementation,
            "retenu": self.refus is None,
            "refus": self.refus,
        }


# ------------------------------------------------------------------ enumeration


def _cle(chemin):
    """Identite d'un interpreteur pour la deduplication.

    `realpath` suit les liens : sur Debian, `python3`, `python3.11` et
    `/usr/bin/python3.11` sont le meme fichier et n'ont pas a etre sondes trois
    fois. `normcase` couvre la casse de Windows.
    """
    return os.path.normcase(os.path.realpath(chemin))


def _ajouter(trouves, chemin, origine, rang):
    """Retient un chemin s'il designe bien un interpreteur, et une seule fois."""
    if not chemin:
        return
    chemin = os.path.expanduser(os.path.expandvars(chemin))
    if not os.path.isfile(chemin):
        return
    if not _NOM_INTERPRETEUR.match(os.path.basename(chemin)):
        return
    # Le raccourci du Microsoft Store ouvre la boutique au lieu de lancer
    # Python. Il repondrait a la sonde par un silence, donc autant le nommer.
    # Comparaison en minuscules et non via `normcase` : `normcase` ne change
    # rien sous POSIX, et ce test doit se verifier partout, y compris depuis les
    # tests du depot qui tournent sur les deux familles de systemes.
    if "windowsapps" in chemin.lower():
        return
    cle = _cle(chemin)
    if cle in trouves:
        return
    trouves[cle] = Fiche(os.path.abspath(chemin), origine, rang)


def _glob(trouves, motifs):
    for motif, origine, rang in motifs:
        developpe = os.path.expanduser(os.path.expandvars(motif))
        try:
            resultats = glob.glob(developpe)
        except OSError:  # pragma: no cover - chemin reseau injoignable
            continue
        for chemin in sorted(resultats):
            _ajouter(trouves, chemin, origine, rang)


def _du_path(trouves):
    """Tout ce que le PATH contient et qui ressemble a un interpreteur.

    Un balayage des dossiers plutot que `shutil.which("python")` : le PATH d'une
    machine de developpement porte souvent `python3.11` et `python3.12` sans
    qu'aucun ne s'appelle `python`.
    """
    for dossier in os.environ.get("PATH", "").split(os.pathsep):
        if not dossier:
            continue
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        for nom in sorted(noms):
            if _NOM_INTERPRETEUR.match(nom):
                _ajouter(trouves, os.path.join(dossier, nom), "PATH", RANG_ORDINAIRE)


def _sortie(commande, delai=30):
    """Sortie standard d'une commande, ou None. Ne leve jamais."""
    try:
        processus = subprocess.Popen(
            commande,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
    except (OSError, ValueError):
        return None
    try:
        sortie, _ = processus.communicate(timeout=delai)
    except Exception:  # pragma: no cover - timeout ou processus recalcitrant
        try:
            processus.kill()
            processus.communicate()
        except Exception:
            pass
        return None
    if processus.returncode != 0:
        return None
    return sortie


def lire_lanceur_py(texte):
    """Chemins listes par `py --list-paths`, quelle que soit sa mise en forme.

    Deux formats coexistent selon l'age du lanceur :

        -V:3.12 *        C:\\Users\\x\\AppData\\Local\\Programs\\Python\\Python312\\python.exe
         -3.9-64         C:\\Python39\\python.exe

    Les deux finissent par le chemin, ce qui suffit : on prend la fin de ligne a
    partir de ce qui ressemble a un debut de chemin absolu.
    """
    chemins = []
    for ligne in (texte or "").splitlines():
        ligne = ligne.strip()
        if not ligne or not ligne.startswith("-"):
            continue
        trouve = re.search(r"([A-Za-z]:\\.+|/.+)$", ligne)
        if trouve:
            chemins.append(trouve.group(1).strip())
    return chemins


def _lanceur_py(trouves):
    """Le lanceur `py` connait les installations enregistrees, PATH ou non."""
    lanceur = shutil.which("py")
    if not lanceur:
        return
    for options in (["--list-paths"], ["-0p"]):
        texte = _sortie([lanceur] + options, delai=20)
        if texte:
            for chemin in lire_lanceur_py(texte):
                _ajouter(trouves, chemin, "lanceur py", RANG_ORDINAIRE)
            return


def lire_conda_envs(texte):
    """Chemins d'environnements dans la sortie de `conda env list --json`."""
    try:
        donnees = json.loads(texte or "")
    except ValueError:
        return []
    envs = donnees.get("envs") if isinstance(donnees, dict) else None
    return [x for x in envs if isinstance(x, str)] if isinstance(envs, list) else []


def _conda(trouves):
    """Environnements declares par conda, y compris hors des dossiers usuels.

    Interroger conda coute quelques secondes, mais c'est le seul moyen de voir
    un environnement cree ailleurs -- sur un autre disque, ou dans un dossier de
    projet. Les motifs de `MOTIFS_*` ne couvrent que les emplacements par defaut.
    """
    for programme in ("conda", "mamba", "micromamba"):
        # `shutil.which` applique PATHEXT : sous Windows, `conda` designe un
        # `conda.exe` que `Popen` seul ne saurait pas resoudre depuis `conda`.
        chemin = shutil.which(programme)
        if not chemin:
            continue
        texte = _sortie([chemin, "env", "list", "--json"], delai=60)
        if not texte:
            continue
        for prefixe in lire_conda_envs(texte):
            if os.name == "nt":
                _ajouter(trouves, os.path.join(prefixe, "python.exe"), "conda (env)", RANG_GERE)
            else:
                _ajouter(trouves, os.path.join(prefixe, "bin", "python3"), "conda (env)", RANG_GERE)
        return


def _registre(trouves):
    """Installations declarees dans le registre Windows.

    Couvre les installations "pour tous les utilisateurs" faites par un
    administrateur, qui ne sont ni dans le PATH de l'utilisateur courant, ni
    forcement connues du lanceur `py`.
    """
    if os.name != "nt":
        return
    try:
        import winreg
    except ImportError:  # pragma: no cover - Windows sans winreg
        return

    acces = [winreg.KEY_READ]
    for extra in ("KEY_WOW64_32KEY", "KEY_WOW64_64KEY"):
        drapeau = getattr(winreg, extra, None)
        if drapeau is not None:
            acces.append(winreg.KEY_READ | drapeau)

    for ruche in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for droits in acces:
            _registre_ruche(trouves, winreg, ruche, droits)


def _registre_ruche(trouves, winreg, ruche, droits):
    try:
        racine = winreg.OpenKey(ruche, r"Software\Python", 0, droits)
    except OSError:
        return
    with racine:
        for editeur in _sous_clefs(winreg, racine):
            try:
                clef_editeur = winreg.OpenKey(racine, editeur, 0, droits)
            except OSError:
                continue
            with clef_editeur:
                for tag in _sous_clefs(winreg, clef_editeur):
                    chemin = _chemin_installation(winreg, clef_editeur, tag, droits)
                    if chemin:
                        _ajouter(trouves, chemin, "registre (%s)" % editeur, RANG_ORDINAIRE)


def _sous_clefs(winreg, clef):
    noms = []
    index = 0
    while True:
        try:
            noms.append(winreg.EnumKey(clef, index))
        except OSError:
            break
        index += 1
    return noms


def _chemin_installation(winreg, clef_editeur, tag, droits):
    try:
        clef = winreg.OpenKey(clef_editeur, tag + r"\InstallPath", 0, droits)
    except OSError:
        return None
    with clef:
        # `ExecutablePath` quand elle existe : c'est le chemin exact, la valeur
        # par defaut n'etant qu'un dossier auquel il faut ajouter `python.exe`.
        try:
            valeur, _ = winreg.QueryValueEx(clef, "ExecutablePath")
            if valeur:
                return valeur
        except OSError:
            pass
        try:
            dossier, _ = winreg.QueryValueEx(clef, "")
        except OSError:
            return None
    if not dossier:
        return None
    return os.path.join(dossier, "python.exe")


def enumerer(racine_projet=None):
    """Tous les chemins d'interpreteurs de la machine, dedupliques.

    `racine_projet` sert a ecarter le `.venv` du depot : il n'existe pas encore
    au premier passage, et au second il est le resultat de l'installation, pas
    son point de depart.
    """
    trouves = {}
    _ajouter(trouves, os.environ.get("AIW_PYTHON"), "AIW_PYTHON", RANG_ORDINAIRE)
    _du_path(trouves)
    if os.name == "nt":
        _lanceur_py(trouves)
        _registre(trouves)
        _glob(trouves, MOTIFS_WINDOWS)
    else:
        _glob(trouves, MOTIFS_POSIX)
    _conda(trouves)

    if racine_projet:
        interdit = os.path.normcase(os.path.realpath(os.path.join(racine_projet, ".venv")))
        for cle in list(trouves):
            if cle.startswith(interdit + os.sep):
                del trouves[cle]

    return [trouves[cle] for cle in sorted(trouves)]


# ----------------------------------------------------------------------- sondage


def sonder(fiche):
    """Interroge l'interpreteur et remplit la fiche. Ne leve jamais."""
    try:
        processus = subprocess.Popen(
            [fiche.chemin, "-E", "-s", "-c", _SONDE],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
    except (OSError, ValueError):
        fiche.refus = "ne demarre pas"
        return fiche
    try:
        sortie, _ = processus.communicate(timeout=DELAI_SONDE)
    except Exception:
        try:
            processus.kill()
            processus.communicate()
        except Exception:
            pass
        fiche.refus = "aucune reponse en %d s" % DELAI_SONDE
        return fiche

    texte = (sortie or "").strip()
    debut = texte.rfind("{")
    if processus.returncode != 0 or debut < 0:
        fiche.refus = "ne repond pas"
        return fiche
    try:
        donnees = json.loads(texte[debut:])
    except ValueError:
        fiche.refus = "reponse illisible"
        return fiche

    fiche.version = tuple(donnees.get("version") or ())
    fiche.venv = bool(donnees.get("venv"))
    fiche.ensurepip = bool(donnees.get("ensurepip"))
    fiche.tkinter = bool(donnees.get("tkinter"))
    fiche.ssl = bool(donnees.get("ssl"))
    fiche.implementation = donnees.get("implementation")
    fiche.dans_venv = donnees.get("prefix") != donnees.get("base_prefix")
    return fiche


def sonder_tous(fiches):
    """Sonde en parallele : une trentaine de candidats, un demarrage chacun."""
    if ThreadPoolExecutor is None or len(fiches) < 2:  # pragma: no cover
        return [sonder(f) for f in fiches]
    executeur = ThreadPoolExecutor(max_workers=8)
    try:
        return list(executeur.map(sonder, fiches))
    finally:
        executeur.shutdown()


def juger(fiche, minimum):
    """Pose `fiche.refus` si l'interpreteur ne peut pas porter l'installation."""
    if fiche.refus:
        return fiche
    if not fiche.version:
        fiche.refus = "version inconnue"
    elif fiche.version < tuple(minimum):
        fiche.refus = "version < %s" % ".".join(str(n) for n in minimum)
    elif fiche.implementation not in (None, "cpython"):
        fiche.refus = "implementation %s" % fiche.implementation
    elif not fiche.venv:
        fiche.refus = "module venv absent"
    elif not fiche.ensurepip:
        # Debian et Ubuntu decoupent `ensurepip` dans `python3-venv`. Sans lui,
        # `python -m venv` echoue a la creation, apres avoir laisse un dossier
        # a moitie fait : autant l'ecarter avant.
        fiche.refus = "ensurepip absent (paquet python3-venv)"
    elif not fiche.ssl:
        fiche.refus = "module ssl absent (pip ne pourra rien telecharger)"
    return fiche


def classer(fiches):
    """Trie les fiches utilisables, meilleure d'abord.

    L'ordre suit une seule idee : ce qui rend la passerelle inutilisable passe
    avant ce qui la rend seulement plus ancienne.

    1. **tkinter d'abord.** Sans lui, la selection du dossier autorise est
       impossible sous Windows, et la passerelle ne sert plus a rien : ni
       fichier lisible, ni commande executable. Une version plus recente ne
       rachete pas cette absence.
    2. Puis la version, decroissante.
    3. Puis l'origine : une installation Python ordinaire avant un environnement
       gere, et un environnement gere avant le Python d'une application, qu'on
       ne casse pas sans casser l'application.
    4. Puis hors environnement virtuel, puis le chemin, pour que deux executions
       sur la meme machine rendent le meme resultat.
    """

    def cle(fiche):
        return (
            0 if fiche.tkinter else 1,
            tuple(-n for n in fiche.version),
            fiche.rang,
            1 if fiche.dans_venv else 0,
            os.path.normcase(fiche.chemin),
        )

    return sorted([f for f in fiches if f.refus is None], key=cle)


def impose(retenues, choix):
    """Remonte en tete l'interpreteur designe par `AIW_PYTHON`, s'il est utilisable.

    Le classement repond a la question "lequel prendre quand personne n'a
    tranche". Quand quelqu'un a tranche, il n'y a plus de question : un chemin
    pose dans `AIW_PYTHON` l'emporte sur le meilleur candidat, et c'est le seul
    moyen de designer un interpreteur que la recherche ne connait pas.

    S'il est inutilisable, il ne remonte pas -- il figure alors dans les ecartes
    avec sa raison, et l'installation continue avec le meilleur des autres
    plutot que de s'arreter.
    """
    if not choix:
        return retenues
    vise = _cle(choix)
    for rang, fiche in enumerate(retenues):
        if _cle(fiche.chemin) == vise:
            return [fiche] + retenues[:rang] + retenues[rang + 1 :]
    return retenues


# ------------------------------------------------------------------- restitution


def _dire(texte=""):
    sys.stderr.write(texte + "\n")


def afficher(retenues, ecartees):
    _dire()
    _dire(
        "Interpreteurs Python trouves : %d utilisable(s), %d ecarte(s)."
        % (len(retenues), len(ecartees))
    )
    if retenues:
        _dire()
        _dire("  %-9s %-8s %-20s %s" % ("version", "tkinter", "origine", "chemin"))
        for rang, fiche in enumerate(retenues):
            _dire(
                "  %-9s %-8s %-20s %s%s"
                % (
                    fiche.version_texte,
                    "oui" if fiche.tkinter else "NON",
                    fiche.origine[:20],
                    fiche.chemin,
                    "   <- retenu" if rang == 0 else "",
                )
            )
    if ecartees:
        _dire()
        _dire("  Ecartes :")
        for fiche in ecartees:
            _dire(
                "  %-9s %-20s %-32s %s"
                % (fiche.version_texte, fiche.origine[:20], fiche.refus, fiche.chemin)
            )
    _dire()


def _avertir(fiche):
    """Ce qu'il faut savoir sur l'interpreteur retenu avant de s'en servir."""
    if not fiche.tkinter:
        _dire("[--] Le meilleur interpreteur trouve n'a PAS tkinter.")
        if os.name == "nt":
            _dire("     La selection du dossier autorise sera alors impossible, donc la")
            _dire("     passerelle restera inutilisable. Installez plutot un Python de")
            _dire("     python.org (option \"pour moi uniquement\"), puis :")
            _dire("         set AIW_PYTHON=chemin\\vers\\python.exe")
        else:
            _dire("     Repli possible sur zenity ou kdialog, avec des dialogues moins")
            _dire("     detailles. Sinon : sudo apt install python3-tk")
    if fiche.rang == RANG_APPLICATION:
        _dire("[--] Cet interpreteur appartient a une application (%s)." % fiche.origine)
        _dire("     L'environnement virtuel cree a partir de lui fonctionne, mais il")
        _dire("     n'herite ni des bibliotheques ni des variables de cette")
        _dire("     application : les DLL de GDAL, notamment, ne suivent pas.")
    if fiche.dans_venv:
        _dire("[--] Cet interpreteur est lui-meme dans un environnement virtuel.")
        _dire("     Cela fonctionne, mais l'installation dependra de sa survie.")


def _dire_impose(fiches, choix):
    """Explique le sort reserve a `AIW_PYTHON`, quand il est renseigne.

    Un choix explicite qui n'aboutit pas doit se voir : sans ce message,
    l'installation reussirait avec un autre interpreteur, et la difference ne se
    remarquerait qu'a la premiere panne.
    """
    if not choix:
        return
    vise = _cle(choix)
    for fiche in fiches:
        if _cle(fiche.chemin) == vise:
            if fiche.refus:
                _dire("[--] AIW_PYTHON designe %s," % fiche.chemin)
                _dire("     ecarte : %s. La recherche a repris la main." % fiche.refus)
            else:
                _dire("[ok] AIW_PYTHON impose %s." % fiche.chemin)
            _dire()
            return
    _dire("[--] AIW_PYTHON vaut %s, qui n'est pas un interpreteur joignable." % choix)
    _dire("     La recherche a repris la main.")
    _dire()


def _aucun(ecartees, minimum):
    version = ".".join(str(n) for n in minimum)
    _dire("[!!] Aucun interpreteur Python %s+ utilisable sur cette machine." % version)
    _dire()
    if ecartees:
        _dire("     %d interpreteur(s) trouve(s), tous ecartes -- voir ci-dessus." % len(ecartees))
        trop_vieux = [f for f in ecartees if f.version and f.version < tuple(minimum)]
        if trop_vieux:
            recent = max(f.version for f in trop_vieux)
            _dire(
                "     Le plus recent est en %s. Le SDK MCP ne publie aucune version"
                % ".".join(str(n) for n in recent)
            )
            _dire("     en dessous de %s : ce plancher ne vient pas de ce depot." % version)
    else:
        _dire("     Aucun interpreteur n'a meme ete trouve.")
    _dire()
    if os.name == "nt":
        _dire("     Installation sans droits administrateur :")
        _dire("         winget install --id Python.Python.3.12 --source winget")
        _dire("     puis FERMEZ ET ROUVREZ ce terminal.")
        _dire()
        _dire("     Ou, si vous en connaissez un que la recherche n'a pas vu :")
        _dire("         set AIW_PYTHON=C:\\chemin\\vers\\python.exe")
    else:
        _dire("     Debian / Ubuntu : sudo apt install python3 python3-venv python3-tk")
        _dire("     Fedora          : sudo dnf install python3 python3-tkinter")
        _dire("     macOS           : brew install python-tk")
        _dire()
        _dire("     Ou : AIW_PYTHON=/chemin/vers/python sh .ai_wrapper/scripts/install.sh")


def _minimum(texte):
    morceaux = str(texte).split(".")
    try:
        return tuple(int(m) for m in morceaux)
    except ValueError:
        raise SystemExit("[!!] --min attend une version, par exemple 3.10")


def main(argv=None):
    # Le fichier reste analysable par un Python 2 pour que ce message-la puisse
    # s'afficher au lieu d'une `SyntaxError`. Il ne tourne pas pour autant :
    # `subprocess` n'y accepte pas de delai, et chaque sondage y resterait
    # suspendu.
    if sys.version_info < (3, 3):
        sys.stderr.write(
            "[!!] Ce script demande Python 3.3 ou plus pour tourner lui-meme.\n"
            "     Il en cherche ensuite un plus recent pour le projet.\n"
        )
        return 1

    analyseur = argparse.ArgumentParser(
        description="Trouve le meilleur interpreteur Python de la machine."
    )
    analyseur.add_argument(
        "--min",
        dest="minimum",
        default=".".join(str(n) for n in MIN_DEFAUT),
        help="Version minimale exigee. Defaut : %s." % ".".join(str(n) for n in MIN_DEFAUT),
    )
    analyseur.add_argument(
        "--list",
        dest="lister",
        action="store_true",
        help="Affiche le tableau et s'arrete, sans rien retenir.",
    )
    analyseur.add_argument(
        "--json",
        dest="json",
        action="store_true",
        help="Ecrit sur stdout tout ce qui a ete sonde, en JSON.",
    )
    analyseur.add_argument(
        "--quiet", dest="muet", action="store_true", help="N'affiche pas le tableau."
    )
    args = analyseur.parse_args(argv)
    minimum = _minimum(args.minimum)

    racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fiches = [juger(f, minimum) for f in sonder_tous(enumerer(racine))]
    retenues = impose(classer(fiches), os.environ.get("AIW_PYTHON"))
    ecartees = [f for f in fiches if f.refus is not None]

    if not args.muet:
        afficher(retenues, ecartees)
    _dire_impose(fiches, os.environ.get("AIW_PYTHON"))

    if args.json:
        sys.stdout.write(
            json.dumps(
                {
                    "minimum": ".".join(str(n) for n in minimum),
                    "retenu": retenues[0].chemin if retenues else None,
                    "interpreteurs": [f.en_dict() for f in retenues + ecartees],
                },
                indent=2,
            )
            + "\n"
        )
        return 0 if retenues else 1

    if args.lister:
        return 0 if retenues else 1

    if not retenues:
        _aucun(ecartees, minimum)
        return 1

    _avertir(retenues[0])
    sys.stdout.write(retenues[0].chemin + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
