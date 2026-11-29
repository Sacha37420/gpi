"""La consolidation : ce que la méthode fait d'une saisie avant de calculer.

Entre la saisie d'un agent et le nombre qui entre dans un calcul, le classeur
interpose une cellule de feuille `sheet_Validation` ou `sheet_Defaults`. Cette
cellule **porte la valeur retenue** : la saisie si elle existe, autre chose
sinon. C'est elle qui est écrite dans `{groupe}default`, **sous le même nom de
colonne que l'input**. Une même colonne, dans deux tables, deux natures, aucun
drapeau : c'est la confusion que tout ce module existe pour lever.

Deux décisions de conception, qui sont les raisons d'être du fichier.

**L'existence du nœud s'établit par l'adresse, jamais par le motif.** Une
reconnaissance par motif (`IF(ref="", R, ref)`) ne couvre que le cas scalaire
dégénéré ; la consolidation réelle empile jusqu'à trois mécanismes :

    sheet_Validation!S2 = IF(sheet_Inputs!S2 = "Mixte", "Artificialisée claire",
                            IF(sheet_Inputs!S2 = "",
                               IF(sheet_Data!S4 = "", "", sheet_Data!S4),
                               sheet_Inputs!S2))

Reconnaître par motif rendrait la première forme en « consolidation » et la
seconde en « fonction » — deux régimes d'affichage pour la même notion. On
apparie donc `sheet_Validation!X2` à `sheet_Inputs!X2` : même lettre, même
ligne. Cet appariement ne peut pas échouer.

**La forme sert ensuite à déduire le genre de chaque cas, jamais l'existence
du nœud.** Et quand l'aplatissement échoue — conditions portant sur des
cellules différentes — on n'invente rien : `cas` vaut `None` et l'écran dit
« règle de consolidation non reconnue (n règles) », dépliable. *Un échec de
reconnaissance est affichable ; une reconnaissance fausse ne l'est pas.*

Ce module est lu par deux appelants qui doivent dire la même chose :
`formula_tree_builder` (le nœud `consolidation` de l'arbre) et
`value_resolution` (la nature d'une valeur : saisie, repli, réécriture).
"""

from . import excel_ref

#: Marqueurs de feuille de consolidation, dans l'adresse de la cellule. Même
#: convention que `excel_writter/types.py:35-36`, qui décide déjà par ce test
#: ce qui part dans la feuille `sheet_Defaults` à l'export. Le test est une
#: recherche de sous-chaîne insensible à la casse, volontairement : les treize
#: classeurs n'écrivent pas tous le nom de la même façon.
MARQUEURS_FEUILLE = ("default", "validation")

#: Garde-fou d'aplatissement. Une chaîne de consolidation réelle compte deux ou
#: trois cas ; au-delà de ce seuil on a affaire à autre chose, et mieux vaut
#: rendre la formule telle quelle que la travestir en liste de cas.
MAX_CAS = 40

GENRE_PASSAGE = "passage"
GENRE_REPLI = "repli"
GENRE_REECRITURE = "reecriture"

_COMPARAISONS = {"=", "==", "<", ">", "<=", ">=", "<>"}


#: La lecture d'un AST stocké, en un seul exemplaire (cf. `excel_ref`).
_parse = excel_ref.parse_ast


def est_feuille_de_consolidation(excel_simple_name: str) -> bool:
    """La cellule est-elle sur une feuille de validation / de défauts ?"""
    feuille, _, _ = excel_ref.decomposer(excel_simple_name)
    if not feuille:
        return False
    bas = feuille.lower()
    return any(marqueur in bas for marqueur in MARQUEURS_FEUILLE)


def indexer_inputs_par_adresse(inputs_par_nom: dict) -> dict:
    """`{(col, ligne): ligne_input}` — et rien pour une adresse ambiguë.

    Les inputs d'un kind viennent en principe d'une seule feuille, mais
    `calculation_add` en déclare deux (la feuille de saisie et `sheet_Ref`).
    Si deux inputs partagent (colonne, ligne) sur des feuilles différentes,
    l'appariement par adresse ne peut pas trancher : on n'en garde aucun, et
    la cellule reste une `data` ordinaire. Mieux vaut un nœud moins riche
    qu'un nœud faux.
    """
    par_adresse = {}
    ambigues = set()
    for nom, ligne in inputs_par_nom.items():
        _, col, lig = excel_ref.decomposer(nom)
        if not col or not lig:
            continue
        cle = (col, lig)
        if cle in par_adresse:
            ambigues.add(cle)
        par_adresse[cle] = ligne
    for cle in ambigues:
        par_adresse.pop(cle, None)
    return par_adresse


def apparier(excel_simple_name: str, inputs_par_adresse: dict):
    """Rend la ligne d'`inputs` consolidée par cette cellule, ou `None`."""
    if not est_feuille_de_consolidation(excel_simple_name):
        return None
    _, col, ligne = excel_ref.decomposer(excel_simple_name)
    if not col or not ligne:
        return None
    return inputs_par_adresse.get((col, ligne))


# --- Déduction du genre des cas -------------------------------------------

def _est_fonction(noeud, noms=None) -> bool:
    if not isinstance(noeud, dict) or "function" not in noeud:
        return False
    if noms is None:
        return True
    return str(noeud["function"]).upper() in noms


def _sujet_de_condition(condition, sujet_ref: str):
    """La condition porte-t-elle sur le sujet, et sous quelle forme ?

    Rend `(porte_sur_le_sujet, valeur_comparee, operateur)`. `valeur_comparee`
    est l'autre opérande quand c'est un littéral, sinon `None`.
    """
    if not _est_fonction(condition):
        return False, None, None
    op = str(condition["function"])
    if op.upper() not in _COMPARAISONS:
        return False, None, None
    args = condition.get("arguments") or []
    if len(args) != 2:
        return False, None, None
    gauche, droite = args
    if gauche == sujet_ref:
        autre = droite
    elif droite == sujet_ref:
        autre = gauche
    else:
        return False, None, None
    # Un littéral est une chaîne qui n'est pas une adresse ; une sous-formule
    # n'est pas une valeur comparable qu'on sache nommer à l'écran.
    if isinstance(autre, str) and not excel_ref.est_reference(autre):
        return True, autre, op
    return True, None, op


def _genre_du_cas(condition, alors, sujet_ref: str, valeur_comparee, operateur) -> str:
    if alors == sujet_ref:
        return GENRE_PASSAGE
    vide = operateur in ("=", "==") and valeur_comparee == ""
    if vide:
        return GENRE_REPLI
    litteral = isinstance(alors, str) and not excel_ref.est_reference(alors)
    if litteral:
        return GENRE_REECRITURE
    # La méthode substitue quelque chose de calculé : c'est un repli, même
    # quand la condition n'est pas « la saisie est vide ».
    return GENRE_REPLI


def aplatir(calculation, sujet_ref: str):
    """La chaîne de `SI` portant sur `sujet_ref`, en liste de cas ordonnés.

    Rend `None` dès qu'un `SI` teste une autre cellule que le sujet : c'est le
    refus de reconnaître, et il est volontaire.

    Chaque cas rendu :
        `{'condition': <AST|None>, 'valeur_comparee': str|None,
          'operateur': str|None, 'donne': <AST>, 'genre': str}`
    `condition is None` marque le dernier cas, le « sinon ».
    """
    calc = _parse(calculation)
    cas = []
    noeud = calc
    while True:
        if len(cas) > MAX_CAS:
            return None
        if _est_fonction(noeud, {"IF"}):
            args = noeud.get("arguments") or []
            if len(args) != 3:
                return None
            condition, alors, sinon = args
            porte, valeur_comparee, operateur = _sujet_de_condition(condition, sujet_ref)
            if not porte:
                return None
            cas.append({
                "condition": condition,
                "valeur_comparee": valeur_comparee,
                "operateur": operateur,
                "donne": alors,
                "genre": _genre_du_cas(condition, alors, sujet_ref,
                                       valeur_comparee, operateur),
            })
            noeud = sinon
            continue
        # Terminal : le « sinon » de la chaîne.
        cas.append({
            "condition": None,
            "valeur_comparee": None,
            "operateur": None,
            "donne": noeud,
            "genre": GENRE_PASSAGE if noeud == sujet_ref else GENRE_REPLI,
        })
        return cas


def compter_regles(calculation) -> int:
    """Nombre de `SI` empilés — ce qu'on affiche quand on n'a pas reconnu."""
    noeud = _parse(calculation)
    n = 0
    while _est_fonction(noeud, {"IF"}) and n <= MAX_CAS:
        n += 1
        args = noeud.get("arguments") or []
        if len(args) != 3:
            break
        noeud = args[2]
    return n


def repli_litteral(cas):
    """La valeur que la méthode substitue au silence du parc, si elle se nomme.

    Rend `None` quand le repli est lui-même une formule : on ne devine pas un
    nombre qu'il faudrait évaluer pour connaître. L'écran dira « repli calculé »
    plutôt que d'inventer.
    """
    if not cas:
        return None
    for c in cas:
        if c["genre"] != GENRE_REPLI:
            continue
        donne = c["donne"]
        if isinstance(donne, str) and not excel_ref.est_reference(donne):
            return donne
    return None


def reecritures(cas):
    """`[{'de': 'Mixte', 'vers': 'Artificialisée claire'}]`.

    Sert deux fois : à dire « réécrit » dans le formulaire et le visualiseur,
    et à repérer à l'import une condition de conseil posée sur une valeur que
    la consolidation réécrit — donc devenue inatteignable.
    """
    sortie = []
    for c in (cas or []):
        if c["genre"] != GENRE_REECRITURE:
            continue
        if c["valeur_comparee"] is None:
            continue
        donne = c["donne"]
        if isinstance(donne, str) and not excel_ref.est_reference(donne):
            sortie.append({"de": c["valeur_comparee"], "vers": donne})
    return sortie


def analyser(excel_simple_name: str, calculation, input_row: dict) -> dict:
    """L'analyse complète d'une cellule de consolidation déjà appariée.

    `input_row` est la ligne d'`inputs` rendue par `apparier()`.
    """
    sujet_ref = input_row.get("excel_simple_name")
    cas = aplatir(calculation, sujet_ref)
    return {
        "excel_simple_name": excel_simple_name,
        "input_ref": sujet_ref,
        "input_name": input_row.get("name"),
        "input_id": input_row.get("id"),
        "cas": cas,
        "n_regles": compter_regles(calculation),
        "repli": repli_litteral(cas),
        "reecritures": reecritures(cas),
    }


def indexer(kind_id: int, tables: dict) -> dict:
    """Toutes les consolidations d'un kind, indexées **par nom d'input**.

    `tables` est le dictionnaire produit par `formula_tree_builder._load_tables`
    (`{'inputs': …, 'datas': …, 'indicators': …}`, chacun indexé par
    `excel_simple_name`).

    La clé est le nom de l'input et non celui de la cellule de validation,
    parce que c'est sous ce nom que la question se pose partout ailleurs :
    « cette valeur de hauteur sous plafond, d'où vient-elle ? »

    Une même entrée peut être consolidée par deux cellules de validation (deux
    feuilles, p. ex. `sheet_Validation` et `sheet_Defaults`) : on garde la
    première par ordre d'adresse, de façon déterministe, et on compte les
    autres dans `doublons` — un classeur qui en contient a un défaut, et
    l'import le signalera.
    """
    inputs_par_adresse = indexer_inputs_par_adresse(tables.get("inputs") or {})
    par_input = {}
    doublons = []
    for nom in sorted((tables.get("datas") or {}).keys()):
        if not est_feuille_de_consolidation(nom):
            continue
        input_row = apparier(nom, inputs_par_adresse)
        if input_row is None:
            continue
        analyse = analyser(nom, (tables["datas"][nom] or {}).get("calculation"), input_row)
        cle = input_row.get("excel_simple_name")
        if cle in par_input:
            doublons.append((cle, nom))
            continue
        par_input[cle] = analyse
    return {"par_input": par_input, "doublons": doublons}
