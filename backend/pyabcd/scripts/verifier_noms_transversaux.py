"""Les noms réservés de la transversalité entrent-ils en conflit avec l'existant ?

**Pourquoi ce script, et pas une requête en base.** Les bases de production ne
sont ni lisibles ni consultables : la question se tranche donc sur la seule
source disponible dans le dépôt, et elle est bonne — les méthodes de calcul
déployées y sont décrites en entier :

- `pyabcd/migrations/data/inputs.sql` et `indicators.sql` : export des neuf
  premières méthodes (cf. `migrations/data/README.md`) ;
- `pyabcd/migrations/00*.py` : les treize méthodes « IDF », déclarées en Python
  par `generer_migration_kind.py`.

Deux conflits possibles, et ils ne coûtent pas la même chose :

1. **Collision de colonne** — un nom existant qui se simplifie comme un nom
   réservé. Conséquence : la projection écraserait de la donnée saisie, et rien
   ne le dirait. C'est bloquant, et cela oblige à renommer l'entrée du
   catalogue.
2. **Préfixe réservé déjà employé** — un nom existant qui commence par « BT »
   ou « PR ». Conséquence : la règle des préfixes (`catalogue.verdict`)
   refuserait le réimport d'un classeur qui marchait. C'est une régression, et
   elle oblige soit à renommer l'entrée existante, soit à prévoir une
   dérogation nommée.

Le balayage est volontairement **trop large** : il examine *toutes* les chaînes
de caractères des fichiers, pas seulement la colonne `name`. Un faux positif ne
coûte qu'une lecture ; un faux négatif coûte une colonne écrasée en production.

Usage, depuis `backend/` :

    python pyabcd/scripts/verifier_noms_transversaux.py

Sortie : un compte rendu, et un code de retour non nul s'il reste un conflit.
"""

import ast
import os
import re
import sys
import types

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# `pyabcd/api/__init__.py` importe les ~70 modules d'endpoints, dont le bilan
# thermique et donc trimesh, rtree et laspy. Rien de cela n'est nécessaire pour
# comparer des chaînes de caractères : on déclare un paquet `pyabcd.api` vide
# mais pointant sur le bon dossier, dont les sous-modules s'importent
# normalement et dont l'`__init__` ne s'exécute pas. Même procédé, et mêmes
# raisons, que `backend/run_pure_tests.py`.
_api = types.ModuleType("pyabcd.api")
_api.__path__ = [os.path.join(BASE, "pyabcd", "api")]
_api.__package__ = "pyabcd.api"
import pyabcd

sys.modules["pyabcd.api"] = _api
pyabcd.api = _api

from pyabcd.api.v1.transversalite import catalogue as cat
from pyabcd.api.v1.Utils.Text import simplify

MIGRATIONS = os.path.join(BASE, "pyabcd", "migrations")
DONNEES = os.path.join(MIGRATIONS, "data")

#: Un littéral SQL entre apostrophes, les apostrophes doublées comprises.
_LITTERAL_SQL = re.compile(r"'((?:[^']|'')*)'", re.DOTALL)


def chaines_d_un_sql(chemin):
    """Toutes les chaînes d'un fichier SQL."""
    with open(chemin, encoding="utf-8") as fichier:
        texte = fichier.read()
    return [m.group(1).replace("''", "'") for m in _LITTERAL_SQL.finditer(texte)]


def chaines_d_un_python(chemin):
    """Toutes les chaînes d'un fichier Python, par l'arbre syntaxique.

    `ast` plutôt qu'une expression régulière : ces migrations portent des aides
    en HTML pleines d'apostrophes et de guillemets, qu'aucun motif ne découpe
    correctement. L'arbre, lui, ne se trompe pas.
    """
    with open(chemin, encoding="utf-8") as fichier:
        arbre = ast.parse(fichier.read(), filename=chemin)
    return [n.value for n in ast.walk(arbre)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def fichiers_examines():
    for nom in sorted(os.listdir(DONNEES)):
        if nom.endswith(".sql"):
            yield os.path.join(DONNEES, nom), chaines_d_un_sql
    for nom in sorted(os.listdir(MIGRATIONS)):
        if nom.endswith(".py") and nom[0].isdigit():
            yield os.path.join(MIGRATIONS, nom), chaines_d_un_python


def main():
    colonnes_reservees = cat.colonnes()
    par_colonne = cat.par_colonne()

    collisions = {}   # colonne réservée -> {chaîne existante}
    prefixes = {}     # chaîne existante -> fichier
    examines = 0
    chaines_vues = 0

    for chemin, lecteur in fichiers_examines():
        try:
            chaines = lecteur(chemin)
        except (OSError, SyntaxError, ValueError) as exc:
            print(f"  ! {os.path.basename(chemin)} illisible : {exc}")
            continue
        examines += 1
        chaines_vues += len(chaines)
        for chaine in chaines:
            colonne = simplify(chaine)
            if colonne in colonnes_reservees:
                collisions.setdefault(colonne, set()).add(chaine[:120])
            if cat.porte_un_prefixe_reserve(chaine):
                prefixes.setdefault(chaine[:120], os.path.basename(chemin))

    print(f"Catalogue : {len(cat.CATALOGUE)} noms réservés, "
          f"{len(colonnes_reservees)} colonnes distinctes.")
    print(f"Examiné : {examines} fichiers, {chaines_vues} chaînes de caractères.\n")

    if collisions:
        print("CONFLIT BLOQUANT — collision de colonne :")
        for colonne, chaines in sorted(collisions.items()):
            print(f"  {colonne!r} ← nom réservé « {par_colonne[colonne].nom} »")
            for chaine in sorted(chaines):
                print(f"      existant : {chaine!r}")
    else:
        print("Aucune collision de colonne : aucun nom réservé ne se simplifie "
              "comme une chaîne existante.")

    if prefixes:
        print("\nRÉGRESSION POSSIBLE — préfixe réservé déjà employé :")
        for chaine, fichier in sorted(prefixes.items()):
            print(f"  {chaine!r}  ({fichier})")
    else:
        print("Aucun nom existant ne commence par « BT » ou « PR » : la règle des "
              "préfixes ne refuse aucun classeur qui marchait.")

    return 1 if (collisions or prefixes) else 0


if __name__ == "__main__":
    sys.exit(main())
