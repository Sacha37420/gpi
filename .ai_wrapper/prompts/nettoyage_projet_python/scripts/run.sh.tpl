#!/usr/bin/env bash
# Lance {{NOM_PROGRAMME}} ({{CHEMIN_RELATIF_AFFICHE}}) dans l'environnement du
# projet. Si l'environnement n'existe pas encore, installe-le d'abord.
#
# Ce script n'est pas execute par la passerelle aiw : c'est un livrable, a
# lancer soi-meme (./scripts/{{NOM_SCRIPT}} [arguments...]).
set -euo pipefail

ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ICI"

if [ ! -d "../.venv" ]; then
  echo "Environnement absent -- installation..."
  ./install.sh
fi

# shellcheck disable=SC1091
source ../.venv/bin/activate
exec python "{{CHEMIN_RELATIF_DEPUIS_SCRIPTS}}" "$@"
