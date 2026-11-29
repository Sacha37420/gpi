#!/usr/bin/env python3
"""
Test du registre des fonctions — et surtout, **détection de dérive**.

C'est le seul test de ce lot qui vaut par lui-même plutôt que par ce qu'il
vérifie. `function_registry` déclare à la main quelle fonction est évaluable et
par quel moteur. Une déclaration à la main dérive dès que quelqu'un ajoute une
branche à l'un des deux dispatchs sans y penser — et une dérive est
silencieuse : l'écran annoncerait « évaluable en SQL » une fonction qui fait
basculer le kind entier en repli Python, ou refuserait à l'import une fonction
qu'on vient d'implémenter.

Ce fichier lit donc **les deux dispatchs réels**, dans leur source, et compare.
Il échoue bruyamment à la première divergence. C'est ce test qui aurait attrapé
d'un coup les quatre défauts recensés : `RECHERCHEX` traduite vers un
`XLOOKUP` jamais appelé, les dix-sept noms français à point inatteignables,
`ROUND` traduite et implémentée par personne, et `<>` parsé puis ré-exporté
sans jamais être évalué.

Exécution : `python test_function_registry.py` depuis ce dossier.
"""
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import function_registry as reg  # noqa: E402

ICI = os.path.dirname(os.path.abspath(__file__))
failures = []


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}{(' — ' + detail) if detail and not condition else ''}")
    if not condition:
        failures.append(f"{label} {detail}".strip())


def _corps(chemin, debut_motif, fin_motif=None):
    """Le texte d'une fonction, depuis sa signature jusqu'au prochain `def`."""
    with open(chemin, encoding="utf-8") as f:
        texte = f.read()
    depart = re.search(debut_motif, texte)
    if depart is None:
        return None
    reste = texte[depart.end():]
    fin = re.search(fin_motif or r'\n    def ', reste)
    return reste[:fin.start()] if fin else reste


def _noms_dispatches(corps, motifs):
    """Les littéraux de nom de fonction testés dans un dispatch."""
    noms = set()
    for motif in motifs:
        for trouve in re.finditer(motif, corps):
            groupe = trouve.group(1)
            noms |= {m.group(1) for m in re.finditer(r'["\']([^"\']+)["\']', groupe)}
    return noms


def test_dispatch_python():
    print("--- Le dispatch de l'évaluateur Python ---")
    corps = _corps(
        os.path.join(ICI, "ExcelCalculator.py"),
        r'def __calculate\(self, dct\):',
    )
    check("le dispatch Python a été localisé", corps is not None)
    if corps is None:
        return
    noms = _noms_dispatches(corps, [
        # `dct["function"] in ["SUM", "+"]` et `dct.get("function") in [...]`
        r'\[?"function"\]?\)?\s+in\s+(\[[^\]]*\])',
        r'\[?"function"\]?\)?\s+in\s+(\([^)]*\))',
        # `dct["function"] == "NEG"`
        r'\[?"function"\]?\)?\s*==\s*(["\'][^"\']+["\'])',
    ])
    check("des noms ont été extraits", bool(noms), str(len(noms)))

    manquants = noms - set(reg.MOTEUR_PYTHON)
    check("aucune fonction dispatchée n'est absente du registre",
          not manquants, f"absentes du registre : {sorted(manquants)}")

    en_trop = set(reg.MOTEUR_PYTHON) - noms
    check("aucune fonction du registre n'est absente du dispatch",
          not en_trop, f"déclarées mais non dispatchées : {sorted(en_trop)}")


def test_dispatch_sql():
    print("--- Le dispatch du compilateur SQL ---")
    corps = _corps(
        os.path.join(ICI, "sql_compiler", "expression_compiler.py"),
        r'def _compile_function\(self, node: dict\) -> CompiledExpr:',
    )
    check("le dispatch SQL a été localisé", corps is not None)
    if corps is None:
        return
    noms = _noms_dispatches(corps, [
        r'\bfn\s+in\s+(\([^)]*\))',
        r'\bfn\s+in\s+(\[[^\]]*\])',
        r'\bfn\s*==\s*(["\'][^"\']+["\'])',
    ])
    check("des noms ont été extraits", bool(noms), str(len(noms)))

    manquants = noms - set(reg.MOTEUR_SQL)
    check("aucune fonction compilée n'est absente du registre",
          not manquants, f"absentes du registre : {sorted(manquants)}")

    en_trop = set(reg.MOTEUR_SQL) - noms
    check("aucune fonction du registre n'est absente du compilateur",
          not en_trop, f"déclarées mais non compilées : {sorted(en_trop)}")


def test_sql_est_inclus_dans_python():
    print("--- Le SQL n'évalue rien que Python n'évalue pas ---")
    hors = set(reg.MOTEUR_SQL) - set(reg.MOTEUR_PYTHON)
    check("tout ce que SQL compile, Python sait l'évaluer",
          not hors, f"compilées en SQL mais non évaluables en Python : {sorted(hors)}")
    check("le repli Python est exactement l'écart entre les deux",
          set(reg.REPLI_PYTHON) == set(reg.MOTEUR_PYTHON) - set(reg.MOTEUR_SQL))
    check("et il vaut OR, NOT, SQRT, HLOOKUP",
          set(reg.REPLI_PYTHON) == {"OR", "NOT", "SQRT", "HLOOKUP"},
          str(sorted(reg.REPLI_PYTHON)))


def test_traductions_francaises_sans_moteur():
    print("--- Les cibles françaises qu'aucun moteur n'évalue ---")
    chemin = os.path.join(ICI, "ExcelParser.py")
    with open(chemin, encoding="utf-8") as f:
        texte = f.read()
    depart = texte.find("_FR_TO_EN")
    fin = texte.find("}", depart)
    table = texte[depart:fin]
    paires = re.findall(r'["\']([^"\']+)["\']\s*:\s*["\']([^"\']+)["\']', table)
    check("la table de traduction a été lue", len(paires) > 50, str(len(paires)))

    cibles = {cible for _fr, cible in paires}
    sans_moteur = {c for c in cibles if not reg.evaluable(c)}
    declarees = set(reg.CIBLES_FR_NON_EVALUABLES) | set(reg.CONNUS_NON_EVALUABLES)
    oubliees = sans_moteur - declarees
    check("toute cible française non évaluable est déclarée comme telle",
          not oubliees, f"oubliées : {sorted(oubliees)}")

    # ROUND est le cas qui coûte le plus cher : le générateur le réémet vers
    # Excel, donc le classeur exporté arrondit là où le backend n'a jamais
    # arrondi.
    check("ROUND est bien traduite depuis ARRONDI", ("ARRONDI", "ROUND") in paires)
    check("ROUND n'est évaluable par aucun moteur", not reg.evaluable("ROUND"))

    # RECHERCHEX mène à une implémentation que le dispatch n'appelle jamais.
    check("RECHERCHEX est traduite vers XLOOKUP", ("RECHERCHEX", "XLOOKUP") in paires)
    check("XLOOKUP n'est évaluable par aucun moteur", not reg.evaluable("XLOOKUP"))


def test_noms_a_point_inatteignables():
    print("--- Les noms français à point sont bien inatteignables ---")
    chemin = os.path.join(ICI, "ExcelParser.py")
    with open(chemin, encoding="utf-8") as f:
        texte = f.read()
    motif = re.search(r'func_pattern\s*=\s*r?["\'](.+?)["\']\s*$', texte, re.MULTILINE)
    check("le motif de reconnaissance des fonctions a été localisé", motif is not None)
    if motif is not None:
        classe = motif.group(1)
        check("le motif n'accepte pas le point dans un nom de fonction",
              r'\.' not in classe.split(r'\(')[0], classe)

    # Et ces noms sont déclarés, pour que le contrôle d'import les refuse sur
    # le texte brut — seule façon de rendre un refus qui nomme la cellule.
    depart = texte.find("_FR_TO_EN")
    fin = texte.find("}", depart)
    table = texte[depart:fin]
    a_point = {fr for fr, _c in
               re.findall(r'["\']([^"\']+)["\']\s*:\s*["\']([^"\']+)["\']', table)
               if "." in fr}
    check("tous les noms à point de la table sont déclarés dans le registre",
          a_point <= set(reg.NOMS_FR_A_POINT),
          f"non déclarés : {sorted(a_point - set(reg.NOMS_FR_A_POINT))}")
    check("et le registre n'en déclare aucun qui n'existe pas",
          set(reg.NOMS_FR_A_POINT) <= a_point,
          f"déclarés en trop : {sorted(set(reg.NOMS_FR_A_POINT) - a_point)}")


def test_api_du_registre():
    print("--- L'API du registre ---")
    check("un opérateur garde sa casse", reg.moteur("<=") == "sql")
    check("une fonction est insensible à la casse", reg.moteur("vlookup") == "sql")
    check("OR est en repli Python", reg.moteur("OR") == "python")
    check("'<>' n'a aucun moteur", reg.moteur("<>") == "aucun")
    check("un nom vide n'a aucun moteur", reg.moteur("") == "aucun")
    check("'<>' est reconnu comme opérateur", reg.est_operateur("<>"))
    check("'VLOOKUP' n'est pas un opérateur", not reg.est_operateur("VLOOKUP"))
    check("une fonction évaluable n'a pas de raison de refus",
          reg.raison_non_evaluable("SUM") is None)
    check("'<>' a une raison de refus qui propose le geste",
          "NOT(a=b)" in (reg.raison_non_evaluable("<>") or ""))
    check("une fonction en repli a un avertissement nommé",
          "moteur Python" in (reg.avertissement_repli("OR") or ""))
    check("une fonction compilée en SQL n'a pas d'avertissement de repli",
          reg.avertissement_repli("SUM") is None)


if __name__ == "__main__":
    test_dispatch_python()
    test_dispatch_sql()
    test_sql_est_inclus_dans_python()
    test_traductions_francaises_sans_moteur()
    test_noms_a_point_inatteignables()
    test_api_du_registre()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec :")
        for f in failures:
            print(f"   - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
