#!/usr/bin/env bash
# Installe l'environnement du projet : trouve un interpreteur Python, cree
# .venv a la racine du projet, y installe les dependances, et s'assure que
# .venv ne partira jamais dans un commit.
#
# Ce script n'est pas execute par la passerelle aiw : c'est un livrable, a
# lancer soi-meme (./scripts/install.sh depuis n'importe ou).
#
# Pour imposer un interpreteur precis plutot que la recherche automatique :
#   PYTHON_BIN=/chemin/vers/python ./scripts/install.sh
set -euo pipefail

RACINE_PROJET="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RACINE_PROJET"

trouver_python() {
  # 1) le python du PATH
  for candidat in python3 python; do
    if command -v "$candidat" >/dev/null 2>&1; then
      command -v "$candidat"
      return 0
    fi
  done

  # 2) un python conda (variable d'environnement, puis emplacements usuels --
  #    ajoute les tiens ici si ton installation differe)
  for candidat in \
    "${CONDA_PREFIX:-}/bin/python" \
    "${CONDA_EXE:-}" \
    "$HOME/miniconda3/bin/python" \
    "$HOME/anaconda3/bin/python" \
    "/opt/miniconda3/bin/python" \
    "/opt/anaconda3/bin/python"
  do
    if [ -n "$candidat" ] && [ -x "$candidat" ]; then
      echo "$candidat"
      return 0
    fi
  done

  # 3) le python embarque par un logiciel tiers (Spyder, puis QGIS) --
  #    emplacements usuels, a completer si l'utilisateur en cite d'autres
  if [ -x "$HOME/.local/share/spyder-ide/envs/spyder-runtime/bin/python" ]; then
    echo "$HOME/.local/share/spyder-ide/envs/spyder-runtime/bin/python"
    return 0
  fi
  for base in /usr/lib/qgis /opt/qgis /Applications/QGIS.app/Contents/MacOS; do
    if [ -x "$base/bin/python3" ]; then
      echo "$base/bin/python3"
      return 0
    fi
  done

  return 1
}

if [ -n "${PYTHON_BIN:-}" ]; then
  echo "Python impose par PYTHON_BIN : $PYTHON_BIN"
else
  if ! PYTHON_BIN="$(trouver_python)"; then
    echo "[!!] Aucun interpreteur Python trouve (PATH, conda, Spyder, QGIS)." >&2
    echo "Installe Python, ou relance avec PYTHON_BIN=/chemin/vers/python ./scripts/install.sh" >&2
    exit 1
  fi
fi

echo "Python retenu : $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"

if [ ! -d ".venv" ]; then
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

python -m pip install --upgrade pip
{{COMMANDE_INSTALL_DEPENDANCES}}

# .venv ne doit jamais partir dans un commit.
if [ -f .gitignore ]; then
  grep -qxF '.venv/' .gitignore || echo '.venv/' >> .gitignore
else
  echo '.venv/' > .gitignore
fi

echo "Environnement pret. Pour l'activer manuellement : source .venv/bin/activate"
