"""D'où vient une valeur de bâtiment — la seule réponse, pour tous les écrans.

Cette résolution vivait en ligne dans la vue `valuegetrow`. Elle en est sortie
pour une raison de fond, pas de propreté : **deux chemins de lecture finissent
toujours par donner deux réponses.** Le dépôt en portait déjà trois —
`valuegetrow`, `Bats.getValueForId` (qui ignore `{groupe}default`, la
provenance et le masquage), et ce que chaque page reconstituait. Ouvrir un
quatrième chemin pour l'écran de dérivation aurait créé deux notions
concurrentes de « source » dans la même page, ce qui est exactement le défaut
qu'on inventorie par ailleurs.

Donc : un seul cœur, deux façades. `valuegetrow` garde son contrat mot pour
mot ; `calculationformulavalues` ajoute le pré-jointage des erreurs.

**Les cinq natures.** La valeur de toutes les natures d'origine humaine ou
automatique atterrit dans la même colonne, `{groupe}inputs.<simplify(nom)>`.
La nature n'est ni une colonne, ni un suffixe, ni un type. Elle se déduit de
la confrontation de trois tables, et cette déduction se fait **ici**, jamais
dans un navigateur :

| Nature       | Ce qui la caractérise                                      |
|--------------|------------------------------------------------------------|
| `saisie`     | le parc a déclaré, et c'est ce que le calcul a vu           |
| `repli`      | le parc s'est tu, la méthode a substitué                    |
| `reecriture` | le parc a déclaré, la méthode a traduit avant de calculer   |
| `indicateur` | la valeur est calculée, pas déclarée                        |
| `transversal`| la valeur est projetée par un autre module                  |

La quatrième ligne est celle que personne n'avait nommée, et c'est la plus
dangereuse : une saisie « Mixte » devenue « Artificialisée claire » pour le
calcul. Un formulaire qui affiche « Mixte » pendant que le calcul a vu autre
chose ment, et aucun contrôle d'import ne peut détecter ce décalage-là.
"""

from ...Database.BDD import database
from ...Utils.Text import simplify
from ...Utils.identifiants import L_identifiants
from ...enrichment import provenance as prov
from ...display import masquage
from ...transversalite.catalogue import LIBELLE_SOURCE, entree_de

# --- Vocabulaire ------------------------------------------------------------

RETENUE_SAISIE = "saisie"
RETENUE_REPLI = "repli"
RETENUE_REECRITURE = "reecriture"
RETENUE_INDICATEUR = "indicateur"
RETENUE_TRANSVERSAL = "transversal"
RETENUE_AUCUNE = "aucune"

#: Les quatre absences nommées. Un vide typographique est interdit : le mot
#: **remplace** le nombre, et chacun de ces quatre mots dit une chose
#: différente. Distinguer « jamais calculé » de « rien » rend notamment visible
#: à l'œil le défaut de `dual_check`, qui tient un NULL d'échec SQL et un vide
#: légitime pour la même chose.
ABSENCE_RIEN_SAISI = "rien_saisi"          # pas de saisie, mais un repli a joué
ABSENCE_RIEN = "rien"                      # ni saisie ni repli
ABSENCE_RIEN_APRES_REPLI = "rien_apres_repli"   # le repli lui-même est vide
ABSENCE_JAMAIS_CALCULE = "jamais_calcule"  # le kind n'a pas tourné


def _vide(valeur) -> bool:
    return valeur is None or (isinstance(valeur, str) and valeur.strip() == "")


def _meme_valeur(a, b) -> bool:
    """Égalité au sens de l'affichage : « 2.70 » et « 2,7 » sont la même chose.

    Sans la tolérance numérique, toute colonne stockée en `double precision`
    d'un côté et relue en texte de l'autre se présenterait comme une
    réécriture — et l'écran annoncerait des traductions qui n'ont pas eu lieu.
    """
    if _vide(a) and _vide(b):
        return True
    if _vide(a) or _vide(b):
        return False
    sa, sb = str(a).strip(), str(b).strip()
    if sa == sb:
        return True
    try:
        return abs(float(sa.replace(",", ".")) - float(sb.replace(",", "."))) < 1e-9
    except (TypeError, ValueError):
        return False


# --- Lecture des tables de groupe ------------------------------------------

class ContexteGroupe:
    """Les tables d'un groupe et la ligne d'un bâtiment, lues une seule fois."""

    def __init__(self, group_row: dict, bat_id):
        self.group_row = group_row
        self.basename = group_row["tablename"]
        self.bat_id = bat_id

        self.DB_inputs = database(f"{self.basename}inputs")
        self.DB_indicators = database(f"{self.basename}indicators")
        # ⚠ la table est bien au singulier : `{basename}default`.
        self.DB_defaults = database(f"{self.basename}default")

        # L'existence est vérifiée **avant** la lecture, et le nom de table
        # annoncé est celui qui existe vraiment : la version précédente
        # signalait `{basename}defaults` au pluriel, alors que la table est au
        # singulier — l'avertissement désignait une table inexistante.
        self.missing_tables = []
        existe_inputs = self.DB_inputs.check().exist()
        existe_indicators = self.DB_indicators.check().exist()
        existe_defaults = self.DB_defaults.check().exist()
        if not existe_inputs:
            self.missing_tables.append(f"{self.basename}inputs")
        if not existe_indicators:
            self.missing_tables.append(f"{self.basename}indicators")
        if not existe_defaults:
            self.missing_tables.append(f"{self.basename}default")

        self.inputs = self._ligne(self.DB_inputs) if existe_inputs else None
        self.indicators = self._ligne(self.DB_indicators) if existe_indicators else None
        self.defaults = self._ligne(self.DB_defaults) if existe_defaults else None

        try:
            bat_int = int(bat_id)
        except (TypeError, ValueError):
            bat_int = None
        self.provenances = (prov.lire(self.basename, [bat_int]).get(bat_int, {})
                            if bat_int is not None else {})
        self.reglage_masquage = masquage.lire(group_row.get('masquage'))

    def _ligne(self, DB):
        brut = DB.get_rows_from_attr("id", self.bat_id)
        if not brut:
            return None
        return {simplify(k): v for k, v in brut[0].items()}


def provenance_affichable(entree):
    """La provenance réduite à ce qui se montre à l'écran.

    Rend `None` quand l'origine est inconnue — ce qui est le cas de **toutes**
    les valeurs écrites avant l'existence de la table de provenance. Ne pas
    confondre avec « saisie à la main » : on ne sait pas, et aucun écran ne
    doit donc rien affirmer.

    Ce qui est rendu est ce dont un agent a besoin pour juger d'un coup d'œil :
    d'où vient la valeur, **sous quel libellé la source la désignait** — c'est
    cette ligne qui révèle un mauvais rattachement —, la citation qui la
    prouve, et la fiabilité de l'appariement. Le détail complet reste en base ;
    l'afficher en entier noierait le signal.
    """
    if not isinstance(entree, dict):
        return None
    appariement = entree.get('appariement') or {}
    return {
        'origine': entree.get('origine'),
        'source': entree.get('source'),
        'voie': entree.get('voie'),
        'libelle_source': entree.get('libelle_source'),
        'citation': entree.get('citation'),
        # Page du document d'où la citation a été lue : sans elle, retrouver un
        # fragment dans un rapport de cent pages est un travail de fouille.
        'page': entree.get('page'),
        'date': entree.get('date'),
        'fiabilite': appariement.get('fiabilite'),
        'maille': appariement.get('maille'),
        'methode': appariement.get('methode'),
        'score': appariement.get('score'),
    }


# --- Le cœur ---------------------------------------------------------------

def _consolidations_du_kind(kind_id):
    """`{colonne: analyse}` — le repli nommé et les réécritures d'un kind.

    Sans `kind_id` on rend un dictionnaire vide, et c'est assumé : `valuegetrow`
    interroge un groupe dont les colonnes sont plates, tous kinds confondus, et
    il n'a pas de quoi savoir de quelle méthode vient une colonne. La nature se
    déduit alors des tables seules — ce qui suffit à dire « repli » ou
    « réécriture », mais pas à **nommer** la valeur de repli. Un écran qui
    connaît son kind, lui, l'obtient.
    """
    if kind_id is None:
        return {}
    from ...Excel import consolidation as conso
    from ...Excel.formula_tree_builder import load_tables

    index = conso.indexer(int(kind_id), load_tables(int(kind_id)))
    par_colonne = {}
    for analyse in index["par_input"].values():
        nom = analyse.get("input_name")
        if not nom:
            continue
        par_colonne[simplify(nom)] = analyse
    return par_colonne


def resoudre(group_row: dict, bat_id, param_names, prioritize_indicators=False,
             kind_id=None, contexte: ContexteGroupe = None) -> dict:
    """Résout une liste de colonnes pour un bâtiment, nature comprise.

    `param_names` est déjà passé par `simplify()`. Le retour est **aligné** sur
    cette liste, index par index, comme le contrat historique de `valuegetrow`.
    """
    ctx = contexte or ContexteGroupe(group_row, bat_id)
    consolidations = _consolidations_du_kind(kind_id)
    simpl_ids = [simplify(x) for x in L_identifiants]

    # Colonnes réservées à la transversalité : une valeur projetée vit dans
    # `inputs` quelle que soit la priorité demandée — aucune méthode ne peut la
    # produire en indicateur ni en valeur par défaut.
    reservees = {p: entree_de(p) for p in param_names if entree_de(p) is not None}

    lignes = []
    not_found = []

    for param in param_names:
        inp = ctx.inputs
        ind = ctx.indicators
        dft = ctx.defaults

        a_colonne_input = bool(inp) and param in inp
        a_colonne_ind = bool(ind) and param in ind
        a_colonne_dft = bool(dft) and param in dft

        valeur_saisie = inp[param] if a_colonne_input else None
        valeur_indicateur = ind[param] if a_colonne_ind else None
        valeur_defaut = dft[param] if a_colonne_dft else None

        # --- `values` et `sources` : le contrat historique, inchangé --------
        value, source, trouve = None, 'not_found', False
        if param in reservees:
            if a_colonne_input:
                value, source, trouve = valeur_saisie, 'transversal', True
        elif prioritize_indicators:
            if a_colonne_ind and param not in simpl_ids:
                value, source, trouve = valeur_indicateur, 'indicators', True
            elif a_colonne_dft:
                value, source, trouve = valeur_defaut, 'defaults', True
            elif a_colonne_input:
                value, source, trouve = valeur_saisie, 'inputs', True
        else:
            if a_colonne_input:
                value, source, trouve = valeur_saisie, 'inputs', True
            elif a_colonne_ind:
                value, source, trouve = valeur_indicateur, 'indicators', True

        if not trouve:
            not_found.append(param)

        # --- La nature -----------------------------------------------------
        analyse = consolidations.get(param)
        nature = _nature(param, reservees, a_colonne_input, a_colonne_ind,
                         a_colonne_dft, valeur_saisie, valeur_indicateur,
                         valeur_defaut, analyse)

        provenance_brute = ctx.provenances.get(param)
        lignes.append({
            'ref': param,
            'value': value if value is not None else '',
            'source': source,
            'trouve': trouve,
            'provenance': provenance_affichable(provenance_brute),
            'masquage': masquage.etat(ctx.reglage_masquage,
                                      value if value is not None else '',
                                      provenance_brute),
            'transversal': ({
                'module': LIBELLE_SOURCE[reservees[param].source],
                'date': (provenance_brute or {}).get('date'),
            } if param in reservees else None),
            **nature,
        })

    warnings = []
    if not_found:
        warnings.append(f"Paramètres non trouvés: {', '.join(not_found)}")
    if ctx.missing_tables:
        warnings.append(f"Tables non trouvées: {', '.join(ctx.missing_tables)}")

    return {
        'lignes': lignes,
        'reservees': reservees,
        'warning': ' | '.join(warnings) if warnings else None,
        'missing_tables': ctx.missing_tables,
        'contexte': ctx,
    }


def _nature(param, reservees, a_input, a_ind, a_dft,
            valeur_saisie, valeur_indicateur, valeur_defaut, analyse) -> dict:
    """Les cinq natures et les quatre absences, pour une colonne.

    La table `{groupe}default` ne porte **pas** la valeur de repli : elle porte
    la valeur **retenue**, parce que la cellule de validation du classeur est de
    la forme `SI(saisie = ""; repli; saisie)`. C'est le piège central du modèle,
    et la raison pour laquelle on ne peut pas déduire la nature d'un nom de
    table. Elle se déduit de la confrontation saisie ↔ retenue, et la valeur de
    repli elle-même ne se nomme qu'en lisant l'AST de la consolidation.
    """
    repli_nomme = (analyse or {}).get("repli")
    reecritures = (analyse or {}).get("reecritures") or []

    if param in reservees:
        return {
            'valeur_retenue': valeur_saisie if valeur_saisie is not None else '',
            'valeur_saisie': valeur_saisie,
            'valeur_repli': None,
            'retenue_de': RETENUE_TRANSVERSAL,
            'repli_ecarte': False,
            'reecriture': None,
            'absence': ABSENCE_RIEN if _vide(valeur_saisie) else None,
        }

    if a_dft:
        retenue = valeur_defaut
        if _vide(valeur_saisie) and not _vide(retenue):
            retenue_de = RETENUE_REPLI
        elif _vide(valeur_saisie) and _vide(retenue):
            retenue_de = RETENUE_AUCUNE
        elif _meme_valeur(valeur_saisie, retenue):
            retenue_de = RETENUE_SAISIE
        else:
            retenue_de = RETENUE_REECRITURE

        reecriture = None
        if retenue_de == RETENUE_REECRITURE:
            # Nommée quand la méthode la déclare, déduite sinon. La distinction
            # compte : une réécriture déclarée se cite, une réécriture
            # seulement constatée s'annonce comme telle.
            declaree = next((r for r in reecritures
                             if _meme_valeur(r['de'], valeur_saisie)), None)
            reecriture = {
                'de': valeur_saisie,
                'vers': retenue,
                'declaree': declaree is not None,
            }

        if _vide(retenue):
            absence = ABSENCE_RIEN_APRES_REPLI
        elif retenue_de == RETENUE_REPLI:
            absence = ABSENCE_RIEN_SAISI
        else:
            absence = None

        return {
            'valeur_retenue': retenue if retenue is not None else '',
            'valeur_saisie': valeur_saisie,
            'valeur_repli': repli_nomme,
            'retenue_de': retenue_de,
            # Le repli existait et n'a pas servi : il s'affiche barré, en
            # pointillés. Distinction délibérée avec la réécriture, qui a servi
            # sous une autre forme et s'affiche reliée par une flèche.
            'repli_ecarte': retenue_de == RETENUE_SAISIE,
            'reecriture': reecriture,
            'absence': absence,
        }

    if a_ind and not a_input:
        return {
            'valeur_retenue': valeur_indicateur if valeur_indicateur is not None else '',
            'valeur_saisie': None,
            'valeur_repli': None,
            'retenue_de': RETENUE_INDICATEUR,
            'repli_ecarte': False,
            'reecriture': None,
            'absence': ABSENCE_RIEN if _vide(valeur_indicateur) else None,
        }

    return {
        'valeur_retenue': valeur_saisie if valeur_saisie is not None else '',
        'valeur_saisie': valeur_saisie,
        'valeur_repli': repli_nomme,
        'retenue_de': RETENUE_SAISIE if not _vide(valeur_saisie) else RETENUE_AUCUNE,
        'repli_ecarte': False,
        'reecriture': None,
        'absence': ABSENCE_RIEN if _vide(valeur_saisie) else None,
    }


def en_reponse_valuegetrow(resultat: dict, param_names, prioritize_indicators: bool) -> dict:
    """Le contrat historique de `valuegetrow`, mot pour mot — plus les natures.

    Les quatre tableaux d'origine gardent leur sens exact. `retenue_de`,
    `valeur_retenue`, `valeur_saisie`, `valeur_repli` et `absence` s'y ajoutent,
    alignés comme les autres : c'est ce qui permet au tableau de saisie et au
    formulaire de dire **la même chose** qu'un écran de dérivation, au lieu de
    deux vérités dans la même application.
    """
    lignes = resultat['lignes']
    reponse = {
        'values': [l['value'] for l in lignes],
        'priority': 'indicators_first' if prioritize_indicators else 'inputs_first',
        'sources': [l['source'] for l in lignes],
        'provenance': [l['provenance'] for l in lignes],
        'masquage': [l['masquage'] for l in lignes],
        'valeur_retenue': [l['valeur_retenue'] for l in lignes],
        'valeur_saisie': [l['valeur_saisie'] for l in lignes],
        'valeur_repli': [l['valeur_repli'] for l in lignes],
        'retenue_de': [l['retenue_de'] for l in lignes],
        'repli_ecarte': [l['repli_ecarte'] for l in lignes],
        'reecriture': [l['reecriture'] for l in lignes],
        'absence': [l['absence'] for l in lignes],
    }
    if resultat['reservees']:
        reponse['transversal'] = [l['transversal'] for l in lignes]
    if resultat['warning']:
        reponse['warning'] = resultat['warning']
    return reponse
