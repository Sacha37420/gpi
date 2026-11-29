"""Les conseils : un inventaire de fiches, et ce qui décide de leur affichage.

Il n'existe pas de table « conseil ». Un seul aléa sur treize en porte — la
canicule — et c'est quatre objets éparpillés dans trois tables :

1. un indicateur dont la formule **concatène** les colonnes de conditions ;
2. un catalogue de fiches en feuille `data_adapt` — les rubriques métier d'un
   côté, le numéro et un bloc HTML pré-assemblé de l'autre ;
3. une colonne de condition par fiche en feuille `calculate_adapt`, de la forme
   `SI(SOMME(<votes>) >= 1; RECHERCHEV(<n°>; data_adapt!U2:V86; 2; FAUX); "")` ;
4. une colonne de texte par bâtiment, qui reçoit la concaténation brute des
   blocs HTML des fiches retenues.

Ce module lit cet assemblage et rend ce qu'un écran peut montrer. Trois choses
y sont faites qui ne se faisaient nulle part.

**Le catalogue est servi sur toutes ses colonnes.** Les vingt rubriques métier
— temporalité, difficulté, durée de vie, impact carbone, maladaptation… —
existent en base mais aucune formule ne les cite : personne ne pouvait les
lire, et « difficulté » n'était pas un champ mais une phrase dans un `<li>`.
Les servir est gratuit, et c'est ce qui permet de grouper les fiches par
rubrique.

**Une condition structurellement toujours vraie est nommée.** Deux votes
inversés sur un même champ d'énumération rendent la somme ≥ 1 en toutes
circonstances ; la fiche sort alors pour tous les bâtiments du parc, et rien ne
le disait. Le calcul se fait par bornes sur le domaine déclaré du champ, et il
est **sûr dans un seul sens** : il ne dit « toujours vraie » que lorsqu'il en a
la preuve, et répond « indécidable » le reste du temps.

**Une fiche s'identifie par son numéro, jamais par sa mise en forme.** Le
grisage « non applicable a priori » se calculait par comparaison stricte de
chaînes HTML entre un bâtiment et son jumeau `_POT`. Le catalogue donnant la
correspondance numéro ↔ bloc, la décomposition se fait désormais par numéro :
on compare des ensembles de fiches, pas des octets de présentation. *Une mise
en forme ne peut pas servir de donnée.*
"""

import re

from . import consolidation as conso
from . import excel_ref

#: Le contrat réel du nom d'une colonne de conseil : il **commence** par
#: « Conseil ». Ce n'est pas un choix de ce module — c'est ce que sept endroits
#: du frontend testent déjà par `/^conseil/i`, et ce que la chaîne de
#: fabrication documente (« le nom commence par Conseil, sinon traité comme
#: numérique et perdu »).
MOTIF_CONSEIL = re.compile(r'^\s*conseil', re.IGNORECASE)

VERDICT_VARIABLE = "variable"
VERDICT_TOUJOURS_VRAIE = "toujours_vraie"
VERDICT_JAMAIS_VRAIE = "jamais_vraie"
VERDICT_INDECIDABLE = "indecidable"

_COMPARAISONS_SEUIL = {">=", ">", "=", "==", "<=", "<"}


#: La lecture d'un AST stocké, en un seul exemplaire (cf. `excel_ref`).
_parse = excel_ref.parse_ast
parse_ast = excel_ref.parse_ast


def _fonction(noeud, noms=None):
    if not isinstance(noeud, dict) or "function" not in noeud:
        return None
    nom = str(noeud["function"]).upper()
    if noms is not None and nom not in noms:
        return None
    return nom


def _litteral(valeur):
    """La valeur si c'est un littéral (et non une adresse), sinon `None`."""
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        return str(valeur)
    if isinstance(valeur, str) and not excel_ref.est_reference(valeur):
        return valeur
    return None


def _nombre(valeur):
    try:
        return float(str(valeur).replace(",", "."))
    except (TypeError, ValueError):
        return None


# --- Le domaine déclaré d'un champ ----------------------------------------

def domaine_declare(type_excel):
    """Les valeurs qu'un champ peut prendre, telles que le classeur les déclare.

    La colonne `inputs.possible_values` existe mais l'import y écrit
    systématiquement la chaîne vide : le domaine réel vit dans `inputs.type`,
    qui porte l'énumération quand il y en a une. Deux séparateurs sont en
    usage, et l'ordre du test compte : `Oui/Non` se sépare par `/`, mais la
    liste des usages se sépare par `\\` et contient des `/` **à l'intérieur**
    d'une valeur (« Etablissement hospitalier/soin »). On regarde donc `\\`
    d'abord.

    Rend `None` quand le type est scalaire : c'est une absence de domaine, pas
    un domaine vide — et un contrôle qui confondrait les deux déclarerait
    toutes les conditions numériques indécidables au lieu de le dire.
    """
    if not type_excel or not isinstance(type_excel, str):
        return None
    brut = type_excel.strip()
    for separateur in ("\\", "/"):
        if separateur in brut:
            valeurs = [v.strip() for v in brut.split(separateur)]
            valeurs = [v for v in valeurs if v]
            return valeurs if len(valeurs) > 1 else None
    return None


# --- Les votes -------------------------------------------------------------

def _champ_derriere(ref, tables, index_conso):
    """Le champ de saisie derrière une référence de vote.

    Une condition de conseil porte sur la **valeur consolidée**, c'est la règle
    de la chaîne de fabrication. La référence pointe donc une cellule de
    validation, et c'est l'input qu'elle consolide qui porte le nom, le type et
    donc le domaine. Sans ce détour, aucun domaine ne serait trouvé et toute
    condition serait déclarée indécidable.
    """
    input_row = conso.apparier(ref, index_conso["par_adresse"])
    if input_row is not None:
        return {
            "ref": ref,
            "input_ref": input_row.get("excel_simple_name"),
            "nom": input_row.get("name"),
            "domaine": domaine_declare(input_row.get("type")),
            "type": input_row.get("type"),
            "consolide": True,
            "reecritures": (index_conso["par_input"]
                            .get(input_row.get("excel_simple_name"), {})
                            .get("reecritures") or []),
        }
    row = (tables.get("inputs") or {}).get(ref)
    if row is not None:
        return {
            "ref": ref,
            "input_ref": ref,
            "nom": row.get("name"),
            "domaine": domaine_declare(row.get("type")),
            "type": row.get("type"),
            "consolide": False,
            "reecritures": [],
        }
    return None


def analyser_vote(valeur, tables, index_conso):
    """Un vote : `SI(<champ> = "<valeur>"; 1; 0)`, sous l'une de ses formes.

    Rend `None` quand la forme n'est pas reconnue. C'est un refus utile : le
    verdict devient « indécidable », et personne n'affirme rien.
    """
    # Un vote peut être une constante dans la somme.
    direct = _nombre(_litteral(valeur))
    if direct is not None:
        return {"constante": direct}

    noeud = valeur
    if isinstance(noeud, str) and excel_ref.est_cellule(noeud):
        row = (tables.get("datas") or {}).get(noeud)
        if row is None:
            return None
        noeud = _parse(row.get("calculation"))
        cellule = valeur
    else:
        cellule = None

    if _fonction(noeud, {"IF"}) is None:
        return None
    args = noeud.get("arguments") or []
    if len(args) != 3:
        return None
    condition, si_vrai, si_faux = args

    operateur = _fonction(condition)
    if operateur is None or operateur not in _COMPARAISONS_SEUIL | {"<>"}:
        return None
    operandes = condition.get("arguments") or []
    if len(operandes) != 2:
        return None

    gauche, droite = operandes
    if excel_ref.est_cellule(gauche):
        champ_ref, comparee = gauche, _litteral(droite)
    elif excel_ref.est_cellule(droite):
        champ_ref, comparee = droite, _litteral(gauche)
    else:
        return None
    if comparee is None:
        return None

    poids_vrai = _nombre(_litteral(si_vrai))
    poids_faux = _nombre(_litteral(si_faux))
    if poids_vrai is None or poids_faux is None:
        return None

    champ = _champ_derriere(champ_ref, tables, index_conso)
    if champ is None:
        return None

    return {
        "cellule": cellule,
        "champ": champ,
        "operateur": str(condition["function"]),
        "valeur": comparee,
        "poids_vrai": poids_vrai,
        "poids_faux": poids_faux,
    }


def _vote_vrai_pour(vote, valeur_du_champ):
    """Le prédicat d'un vote, évalué sur une valeur du domaine.

    Rend `None` quand la comparaison n'a pas de sens sur des libellés (un
    `<=` entre deux chaînes) : l'appelant retombe alors sur un encadrement
    large, qui ne peut pas conclure à tort.
    """
    op = vote["operateur"]
    attendue = vote["valeur"]
    if op in ("=", "=="):
        return str(valeur_du_champ).strip().lower() == str(attendue).strip().lower()
    if op == "<>":
        return str(valeur_du_champ).strip().lower() != str(attendue).strip().lower()
    a, b = _nombre(valeur_du_champ), _nombre(attendue)
    if a is None or b is None:
        return None
    return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}.get(op)


def _bornes_du_champ(votes):
    """L'encadrement de la contribution d'un champ, sur son domaine déclaré.

    L'encadrement est **exact** quand le domaine est connu et que tous les
    prédicats s'y évaluent : la somme étant séparable par champ, le minimum de
    la somme totale est la somme des minimums par champ. Sinon on rend un
    encadrement large, qui n'est jamais faux — seulement moins sensible.
    """
    domaine = votes[0]["champ"]["domaine"]
    large = (sum(min(v["poids_vrai"], v["poids_faux"]) for v in votes),
             sum(max(v["poids_vrai"], v["poids_faux"]) for v in votes),
             False)
    if not domaine:
        return large

    totaux = []
    for valeur in domaine:
        total = 0.0
        for vote in votes:
            vrai = _vote_vrai_pour(vote, valeur)
            if vrai is None:
                return large
            total += vote["poids_vrai"] if vrai else vote["poids_faux"]
        totaux.append(total)
    if not totaux:
        return large
    return min(totaux), max(totaux), True


def analyser_condition(ast, tables, index_conso):
    """La condition d'affichage d'une fiche, décomposée et encadrée.

    Rend un verdict, et c'est le seul contrat qui compte : `toujours_vraie` et
    `jamais_vraie` ne sont rendus **qu'avec preuve**. Tout le reste est
    `variable` ou `indecidable`, et la différence entre les deux se dit à
    l'écran : « cette règle dépend du bâtiment » n'est pas « on n'a pas su
    lire cette règle ».
    """
    vide = {
        "verdict": VERDICT_INDECIDABLE, "raison": None, "seuil": None,
        "operateur": None, "votes": [], "champs": [], "exact": False,
        "borne_min": None, "borne_max": None,
    }

    operateur = _fonction(ast)
    if operateur is None or operateur not in _COMPARAISONS_SEUIL:
        vide["raison"] = ("La condition n'est pas une comparaison à un seuil : "
                          "sa forme n'est pas reconnue.")
        return vide

    operandes = ast.get("arguments") or []
    if len(operandes) != 2:
        return vide

    gauche, droite = operandes
    somme = gauche if _fonction(gauche, {"SUM", "+"}) else (
        droite if _fonction(droite, {"SUM", "+"}) else None)
    if somme is None:
        # Une condition à un seul vote, sans somme : `SI(champ = "x"; …)`.
        vote_unique = analyser_vote(gauche if excel_ref.est_cellule(gauche) else droite,
                                    tables, index_conso)
        if vote_unique is None or "champ" not in vote_unique:
            vide["raison"] = ("La condition ne se ramène pas à une somme de "
                              "votes sur des champs de saisie.")
            return vide
        votes_bruts = [vote_unique]
        seuil = _nombre(_litteral(droite if excel_ref.est_cellule(gauche) else gauche))
    else:
        autre = droite if somme is gauche else gauche
        seuil = _nombre(_litteral(autre))
        votes_bruts = []
        for argument in (somme.get("arguments") or []):
            vote = analyser_vote(argument, tables, index_conso)
            if vote is None:
                vide["raison"] = ("Au moins un vote de la somme n'a pas une "
                                  "forme reconnue : le verdict serait une "
                                  "supposition.")
                return vide
            votes_bruts.append(vote)

    if seuil is None or not votes_bruts:
        vide["raison"] = "Le seuil de la condition n'est pas un nombre littéral."
        return vide

    constantes = sum(v["constante"] for v in votes_bruts if "constante" in v)
    votes = [v for v in votes_bruts if "champ" in v]

    par_champ = {}
    for vote in votes:
        par_champ.setdefault(vote["champ"]["input_ref"], []).append(vote)

    borne_min, borne_max, exact = constantes, constantes, True
    for groupe in par_champ.values():
        mini, maxi, groupe_exact = _bornes_du_champ(groupe)
        borne_min += mini
        borne_max += maxi
        exact = exact and groupe_exact

    def satisfait(valeur):
        return {
            ">=": valeur >= seuil, ">": valeur > seuil,
            "<=": valeur <= seuil, "<": valeur < seuil,
            "=": valeur == seuil, "==": valeur == seuil,
        }[operateur]

    if operateur in (">=", ">"):
        toujours, jamais = satisfait(borne_min), not satisfait(borne_max)
    elif operateur in ("<=", "<"):
        toujours, jamais = satisfait(borne_max), not satisfait(borne_min)
    else:
        toujours = borne_min == borne_max and satisfait(borne_min)
        jamais = not (borne_min <= seuil <= borne_max)

    champs = [{
        "input_ref": votes_du_champ[0]["champ"]["input_ref"],
        "nom": votes_du_champ[0]["champ"]["nom"],
        "domaine": votes_du_champ[0]["champ"]["domaine"],
        "consolide": votes_du_champ[0]["champ"]["consolide"],
        "n_votes": len(votes_du_champ),
    } for votes_du_champ in par_champ.values()]

    if toujours:
        verdict = VERDICT_TOUJOURS_VRAIE
        raison = (f"La somme des votes vaut au moins {borne_min:g} quelle que "
                  f"soit la saisie, pour un seuil de {seuil:g} : cette fiche "
                  f"sort pour tous les bâtiments du parc.")
    elif jamais:
        verdict = VERDICT_JAMAIS_VRAIE
        raison = (f"La somme des votes ne dépasse jamais {borne_max:g}, pour un "
                  f"seuil de {seuil:g} : cette fiche ne peut sortir pour aucun "
                  f"bâtiment.")
    elif exact:
        verdict = VERDICT_VARIABLE
        raison = None
    else:
        verdict = VERDICT_VARIABLE
        raison = ("Le domaine d'au moins un champ n'est pas déclaré : la règle "
                  "est tenue pour variable sans que ce soit démontré.")

    return {
        "verdict": verdict,
        "raison": raison,
        "seuil": seuil,
        "operateur": operateur,
        "exact": exact,
        "borne_min": borne_min,
        "borne_max": borne_max,
        "votes": [{
            "cellule": v.get("cellule"),
            "champ_ref": v["champ"]["input_ref"],
            "champ_nom": v["champ"]["nom"],
            "operateur": v["operateur"],
            "valeur": v["valeur"],
            "poids_vrai": v["poids_vrai"],
            "poids_faux": v["poids_faux"],
            "hors_domaine": bool(
                v["champ"]["domaine"]
                and v["operateur"] in ("=", "==")
                and not any(str(d).strip().lower() == str(v["valeur"]).strip().lower()
                            for d in v["champ"]["domaine"])),
            "reecrite": next(
                (r for r in v["champ"]["reecritures"]
                 if str(r["de"]).strip().lower() == str(v["valeur"]).strip().lower()),
                None),
        } for v in votes],
        "champs": champs,
    }


# --- Les fiches ------------------------------------------------------------

def _aplatir_concat(ast):
    """Les éléments d'une chaîne de `&`, dans l'ordre de lecture."""
    items, pile = [], [ast]
    while pile:
        courant = pile.pop()
        nom = _fonction(courant, {"&", "CONCAT"})
        if nom is not None:
            for arg in reversed(courant.get("arguments") or []):
                pile.append(arg)
            continue
        items.append(courant)
    return items


def _analyser_colonne_de_fiche(ref, tables, index_conso):
    """Une colonne de `calculate_adapt` : son numéro de fiche et sa condition."""
    row = (tables.get("datas") or {}).get(ref)
    if row is None:
        return None
    ast = _parse(row.get("calculation"))

    numero, catalogue_ref, index_colonne, condition_ast = None, None, None, None

    def _lire_recherche(noeud):
        """Le numéro cherché, la plage du catalogue et l'index de colonne."""
        recherche = noeud.get("arguments") or []
        num = _litteral(recherche[0]) if recherche else None
        plage = (recherche[1] if len(recherche) > 1
                 and excel_ref.est_plage(recherche[1]) else None)
        # Le 3ᵉ argument du RECHERCHEV dit quelle colonne de la plage porte le
        # contenu. Le lire plutôt que de supposer 2 : c'est ce qui fait tenir
        # l'inventaire sur un classeur dont la plage serait écrite autrement.
        index = _nombre(_litteral(recherche[2])) if len(recherche) > 2 else None
        return num, plage, int(index) if index else None

    if _fonction(ast, {"IF"}) is not None:
        args = ast.get("arguments") or []
        if len(args) == 3:
            condition_ast, alors, _sinon = args
            if _fonction(alors, {"VLOOKUP", "HLOOKUP", "XLOOKUP"}) is not None:
                numero, catalogue_ref, index_colonne = _lire_recherche(alors)
    elif _fonction(ast, {"VLOOKUP", "HLOOKUP", "XLOOKUP"}) is not None:
        # Fiche sans condition : elle sort toujours, et par construction.
        numero, catalogue_ref, index_colonne = _lire_recherche(ast)

    if condition_ast is None:
        analyse = {
            "verdict": VERDICT_TOUJOURS_VRAIE if numero else VERDICT_INDECIDABLE,
            "raison": ("Cette colonne n'a pas de condition : la fiche sort "
                       "inconditionnellement." if numero else
                       "La forme de cette colonne n'est pas reconnue."),
            "seuil": None, "operateur": None, "votes": [], "champs": [],
            "exact": False, "borne_min": None, "borne_max": None,
        }
    else:
        analyse = analyser_condition(condition_ast, tables, index_conso)

    feuille, col, ligne = excel_ref.decomposer(ref)
    return {
        "cellule": ref,
        "sheet": feuille,
        "col": col,
        "row": ligne,
        "numero": numero,
        "catalogue_ref": catalogue_ref,
        "index_colonne": index_colonne,
        "condition": analyse,
    }


def indicateurs_de_conseil(indicators_par_nom: dict):
    """Les indicateurs dont le nom commence par « Conseil »."""
    return [row for row in indicators_par_nom.values()
            if row.get("name") and MOTIF_CONSEIL.match(row["name"])]


def analyser_indicateur(indicator_row, tables, index_conso):
    """L'inventaire des fiches d'une colonne de conseil."""
    ast = _parse(indicator_row.get("calculation"))
    colonnes = []
    for element in _aplatir_concat(ast):
        if not (isinstance(element, str) and excel_ref.est_cellule(element)):
            continue
        analyse = _analyser_colonne_de_fiche(element, tables, index_conso)
        if analyse is not None:
            colonnes.append(analyse)

    numeros = {}
    doublons = []
    for colonne in colonnes:
        numero = colonne["numero"]
        if numero is None:
            continue
        if numero in numeros:
            # Le second est mort : la concaténation prend le premier, et rien
            # ne signalait l'autre.
            doublons.append({"numero": numero,
                             "garde": numeros[numero]["cellule"],
                             "mort": colonne["cellule"]})
            continue
        numeros[numero] = colonne

    catalogue_ref = next((c["catalogue_ref"] for c in colonnes if c["catalogue_ref"]), None)
    index_colonne = next((c["index_colonne"] for c in colonnes
                          if c["catalogue_ref"] and c["index_colonne"]), 2)
    return {
        "indicator_id": indicator_row.get("id"),
        "name": indicator_row.get("name"),
        "excel_simple_name": indicator_row.get("excel_simple_name"),
        "colonnes": colonnes,
        "par_numero": numeros,
        "doublons": doublons,
        "catalogue_ref": catalogue_ref,
        "index_colonne": index_colonne,
        "catalogue_sheet": (excel_ref.decomposer_plage(catalogue_ref)[0]
                            if catalogue_ref else None),
    }


def index_consolidations(kind_id, tables):
    """Les consolidations d'un kind, dans la forme attendue par ce module."""
    index = conso.indexer(kind_id, tables)
    index["par_adresse"] = conso.indexer_inputs_par_adresse(tables.get("inputs") or {})
    return index


# --- Identifier une fiche dans une valeur de bâtiment ---------------------

def numeros_retenus(valeur_colonne, catalogue_par_numero):
    """Les numéros de fiche présents dans la valeur d'un bâtiment.

    Deux conventions coexistent et doivent composer, c'est tout l'enjeu :

    - **aujourd'hui**, la colonne porte la concaténation des blocs HTML. On
      reconnaît chaque bloc par le catalogue, qui donne la correspondance
      numéro ↔ bloc : la reconnaissance passe par le numéro, et non par une
      comparaison de mise en forme ;
    - **demain**, la colonne porte `42|43|` — des numéros, et plus de HTML.

    Le même appel sert les deux, et c'est la condition pour que l'écran
    d'inventaire marche sur la production actuelle sans attendre un réimport.
    """
    if valeur_colonne is None:
        return []
    texte = str(valeur_colonne).strip()
    if texte in ("", "-1"):
        return []

    # Convention « numéros » : une suite de nombres séparés par des barres.
    if re.fullmatch(r'\s*\d+(\s*\|\s*\d+)*\s*\|?\s*', texte):
        return [n for n in re.findall(r'\d+', texte)]

    # Convention « HTML » : on cherche chaque bloc du catalogue dans le texte.
    retenus = []
    for numero, fiche in catalogue_par_numero.items():
        bloc = (fiche.get("bloc") or "").strip()
        if bloc and bloc in texte:
            retenus.append(numero)
    return retenus
