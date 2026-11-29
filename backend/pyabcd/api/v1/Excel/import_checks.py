"""Ce qu'on vérifie d'un classeur avant de remplacer une méthode de calcul.

**Pourquoi la vérification, et pas un éditeur de formules.** Aucun des défauts
recensés dans les treize méthodes en place n'aurait été évité par un éditeur en
ligne : ils se corrigent à l'import, ou pas du tout. Une fonction traduite mais
implémentée par personne, un opérateur qui se parse et ne s'évalue nulle part,
une condition structurellement toujours vraie, un numéro de fiche en doublon
dont le second est mort — tout cela s'écrit dans un classeur, passe l'import
sans un mot, et ne se découvre qu'à l'usage.

**Un import ne rend jamais « erreur » seul.** Il rend **la liste** : refus et
avertissements séparés, chacun avec la cellule et le geste de correction. Et
chaque refus dit **ce qui ne s'est pas écrit** — « la méthode en place est
intacte » — parce qu'un administrateur qui vient de voir vingt lignes rouges a
d'abord besoin de savoir si son parc tourne encore.

**Deux moments, parce que le parseur ne pardonne pas.** Les noms français à
point (`NB.SI`, `ARRONDI.SUP`, `SI.CONDITIONS`) sont listés dans la table de
traduction mais inatteignables : le motif de reconnaissance des fonctions
n'accepte pas le point. Pire, la reconnaissance n'étant pas ancrée, `NB.SI(`
accroche le suffixe `SI(` et fabrique un nœud `SI` parasite, le préfixe reste
en texte, et le refus arrive sous la forme illisible « cette formule utilise
une syntaxe non reconnue … état partiel obtenu ». Ces noms se contrôlent donc
**sur le texte brut, avant parsing** : c'est la seule façon de rendre un refus
qui nomme la fonction et la cellule.

Le reste se contrôle après lecture et **avant écriture**, pour que le mot
« refus » soit vrai.
"""

import re

from ..Utils.Text import simplify
from . import conseils as conseils_mod
from . import consolidation as conso
from . import excel_ref
from .function_registry import (
    CIBLES_FR_NON_EVALUABLES,
    NOMS_FR_A_POINT,
    REPLI_PYTHON,
    avertissement_repli,
    evaluable,
    raison_non_evaluable,
)

REFUS = "refus"
AVERTISSEMENT = "avertissement"

#: Verdict du contrôle de condition tautologique.
#:
#: Le document d'analyse en faisait un refus — c'est le contrôle qui vaut le
#: plus, 39 conditions sur 66. Mais la polarité mélangée des votes **pourrait**
#: être intentionnelle : « afficher large, laisser le grisage faire le tri ».
#: Aucun commentaire, document ou test ne l'énonce, et un refus bloquerait
#: alors des classeurs volontairement écrits ainsi — dont la canicule en
#: production. Avertissement donc, le temps que le métier tranche : la
#: condition est nommée à l'écran et enregistrée, et rien ne se bloque.
#:
#: **Passer au refus est une seule ligne** : mettre `REFUS` ici.
VERDICT_CONDITION_CONSTANTE = AVERTISSEMENT

_MOTIF_NOMBRE = re.compile(r'^[+-]?\d+([.,]\d+)?$')


def _constat(code, verdict, titre, consequence, geste,
             cellule=None, feuille=None, detail=None):
    """Un constat : ce qui est faux, ce que ça produit, et quoi faire.

    Les trois champs de texte ne sont pas redondants. `titre` nomme le défaut,
    `consequence` dit ce que l'utilisateur verra si on laisse passer, `geste`
    dit quoi changer dans le classeur. Un message qui n'énonce que le premier
    oblige le lecteur à deviner les deux autres.
    """
    return {
        "code": code,
        "verdict": verdict,
        "titre": titre,
        "consequence": consequence,
        "geste": geste,
        "cellule": cellule,
        "feuille": feuille or (excel_ref.decomposer(cellule)[0] if cellule else None),
        "detail": detail,
    }


# --- Premier moment : le texte brut, avant parsing ------------------------

def controler_texte_brut(wb):
    """Les noms de fonction que le parseur ne sait pas lire, nommés d'avance.

    Seule fonction de ce module qui touche à openpyxl. Elle parcourt les
    formules telles qu'elles sont écrites, avant toute réécriture, et cherche
    les noms français à point. Sans elle, le refus existe quand même — mais
    sous une forme que personne ne peut corriger.
    """
    constats = []
    motif = re.compile(
        r'\b(' + '|'.join(re.escape(n) for n in sorted(NOMS_FR_A_POINT)) + r')\s*\(',
        re.IGNORECASE)
    for feuille in wb.worksheets:
        for ligne in feuille.iter_rows():
            for cellule in ligne:
                valeur = cellule.value
                if not isinstance(valeur, str) or not valeur.startswith('='):
                    continue
                for trouve in motif.finditer(valeur):
                    nom = trouve.group(1).upper()
                    constats.append(_constat(
                        "nom_fr_a_point", REFUS,
                        titre=f"La fonction « {nom} » n'est pas reconnue par l'import.",
                        consequence=(
                            "Le lecteur de formules n'accepte pas le point dans "
                            "un nom de fonction. Il accroche le suffixe du nom "
                            "— « SI( » dans « NB.SI( » — fabrique une fonction "
                            "parasite, et refuse ensuite la formule avec un "
                            "message qui ne désigne pas la cause."),
                        geste=(
                            "Réécrire la formule sans cette fonction. "
                            "La plupart se remplacent par une combinaison de "
                            "SI, SOMME et RECHERCHEV, qui sont, elles, "
                            "évaluées."),
                        cellule=f"{feuille.title}!{cellule.coordinate}",
                        feuille=feuille.title,
                        detail=valeur if len(valeur) < 400 else valeur[:400] + '…',
                    ))
    return constats


# --- Parcours d'un AST ----------------------------------------------------

def _fonction(noeud):
    if isinstance(noeud, dict) and "function" in noeud:
        return str(noeud["function"])
    return None


def _parcourir(noeud, visite, chemin=()):
    """Parcours en profondeur d'un AST, en passant le chemin des fonctions."""
    visite(noeud, chemin)
    nom = _fonction(noeud)
    if nom is None:
        return
    for argument in (noeud.get("arguments") or []):
        _parcourir(argument, visite, chemin + (noeud,))


def _refs_de(noeud):
    """Toutes les adresses de cellule citées dans un sous-arbre."""
    trouvees = set()

    def _voir(n, _chemin):
        if isinstance(n, str) and excel_ref.est_cellule(n):
            trouvees.add(n)

    _parcourir(noeud, _voir)
    return trouvees


def _positions_rendues(noeud):
    """Les sous-arbres dont la valeur **sort** de la formule.

    Les opérandes d'une comparaison ne sortent pas : dans `SI(x = "Oui"; 1; 0)`,
    « Oui » n'est jamais la valeur de la formule. Sans cette distinction, tout
    indicateur comparant une énumération serait signalé comme rendant du texte.
    """
    rendues = []
    nom = _fonction(noeud)
    if nom is None:
        return [noeud]
    args = noeud.get("arguments") or []
    haut = nom.upper()
    if haut == "IF" and len(args) == 3:
        rendues += _positions_rendues(args[1])
        rendues += _positions_rendues(args[2])
    elif haut in ("CONCAT", "&"):
        for a in args:
            rendues += _positions_rendues(a)
    elif haut in ("VLOOKUP", "HLOOKUP", "XLOOKUP"):
        rendues.append(noeud)
    else:
        rendues.append(noeud)
    return rendues


# --- Deuxième moment : après lecture, avant écriture ---------------------

def _tables_de_lecteur(ER):
    """Les trois tables d'un `ExcelReader`, dans la forme des modules d'analyse."""
    def _index(elements):
        return {e["excel_simple_name"]: e for e in elements
                if e.get("excel_simple_name")}
    return {
        "inputs": _index(ER.inputs),
        "datas": _index(ER.datas),
        "indicators": _index(ER.indicators),
    }


def _controler_fonctions(tables):
    """Fonctions non évaluables, et fonctions qui déclassent le kind entier."""
    refus, avertissements, fonctions_repli = [], [], set()
    vus_non_evaluables, vus_repli = set(), set()

    porteurs = [("indicator", nom, row.get("calculation"))
                for nom, row in tables["indicators"].items()]
    porteurs += [("data", nom, row.get("calculation"))
                 for nom, row in tables["datas"].items()]

    for _genre, cellule, calculation in porteurs:
        ast = conseils_mod._parse(calculation)

        def _voir(noeud, _chemin, cellule=cellule):
            nom = _fonction(noeud)
            if nom is None:
                return
            if not evaluable(nom):
                cle = (nom, cellule)
                if cle in vus_non_evaluables:
                    return
                vus_non_evaluables.add(cle)
                if nom == "<>":
                    refus.append(_constat(
                        "operateur_different", REFUS,
                        titre="L'opérateur « <> » n'est évalué par aucun moteur.",
                        consequence=(
                            "La formule s'importe, s'affiche et se ré-exporte "
                            "sans un mot — et au calcul, la cellule échoue. "
                            "C'est le seul opérateur dans ce cas, et rien ne "
                            "le signalait."),
                        geste=("Écrire NOT(a=b). Mieux encore, pour rester "
                               "compilable en SQL : inverser les deux branches "
                               "du SI qui l'utilise."),
                        cellule=cellule))
                else:
                    extra = ("" if nom.upper() not in CIBLES_FR_NON_EVALUABLES else
                             " Elle est acceptée par la table de traduction "
                             "française, ce qui laisse croire qu'elle marche.")
                    refus.append(_constat(
                        "fonction_non_evaluable", REFUS,
                        titre=f"La fonction « {nom} » n'est implémentée par aucun moteur.",
                        consequence=(raison_non_evaluable(nom) or "") + extra,
                        geste=("Remplacer cette fonction par une combinaison de "
                               "fonctions évaluées, ou pré-calculer sa valeur "
                               "dans une cellule littérale du classeur."),
                        cellule=cellule))
                return
            if nom.upper() in REPLI_PYTHON:
                fonctions_repli.add(nom.upper())
                cle = (nom.upper(), cellule)
                if cle in vus_repli:
                    return
                vus_repli.add(cle)
                avertissements.append(_constat(
                    "repli_python", AVERTISSEMENT,
                    titre=f"La fonction « {nom} » est absente du compilateur SQL.",
                    consequence=avertissement_repli(nom),
                    geste=("Si c'est évitable : OU se remplace par une somme de "
                           "SI comparée à 1, NON par l'inversion des branches "
                           "d'un SI, RACINE par PUISSANCE(x; 0,5). Sinon, "
                           "accepter le repli en connaissance de cause."),
                    cellule=cellule))

        _parcourir(ast, _voir)

    return refus, avertissements, sorted(fonctions_repli)


def _controler_denominateurs(tables):
    """Division par une valeur calculée, sans garde visible.

    Indécidable statiquement, donc avertissement : on ne peut pas savoir qu'un
    dénominateur ne vaudra jamais zéro. Mais une division dont le dénominateur
    n'est testé par aucun SI englobant est le motif qui produit le plus
    d'échecs de calcul inexpliqués.
    """
    avertissements = []
    for cellule, row in list(tables["indicators"].items()) + list(tables["datas"].items()):
        ast = conseils_mod._parse(row.get("calculation"))

        def _voir(noeud, chemin, cellule=cellule):
            nom = _fonction(noeud)
            if nom is None or nom.upper() not in ("DIV", "/"):
                return
            args = noeud.get("arguments") or []
            if len(args) < 2:
                return
            denominateur = args[1]
            if isinstance(denominateur, str) and not excel_ref.est_reference(denominateur):
                return   # un littéral : rien à garder
            refs_den = _refs_de(denominateur)
            if not refs_den:
                return
            gardees = set()
            for ancetre in chemin:
                if (_fonction(ancetre) or "").upper() != "IF":
                    continue
                conditions = (ancetre.get("arguments") or [])[:1]
                for condition in conditions:
                    gardees |= _refs_de(condition)
            if refs_den <= gardees:
                return
            avertissements.append(_constat(
                "denominateur_non_garde", AVERTISSEMENT,
                titre="Division par une valeur calculée, sans garde.",
                consequence=(
                    "Si le dénominateur vaut zéro ou reste vide, la cellule "
                    "échoue et l'échec se propage à tout ce qui en dépend. "
                    "L'écran affichera « en erreur » sans dire pourquoi."),
                geste=("Envelopper la division : SI(dénominateur = 0; \"\"; "
                       "numérateur / dénominateur). Ce contrôle est une "
                       "heuristique — un dénominateur qui ne peut pas valoir "
                       "zéro n'a pas besoin de garde."),
                cellule=cellule,
                detail="Dénominateur : " + ", ".join(sorted(refs_den))))

        _parcourir(ast, _voir)
    return avertissements


def _controler_collisions(kind_id, kind_name, tables):
    """Collision de nom réduit **entre kinds**.

    Les colonnes d'un parc sont plates, tous kinds confondus : deux méthodes
    dont un nom se réduit au même `simplify()` écrivent dans la même colonne.
    C'est le seul écrasement silencieux qui détruit les données d'un **autre**
    kind, et aucun écran ne le montre.
    """
    # Importé à l'appel, et non en tête de module : c'est le seul contrôle qui
    # lit la base, et le reste du fichier doit rester testable sans Django.
    from ..Database.BDD import database

    refus = []
    noms_locaux = {}
    for genre, index in (("input", tables["inputs"]), ("indicateur", tables["indicators"])):
        for cellule, row in index.items():
            nom = row.get("name")
            if not nom:
                continue
            noms_locaux.setdefault(simplify(nom), []).append((genre, nom, cellule))

    kinds = {k["id"]: k.get("name") for k in database("kind").get_all_rows()}
    for table, genre in (("inputs", "input"), ("indicators", "indicateur")):
        for row in database(table).get_all_rows():
            autre_kind = row.get("kind_id")
            if autre_kind == kind_id or not row.get("name"):
                continue
            reduit = simplify(row["name"])
            if reduit not in noms_locaux:
                continue
            for _genre_local, nom_local, cellule in noms_locaux[reduit]:
                if nom_local == row["name"]:
                    continue   # même nom, même colonne : c'est voulu
                refus.append(_constat(
                    "collision_de_colonne", REFUS,
                    titre=(f"« {nom_local} » et « {row['name']} » se réduisent "
                           f"au même nom de colonne : {reduit}."),
                    consequence=(
                        f"Les colonnes d'un parc sont communes à toutes les "
                        f"méthodes. Importer celle-ci écrirait dans la colonne "
                        f"déjà utilisée par « {kinds.get(autre_kind) or autre_kind} » "
                        f"et détruirait ses données, sans trace et sans "
                        f"message."),
                    geste=(f"Renommer la grandeur dans le classeur « {kind_name} » "
                           f"pour que sa réduction diffère. La réduction ne garde "
                           f"que les lettres et coupe à 50 caractères : deux noms "
                           f"qui ne diffèrent que par la ponctuation, les "
                           f"chiffres ou la longueur se confondent."),
                    cellule=cellule))
    return refus


def _controler_indicateurs_textuels(tables):
    """Un indicateur qui rend du texte doit s'appeler « Conseil… ».

    Le contrat est réel même s'il n'est écrit nulle part dans le code : sept
    endroits du frontend reconnaissent une colonne de conseil par le motif
    `^conseil`, et une colonne de texte qui n'y répond pas est traitée comme
    numérique — donc perdue.
    """
    refus = []
    for cellule, row in tables["indicators"].items():
        nom = row.get("name") or ""
        if conseils_mod.MOTIF_CONSEIL.match(nom):
            continue
        ast = conseils_mod._parse(row.get("calculation"))
        textes = []
        for rendu in _positions_rendues(ast):
            if (isinstance(rendu, str) and not excel_ref.est_reference(rendu)
                    and rendu.strip() != ""
                    and not _MOTIF_NOMBRE.match(rendu.strip())):
                textes.append(rendu)
        if not textes:
            continue
        refus.append(_constat(
            "indicateur_textuel_non_conseil", REFUS,
            titre=f"L'indicateur « {nom} » peut rendre du texte sans s'appeler « Conseil… ».",
            consequence=(
                "Une colonne de résultat dont le nom ne commence pas par "
                "« Conseil » est traitée comme numérique par les écrans "
                "d'analyse : son contenu est perdu à l'affichage, sans erreur."),
            geste=("Préfixer le nom par « Conseil » — et de préférence nommer "
                   "l'aléa : « Conseil îlot de chaleur » plutôt que "
                   "« Conseil adaptation », qui collisionne entre méthodes."),
            cellule=cellule,
            detail="Valeurs textuelles rendues : "
                   + ", ".join(f'« {t} »' for t in textes[:5])))
    return refus


def _controler_nom_de_conseil(tables):
    """Un nom de conseil générique collisionne entre méthodes."""
    avertissements = []
    for cellule, row in tables["indicators"].items():
        nom = row.get("name") or ""
        if not conseils_mod.MOTIF_CONSEIL.match(nom):
            continue
        if nom.strip().lower() != "conseil adaptation":
            continue
        avertissements.append(_constat(
            "nom_de_conseil_generique", AVERTISSEMENT,
            titre="« Conseil adaptation » ne nomme pas son aléa.",
            consequence=(
                "La table d'indicateurs d'un parc est plate, toutes méthodes "
                "confondues. Une seconde méthode portant ce même nom "
                "écraserait les conseils de celle-ci."),
            geste="Nommer la colonne « Conseil {nom de l'aléa} ».",
            cellule=cellule))
    return avertissements


def _controler_conseils(kind_id, tables):
    """Les contrôles propres aux fiches de conseil."""
    refus, avertissements = [], []
    indicateurs = conseils_mod.indicateurs_de_conseil(tables["indicators"])
    if not indicateurs:
        return refus, avertissements, []

    index_conso = conseils_mod.index_consolidations(kind_id, tables)
    analyses = []
    for indicator_row in indicateurs:
        analyse = conseils_mod.analyser_indicateur(indicator_row, tables, index_conso)
        analyses.append(analyse)

        numeros_au_catalogue = _numeros_du_catalogue(analyse, tables)

        for doublon in analyse["doublons"]:
            refus.append(_constat(
                "numero_de_fiche_double", REFUS,
                titre=f"Le numéro de fiche {doublon['numero']} apparaît deux fois.",
                consequence=(
                    f"La concaténation prend la première occurrence "
                    f"({doublon['garde']}). La seconde est morte : sa condition "
                    f"ne produira jamais rien, et rien ne le dit."),
                geste="Donner un numéro distinct à chaque colonne de condition.",
                cellule=doublon["mort"]))

        for colonne in analyse["colonnes"]:
            numero = colonne["numero"]
            condition = colonne["condition"]

            if numero is None:
                avertissements.append(_constat(
                    "colonne_de_conseil_illisible", AVERTISSEMENT,
                    titre="Cette colonne de conseil n'a pas de numéro de fiche lisible.",
                    consequence=("L'inventaire ne pourra pas la rattacher à une "
                                 "fiche du catalogue : elle s'affichera sans "
                                 "rubriques."),
                    geste=("Donner à la recherche un numéro littéral en premier "
                           "argument : RECHERCHEV(42; data_adapt!U2:V86; 2; FAUX)."),
                    cellule=colonne["cellule"]))
            elif numeros_au_catalogue and numero not in numeros_au_catalogue:
                refus.append(_constat(
                    "numero_hors_catalogue", REFUS,
                    titre=f"La fiche {numero} n'existe pas dans le catalogue.",
                    consequence=("La recherche ne trouvera rien : la condition "
                                 "pourra être vraie et n'afficher aucun conseil."),
                    geste=(f"Ajouter la fiche {numero} au catalogue, ou corriger "
                           f"le numéro de cette colonne."),
                    cellule=colonne["cellule"]))

            if (condition["verdict"] == conseils_mod.VERDICT_TOUJOURS_VRAIE
                    and condition["votes"]):
                (refus if VERDICT_CONDITION_CONSTANTE == REFUS
                 else avertissements).append(_constat(
                     "condition_toujours_vraie", VERDICT_CONDITION_CONSTANTE,
                     titre=(f"La condition de la fiche {numero} est "
                            f"structurellement toujours vraie."),
                     consequence=(condition["raison"] or "") +
                     " La fiche s'affichera pour tous les bâtiments du parc, et "
                     "l'écran la présentera comme une recommandation retenue.",
                     geste=("Vérifier la polarité des votes. Deux votes inversés "
                            "sur le même champ rendent la somme ≥ 1 en toutes "
                            "circonstances. Si c'est voulu — « afficher large, "
                            "laisser le grisage trier » — rien à faire : la "
                            "condition sera nommée comme constante à l'écran."),
                     cellule=colonne["cellule"],
                     detail=_detail_des_votes(condition)))

            if condition["verdict"] == conseils_mod.VERDICT_JAMAIS_VRAIE:
                avertissements.append(_constat(
                    "condition_jamais_vraie", AVERTISSEMENT,
                    titre=f"La condition de la fiche {numero} ne peut jamais être vraie.",
                    consequence=(condition["raison"] or "") +
                    " Cette fiche n'apparaîtra pour aucun bâtiment.",
                    geste="Corriger le seuil, ou les poids des votes.",
                    cellule=colonne["cellule"],
                    detail=_detail_des_votes(condition)))

            for vote in condition["votes"]:
                if vote["hors_domaine"]:
                    refus.append(_constat(
                        "valeur_hors_domaine", REFUS,
                        titre=(f"« {vote['valeur']} » n'est pas une valeur "
                               f"déclarée de « {vote['champ_nom']} »."),
                        consequence=("Ce vote ne pourra jamais être vrai : la "
                                     "condition est faussée, sans message."),
                        geste=(f"Reprendre une des valeurs déclarées du champ, "
                               f"à la lettre."),
                        cellule=vote["cellule"] or colonne["cellule"],
                        detail=f"Champ : {vote['champ_ref']}"))
                elif vote["reecrite"]:
                    avertissements.append(_constat(
                        "valeur_reecrite_par_consolidation", AVERTISSEMENT,
                        titre=(f"« {vote['valeur']} » est réécrite en "
                               f"« {vote['reecrite']['vers']} » avant le calcul."),
                        consequence=(
                            "La condition porte sur la valeur consolidée. Comme "
                            "la consolidation traduit cette valeur, le vote ne "
                            "pourra plus jamais être vrai."),
                        geste=(f"Poser la condition sur "
                               f"« {vote['reecrite']['vers']} ». Ce contrôle est "
                               f"une heuristique : une réécriture conditionnelle "
                               f"peut laisser passer la valeur d'origine."),
                        cellule=vote["cellule"] or colonne["cellule"]))

        avertissements += _controler_valeurs_recopiees(analyse, tables)

        sans_regle = sorted(numeros_au_catalogue - set(analyse["par_numero"]),
                            key=lambda n: (len(n), n))
        if sans_regle:
            avertissements.append(_constat(
                "fiches_sans_regle", AVERTISSEMENT,
                titre=f"{len(sans_regle)} fiches du catalogue n'ont aucune condition.",
                consequence=("Elles ne s'afficheront jamais. Une fiche en "
                             "réserve peut être voulue ; une fiche oubliée ne "
                             "se distingue pas d'une fiche en réserve."),
                geste=("Ajouter une colonne de condition, ou retirer la fiche du "
                       "catalogue si elle n'a plus lieu d'être."),
                cellule=analyse["excel_simple_name"],
                detail="Numéros : " + ", ".join(sans_regle[:30])
                       + ("…" if len(sans_regle) > 30 else "")))

    return refus, avertissements, analyses


def _controler_valeurs_recopiees(analyse, tables):
    """Une fiche qui recopie une valeur de bâtiment au lieu de la citer.

    **Pourquoi ce contrôle existe, et pourquoi il est si étroit.** Le jour où la
    colonne de conseil ne transportera plus du HTML mais des numéros de fiche,
    une valeur recopiée en dur dans le catalogue restera fausse **et deviendra
    invisible** : aujourd'hui le bloc faux se voit à l'écran, demain il ne sera
    plus affiché tel quel. Toute valeur de bâtiment citée dans une fiche doit
    donc l'être par jeton — `{revetement_cour}` — résolu au rendu. Sans cela, on
    déplace le défaut au lieu de le tuer.

    Le contrôle ne compare **pas** le texte à tous les domaines déclarés du
    kind : « Oui », « Moyenne », « Forte » sont des valeurs de domaine et aussi
    des mots de rubrique parfaitement légitimes, et l'avertissement sonnerait
    sans arrêt. Il ne regarde que les valeurs du ou des champs que la fiche
    **teste elle-même** : c'est là que le risque de recopie est réel, et le
    signal y est net.
    """
    avertissements = []
    for colonne in analyse["colonnes"]:
        condition = colonne["condition"]
        numero = colonne["numero"]
        if not condition["votes"] or not numero:
            continue

        bloc = _bloc_de_la_fiche(analyse, numero, tables)
        if not bloc:
            continue

        for vote in condition["votes"]:
            valeur = str(vote["valeur"]).strip()
            if len(valeur) < 3:
                continue   # « Oui », « 1 » : trop courts pour signifier quoi que ce soit
            if re.search(r'(?<![\w-])' + re.escape(valeur) + r'(?![\w-])',
                         bloc, re.IGNORECASE) is None:
                continue
            avertissements.append(_constat(
                "valeur_recopiee_dans_la_fiche", AVERTISSEMENT,
                titre=(f"La fiche {numero} recopie « {valeur} », qui est une "
                       f"valeur du champ « {vote['champ_nom']} »."),
                consequence=(
                    "Cette valeur est figée dans le texte de la fiche. Si la "
                    "saisie du bâtiment en diffère, la fiche affirme quelque "
                    "chose de faux — et le jour où la colonne ne transportera "
                    "plus de HTML, cette erreur ne se verra plus du tout."),
                geste=(f"Citer la valeur par un jeton résolu au rendu — "
                       f"`{{{simplify(vote['champ_nom'] or '')}}}` — au lieu de "
                       f"l'écrire en clair dans la fiche."),
                cellule=colonne["cellule"],
                detail=f"Champ : {vote['champ_ref']}"))
    return avertissements


def _bloc_de_la_fiche(analyse, numero, tables):
    """Le texte assemblé d'une fiche, lu dans la colonne que le RECHERCHEV cite."""
    if not analyse["catalogue_ref"]:
        return None
    feuille, cmin, lmin, cmax, lmax = excel_ref.decomposer_plage(analyse["catalogue_ref"])
    if not feuille:
        return None
    col_bloc = cmin + max(1, analyse["index_colonne"] or 2) - 1
    for ligne in range(lmin, lmax + 1):
        ref_numero = excel_ref.recomposer(feuille, cmin, ligne)
        row = tables["datas"].get(ref_numero)
        if row is None:
            continue
        valeur = conseils_mod.parse_ast(row.get("calculation"))
        if str(valeur).strip() != str(numero).strip():
            continue
        bloc_row = tables["datas"].get(excel_ref.recomposer(feuille, col_bloc, ligne))
        if bloc_row is None:
            return None
        contenu = conseils_mod.parse_ast(bloc_row.get("calculation"))
        return contenu if isinstance(contenu, str) else None
    return None


def _numeros_du_catalogue(analyse, tables):
    """Les numéros présents dans la colonne de numéros du catalogue."""
    if not analyse["catalogue_ref"]:
        return set()
    feuille, cmin, lmin, cmax, lmax = excel_ref.decomposer_plage(analyse["catalogue_ref"])
    if not feuille:
        return set()
    numeros = set()
    for ligne in range(lmin, lmax + 1):
        ref = excel_ref.recomposer(feuille, cmin, ligne)
        row = tables["datas"].get(ref)
        if row is None:
            continue
        valeur = conseils_mod._parse(row.get("calculation"))
        if isinstance(valeur, (str, int, float)) and not isinstance(valeur, bool):
            texte = str(valeur).strip()
            if texte:
                numeros.add(texte)
    return numeros


def _detail_des_votes(condition):
    morceaux = []
    for vote in condition["votes"]:
        morceaux.append(
            f"{vote['champ_nom'] or vote['champ_ref']} {vote['operateur']} "
            f"« {vote['valeur'] }» → {vote['poids_vrai']:g} sinon "
            f"{vote['poids_faux']:g}")
    return " · ".join(morceaux[:12])


def _controler_rubriques_citees(wb, analyses):
    """Colonnes d'une table de fiches que plus aucune formule ne cite.

    Sans objet pour l'affichage depuis que le catalogue est servi sur toutes
    ses colonnes — c'est précisément ce qui ressuscite les rubriques. Le
    constat reste utile pour une autre raison : il révèle le **décalage** de
    libellés, puisqu'une colonne non citée n'est vérifiée par rien.
    """
    avertissements = []
    if wb is None:
        return avertissements
    for analyse in analyses:
        feuille_nom = analyse.get("catalogue_sheet")
        if not feuille_nom or feuille_nom not in wb.sheetnames:
            continue
        feuille = wb[feuille_nom]
        _f, cmin, _lmin, cmax, _lmax = excel_ref.decomposer_plage(analyse["catalogue_ref"])
        non_citees = [c for c in range(1, (feuille.max_column or 0) + 1)
                      if not (cmin <= c <= cmax)]
        if not non_citees:
            continue
        libelles = []
        for col in non_citees[:30]:
            valeur = feuille.cell(row=1, column=col).value
            libelles.append(f"{excel_ref.num_to_col(col)} « {valeur} »"
                            if valeur else excel_ref.num_to_col(col))
        avertissements.append(_constat(
            "rubriques_non_citees", AVERTISSEMENT,
            titre=(f"{len(non_citees)} colonnes de « {feuille_nom} » ne sont "
                   f"citées par aucune formule."),
            consequence=(
                "Elles seront bien servies à l'écran — le catalogue est lu sur "
                "toutes ses colonnes — mais rien ne les vérifie. C'est dans ces "
                "colonnes qu'un décalage entre un libellé et sa valeur peut "
                "persister sans être détecté."),
            geste=("Relire un échantillon de fiches en regard de la source. Le "
                   "décalage de libellés n'est pas détectable automatiquement : "
                   "il se corrige par construction, en faisant citer ces "
                   "colonnes par le rendu plutôt qu'en les recopiant dans un "
                   "bloc assemblé."),
            feuille=feuille_nom,
            detail=", ".join(libelles)))
    return avertissements


def _controler_consolidations_doubles(kind_id, tables):
    avertissements = []
    index = conso.indexer(kind_id, tables)
    for input_ref, cellule in index["doublons"]:
        avertissements.append(_constat(
            "consolidation_double", AVERTISSEMENT,
            titre=f"Deux cellules consolident la même saisie ({input_ref}).",
            consequence=("Une seule fait foi, et c'est la première par ordre "
                         "d'adresse. L'autre décrit une règle qui ne "
                         "s'appliquera pas."),
            geste="Ne garder qu'une cellule de validation par saisie.",
            cellule=cellule))
    return avertissements


# --- Entrée publique -----------------------------------------------------

def controler(kind_id, kind_name, ER, wb=None, constats_bruts=None):
    """Le rapport complet, avant toute écriture.

    `kind_id` peut être `None` quand la méthode est nouvelle : les contrôles qui
    comparent aux autres kinds s'en accommodent.

    Rend :

        {
          'refus': [constat],            # l'import ne s'est pas fait
          'avertissements': [constat],   # l'import s'est fait, à surveiller
          'groupes': [groupe],           # la même liste, groupée par cause
          'fonctions_repli_python': [str],
          'analyses_conseils': [...],    # à enregistrer après un import réussi
          'rien_na_ete_ecrit': bool,
          'message': str,
        }
    """
    tables = _tables_de_lecteur(ER)
    refus = list(constats_bruts or [])
    avertissements = []

    r, a, fonctions_repli = _controler_fonctions(tables)
    refus += r
    avertissements += a
    avertissements += _controler_denominateurs(tables)
    refus += _controler_indicateurs_textuels(tables)
    avertissements += _controler_nom_de_conseil(tables)
    avertissements += _controler_consolidations_doubles(kind_id or -1, tables)

    # Le contrôle de collision tourne **aussi** quand la méthode est neuve
    # (`kind_id is None`) : c'est précisément le cas où elle compte le plus,
    # puisqu'aucune colonne n'est encore à elle. Rien n'est alors exclu de la
    # comparaison, ce qui est le comportement voulu.
    try:
        refus += _controler_collisions(kind_id, kind_name, tables)
    except Exception as e:  # pragma: no cover - dépend de la base
        avertissements.append(_constat(
            "collision_non_verifiee", AVERTISSEMENT,
            titre="La collision de nom entre méthodes n'a pas pu être vérifiée.",
            consequence=("Si un nom de cette méthode se réduit au même nom de "
                         "colonne qu'une autre, l'import écrasera ses données "
                         "sans trace."),
            geste="Signaler ce message : c'est un défaut technique, pas un défaut du classeur.",
            detail=str(e)))

    r, a, analyses = _controler_conseils(kind_id or -1, tables)
    refus += r
    avertissements += a
    avertissements += _controler_rubriques_citees(wb, analyses)

    bloque = bool(refus)
    return {
        "refus": refus,
        "avertissements": avertissements,
        "groupes": grouper(refus + avertissements),
        "fonctions_repli_python": fonctions_repli,
        "analyses_conseils": analyses,
        "rien_na_ete_ecrit": bloque,
        "message": (
            "La méthode en place est intacte : rien n'a été effacé ni réécrit. "
            f"{len(refus)} refus à corriger dans le classeur avant de "
            f"recommencer." if bloque else
            f"Méthode importée. {len(avertissements)} avertissements à "
            f"connaître." if avertissements else "Méthode importée, sans réserve."
        ),
    }


def grouper(constats):
    """Les constats groupés par cause, la conséquence énoncée d'abord.

    L'écran de restitution est **groupé par défaut, pas par cellule** : vingt
    lignes « la fonction ARRONDI n'est pas évaluable » sont un seul problème, et
    les lire une par une fait manquer les dix-neuf autres causes.
    """
    groupes = {}
    for constat in constats:
        cle = (constat["code"], constat["titre"])
        groupe = groupes.setdefault(cle, {
            "code": constat["code"],
            "verdict": constat["verdict"],
            "titre": constat["titre"],
            "consequence": constat["consequence"],
            "geste": constat["geste"],
            "occurrences": [],
        })
        groupe["occurrences"].append({
            "cellule": constat["cellule"],
            "feuille": constat["feuille"],
            "detail": constat["detail"],
        })
    ordonnes = sorted(groupes.values(),
                      key=lambda g: (g["verdict"] != REFUS, -len(g["occurrences"])))
    for groupe in ordonnes:
        groupe["n_occurrences"] = len(groupe["occurrences"])
    return ordonnes


def en_csv(rapport) -> str:
    """Le rapport en CSV, parce que la correction se fait dans le classeur.

    Un écran ne corrige rien : il faut emporter la liste dans le tableur où les
    formules s'écrivent. Point-virgule en séparateur, comme Excel français.
    """
    lignes = ["verdict;code;feuille;cellule;titre;consequence;geste;detail"]
    for constat in rapport["refus"] + rapport["avertissements"]:
        champs = [
            constat["verdict"], constat["code"], constat["feuille"] or "",
            constat["cellule"] or "", constat["titre"],
            constat["consequence"] or "", constat["geste"] or "",
            constat["detail"] or "",
        ]
        lignes.append(";".join('"' + str(c).replace('"', '""') + '"' for c in champs))
    return "\n".join(lignes)
