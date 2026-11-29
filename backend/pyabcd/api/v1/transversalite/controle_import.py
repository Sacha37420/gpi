"""Le contrôle d'un classeur de méthode de calcul : ce qu'un nom réservé
autorise et ce qu'il interdit.

Module **pur** : il ne lit ni la base ni le classeur, il examine les listes que
`ExcelReader` a déjà constituées. `calculation_add` l'appelle une fois, après
`extand_all()`, et c'est le seul point d'accroche — `ExcelReader` n'est pas
touché, parce qu'il sert à d'autres appelants et qu'un contrôle de plus au
milieu de sa lecture serait un endroit de moins où regarder.

**La règle, en une phrase** : un nom réservé n'est jamais une SORTIE, toujours
une ENTRÉE. Trois contrôles en découlent, et il faut les trois.

1. **Les indicateurs** (`{groupe}indicators`). Interdits : un indicateur est une
   formule, et une valeur transversale a une source, pas une formule.
2. **Les valeurs par défaut** (`{groupe}default`). Interdites aussi, et c'est le
   contrôle qu'on oublie : une cellule d'une feuille `sheet_Default!` placée
   au-dessus d'une colonne d'input réservée fait écrire au calcul une valeur par
   défaut sur ce nom — la méthode écraserait la projection. Le mappage est celui
   de `kind_compiler.resolve_output_mapping` : substitution du préfixe de
   feuille `Default`/`Validation` par `Input`. Les deux listes de préfixes sont
   **passées en argument** plutôt que recopiées ici : elles existent déjà en
   deux endroits (`basic_extraction` et `kind_compiler`), une troisième copie
   dans un module pur serait une de trop.
3. **Les entrées** (`{groupe}inputs`). Autorisées, à deux conditions imposées
   par le catalogue et non par le classeur : le **type**, sans quoi un classeur
   déclarant « BT Besoin de chauffage (kWh) » en `str` ferait naître une colonne
   TEXT où la projection écrit des nombres ; et l'**aide**, parce que c'est la
   seule documentation que lit l'agent de saisie devant un champ grisé. Un type
   absent est corrigé en silence (une absence n'est pas une divergence) ; un
   type **déclaré différent** est refusé — refuser plutôt qu'ignorer, comme
   `rp_analysis_model_save` refuse des coefficients qu'il ne retiendrait pas.

Et par-dessus les trois, la règle des préfixes : sous « BT » ou « PR », ou le
nom est au catalogue, ou c'est une faute de frappe (unité oubliée, le plus
souvent, l'unité faisant partie de l'identité de la colonne). Un tel nom est
refusé des deux côtés, avec les noms les plus proches.
"""

from ..Excel.excel_import_errors import ExcelImportError, ExcelImportErrors
from . import catalogue as cat

#: Ce que peut produire une méthode de calcul, et comment le dire à
#: l'utilisateur. La clé est celle qu'emploie `controler`.
CIBLE_INDICATEUR = 'indicateur'
CIBLE_DEFAUT = 'valeur par défaut'


def _lieu(excel_simple_name):
    """(feuille, cellule) d'un `excel_simple_name` de la forme `feuille!B2`."""
    if not excel_simple_name or '!' not in excel_simple_name:
        return None, excel_simple_name or None
    feuille, cellule = excel_simple_name.split('!', 1)
    return feuille, cellule


def _erreur_sortie_reservee(nom, entree, cible, excel_simple_name):
    feuille, cellule = _lieu(excel_simple_name)
    module = cat.LIBELLE_SOURCE[entree.source]
    return ExcelImportError(
        f"« {nom} » est un nom réservé au module {module} : aucune méthode de calcul "
        f"ne peut le produire (ici, comme {cible}).",
        sheet=feuille, cell=cellule,
        hint=(
            f"Vous pouvez en revanche le LIRE : déclarez « {entree.nom} » comme donnée "
            "d'entrée, dans la feuille d'inputs, et le module le remplira automatiquement. "
            f"Si cette cellule porte votre propre calcul, renommez-la — un nom qui ne "
            "commence ni par « BT » ni par « PR »."
        ),
    )


def _erreur_prefixe_inconnu(nom, proches, cible, excel_simple_name):
    feuille, cellule = _lieu(excel_simple_name)
    conseil = (f"Noms réservés les plus proches : {', '.join(proches)}. "
               if proches else "")
    return ExcelImportError(
        f"« {nom} » commence par un préfixe réservé aux valeurs produites par les modules "
        f"Bilan thermique et Performances réelles, mais ne correspond à aucun nom réservé "
        f"connu (ici, comme {cible}).",
        sheet=feuille, cell=cellule,
        hint=(
            conseil
            + "L'unité fait partie du nom : « BT Besoin de chauffage » et « BT Besoin de "
              "chauffage (kWh) » ne désignent pas la même colonne. Si ce champ est bien le "
              "vôtre, choisissez un nom qui ne commence ni par « BT » ni par « PR »."
        ),
    )


def _erreur_type_divergent(nom, entree, declare, excel_simple_name):
    feuille, cellule = _lieu(excel_simple_name)
    module = cat.LIBELLE_SOURCE[entree.source]
    return ExcelImportError(
        f"La donnée d'entrée « {nom} » est produite par le module {module} : son type est "
        f"imposé ({entree.type_input}), or la feuille de référence en déclare un autre "
        f"({declare}).",
        sheet=feuille, cell=cellule,
        hint=(
            f"Corrigez le type en « {entree.type_input} » dans la feuille de référence, ou "
            "laissez la cellule vide — le type du catalogue s'appliquera alors de lui-même. "
            "Un type différent ferait naître une colonne que le module ne pourrait pas "
            "remplir."
        ),
    )


def controler_sorties(elements, cible):
    """Refus portant sur ce qu'une méthode PRODUIT.

    `elements` : les dicts de `ExcelReader.indicators`, ou ceux reconstitués
    pour les valeurs par défaut (voir `cibles_par_defaut`). Rend une liste
    d'`ExcelImportError`, **jamais** une exception levée : l'appelant collecte
    tout le classeur avant de rendre la main, comme le fait déjà le contrôle
    « indicateur sans formule ».
    """
    erreurs = []
    for element in elements or ():
        nom = element.get('name') or ''
        statut, entree, proches = cat.verdict(nom)
        reference = element.get('excel_simple_name')
        if statut == cat.RESERVE:
            erreurs.append(_erreur_sortie_reservee(nom, entree, cible, reference))
        elif statut == cat.PREFIXE_INCONNU:
            erreurs.append(_erreur_prefixe_inconnu(nom, proches, cible, reference))
    return erreurs


def cibles_par_defaut(datas, inputs, feuilles_input, feuilles_default):
    """Les cellules `datas` qui écriraient une valeur par défaut, et sur quel nom.

    Réplique le mappage de `kind_compiler.resolve_output_mapping` : une cellule
    d'une feuille `Default`/`Validation` dont l'homologue existe dans une feuille
    `Input` écrit sous le nom de cet input. Rend des dicts à la forme attendue
    par `controler_sorties` — `name` est le nom de l'INPUT visé, puisque c'est
    la colonne qui serait écrite, et `excel_simple_name` la cellule fautive,
    puisque c'est elle qu'il faut corriger dans le classeur.
    """
    par_reference = {
        inp.get('excel_simple_name'): inp.get('name')
        for inp in inputs or ()
        if inp.get('excel_simple_name') and inp.get('name')
    }
    cibles = []
    for data in datas or ():
        reference = data.get('excel_simple_name') or ''
        trouve = None
        for feuille_defaut in feuilles_default:
            if not reference.startswith(feuille_defaut):
                continue
            suffixe = reference[len(feuille_defaut):]
            for feuille_input in feuilles_input:
                nom = par_reference.get(feuille_input + suffixe)
                if nom is not None:
                    trouve = nom
                    break
            if trouve is not None:
                break
        if trouve is not None:
            cibles.append({'name': trouve, 'excel_simple_name': reference})
    return cibles


def controler_entrees(inputs):
    """Contrôle de ce qu'une méthode LIT. Rend `(erreurs, corrections)`.

    `corrections` : `{excel_simple_name: {'type', 'help'}}`, à appliquer aux
    inputs du lecteur. Un input réservé reçoit le type et l'aide du catalogue —
    les deux, toujours, même quand le classeur les avait justes : c'est ainsi
    qu'une retouche du catalogue se propage au prochain import sans que
    personne ait à rouvrir les classeurs.
    """
    erreurs, corrections = [], {}
    for inp in inputs or ():
        nom = inp.get('name') or ''
        statut, entree, proches = cat.verdict(nom)
        reference = inp.get('excel_simple_name')
        if statut == cat.PREFIXE_INCONNU:
            erreurs.append(_erreur_prefixe_inconnu(nom, proches, "donnée d'entrée", reference))
            continue
        if statut != cat.RESERVE:
            continue
        declare = (inp.get('type') or '').strip()
        if declare and declare.casefold() != entree.type_input.casefold():
            erreurs.append(_erreur_type_divergent(nom, entree, declare, reference))
            continue
        corrections[reference] = {'type': entree.type_input, 'help': entree.aide}
    return erreurs, corrections


def controler(indicateurs, inputs, datas, feuilles_input, feuilles_default):
    """Tous les contrôles d'un classeur. Rend `(erreurs, corrections)`.

    L'ordre des erreurs suit celui de la lecture — indicateurs, valeurs par
    défaut, entrées — pour qu'un utilisateur les corrige dans l'ordre où il a
    écrit son classeur.
    """
    erreurs = controler_sorties(indicateurs, CIBLE_INDICATEUR)
    erreurs += controler_sorties(
        cibles_par_defaut(datas, inputs, feuilles_input, feuilles_default), CIBLE_DEFAUT)
    erreurs_entrees, corrections = controler_entrees(inputs)
    erreurs += erreurs_entrees
    return erreurs, corrections


def appliquer(lecteur, feuilles_input, feuilles_default):
    """Contrôle un `ExcelReader` et **corrige** ses inputs réservés.

    Lève `ExcelImportErrors` avec le lot complet s'il reste un refus ; sinon
    impose le type et l'aide des entrées réservées, et rend la liste de leurs
    noms — ce que la réponse d'import peut afficher (« 3 données d'entrée
    reprises des modules »).
    """
    erreurs, corrections = controler(
        lecteur.indicators, lecteur.inputs, lecteur.datas, feuilles_input, feuilles_default)
    if erreurs:
        raise ExcelImportErrors(erreurs)

    reprises = []
    for inp in lecteur.inputs:
        correction = corrections.get(inp.get('excel_simple_name'))
        if correction is None:
            continue
        inp['type'] = correction['type']
        inp['help'] = correction['help']
        reprises.append(inp.get('name'))
    return reprises
