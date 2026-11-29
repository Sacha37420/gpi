#!/usr/bin/env python3
"""
Lance tous les tests du chantier « affichage des formules et conseils ».

Le backend n'a pas de harnais de test : les tests du dépôt sont des scripts
autonomes, lancés un par un. Ce fichier n'en est pas un de plus — c'est
seulement le lanceur qui les enchaîne et rend un compte unique, pour qu'une
reprise n'ait qu'une commande à retenir.

    python test_affichage_formules.py

Chaque script reste lançable seul, et c'est voulu : quand un seul échoue, on
veut pouvoir le relancer sans les autres.
"""
import os
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))

SCRIPTS = [
    ("Registre des fonctions (dérive des deux dispatchs)", "test_function_registry.py"),
    ("Consolidations — D3 et D4", "test_consolidation.py"),
    ("Constructeur d'arbre — lot 0", "test_formula_tree_builder.py"),
    ("Conseils et compilateur de règles — lots 5 et 7", "test_conseils.py"),
    ("Vérificateur d'import — lot 6", "test_import_checks.py"),
    ("Trous de couverture du § 7.11", "test_trous_moteur.py"),
]


def main():
    resultats = []
    for titre, script in SCRIPTS:
        chemin = os.path.join(ICI, script)
        print()
        print("=" * 72)
        print(f"  {titre}")
        print(f"  {script}")
        print("=" * 72)
        if not os.path.exists(chemin):
            print(f"  [ABSENT] {chemin}")
            resultats.append((titre, script, None))
            continue
        code = subprocess.call([sys.executable, chemin], cwd=ICI)
        resultats.append((titre, script, code))

    print()
    print("=" * 72)
    print("  Récapitulatif")
    print("=" * 72)
    echecs = 0
    for titre, script, code in resultats:
        if code is None:
            etat = "ABSENT"
        elif code == 0:
            etat = "OK"
        else:
            etat = f"ÉCHEC ({code})"
            echecs += 1
        print(f"  [{etat:>12}] {titre}")

    print()
    if echecs:
        print(f"❌ {echecs} script(s) en échec sur {len(resultats)}.")
        return 1
    print(f"✅ {len(resultats)} script(s), tous passés.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
