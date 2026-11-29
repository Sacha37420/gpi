#!/usr/bin/env sh
# Installation de bout en bout sous Linux et macOS.
#
#   sh .ai_wrapper/scripts/install.sh
#
# Le script trouve un Python utilisable, cree l'environnement virtuel, installe
# le paquet et Chromium, puis inscrit les chemins locaux dans les fichiers de
# configuration. Il est reentrant : le relancer repare une installation
# partielle sans rien casser.
#
# Ce qu'il ne peut pas faire : choisir le dossier de travail a votre place. Cette
# selection ouvre une fenetre et n'appartient qu'a vous.

set -eu

# Deux crans, pas un : ce script vit dans `.ai_wrapper/scripts/`. On se place a
# la racine du depot parce que c'est la que vivent les dossiers imposes par les
# agents (`.claude/`, `.vscode/`, `.vibe/`), que configure.py doit ecrire, et
# que l'emplacement de l'environnement virtuel s'y decide (voir plus bas).
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"

OK="[ok]"
KO="[!!]"
WARN="[--]"

# --------------------------------------------------------------- interpreteur
#
# En deux temps : ce script cherche **un** Python, le premier venu, et delegue a
# `.ai_wrapper/scripts/find_python.py` la recherche du bon. Ce dernier connait le PATH,
# conda, pyenv, uv, Homebrew, les frameworks macOS et les Python d'application
# (QGIS, Spyder), les interroge un par un et les classe -- tkinter d'abord,
# version ensuite, parce qu'un interpreteur sans tkinter rend la selection du
# dossier autorise impossible et la passerelle inutilisable.
#
# La liste ci-dessous n'a donc pas a etre exhaustive : elle sert a demarrer,
# meme avec un interpreteur trop vieux pour le projet.

# Amorce = existe, repond, et est en 3.6 ou plus -- seule exigence de
# `find_python.py`, qui verifie ensuite la version reellement demandee.
bootable() {
    [ -n "${1:-}" ] || return 1
    command -v "$1" >/dev/null 2>&1 || [ -x "$1" ] || return 1
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 6) else 1)' >/dev/null 2>&1
}

find_boot() {
    # `set -u` ferait echouer le script sur un HOME absent -- cron, conteneur.
    maison="${HOME:-/nonexistent}"
    for candidate in \
        "${AIW_PYTHON:-}" \
        python3 python \
        /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3 \
        "$maison/anaconda3/bin/python3" "$maison/miniconda3/bin/python3" \
        "$maison/miniforge3/bin/python3" "$maison/mambaforge/bin/python3" \
        /opt/conda/bin/python3
    do
        if bootable "$candidate"; then
            command -v "$candidate" || echo "$candidate"
            return 0
        fi
    done
    # Les emplacements a joker se resolvent apres, pour ne pas payer le glob
    # quand un `python3` du PATH suffit.
    for candidate in \
        "$maison"/.pyenv/versions/*/bin/python3 \
        "$maison"/.local/share/uv/python/*/bin/python3 \
        /Applications/QGIS*.app/Contents/MacOS/bin/python3
    do
        if bootable "$candidate"; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

printf '%s\n' "Recherche d'un interpreteur Python..."
if ! BOOT=$(find_boot); then
    cat >&2 <<'EOF'
[!!] Aucun interpreteur Python n'a ete trouve sur cette machine.

     Cherche dans : $AIW_PYTHON, le PATH, /usr/bin, Homebrew, conda, pyenv, uv.

     Debian / Ubuntu : sudo apt install python3 python3-venv python3-tk
     Fedora          : sudo dnf install python3 python3-tkinter
     macOS           : brew install python-tk
     Ou indiquez-en un : AIW_PYTHON=/chemin/vers/python sh .ai_wrapper/scripts/install.sh
EOF
    exit 1
fi

# La sortie standard de `find_python.py` ne porte que le chemin retenu ; le
# tableau des candidats et les avertissements partent sur stderr, et s'affichent
# donc pendant la capture.
if ! PYTHON=$("$BOOT" .ai_wrapper/scripts/find_python.py); then
    exit 1
fi
printf '%s %s (%s)\n' "$OK" "$PYTHON" "$("$PYTHON" -c 'import platform; print(platform.python_version())')"

# ------------------------------------------------------------------ le paquet
#
# Ou vit l'environnement depend de ce qu'est ce depot, et le marqueur
# `.ai_wrapper/.installed` -- pose par `integrate.py` -- distingue les deux cas :
#
# * depot INVITE (marqueur present) : l'environnement descend sous
#   `.ai_wrapper/.venv`. Un projet Python porte deja son `.venv` a la racine ;
#   installer la passerelle dedans y verserait numpy, pandas, geopandas,
#   rasterio, pytest et ruff, avec les conflits de versions que cela suppose.
#   Deux environnements, deux vies : c'est la seule facon de garantir que
#   l'installation n'a rien change au projet.
# * depot SOURCE (marqueur absent) : `.venv` a la racine, disposition
#   historique, ou la passerelle *est* le projet.
#
# `configure.py` cherche dans le meme ordre, et le bloc `.gitignore` pose chez
# l'hote ignore `.ai_wrapper/.venv/`.
if [ -f ".ai_wrapper/.installed" ]; then
    VENV_DIR=".ai_wrapper/.venv"
else
    VENV_DIR=".venv"
fi

# Un environnement deja present n'est jamais recree : il porte l'installation en
# cours, et l'effacer d'office ferait perdre plusieurs centaines de Mo pour une
# execution qui ne devait rien changer. Mais s'il vient d'un autre interpreteur
# que celui retenu, il faut le dire : sinon la recherche aurait trouve le bon
# Python sans que rien ne s'en serve.
if [ -x "$VENV_DIR/bin/python" ]; then
    BASE_VENV=$("$VENV_DIR/bin/python" -c 'import sys; print(sys.base_prefix)' 2>/dev/null || true)
    BASE_CHOISI=$("$PYTHON" -c 'import sys; print(sys.base_prefix)' 2>/dev/null || true)
    if [ "$BASE_VENV" != "$BASE_CHOISI" ]; then
        printf '%s Le %s existant vient d un autre interpreteur : %s\n' "$WARN" "$VENV_DIR" "$BASE_VENV"
        printf '     Il est conserve tel quel. Pour repartir de celui retenu ci-dessus :\n'
        printf '         rm -rf %s    puis relancez ce script.\n' "$VENV_DIR"
    fi
fi

if [ ! -x "$VENV_DIR/bin/python" ]; then
    printf '%s\n' "Creation de l'environnement virtuel..."
    "$PYTHON" -m venv "$VENV_DIR"
fi
VENV="$VENV_DIR/bin/python"
printf '%s environnement virtuel : %s\n' "$OK" "$ROOT/$VENV_DIR"

printf '%s\n' "Installation du paquet et de ses dependances..."
"$VENV" -m pip install --quiet --upgrade pip
# `.ai_wrapper[dev]` et non `.[dev]` : le `pyproject.toml` est descendu avec les
# sources, pour qu'un depot invite garde le sien a la racine sans collision.
"$VENV" -m pip install --quiet -e ".ai_wrapper[dev]"
printf '%s paquet installe\n' "$OK"

printf '%s\n' "Installation de Chromium pour Playwright (peut prendre une minute)..."
if "$VENV" -m playwright install chromium; then
    printf '%s Chromium installe\n' "$OK"
else
    printf '%s Chromium non installe. Les outils navigateur ne fonctionneront pas.\n' "$WARN"
    printf '     Reessayez plus tard : %s -m playwright install chromium\n' "$VENV"
fi

# --------------------------------------------------------------- les chemins

printf '%s\n' "Inscription des chemins locaux..."
"$VENV" .ai_wrapper/scripts/configure.py

# ------------------------------------------------------------------ controles

if ! "$VENV" -c 'import tkinter' >/dev/null 2>&1; then
    if command -v zenity >/dev/null 2>&1 || command -v kdialog >/dev/null 2>&1; then
        printf '%s tkinter absent : repli sur zenity/kdialog. Dialogues moins detailles.\n' "$WARN"
    else
        cat >&2 <<'EOF'
[!!] Aucun canal de validation graphique n'est disponible (ni tkinter, ni
     zenity, ni kdialog). En l'etat, toute action sensible sera REFUSEE : c'est
     le comportement voulu, une action non validable ne devient jamais une
     action autorisee.

     Debian / Ubuntu : sudo apt install python3-tk
     Fedora          : sudo dnf install python3-tkinter
EOF
    fi
fi

printf '\n'
"$VENV" -m aiw.cli doctor || true

cat <<EOF

------------------------------------------------------------------------
Il reste une etape, et elle vous appartient : choisir le dossier dans
lequel l'IA sera autorisee a travailler. Tant que ce choix n'est pas
fait, aucun fichier n'est lisible et aucune commande n'est executable.

    $VENV_DIR/bin/aiw select-workspace     # ouvre une fenetre de selection
    $VENV_DIR/bin/aiw test-dialog          # verifie le canal de validation

\`test-dialog\` est le test qui compte : si aucune fenetre n'apparait, le
serveur refusera toute action sensible, par construction.
------------------------------------------------------------------------
EOF
