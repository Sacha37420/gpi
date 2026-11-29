#!/usr/bin/env sh
# Installe la passerelle dans un depot tiers, de bout en bout.
#
#   sh .ai_wrapper/scripts/integrate.sh                 (ouvre un selecteur)
#   sh .ai_wrapper/scripts/integrate.sh /chemin/depot   (sans fenetre)
#
# Trois etapes, dans cet ordre :
#   1. choisir le depot cible ;
#   2. `integrate.py` y copie la charge utile et fusionne les fichiers partages
#      -- en mise a jour si la passerelle y est deja ;
#   3. l'installeur de la CIBLE y cree son environnement et inscrit ses chemins
#      locaux.
#
# Ce qu'il ne fait PAS : desinstaller avant de reinstaller. Voir l'etape 2.
#
# Ce qu'il ne peut pas faire : choisir le dossier de travail de l'IA. Cette
# selection-la se fait dans la cible, apres coup, et n'appartient qu'a vous.

set -eu

# Deux crans : ce script vit dans `.ai_wrapper/scripts/`. On se place a la
# racine du depot SOURCE, celui qui porte la passerelle a installer.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"

OK="[ok]"
KO="[!!]"
WARN="[--]"

# --------------------------------------------------------------- interpreteur
#
# Bien plus court que dans `install.sh`, et c'est justifie : on integre depuis un
# depot ou la passerelle est **deja installee**, donc son `.venv` existe. Les
# replis couvrent le cas d'un clone frais -- `integrate.py` ne depend que de la
# bibliotheque standard, n'importe quel Python recent fait l'affaire.

PY=""
if [ -x ".ai_wrapper/.venv/bin/python" ]; then
    PY=".ai_wrapper/.venv/bin/python"
elif [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
else
    for candidate in "${AIW_PYTHON:-}" python3 python; do
        [ -n "$candidate" ] || continue
        if command -v "$candidate" >/dev/null 2>&1; then
            PY="$candidate"
            break
        fi
    done
fi

if [ -z "$PY" ]; then
    echo "$KO Aucun interpreteur Python trouve."
    echo "     Installez d'abord la passerelle ici : sh .ai_wrapper/scripts/install.sh"
    exit 1
fi

# ------------------------------------------------------------------- la cible

CIBLE="${1:-}"
if [ -z "$CIBLE" ]; then
    echo "Choisissez le depot dans lequel installer la passerelle..."
    # `set -e` ferait sortir sur une annulation avant qu'on ait pu la
    # distinguer d'une panne : on capture le code plutot que de le subir.
    CIBLE=$("$PY" .ai_wrapper/scripts/select_folder.py \
        "Depot dans lequel installer la passerelle aiw" \
        "sh .ai_wrapper/scripts/integrate.sh <chemin-du-depot>") || {
        code=$?
        [ "$code" -eq 1 ] && exit 1
        exit "$code"
    }
fi

if [ ! -d "$CIBLE" ]; then
    echo "$KO Dossier introuvable : $CIBLE"
    exit 1
fi
CIBLE=$(CDPATH= cd -- "$CIBLE" && pwd)
echo "$OK cible : $CIBLE"

# ----------------------------------------------- installation ou mise a jour
#
# Le manifeste `.ai_wrapper.json` vit a la racine de l'hote et signe une
# installation existante. Sa presence decide du mode, et `integrate.py` refuse
# de toute facon d'ecraser sans `--update` : on lui evite un aller-retour.
#
# On ne desinstalle JAMAIS d'abord. `--update` remplace toute la charge utile et
# retire les fichiers obsoletes, retouches comprises ; un `--uninstall` prealable
# ne ferait que perdre le manifeste qui dit lesquels.

MODE=""
if [ -f "$CIBLE/.ai_wrapper.json" ]; then
    MODE="--update"
    echo "$WARN Installation existante detectee : mise a jour."
fi

echo
echo "Copie de la charge utile..."
# shellcheck disable=SC2086
"$PY" .ai_wrapper/scripts/integrate.py "$CIBLE" $MODE

# ------------------------------------------------ environnement de la cible
#
# C'est l'installeur de la CIBLE qui finit le travail, pas une reimplementation
# ici : il cree l'environnement virtuel, installe le paquet et Chromium, puis
# lance `configure.py` -- qui inscrit les chemins de cette machine et complete la
# liste d'outils de `.vibe/config.toml`. Le refaire a la main ferait deux
# installeurs a maintenir, et c'est le second qui prendrait du retard.

if [ ! -f "$CIBLE/.ai_wrapper/scripts/install.sh" ]; then
    echo
    echo "$KO L'installeur de la cible est absent apres la copie :"
    echo "         $CIBLE/.ai_wrapper/scripts/install.sh"
    exit 1
fi

echo
echo "Installation dans la cible..."
(cd "$CIBLE" && sh .ai_wrapper/scripts/install.sh)

echo
echo "------------------------------------------------------------------------"
echo "Passerelle installee dans :"
echo "    $CIBLE"
echo
echo "Il reste une etape, et elle appartient a l'utilisateur de ce depot-la :"
echo "choisir le dossier dans lequel l'IA sera autorisee a travailler."
echo "------------------------------------------------------------------------"
