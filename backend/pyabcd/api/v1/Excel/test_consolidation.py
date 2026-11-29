#!/usr/bin/env python3
"""
Test de la reconnaissance des consolidations (D3 et D4).

Tout est pur : ce module ne touche jamais la base. Les tables sont construites
en mémoire, comme elles le seraient après un import.

Ce qui est vérifié ici tient en deux phrases. **L'existence du nœud s'établit
par l'adresse** — `sheet_Validation!X2` apparié à `sheet_Inputs!X2`, même
lettre, même ligne — et cet appariement ne peut pas échouer. **La forme sert
ensuite à déduire le genre de chaque cas, jamais l'existence du nœud** ; et
quand l'aplatissement échoue, on ne reconnaît rien plutôt que de reconnaître
faux.

Exécution : `python test_consolidation.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import consolidation as conso  # noqa: E402

failures = []


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}{(' — ' + str(detail)) if detail and not condition else ''}")
    if not condition:
        failures.append(label)


def _tables(inputs=None, datas=None):
    def _index(rows):
        return {r["excel_simple_name"]: r for r in (rows or [])}
    return {"inputs": _index(inputs), "datas": _index(datas), "indicators": {}}


def _input(ref, nom, type_=None):
    return {"excel_simple_name": ref, "name": nom, "type": type_, "id": 1}


def _data(ref, calc):
    return {"excel_simple_name": ref, "calculation": calc}


def _si(condition, alors, sinon):
    return {"function": "IF", "arguments": [condition, alors, sinon]}


def _egal(gauche, droite):
    return {"function": "=", "arguments": [gauche, droite]}


# ---------------------------------------------------------------------------

def test_feuilles_reconnues():
    print("--- Quelles feuilles portent une consolidation ---")
    check("sheet_Validation en est une",
          conso.est_feuille_de_consolidation("sheet_Validation!H2"))
    check("sheet_Defaults en est une",
          conso.est_feuille_de_consolidation("sheet_Defaults!H2"))
    check("le test est insensible à la casse",
          conso.est_feuille_de_consolidation("SHEET_VALIDATION!H2"))
    check("sheet_Inputs n'en est pas une",
          not conso.est_feuille_de_consolidation("sheet_Inputs!H2"))
    check("une adresse sans feuille n'en est pas une",
          not conso.est_feuille_de_consolidation("H2"))


def test_appariement_par_adresse():
    print("--- D3 : l'appariement se fait par l'adresse ---")
    inputs = {"sheet_Inputs!H2": _input("sheet_Inputs!H2", "Hauteur")}
    index = conso.indexer_inputs_par_adresse(inputs)
    check("l'index est bâti sur (colonne, ligne)", index == {(8, 2): inputs["sheet_Inputs!H2"]})

    apparie = conso.apparier("sheet_Validation!H2", index)
    check("même lettre, même ligne : apparié",
          apparie is not None and apparie["name"] == "Hauteur")
    check("autre ligne : pas apparié", conso.apparier("sheet_Validation!H3", index) is None)
    check("autre colonne : pas apparié", conso.apparier("sheet_Validation!I2", index) is None)
    check("feuille d'entrée : pas apparié", conso.apparier("sheet_Inputs!H2", index) is None)


def test_adresse_ambigue():
    print("--- Une adresse ambiguë n'apparie rien plutôt que d'apparier au hasard ---")
    inputs = {
        "sheet_Inputs!H2": _input("sheet_Inputs!H2", "Hauteur"),
        "sheet_Ref!H2": _input("sheet_Ref!H2", "Autre chose"),
    }
    index = conso.indexer_inputs_par_adresse(inputs)
    check("les deux inputs à la même adresse s'annulent", index == {})
    check("et la cellule de validation reste sans sujet",
          conso.apparier("sheet_Validation!H2", index) is None)


def test_repli_simple():
    print("--- D4 : le cas scalaire, saisie vide -> repli ---")
    sujet = "sheet_Inputs!E2"
    cas = conso.aplatir(_si(_egal(sujet, ""), "Oui", sujet), sujet)
    check("deux cas reconnus", cas is not None and len(cas) == 2)
    check("le premier est un repli", cas[0]["genre"] == conso.GENRE_REPLI)
    check("le dernier est un passage", cas[1]["genre"] == conso.GENRE_PASSAGE)
    check("le dernier cas n'a pas de condition — c'est le « sinon »",
          cas[1]["condition"] is None)
    check("la valeur de repli se nomme", conso.repli_litteral(cas) == "Oui")
    check("aucune réécriture", conso.reecritures(cas) == [])


def test_trois_mecanismes_empiles():
    print("--- D3 : réécriture, puis repli calculé, puis passage ---")
    sujet = "sheet_Inputs!S2"
    ast = _si(
        _egal(sujet, "Mixte"),
        "Artificialisée claire",
        _si(_egal(sujet, ""),
            _si(_egal("sheet_Data!S4", ""), "", "sheet_Data!S4"),
            sujet),
    )
    cas = conso.aplatir(ast, sujet)
    check("trois cas reconnus", cas is not None and len(cas) == 3)
    check("les genres sont déduits dans l'ordre",
          [c["genre"] for c in cas] == [conso.GENRE_REECRITURE,
                                        conso.GENRE_REPLI,
                                        conso.GENRE_PASSAGE])
    check("la réécriture est nommée, de et vers",
          conso.reecritures(cas) == [{"de": "Mixte", "vers": "Artificialisée claire"}])
    check("un repli calculé n'est pas inventé en littéral",
          conso.repli_litteral(cas) is None)


def test_reecriture_seule():
    print("--- Une réécriture sans repli ---")
    sujet = "sheet_Inputs!S2"
    cas = conso.aplatir(_si(_egal(sujet, "Mixte"), "Clair", sujet), sujet)
    check("le premier cas est une réécriture", cas[0]["genre"] == conso.GENRE_REECRITURE)
    check("la valeur comparée est retenue", cas[0]["valeur_comparee"] == "Mixte")
    check("pas de repli à nommer", conso.repli_litteral(cas) is None)


def test_condition_sur_autre_cellule():
    print("--- D4 : l'aplatissement échoue, et on n'invente rien ---")
    sujet = "sheet_Inputs!K2"
    cas = conso.aplatir(_si(_egal("sheet_Inputs!L2", "A"), "1", sujet), sujet)
    check("la reconnaissance est refusée", cas is None)
    check("mais le nombre de règles reste affichable",
          conso.compter_regles(_si(_egal("sheet_Inputs!L2", "A"), "1", sujet)) == 1)


def test_comparaison_ordonnee():
    print("--- Une condition d'ordre sur le sujet reste reconnue ---")
    sujet = "sheet_Inputs!N2"
    cas = conso.aplatir(
        {"function": "IF",
         "arguments": [{"function": "<", "arguments": [sujet, "10"]}, "0", sujet]},
        sujet)
    check("deux cas reconnus", cas is not None and len(cas) == 2)
    check("un seuil n'est pas un repli de vide, mais une réécriture",
          cas[0]["genre"] == conso.GENRE_REECRITURE)
    check("l'opérateur est conservé", cas[0]["operateur"] == "<")


def test_chaine_trop_longue():
    print("--- Une chaîne déraisonnable n'est pas travestie en liste de cas ---")
    sujet = "sheet_Inputs!A2"
    ast = sujet
    for i in range(conso.MAX_CAS + 5):
        ast = _si(_egal(sujet, f"v{i}"), f"r{i}", ast)
    check("au-delà du garde-fou, la reconnaissance est refusée",
          conso.aplatir(ast, sujet) is None)


def test_indexation_complete():
    print("--- L'index des consolidations d'un kind ---")
    tables = _tables(
        inputs=[_input("sheet_Inputs!H2", "Hauteur"),
                _input("sheet_Inputs!S2", "Revêtement")],
        datas=[
            _data("sheet_Validation!H2", _si(_egal("sheet_Inputs!H2", ""), "2,70",
                                             "sheet_Inputs!H2")),
            _data("sheet_Validation!S2", _si(_egal("sheet_Inputs!S2", "Mixte"), "Clair",
                                             "sheet_Inputs!S2")),
            _data("sheet_hidden!H2", "autre chose"),
        ],
    )
    index = conso.indexer(1, tables)
    check("les deux consolidations sont indexées par nom d'input",
          set(index["par_input"]) == {"sheet_Inputs!H2", "sheet_Inputs!S2"})
    check("une cellule de feuille ordinaire n'en est pas une",
          "sheet_hidden!H2" not in str(index["par_input"]))
    check("le repli de la hauteur est nommé",
          index["par_input"]["sheet_Inputs!H2"]["repli"] == "2,70")
    check("la réécriture du revêtement est nommée",
          index["par_input"]["sheet_Inputs!S2"]["reecritures"]
          == [{"de": "Mixte", "vers": "Clair"}])
    check("aucun doublon", index["doublons"] == [])


def test_consolidation_double():
    print("--- Deux cellules pour la même saisie : une seule fait foi, et on le dit ---")
    tables = _tables(
        inputs=[_input("sheet_Inputs!H2", "Hauteur")],
        datas=[
            _data("sheet_Validation!H2", _si(_egal("sheet_Inputs!H2", ""), "1",
                                             "sheet_Inputs!H2")),
            _data("sheet_Defaults!H2", _si(_egal("sheet_Inputs!H2", ""), "2",
                                           "sheet_Inputs!H2")),
        ],
    )
    index = conso.indexer(1, tables)
    check("une seule consolidation retenue", len(index["par_input"]) == 1)
    check("le choix est déterministe, par ordre d'adresse",
          index["par_input"]["sheet_Inputs!H2"]["excel_simple_name"]
          == "sheet_Defaults!H2")
    check("le doublon est signalé, pour que l'import l'avertisse",
          len(index["doublons"]) == 1)


if __name__ == "__main__":
    test_feuilles_reconnues()
    test_appariement_par_adresse()
    test_adresse_ambigue()
    test_repli_simple()
    test_trois_mecanismes_empiles()
    test_reecriture_seule()
    test_condition_sur_autre_cellule()
    test_comparaison_ordonnee()
    test_chaine_trop_longue()
    test_indexation_complete()
    test_consolidation_double()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
