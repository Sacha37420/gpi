#!/usr/bin/env python3
"""Régénère la fiche des noms réservés depuis le catalogue (transversalité, lot 9).

    venv/bin/python pyabcd/scripts/generer_fiche_noms_reserves.py          # écrit la fiche
    venv/bin/python pyabcd/scripts/generer_fiche_noms_reserves.py --check  # échoue si elle a dérivé

La fiche, `.doc/documentation_utilisateur/inputs_transversaux/README.md`, n'est
jamais modifiée à la main : `transversalite.documentation.fiche_markdown` la
produit, et `test_transversalite` échoue si celle du dépôt n'est plus la même.
Ni Django ni base : même chargement que `verifier_noms_transversaux.py`.
"""
import os
import sys
import types

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# `pyabcd/api/__init__.py` importe tous les endpoints (et le bilan thermique) :
# un paquet vide pointant sur le bon dossier suffit, comme dans
# `verifier_noms_transversaux.py` et `run_pure_tests.py`.
_api = types.ModuleType("pyabcd.api")
_api.__path__ = [os.path.join(BASE, "pyabcd", "api")]
_api.__package__ = "pyabcd.api"
import pyabcd  # noqa: E402

sys.modules["pyabcd.api"] = _api
pyabcd.api = _api

from pyabcd.api.v1.transversalite.documentation import fiche_markdown  # noqa: E402

FICHE = os.path.join(os.path.dirname(BASE), ".doc", "documentation_utilisateur",
                     "inputs_transversaux", "README.md")


def main(argv):
    attendu = fiche_markdown()
    if "--check" in argv:
        try:
            with open(FICHE, encoding="utf-8") as fichier:
                actuel = fichier.read()
        except FileNotFoundError:
            actuel = None
        if actuel != attendu:
            print(f"La fiche {FICHE} n'est plus celle du catalogue : relancez ce script sans --check.")
            return 1
        print("Fiche à jour.")
        return 0
    os.makedirs(os.path.dirname(FICHE), exist_ok=True)
    with open(FICHE, "w", encoding="utf-8") as fichier:
        fichier.write(attendu)
    print(f"Fiche écrite : {FICHE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
