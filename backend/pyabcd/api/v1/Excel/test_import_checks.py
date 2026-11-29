#!/usr/bin/env python3
"""
Test du vérificateur d'import.

Ce fichier garde un risque précis : **ce code peut refuser un import.** Un
contrôle trop zélé bloque un classeur légitime, et l'administrateur n'a aucun
moyen de passer outre. Chaque test ci-dessous vérifie donc autant ce qui est
refusé que ce qui ne doit **pas** l'être.

Pur : ne touche jamais la base, sauf le contrôle de collision entre kinds, qui
reçoit un double.

Exécution : `python test_import_checks.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import import_checks as checks  # noqa: E402

failures = []


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}{(' — ' + str(detail)) if detail and not condition else ''}")
    if not condition:
        failures.append(label)


class _Lecteur:
    """Un double d'`ExcelReader` : trois listes, rien d'autre."""

    def __init__(self, inputs=None, indicators=None, datas=None):
        self.inputs = inputs or []
        self.indicators = indicators or []
        self.datas = datas or []


def _si(c, a, s):
    return {"function": "IF", "arguments": [c, a, s]}


def _egal(g, d):
    return {"function": "=", "arguments": [g, d]}


def _codes(constats):
    return sorted({c["code"] for c in constats})


def _rapport(**kwargs):
    return checks.controler(None, "Méthode d'essai", _Lecteur(**kwargs))


# ---------------------------------------------------------------------------

def test_classeur_sain_ne_refuse_rien():
    print("--- Un classeur sain passe sans refus ---")
    rapport = _rapport(
        inputs=[{"excel_simple_name": "sheet_Inputs!A2", "name": "Surface",
                 "type": "float"}],
        indicators=[{"excel_simple_name": "sheet!M2", "name": "Besoin",
                     "calculation": {"function": "MULT",
                                     "arguments": ["sheet_Inputs!A2", "2"]}}],
    )
    check("aucun refus", rapport["refus"] == [], _codes(rapport["refus"]))
    check("le message dit que la méthode est importée",
          "importée" in rapport["message"], rapport["message"])
    check("et rien n'est annoncé comme non écrit",
          rapport["rien_na_ete_ecrit"] is False)


def test_fonction_non_evaluable_refusee():
    print("--- Une fonction qu'aucun moteur n'implémente est refusée ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Arrondi",
        "calculation": {"function": "ROUND", "arguments": ["1", "2"]}}])
    check("refus émis", "fonction_non_evaluable" in _codes(rapport["refus"]))
    refus = rapport["refus"][0]
    check("il nomme la fonction", "ROUND" in refus["titre"])
    check("il nomme la cellule", refus["cellule"] == "sheet!M2")
    check("il dit que la traduction française laisse croire que ça marche",
          "traduction" in refus["consequence"], refus["consequence"])
    check("il propose un geste", bool(refus["geste"]))
    check("et il dit que rien ne s'est écrit",
          "intacte" in rapport["message"], rapport["message"])


def test_operateur_different_refuse():
    print("--- « <> » est refusé, avec le geste exact ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Test",
        "calculation": {"function": "<>", "arguments": ["1", "2"]}}])
    check("refus émis", "operateur_different" in _codes(rapport["refus"]))
    check("le geste propose NOT(a=b)",
          "NOT(a=b)" in rapport["refus"][0]["geste"])
    check("et suggère mieux, pour rester compilable en SQL",
          "branches" in rapport["refus"][0]["geste"])


def test_repli_python_avertit_sans_refuser():
    print("--- Une fonction absente du compilateur SQL avertit, elle ne refuse pas ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Test",
        "calculation": {"function": "OR", "arguments": ["1", "2"]}}])
    check("aucun refus", rapport["refus"] == [], _codes(rapport["refus"]))
    check("un avertissement nommé", "repli_python" in _codes(rapport["avertissements"]))
    check("la conséquence dit que le kind entier bascule",
          "kind entier" in rapport["avertissements"][0]["consequence"])
    check("la fonction est listée pour marquage",
          rapport["fonctions_repli_python"] == ["OR"])


def test_indicateur_textuel_non_conseil():
    print("--- Un indicateur qui rend du texte doit s'appeler « Conseil… » ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Niveau",
        "calculation": _si(_egal("sheet!A1", "1"), "Élevé", "Faible")}])
    check("refus émis",
          "indicateur_textuel_non_conseil" in _codes(rapport["refus"]))
    check("les valeurs textuelles sont citées",
          "Élevé" in (rapport["refus"][0]["detail"] or ""))
    check("le geste met en garde contre un nom générique",
          "Conseil adaptation" in rapport["refus"][0]["geste"])


def test_chaine_vide_et_reference_ne_sont_pas_du_texte():
    print("--- Ni une chaîne vide ni une référence ne comptent pour du texte ---")
    # `SI(x = ""; ""; x)` est le motif le plus courant du dépôt : il ne doit
    # jamais déclencher le contrôle ci-dessus.
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Valeur",
        "calculation": _si(_egal("sheet!A1", ""), "", "sheet!A1")}])
    check("aucun refus", rapport["refus"] == [], _codes(rapport["refus"]))

    # Une valeur numérique rendue en littéral non plus.
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Note",
        "calculation": _si(_egal("sheet!A1", "Oui"), "4", "1")}])
    check("un littéral numérique n'est pas du texte",
          rapport["refus"] == [], _codes(rapport["refus"]))

    # Et l'opérande d'une comparaison non plus : « Oui » ne sort jamais.
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Note",
        "calculation": _si(_egal("sheet!A1", "Oui"), "sheet!B1", "0")}])
    check("un opérande de comparaison n'est pas une valeur rendue",
          rapport["refus"] == [], _codes(rapport["refus"]))


def test_nom_de_conseil_generique_avertit():
    print("--- « Conseil adaptation » avertit : il collisionne entre méthodes ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Conseil adaptation",
        "calculation": "x"}])
    check("aucun refus", rapport["refus"] == [], _codes(rapport["refus"]))
    check("un avertissement", "nom_de_conseil_generique" in _codes(rapport["avertissements"]))
    check("il dit que la table d'indicateurs est plate",
          "plate" in rapport["avertissements"][0]["consequence"])


def test_denominateur_non_garde():
    print("--- Une division non gardée avertit ; une division gardée non ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Ratio",
        "calculation": {"function": "DIV",
                        "arguments": ["sheet!A1", "sheet!B1"]}}])
    check("avertissement émis", "denominateur_non_garde" in _codes(rapport["avertissements"]))
    check("le dénominateur est nommé",
          "sheet!B1" in (rapport["avertissements"][0]["detail"] or ""))
    check("et le contrôle s'annonce comme heuristique",
          "heuristique" in rapport["avertissements"][0]["geste"])

    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Ratio",
        "calculation": _si(_egal("sheet!B1", "0"), "",
                           {"function": "DIV",
                            "arguments": ["sheet!A1", "sheet!B1"]})}])
    check("une division gardée par un SI ne déclenche rien",
          "denominateur_non_garde" not in _codes(rapport["avertissements"]),
          _codes(rapport["avertissements"]))

    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Ratio",
        "calculation": {"function": "DIV", "arguments": ["sheet!A1", "2"]}}])
    check("une division par un littéral ne déclenche rien",
          "denominateur_non_garde" not in _codes(rapport["avertissements"]))


def test_condition_toujours_vraie_avertit_et_ne_refuse_pas():
    print("--- Une condition toujours vraie : avertissement, par décision ---")
    # Deux votes inversés sur le même champ d'énumération.
    recherche = {"function": "VLOOKUP",
                 "arguments": ["42", "data_adapt!U2:V3", "2", "FALSE"]}
    somme = {"function": ">=", "arguments": [
        {"function": "SUM", "arguments": ["h!A1", "h!A2"]}, "1"]}
    rapport = _rapport(
        inputs=[{"excel_simple_name": "sheet_Inputs!V2", "name": "Végétation",
                 "type": "Abondante\\Moyenne\\Absente"}],
        indicators=[{"excel_simple_name": "sheet!M2", "name": "Conseil chaleur",
                     "calculation": {"function": "&",
                                     "arguments": ["calculate_adapt!A2", ""]}}],
        datas=[
            {"excel_simple_name": "sheet_Validation!V2",
             "calculation": _si(_egal("sheet_Inputs!V2", ""), "Absente",
                                "sheet_Inputs!V2")},
            {"excel_simple_name": "h!A1",
             "calculation": _si(_egal("sheet_Validation!V2", "Abondante"), "1", "0")},
            {"excel_simple_name": "h!A2",
             "calculation": _si(_egal("sheet_Validation!V2", "Abondante"), "0", "1")},
            {"excel_simple_name": "calculate_adapt!A2",
             "calculation": _si(somme, recherche, "")},
            {"excel_simple_name": "data_adapt!U2", "calculation": "42"},
            {"excel_simple_name": "data_adapt!V2", "calculation": "<div>42</div>"},
            {"excel_simple_name": "data_adapt!U3", "calculation": "43"},
            {"excel_simple_name": "data_adapt!V3", "calculation": "<div>43</div>"},
        ],
    )
    check("l'import n'est PAS bloqué — c'est la décision prise",
          "condition_toujours_vraie" not in _codes(rapport["refus"]),
          _codes(rapport["refus"]))
    check("mais la condition est nommée en avertissement",
          "condition_toujours_vraie" in _codes(rapport["avertissements"]),
          _codes(rapport["avertissements"]))
    constat = next(c for c in rapport["avertissements"]
                   if c["code"] == "condition_toujours_vraie")
    check("la conséquence dit que la fiche sortira partout",
          "tous les bâtiments" in constat["consequence"])
    check("le geste admet que ce peut être voulu",
          "voulu" in constat["geste"])
    check("une fiche du catalogue sans règle est signalée",
          "fiches_sans_regle" in _codes(rapport["avertissements"]))
    check("et le verdict est prêt à être enregistré",
          len(rapport["analyses_conseils"]) == 1)
    check("le verdict stocké est bien « toujours vraie »",
          rapport["analyses_conseils"][0]["colonnes"][0]["condition"]["verdict"]
          == "toujours_vraie")


def test_numero_hors_catalogue_refuse():
    print("--- Une condition qui pointe un numéro absent du catalogue est refusée ---")
    rapport = _rapport(
        indicators=[{"excel_simple_name": "sheet!M2", "name": "Conseil test",
                     "calculation": "calculate_adapt!A2"}],
        datas=[
            {"excel_simple_name": "calculate_adapt!A2",
             "calculation": {"function": "VLOOKUP",
                             "arguments": ["99", "data_adapt!U2:V2", "2", "FALSE"]}},
            {"excel_simple_name": "data_adapt!U2", "calculation": "42"},
            {"excel_simple_name": "data_adapt!V2", "calculation": "<div>42</div>"},
        ],
    )
    check("refus émis", "numero_hors_catalogue" in _codes(rapport["refus"]),
          _codes(rapport["refus"]))
    check("il dit que la condition peut être vraie sans rien afficher",
          "aucun conseil" in rapport["refus"][0]["consequence"])


def test_groupement_par_cause():
    print("--- L'écran de restitution groupe par cause, pas par cellule ---")
    rapport = _rapport(indicators=[
        {"excel_simple_name": f"sheet!M{i}", "name": f"Ind {i}",
         "calculation": {"function": "ROUND", "arguments": ["1", "2"]}}
        for i in range(1, 6)
    ])
    check("cinq refus, un seul groupe", len(rapport["refus"]) == 5
          and len([g for g in rapport["groupes"]
                   if g["code"] == "fonction_non_evaluable"]) == 1)
    groupe = next(g for g in rapport["groupes"]
                  if g["code"] == "fonction_non_evaluable")
    check("le groupe compte ses occurrences", groupe["n_occurrences"] == 5)
    check("et les refus passent avant les avertissements",
          rapport["groupes"][0]["verdict"] == checks.REFUS)


def test_export_csv():
    print("--- Le rapport s'exporte, parce que la correction se fait au tableur ---")
    rapport = _rapport(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Test",
        "calculation": {"function": "<>", "arguments": ["1", "2"]}}])
    csv = checks.en_csv(rapport)
    lignes = csv.splitlines()
    check("une ligne d'en-tête", lignes[0].startswith("verdict;code;"))
    check("une ligne par constat", len(lignes) == 1 + len(rapport["refus"])
          + len(rapport["avertissements"]))
    check("le séparateur est le point-virgule, comme Excel français",
          lignes[1].count(";") >= 7)
    check("le verdict ouvre la ligne", lignes[1].startswith('"refus"'))
    check("chaque champ est encadré de guillemets",
          lignes[1].endswith('"'))


def test_collision_entre_kinds():
    print("--- La collision de colonne entre méthodes est refusée ---")
    autres = {
        "inputs": [{"id": 1, "kind_id": 2, "name": "Surface chauffee"}],
        "indicators": [],
        "kind": [{"id": 2, "name": "IDF Canicule"}],
    }

    class _FauxDB:
        def __init__(self, nom):
            self.nom = nom

        def get_all_rows(self):
            return autres.get(self.nom, [])

    # Ce contrôle est le seul du module à lire la base. On remplace la fonction
    # d'accès sur le module lui-même : `_controler_collisions` l'importe à
    # l'appel, donc la substitution est vue.
    try:
        from pyabcd.api.v1.Database import BDD as bdd
    except Exception as e:
        print(f"  [SKIP] contrôle de collision non testé : {e}")
        print("         (ce test demande que Django soit importable)")
        return

    original = bdd.database
    bdd.database = lambda nom, *a, **k: _FauxDB(nom)
    try:
        rapport = checks.controler(
            7, "IDF Fortes pluies",
            _Lecteur(inputs=[{"excel_simple_name": "sheet_Inputs!A2",
                              "name": "Surface chauffée", "type": "float"}]))
    finally:
        bdd.database = original

    check("refus émis", "collision_de_colonne" in _codes(rapport["refus"]),
          _codes(rapport["refus"]))
    refus = next(c for c in rapport["refus"] if c["code"] == "collision_de_colonne")
    check("le nom de colonne réduit est cité", "surfacechauffe" in refus["titre"])
    check("l'autre méthode est nommée", "IDF Canicule" in refus["consequence"])
    check("la conséquence dit que les données de l'autre seraient détruites",
          "détruirait" in refus["consequence"])


if __name__ == "__main__":
    test_classeur_sain_ne_refuse_rien()
    test_fonction_non_evaluable_refusee()
    test_operateur_different_refuse()
    test_repli_python_avertit_sans_refuser()
    test_indicateur_textuel_non_conseil()
    test_chaine_vide_et_reference_ne_sont_pas_du_texte()
    test_nom_de_conseil_generique_avertit()
    test_denominateur_non_garde()
    test_condition_toujours_vraie_avertit_et_ne_refuse_pas()
    test_numero_hors_catalogue_refuse()
    test_groupement_par_cause()
    test_export_csv()
    test_collision_entre_kinds()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
