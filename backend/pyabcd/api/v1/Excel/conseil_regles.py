"""Écrire une règle d'affichage de conseil sans écrire de formule.

**Ce que cet outil fait, et surtout ce qu'il ne fait pas.** Les formules ne
deviennent pas éditables : l'AST stocké est un format *compilé*, sans texte
source ni identité de nœud, donc sans ancre pour une édition partielle ; le
parseur n'a pas de mode de refus présentable à un rédacteur ; et un réimport
efface tout sans trace. Trois éditions bornées restent pourtant légitimes
parce qu'elles ne touchent **jamais la structure** d'une formule, et une règle
d'affichage de conseil en fait partie — à condition qu'elle soit *générée
depuis un formulaire*, pas tapée.

**La compilation est imposée par le serveur.** C'est le point entier du
fichier. Deux traductions ne sont pas négociables côté navigateur :

- *est* → `SI(<champ> = "v"; 1; 0)`
- *n'est pas* → `SI(<champ> = "v"; 0; 1)` — **et surtout pas `NON(…)`**, qui
  est absente du compilateur SQL et ferait basculer le kind entier, tous
  bâtiments et toutes colonnes, sur le moteur Python.

**Le vocabulaire est délibérément pauvre** : « AU MOINS UNE » et « TOUTES ».
Pas de parenthèses, pas de OU dans un ET. *Une règle qui ne tient pas dans
cette forme n'est pas écrite ici : elle est écrite dans le classeur. C'est la
limite qui rend l'outil tenable.*

**Le verdict vient du même analyseur que le vérificateur d'import.** Une règle
refusée à la saisie et une règle refusée à l'import doivent l'être pour la même
raison et avec la même phrase : `analyser_condition` est appelée sur l'AST que
l'on vient de compiler. Deux analyses séparées finiraient par se contredire, et
l'éditeur autoriserait ce que l'import refuse.
"""

import logging

from . import conseils as conseils_mod
from . import consolidation as conso
from .excel_writter.formula_generator import FormulaGenerator

OPERATEUR_EST = "est"
OPERATEUR_NEST_PAS = "nest_pas"
OPERATEURS = (OPERATEUR_EST, OPERATEUR_NEST_PAS)

MODE_AU_MOINS_UNE = "au_moins_une"
MODE_TOUTES = "toutes"
MODES = (MODE_AU_MOINS_UNE, MODE_TOUTES)

LIBELLE_MODE = {
    MODE_AU_MOINS_UNE: "Vraie si AU MOINS UNE ligne l'est",
    MODE_TOUTES: "Vraie si TOUTES les lignes le sont",
}
LIBELLE_OPERATEUR = {
    OPERATEUR_EST: "est",
    OPERATEUR_NEST_PAS: "n'est pas",
}


def champs_disponibles(kind_id: int, tables: dict) -> list:
    """Les champs qu'une règle peut citer, avec leur domaine déclaré.

    **La référence écrite dans la formule est celle de la cellule de
    consolidation, pas celle de la saisie.** Une condition de conseil porte
    toujours sur la valeur consolidée, et c'est une règle de la chaîne de
    fabrication, pas une préférence : poser la condition sur la saisie brute
    ferait dépendre l'affichage d'une valeur que le calcul n'a pas vue.

    L'écran doit le **dire** au rédacteur — « la saisie brute n'est pas lue » —
    parce que c'est contre-intuitif et que rien ne le laisse devenir visible
    autrement.

    Un champ sans domaine déclaré est rendu quand même, avec `domaine: null` :
    la valeur devra alors être tapée, et le contrôle de couverture ne pourra
    rien démontrer. L'écran le signale plutôt que de masquer le champ.
    """
    index = conso.indexer(kind_id, tables)
    par_adresse = conso.indexer_inputs_par_adresse(tables.get("inputs") or {})

    consolidation_par_input = {}
    for nom_cellule, row in (tables.get("datas") or {}).items():
        input_row = conso.apparier(nom_cellule, par_adresse)
        if input_row is None:
            continue
        consolidation_par_input.setdefault(
            input_row.get("excel_simple_name"), nom_cellule)

    from ..Utils.Text import simplify

    champs = []
    for input_ref, row in (tables.get("inputs") or {}).items():
        nom = row.get("name")
        if not nom:
            continue
        consolidation_ref = consolidation_par_input.get(input_ref)
        analyse = index["par_input"].get(input_ref) or {}
        champs.append({
            "input_ref": input_ref,
            "consolidation_ref": consolidation_ref,
            # La référence à écrire dans la formule.
            "ref": consolidation_ref or input_ref,
            "nom": nom,
            "column": simplify(nom),
            "type": row.get("type"),
            "domaine": conseils_mod.domaine_declare(row.get("type")),
            "consolide": consolidation_ref is not None,
            "aide": row.get("help"),
            # Une valeur que la consolidation traduit ne peut pas servir de
            # condition : le rédacteur doit le voir dans la liste.
            "reecritures": analyse.get("reecritures") or [],
            "repli": analyse.get("repli"),
        })
    champs.sort(key=lambda c: (c["nom"] or "").lower())
    return champs


def _vote(ref: str, valeur: str, operateur: str) -> dict:
    """Un vote, compilé. La polarité se porte sur les **branches**, pas sur NON.

    `SI(champ = "v"; 0; 1)` et `NON(champ = "v")` disent la même chose en
    Excel. Seule la première est compilable en SQL, et c'est pourquoi le
    serveur impose la traduction au lieu de la proposer.
    """
    egalite = {"function": "=", "arguments": [ref, valeur]}
    if operateur == OPERATEUR_NEST_PAS:
        return {"function": "IF", "arguments": [egalite, "0", "1"]}
    return {"function": "IF", "arguments": [egalite, "1", "0"]}


def _condition(votes: list, seuil: int) -> dict:
    return {
        "function": ">=",
        "arguments": [{"function": "SUM", "arguments": votes}, str(seuil)],
    }


def _texte_excel(ast) -> str | None:
    """Le texte Excel de la formule produite, pour l'afficher en lecture seule.

    C'est l'exemple qui enseigne la règle : le rédacteur voit ce que son
    tableau de lignes a produit, et apprend la forme en la lisant. Le principe
    — « chaque règle qui a une chance d'être mal comprise est posée avec un
    exemple concret » — s'applique ici et non ailleurs.
    """
    journal = logging.getLogger(FormulaGenerator.__module__)
    precedent = journal.level
    journal.setLevel(logging.ERROR)
    try:
        texte = FormulaGenerator().convert_calculation_to_formula(ast)
    except Exception:
        return None
    finally:
        journal.setLevel(precedent)
    if not texte:
        return None
    return texte if texte.startswith('=') else f'={texte}'


def compiler(mode: str, lignes: list, champs: list, tables: dict,
             kind_id: int, numero: str = None,
             catalogue_ref: str = None, index_colonne: int = 2) -> dict:
    """Compile un tableau de lignes en une condition, et la juge.

    Rend `{'refus', 'avertissements', 'condition_ast', 'colonne_ast',
    'formule_excel', 'formule_condition_excel', 'seuil', 'verdict', 'raison',
    'colonne_numeros_ast', 'formule_numeros_excel'}`.

    Les refus sont rendus **avec leur conséquence**, pas seulement leur énoncé :
    un rédacteur à qui l'on dit « deux lignes couvrent tout le domaine » n'a pas
    la même information qu'un rédacteur à qui l'on dit « cette règle serait
    vraie pour tous les bâtiments ».
    """
    refus, avertissements = [], []

    if mode not in MODES:
        refus.append({
            "code": "mode_inconnu",
            "titre": f"Mode « {mode} » inconnu.",
            "consequence": "Seuls « AU MOINS UNE » et « TOUTES » existent.",
            "geste": "Choisir l'un des deux modes.",
        })
        return _vide(refus, avertissements)

    if not lignes:
        refus.append({
            "code": "regle_vide",
            "titre": "Cette règle n'a aucune ligne.",
            "consequence": ("Une règle sans ligne n'affiche jamais la fiche. "
                            "Une fiche sans règle est voulue parfois — mais "
                            "elle se laisse alors sans règle, pas avec une "
                            "règle vide."),
            "geste": "Ajouter au moins une ligne, ou laisser la fiche sans règle.",
        })
        return _vide(refus, avertissements)

    par_ref = {c["input_ref"]: c for c in champs}
    par_ref.update({c["ref"]: c for c in champs})

    votes = []
    lignes_lisibles = []
    for i, ligne in enumerate(lignes):
        champ_cle = ligne.get("champ_ref")
        operateur = ligne.get("operateur")
        valeur = ligne.get("valeur")
        champ = par_ref.get(champ_cle)

        if champ is None:
            refus.append({
                "code": "champ_inconnu",
                "titre": f"Le champ « {champ_cle} » n'existe pas dans cette méthode.",
                "consequence": ("La condition citerait une cellule absente : la "
                                "formule échouerait au calcul."),
                "geste": "Choisir un champ dans la liste proposée.",
                "ligne": i,
            })
            continue
        if operateur not in OPERATEURS:
            refus.append({
                "code": "operateur_inconnu",
                "titre": f"L'opérateur « {operateur} » n'existe pas.",
                "consequence": "Seuls « est » et « n'est pas » sont compilables.",
                "geste": "Choisir « est » ou « n'est pas ».",
                "ligne": i,
            })
            continue
        if valeur is None or str(valeur).strip() == "":
            refus.append({
                "code": "valeur_vide",
                "titre": f"La ligne sur « {champ['nom']} » n'a pas de valeur.",
                "consequence": "Comparer à rien ne produit pas une condition.",
                "geste": "Choisir une valeur dans la liste du champ.",
                "ligne": i,
            })
            continue

        # La valeur se choisit dans une liste, jamais en champ libre : un
        # libellé approchant ne lèvera jamais la condition, et rien ne le
        # dirait.
        if champ["domaine"] and not any(
                str(d).strip().lower() == str(valeur).strip().lower()
                for d in champ["domaine"]):
            refus.append({
                "code": "valeur_hors_domaine",
                "titre": (f"« {valeur} » n'est pas une valeur déclarée de "
                          f"« {champ['nom']} »."),
                "consequence": ("Ce vote ne pourrait jamais être vrai : la "
                                "condition serait faussée sans message."),
                "geste": ("Reprendre une des valeurs déclarées, à la lettre : "
                          + ", ".join(f"« {d} »" for d in champ["domaine"][:8])
                          + ("…" if len(champ["domaine"]) > 8 else "")),
                "ligne": i,
            })
            continue
        if not champ["domaine"]:
            avertissements.append({
                "code": "domaine_non_declare",
                "titre": f"Le domaine de « {champ['nom']} » n'est pas déclaré.",
                "consequence": ("La valeur ne peut pas être vérifiée, et le "
                                "contrôle « cette règle serait vraie partout » "
                                "ne pourra rien démontrer sur ce champ."),
                "geste": ("Déclarer les valeurs possibles du champ dans le "
                          "classeur, ou vérifier la valeur à la main."),
                "ligne": i,
            })

        reecriture = next((r for r in champ["reecritures"]
                           if str(r["de"]).strip().lower() == str(valeur).strip().lower()),
                          None)
        if reecriture:
            refus.append({
                "code": "valeur_reecrite",
                "titre": (f"« {valeur} » est réécrite en « {reecriture['vers']} » "
                          f"avant le calcul."),
                "consequence": ("La condition porte sur la valeur consolidée. "
                                "Comme la méthode traduit cette valeur, le vote "
                                "ne pourrait plus jamais être vrai."),
                "geste": f"Poser la condition sur « {reecriture['vers']} ».",
                "ligne": i,
            })
            continue

        votes.append(_vote(champ["ref"], str(valeur), operateur))
        lignes_lisibles.append({
            "champ_ref": champ["ref"],
            "champ_nom": champ["nom"],
            "operateur": operateur,
            "operateur_libelle": LIBELLE_OPERATEUR[operateur],
            "valeur": str(valeur),
            "consolide": champ["consolide"],
        })

    if refus or not votes:
        return _vide(refus, avertissements)

    seuil = 1 if mode == MODE_AU_MOINS_UNE else len(votes)
    condition_ast = _condition(votes, seuil)

    # Le verdict vient du **même** analyseur que le vérificateur d'import :
    # l'éditeur ne doit pas autoriser ce que l'import refuserait.
    index_conso = conseils_mod.index_consolidations(kind_id, tables)
    analyse = conseils_mod.analyser_condition(condition_ast, tables, index_conso)

    if analyse["verdict"] == conseils_mod.VERDICT_TOUJOURS_VRAIE:
        refus.append({
            "code": "regle_toujours_vraie",
            "titre": "Cette règle serait vraie pour tous les bâtiments.",
            "consequence": (analyse["raison"] or "") +
            " La fiche sortirait partout, et l'écran la présenterait comme une "
            "recommandation retenue — ce qui la rend inutile et noie les "
            "autres.",
            "geste": ("Vérifier la polarité des lignes. Deux lignes qui "
                      "couvrent ensemble tout le domaine d'un même champ sont "
                      "vraies en toutes circonstances."),
        })
    elif analyse["verdict"] == conseils_mod.VERDICT_JAMAIS_VRAIE:
        refus.append({
            "code": "regle_jamais_vraie",
            "titre": "Cette règle ne pourrait jamais être vraie.",
            "consequence": (analyse["raison"] or "") +
            " La fiche n'apparaîtrait pour aucun bâtiment.",
            "geste": ("En mode TOUTES, deux lignes « est » sur le même champ "
                      "avec deux valeurs différentes ne peuvent pas être "
                      "vraies ensemble : un champ n'a qu'une valeur."),
        })
    elif not analyse["exact"]:
        avertissements.append({
            "code": "verdict_non_demontre",
            "titre": "La règle est tenue pour variable sans que ce soit démontré.",
            "consequence": (analyse["raison"] or
                            "Le domaine d'au moins un champ n'est pas déclaré."),
            "geste": "Relire la règle à la main.",
        })

    colonne_ast = None
    formule_excel = None
    if numero and catalogue_ref:
        colonne_ast = {
            "function": "IF",
            "arguments": [
                condition_ast,
                {"function": "VLOOKUP",
                 "arguments": [str(numero), catalogue_ref,
                               str(index_colonne or 2), "FALSE"]},
                "",
            ],
        }
        formule_excel = _texte_excel(colonne_ast)

    colonne_numeros_ast = None
    if numero:
        colonne_numeros_ast = colonne_a_numeros([(numero, condition_ast)])

    return {
        "refus": refus,
        "avertissements": avertissements,
        "mode": mode,
        "mode_libelle": LIBELLE_MODE[mode],
        "lignes": lignes_lisibles,
        "seuil": seuil,
        "condition_ast": condition_ast,
        "formule_condition_excel": _texte_excel(condition_ast),
        "colonne_ast": colonne_ast,
        "formule_excel": formule_excel,
        "colonne_numeros_ast": colonne_numeros_ast,
        "formule_numeros_excel": (_texte_excel(colonne_numeros_ast)
                                  if colonne_numeros_ast else None),
        "verdict": analyse["verdict"],
        "raison": analyse["raison"],
        "exact": analyse["exact"],
        "borne_min": analyse["borne_min"],
        "borne_max": analyse["borne_max"],
        "publiable": not refus,
    }


def _vide(refus, avertissements):
    return {
        "refus": refus, "avertissements": avertissements,
        "mode": None, "mode_libelle": None, "lignes": [], "seuil": None,
        "condition_ast": None, "formule_condition_excel": None,
        "colonne_ast": None, "formule_excel": None,
        "colonne_numeros_ast": None, "formule_numeros_excel": None,
        "verdict": None, "raison": None, "exact": False,
        "borne_min": None, "borne_max": None, "publiable": False,
    }


def colonne_a_numeros(fiches: list) -> dict:
    """La convention « numéros » : la colonne ne transporte plus de HTML.

    `IF(<règle>; "42|"; "") & IF(<règle>; "43|"; "") & …` — uniquement `SI`,
    `=`, `&` et `SOMME`, donc **entièrement compilable en SQL**, là où un
    `RECHERCHEV` par fiche multiplie les plages.

    Ce que cette convention gagne : les rubriques redeviennent vivantes, le
    décalage entre un libellé et sa valeur devient impossible par construction
    puisque le rendu lit les colonnes sources, et le HTML — avec son injection
    non filtrée — disparaît.

    Ce qu'elle coûte, et qu'il faut assumer : le décalage de rubriques est
    aujourd'hui au moins *observable*, parce que le HTML faux se voit à
    l'écran. Si la colonne ne transporte plus que des numéros, une colonne
    littérale fausse resterait fausse et deviendrait **invisible**. D'où la
    règle qui accompagne la bascule : toute valeur de bâtiment citée dans une
    fiche l'est **par jeton** (`{revetement_cour}`) résolu au rendu, et un
    littéral de catalogue qui ressemble à une valeur de champ déclenche un
    avertissement d'import. Sans cela, on déplace le défaut au lieu de le tuer.

    `fiches` est une liste de `(numero, condition_ast)`, dans l'ordre
    d'affichage souhaité.
    """
    termes = [
        {"function": "IF", "arguments": [condition, f"{numero}|", ""]}
        for numero, condition in fiches
    ]
    if not termes:
        return {"function": "CONCAT", "arguments": [""]}
    if len(termes) == 1:
        return termes[0]
    return {"function": "CONCAT", "arguments": termes}


def decompiler(condition_ast, tables: dict, kind_id: int) -> dict:
    """L'inverse : une condition existante, ramenée à un tableau de lignes.

    Sans cela, l'écran de rédaction ne saurait **ouvrir** une règle déjà
    écrite — il ne servirait qu'à en créer. Rend `None` dans `lignes` quand la
    forme n'entre pas dans le vocabulaire : la règle s'affiche alors en lecture
    seule, et l'écran dit qu'elle a été écrite dans le classeur. *Une règle
    qu'on ne sait pas relire ne doit pas être proposée à la réécriture.*
    """
    index_conso = conseils_mod.index_consolidations(kind_id, tables)
    analyse = conseils_mod.analyser_condition(condition_ast, tables, index_conso)
    if not analyse["votes"] or analyse["operateur"] not in (">=", ">"):
        return {"lignes": None, "mode": None, "analyse": analyse,
                "raison": ("Cette règle n'entre pas dans le vocabulaire de "
                           "l'écran : elle se lit, elle ne se réécrit pas ici.")}

    lignes = []
    for vote in analyse["votes"]:
        if vote["operateur"] not in ("=", "=="):
            return {"lignes": None, "mode": None, "analyse": analyse,
                    "raison": ("Un vote compare autrement que par égalité : "
                               "l'écran ne sait écrire que « est » et "
                               "« n'est pas ».")}
        if vote["poids_vrai"] == 1 and vote["poids_faux"] == 0:
            operateur = OPERATEUR_EST
        elif vote["poids_vrai"] == 0 and vote["poids_faux"] == 1:
            operateur = OPERATEUR_NEST_PAS
        else:
            return {"lignes": None, "mode": None, "analyse": analyse,
                    "raison": ("Les poids des votes ne sont pas 0 et 1 : "
                               "l'écran ne sait pas représenter une "
                               "pondération.")}
        lignes.append({
            "champ_ref": vote["champ_ref"],
            "champ_nom": vote["champ_nom"],
            "operateur": operateur,
            "operateur_libelle": LIBELLE_OPERATEUR[operateur],
            "valeur": vote["valeur"],
        })

    seuil = analyse["seuil"]
    mode = (MODE_AU_MOINS_UNE if seuil == 1
            else MODE_TOUTES if seuil == len(lignes) else None)
    if mode is None:
        return {"lignes": None, "mode": None, "analyse": analyse,
                "raison": (f"Le seuil de cette règle ({seuil:g}) n'est ni 1 ni "
                           f"le nombre de lignes : l'écran ne connaît que "
                           f"« AU MOINS UNE » et « TOUTES ».")}
    return {"lignes": lignes, "mode": mode, "analyse": analyse, "raison": None}
