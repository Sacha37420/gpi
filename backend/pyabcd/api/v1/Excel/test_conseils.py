#!/usr/bin/env python3
"""
Test de l'analyse des conseils et du compilateur de règles.

Pur : ne touche jamais la base. Les tables sont construites en mémoire.

Deux choses s'y vérifient, et ce sont les deux qui comptent.

**La détection d'une condition structurellement toujours vraie.** 39 conditions
sur 66 le sont dans le classeur en place, et rien ne le disait : la fiche sort
pour tous les bâtiments du parc et s'affiche comme une recommandation retenue.
L'encadrement se fait sur le domaine déclaré du champ, et il est **sûr dans un
seul sens** : il ne conclut « toujours vraie » qu'avec preuve, et répond
« indécidable » le reste du temps. Un faux positif refuserait un classeur
légitime ; c'est la seule erreur qu'il ne doit jamais commettre.

**L'interdiction de `NON` dans une règle compilée.** `SI(champ = "v"; 0; 1)` et
`NON(champ = "v")` disent la même chose en Excel, mais seule la première est
compilable en SQL — la seconde ferait basculer le kind entier, tous bâtiments
et toutes colonnes, sur le moteur Python. C'est pour cela que le serveur impose
la traduction au lieu de la proposer, et c'est ce que ce test garde.

Exécution : `python test_conseils.py` depuis ce dossier.
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import conseil_regles, conseils  # noqa: E402

failures = []


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}{(' — ' + str(detail)) if detail and not condition else ''}")
    if not condition:
        failures.append(label)


def _tables(inputs=None, datas=None, indicators=None):
    def _index(rows):
        return {r["excel_simple_name"]: r for r in (rows or [])}
    return {"inputs": _index(inputs), "datas": _index(datas),
            "indicators": _index(indicators)}


def _input(ref, nom, type_=None):
    return {"excel_simple_name": ref, "name": nom, "type": type_, "id": 1}


def _data(ref, calc):
    return {"excel_simple_name": ref, "calculation": calc}


def _si(c, a, s):
    return {"function": "IF", "arguments": [c, a, s]}


def _egal(g, d):
    return {"function": "=", "arguments": [g, d]}


def _vote(champ, valeur, vrai="1", faux="0"):
    return _si(_egal(champ, valeur), vrai, faux)


def _somme_ge(votes, seuil="1"):
    return {"function": ">=",
            "arguments": [{"function": "SUM", "arguments": votes}, seuil]}


#: Un parc minimal : une entrée « Végétation » à trois valeurs, consolidée.
VEGETATION = "sheet_Inputs!V2"
VEGETATION_CONSO = "sheet_Validation!V2"


def _parc(votes_par_cellule=None, type_vegetation="Abondante\\Moyenne\\Absente"):
    datas = [
        _data(VEGETATION_CONSO, _si(_egal(VEGETATION, ""), "Absente", VEGETATION)),
    ]
    for ref, ast in (votes_par_cellule or {}).items():
        datas.append(_data(ref, ast))
    return _tables(
        inputs=[_input(VEGETATION, "Végétation", type_vegetation)],
        datas=datas,
    )


# ---------------------------------------------------------------------------

def test_domaine_declare():
    print("--- Le domaine d'un champ vit dans `inputs.type` ---")
    check("une énumération séparée par des antislashs",
          conseils.domaine_declare("Abondante\\Moyenne\\Absente")
          == ["Abondante", "Moyenne", "Absente"])
    check("Oui/Non se sépare par la barre oblique",
          conseils.domaine_declare("Oui/Non") == ["Oui", "Non"])
    check("l'antislash est testé AVANT la barre oblique",
          conseils.domaine_declare("Hôtel\\Etablissement hospitalier/soin")
          == ["Hôtel", "Etablissement hospitalier/soin"])
    check("un type scalaire n'a pas de domaine",
          conseils.domaine_declare("float") is None)
    check("une absence de type n'est pas un domaine vide",
          conseils.domaine_declare(None) is None)


def test_condition_variable():
    print("--- Une condition ordinaire est variable ---")
    tables = _parc({"h!A1": _vote(VEGETATION_CONSO, "Abondante")})
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(_somme_ge(["h!A1"]), tables, index)
    check("verdict variable", analyse["verdict"] == conseils.VERDICT_VARIABLE,
          analyse["verdict"])
    check("l'encadrement est exact, le domaine étant déclaré", analyse["exact"] is True)
    check("les bornes sont 0 et 1",
          analyse["borne_min"] == 0 and analyse["borne_max"] == 1)
    check("le champ est reconnu comme consolidé",
          analyse["champs"][0]["consolide"] is True)
    check("et il porte le nom de la saisie",
          analyse["champs"][0]["nom"] == "Végétation")


def test_deux_votes_inverses_sont_toujours_vrais():
    print("--- Le défaut réel : deux votes inversés sur un même champ ---")
    tables = _parc({
        "h!A1": _vote(VEGETATION_CONSO, "Abondante"),            # = Abondante -> 1
        "h!A2": _vote(VEGETATION_CONSO, "Abondante", "0", "1"),  # != Abondante -> 1
    })
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(_somme_ge(["h!A1", "h!A2"]), tables, index)
    check("la condition est déclarée toujours vraie",
          analyse["verdict"] == conseils.VERDICT_TOUJOURS_VRAIE, analyse["verdict"])
    check("la preuve est exacte, pas heuristique", analyse["exact"] is True)
    check("le minimum de la somme vaut 1 sur tout le domaine",
          analyse["borne_min"] == 1)
    check("la raison énonce la conséquence, pas la forme",
          "tous les bâtiments" in (analyse["raison"] or ""), analyse["raison"])


def test_couverture_complete_du_domaine():
    print("--- Trois votes qui couvrent les trois valeurs du domaine ---")
    tables = _parc({
        "h!A1": _vote(VEGETATION_CONSO, "Abondante"),
        "h!A2": _vote(VEGETATION_CONSO, "Moyenne"),
        "h!A3": _vote(VEGETATION_CONSO, "Absente"),
    })
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(
        _somme_ge(["h!A1", "h!A2", "h!A3"]), tables, index)
    check("la condition est toujours vraie",
          analyse["verdict"] == conseils.VERDICT_TOUJOURS_VRAIE, analyse["verdict"])


def test_jamais_vraie():
    print("--- Une condition qui ne peut jamais être vraie ---")
    tables = _parc({"h!A1": _vote(VEGETATION_CONSO, "Abondante")})
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(_somme_ge(["h!A1"], "2"), tables, index)
    check("un seuil hors d'atteinte est détecté",
          analyse["verdict"] == conseils.VERDICT_JAMAIS_VRAIE, analyse["verdict"])
    check("la raison dit qu'aucun bâtiment ne la verra",
          "aucun" in (analyse["raison"] or "").lower())


def test_domaine_non_declare_reste_indecidable():
    print("--- Sans domaine déclaré, rien n'est démontré — et c'est dit ---")
    tables = _parc({
        "h!A1": _vote(VEGETATION_CONSO, "Abondante"),
        "h!A2": _vote(VEGETATION_CONSO, "Abondante", "0", "1"),
    }, type_vegetation="str")
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(_somme_ge(["h!A1", "h!A2"]), tables, index)
    check("faute de domaine, la règle est tenue pour variable",
          analyse["verdict"] == conseils.VERDICT_VARIABLE, analyse["verdict"])
    check("et l'encadrement n'est pas exact — pas de faux positif",
          analyse["exact"] is False)
    check("la raison dit que ce n'est pas démontré",
          "déclaré" in (analyse["raison"] or ""), analyse["raison"])


def test_forme_non_reconnue():
    print("--- Une forme non reconnue est indécidable, pas variable ---")
    tables = _parc()
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_condition(
        {"function": "OR", "arguments": ["1", "0"]}, tables, index)
    check("verdict indécidable", analyse["verdict"] == conseils.VERDICT_INDECIDABLE)
    check("et la raison le dit", bool(analyse["raison"]))


def test_valeur_hors_domaine_et_reecrite():
    print("--- Un vote sur une valeur impossible, et un vote sur une valeur réécrite ---")
    tables = _tables(
        inputs=[_input("sheet_Inputs!S2", "Revêtement", "Mixte\\Enrobé")],
        datas=[
            _data("sheet_Validation!S2",
                  _si(_egal("sheet_Inputs!S2", "Mixte"), "Enrobé", "sheet_Inputs!S2")),
            _data("h!B1", _vote("sheet_Validation!S2", "Gazon")),
            _data("h!B2", _vote("sheet_Validation!S2", "Mixte")),
        ],
    )
    index = conseils.index_consolidations(1, tables)

    analyse = conseils.analyser_condition(_somme_ge(["h!B1"]), tables, index)
    check("une valeur absente du domaine est signalée",
          analyse["votes"][0]["hors_domaine"] is True)

    analyse = conseils.analyser_condition(_somme_ge(["h!B2"]), tables, index)
    check("une valeur que la consolidation réécrit est signalée",
          analyse["votes"][0]["reecrite"] == {"de": "Mixte", "vers": "Enrobé"})


def test_numeros_retenus_deux_conventions():
    print("--- Une fiche s'identifie par son numéro, dans les deux conventions ---")
    catalogue = {
        "42": {"numero": "42", "bloc": "<div class='fiche'>Végétaliser</div>"},
        "43": {"numero": "43", "bloc": "<div class='fiche'>Ombrager</div>"},
        "44": {"numero": "44", "bloc": "<div class='fiche'>Désimperméabiliser</div>"},
    }
    html = (catalogue["42"]["bloc"] + catalogue["44"]["bloc"])
    check("convention HTML : la reconnaissance passe par le catalogue",
          sorted(conseils.numeros_retenus(html, catalogue)) == ["42", "44"])
    check("convention numéros : la colonne porte « 42|44| »",
          sorted(conseils.numeros_retenus("42|44|", catalogue)) == ["42", "44"])
    check("une colonne vide ne retient rien",
          conseils.numeros_retenus("", catalogue) == [])
    check("la sentinelle -1 ne retient rien",
          conseils.numeros_retenus("-1", catalogue) == [])
    check("une colonne absente ne retient rien",
          conseils.numeros_retenus(None, catalogue) == [])


def test_inventaire_d_un_indicateur():
    print("--- L'inventaire d'une colonne de conseil ---")
    tables = _parc({
        "calculate_adapt!A1": _vote(VEGETATION_CONSO, "Abondante"),
        "calculate_adapt!A2": _si(
            _somme_ge(["calculate_adapt!A1"]),
            {"function": "VLOOKUP",
             "arguments": ["42", "data_adapt!U2:V86", "2", "FALSE"]},
            ""),
        "data_adapt!U2": "42",
        "data_adapt!V2": "<div>fiche 42</div>",
    })
    tables["indicators"]["sheet!M2"] = {
        "excel_simple_name": "sheet!M2", "id": 7,
        "name": "Conseil îlot de chaleur",
        "calculation": json.dumps({"function": "&",
                                   "arguments": ["calculate_adapt!A2", ""]}),
    }
    index = conseils.index_consolidations(1, tables)
    indicateurs = conseils.indicateurs_de_conseil(tables["indicators"])
    check("l'indicateur est reconnu par son préfixe « Conseil »", len(indicateurs) == 1)

    analyse = conseils.analyser_indicateur(indicateurs[0], tables, index)
    check("une colonne de fiche est trouvée", len(analyse["colonnes"]) == 1)
    check("son numéro est lu dans le RECHERCHEV", analyse["colonnes"][0]["numero"] == "42")
    check("la plage du catalogue est lue",
          analyse["catalogue_ref"] == "data_adapt!U2:V86")
    check("l'index de colonne est lu, non supposé", analyse["index_colonne"] == 2)
    check("la fiche est indexée par numéro", "42" in analyse["par_numero"])
    check("aucun doublon", analyse["doublons"] == [])


def test_doublon_de_numero():
    print("--- Un numéro en doublon : le second est mort, et on le dit ---")
    recherche = {"function": "VLOOKUP",
                 "arguments": ["42", "data_adapt!U2:V86", "2", "FALSE"]}
    tables = _parc({
        "calculate_adapt!A1": _vote(VEGETATION_CONSO, "Abondante"),
        "calculate_adapt!A2": _si(_somme_ge(["calculate_adapt!A1"]), recherche, ""),
        "calculate_adapt!B2": _si(_somme_ge(["calculate_adapt!A1"]), recherche, ""),
    })
    tables["indicators"]["sheet!M2"] = {
        "excel_simple_name": "sheet!M2", "id": 7, "name": "Conseil test",
        "calculation": json.dumps({"function": "&",
                                   "arguments": ["calculate_adapt!A2",
                                                 "calculate_adapt!B2"]}),
    }
    index = conseils.index_consolidations(1, tables)
    analyse = conseils.analyser_indicateur(
        tables["indicators"]["sheet!M2"], tables, index)
    check("le doublon est repéré", len(analyse["doublons"]) == 1)
    check("et il nomme celle qui est morte",
          analyse["doublons"][0]["mort"] == "calculate_adapt!B2")


# --- Le compilateur de règles (lot 7) -------------------------------------

def _champs(tables):
    return conseil_regles.champs_disponibles(1, tables)


def test_compilation_est():
    print("--- Lot 7 : « est » se compile en SI(… = v; 1; 0) ---")
    tables = _parc()
    champs = _champs(tables)
    check("le champ est proposé avec son domaine",
          champs and champs[0]["domaine"] == ["Abondante", "Moyenne", "Absente"])
    check("la référence citée est celle de la consolidation",
          champs[0]["ref"] == VEGETATION_CONSO)
    check("et l'écran saura dire que la saisie brute n'est pas lue",
          champs[0]["consolide"] is True)

    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": VEGETATION, "operateur": "est", "valeur": "Abondante"}],
        champs, tables, 1)
    check("aucun refus", resultat["refus"] == [], resultat["refus"])
    vote = resultat["condition_ast"]["arguments"][0]["arguments"][0]
    check("le vote est un SI à poids 1 / 0",
          vote["function"] == "IF" and vote["arguments"][1] == "1"
          and vote["arguments"][2] == "0")
    check("le seuil est 1 en mode AU MOINS UNE", resultat["seuil"] == 1)
    check("la formule produite est rendue, pour servir d'exemple",
          bool(resultat["formule_condition_excel"]))


def test_compilation_nest_pas_sans_NON():
    print("--- Lot 7 : « n'est pas » n'utilise JAMAIS NON ---")
    tables = _parc()
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": VEGETATION, "operateur": "nest_pas", "valeur": "Abondante"}],
        _champs(tables), tables, 1)
    check("aucun refus", resultat["refus"] == [], resultat["refus"])
    vote = resultat["condition_ast"]["arguments"][0]["arguments"][0]
    check("la polarité est portée par les branches, pas par NON",
          vote["arguments"][1] == "0" and vote["arguments"][2] == "1")
    serialise = json.dumps(resultat["condition_ast"])
    check("l'AST ne contient aucun NOT — il n'est pas compilable en SQL",
          '"NOT"' not in serialise, serialise)
    check("ni aucun OR", '"OR"' not in serialise)
    check("la formule Excel n'écrit pas NON",
          "NOT(" not in (resultat["formule_condition_excel"] or ""))


def test_refus_couverture_du_domaine():
    print("--- Lot 7 : deux lignes qui couvrent le domaine sont refusées à la saisie ---")
    tables = _parc()
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": VEGETATION, "operateur": "est", "valeur": "Abondante"},
         {"champ_ref": VEGETATION, "operateur": "nest_pas", "valeur": "Abondante"}],
        _champs(tables), tables, 1)
    check("la règle est refusée", len(resultat["refus"]) == 1, resultat["refus"])
    check("le code du refus est celui de la règle toujours vraie",
          resultat["refus"][0]["code"] == "regle_toujours_vraie")
    check("le titre énonce le défaut réel, pas la forme",
          "tous les bâtiments" in resultat["refus"][0]["titre"])
    check("la règle n'est pas publiable", resultat["publiable"] is False)


def test_refus_valeur_hors_liste():
    print("--- Lot 7 : la valeur se choisit dans une liste, jamais en champ libre ---")
    tables = _parc()
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": VEGETATION, "operateur": "est", "valeur": "Gazon"}],
        _champs(tables), tables, 1)
    check("la valeur hors domaine est refusée",
          any(r["code"] == "valeur_hors_domaine" for r in resultat["refus"]))
    check("le geste propose les valeurs déclarées",
          "Abondante" in resultat["refus"][0]["geste"])
    check("le refus désigne la ligne fautive", resultat["refus"][0].get("ligne") == 0)


def test_refus_valeur_reecrite():
    print("--- Lot 7 : une valeur que la méthode traduit est refusée ---")
    tables = _tables(
        inputs=[_input("sheet_Inputs!S2", "Revêtement", "Mixte\\Enrobé")],
        datas=[_data("sheet_Validation!S2",
                     _si(_egal("sheet_Inputs!S2", "Mixte"), "Enrobé",
                         "sheet_Inputs!S2"))],
    )
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": "sheet_Inputs!S2", "operateur": "est", "valeur": "Mixte"}],
        _champs(tables), tables, 1)
    check("la valeur réécrite est refusée",
          any(r["code"] == "valeur_reecrite" for r in resultat["refus"]),
          resultat["refus"])
    check("et le geste donne la valeur à poser à la place",
          "Enrobé" in resultat["refus"][0]["geste"])


def test_mode_toutes():
    print("--- Lot 7 : le mode TOUTES fixe le seuil au nombre de lignes ---")
    tables = _tables(
        inputs=[_input("sheet_Inputs!V2", "Végétation", "Abondante\\Moyenne\\Absente"),
                _input("sheet_Inputs!W2", "Ombrage", "Oui/Non")],
        datas=[
            _data("sheet_Validation!V2", _si(_egal("sheet_Inputs!V2", ""), "Absente",
                                             "sheet_Inputs!V2")),
            _data("sheet_Validation!W2", _si(_egal("sheet_Inputs!W2", ""), "Non",
                                             "sheet_Inputs!W2")),
        ],
    )
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_TOUTES,
        [{"champ_ref": "sheet_Inputs!V2", "operateur": "est", "valeur": "Abondante"},
         {"champ_ref": "sheet_Inputs!W2", "operateur": "est", "valeur": "Oui"}],
        _champs(tables), tables, 1)
    check("aucun refus", resultat["refus"] == [], resultat["refus"])
    check("le seuil vaut le nombre de lignes", resultat["seuil"] == 2)


def test_regle_vide():
    print("--- Lot 7 : une règle sans ligne est refusée ---")
    tables = _parc()
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE, [], _champs(tables), tables, 1)
    check("refusée", any(r["code"] == "regle_vide" for r in resultat["refus"]))
    check("et la distinction avec « fiche sans règle » est dite",
          "sans règle" in resultat["refus"][0]["consequence"])


def test_aller_retour_compiler_decompiler():
    print("--- Lot 7 : une règle écrite ici se relit ici ---")
    tables = _parc()
    lignes = [
        {"champ_ref": VEGETATION, "operateur": "est", "valeur": "Abondante"},
        {"champ_ref": VEGETATION, "operateur": "est", "valeur": "Moyenne"},
    ]
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE, lignes, _champs(tables), tables, 1)
    check("aucun refus", resultat["refus"] == [], resultat["refus"])

    relu = conseil_regles.decompiler(resultat["condition_ast"], tables, 1)
    check("la règle se relit", relu["lignes"] is not None, relu["raison"])
    check("le mode est retrouvé", relu["mode"] == conseil_regles.MODE_AU_MOINS_UNE)
    check("les deux lignes sont retrouvées, opérateur compris",
          [(l["valeur"], l["operateur"]) for l in relu["lignes"]]
          == [("Abondante", "est"), ("Moyenne", "est")])


def test_decompilation_refusee():
    print("--- Lot 7 : une règle hors vocabulaire se lit, elle ne se réécrit pas ---")
    tables = _parc({"h!A1": _vote(VEGETATION_CONSO, "Abondante", "2", "0")})
    relu = conseil_regles.decompiler(_somme_ge(["h!A1"]), tables, 1)
    check("une pondération n'est pas représentable", relu["lignes"] is None)
    check("et la raison le dit", "pondération" in (relu["raison"] or ""), relu["raison"])


def test_colonne_a_numeros():
    print("--- Lot 7 : la colonne qui transporte des numéros, pas du HTML ---")
    tables = _parc()
    resultat = conseil_regles.compiler(
        conseil_regles.MODE_AU_MOINS_UNE,
        [{"champ_ref": VEGETATION, "operateur": "est", "valeur": "Abondante"}],
        _champs(tables), tables, 1, numero="42")
    ast = resultat["colonne_numeros_ast"]
    check("la colonne est un SI qui rend « 42| »",
          ast["function"] == "IF" and ast["arguments"][1] == "42|")
    serialise = json.dumps(ast)
    check("elle n'utilise que SI, =, SOMME et >= — donc compilable en SQL",
          all(f'"{nom}"' not in serialise
              for nom in ("NOT", "OR", "VLOOKUP", "HLOOKUP", "XLOOKUP")),
          serialise)

    plusieurs = conseil_regles.colonne_a_numeros([
        ("42", resultat["condition_ast"]), ("43", resultat["condition_ast"])])
    check("plusieurs fiches se concatènent",
          plusieurs["function"] == "CONCAT" and len(plusieurs["arguments"]) == 2)


if __name__ == "__main__":
    test_domaine_declare()
    test_condition_variable()
    test_deux_votes_inverses_sont_toujours_vrais()
    test_couverture_complete_du_domaine()
    test_jamais_vraie()
    test_domaine_non_declare_reste_indecidable()
    test_forme_non_reconnue()
    test_valeur_hors_domaine_et_reecrite()
    test_numeros_retenus_deux_conventions()
    test_inventaire_d_un_indicateur()
    test_doublon_de_numero()
    test_compilation_est()
    test_compilation_nest_pas_sans_NON()
    test_refus_couverture_du_domaine()
    test_refus_valeur_hors_liste()
    test_refus_valeur_reecrite()
    test_mode_toutes()
    test_regle_vide()
    test_aller_retour_compiler_decompiler()
    test_decompilation_refusee()
    test_colonne_a_numeros()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
