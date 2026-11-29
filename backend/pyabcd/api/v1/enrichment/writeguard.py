"""
La porte unique d'écriture de l'enrichissement.

**Rien d'autre n'écrit.** Ni les sources — BDNB et DPE ne font plus que
constater —, ni la phase Albert, ni l'orchestrateur : tous passent par ici.
C'est ce qui rend la garantie démontrable d'un seul regard, au lieu d'être
répartie sur quatre endpoints qui écrivaient chacun à leur façon.

Ce que la porte refuse, et c'est exhaustif :

1. **Un champ qui n'existe pas** dans la table du parc.
2. **Un identifiant du triplet** — Id Site / Id Batiment / Id Section, dont
   `value_set.py` interdit déjà la modification — ou **une colonne technique**
   (`id`, `batid`, `groupids`), qui décrit la table et non le bâtiment.
3. **Un indicateur** : une valeur calculée par les formules du kind n'est
   jamais écrite par un enrichissement. C'est la règle de fond de pyabcd, et
   la table du parc mélangeant les colonnes d'inputs et d'indicateurs, rien ne
   l'imposait jusqu'ici.
4. **Une colonne réservée** (`transversalite.catalogue`) : elle est
   projetée par le Bilan thermique ou les Performances réelles, et la
   projection l'écraserait au passage suivant.
5. **Une valeur qui ne respecte pas le type du champ** (§ ci-dessous).
6. **Une valeur qui écraserait une saisie humaine**, ou une valeur dont
   l'origine est inconnue — cf. `provenance`.

Le type, c'est toute la définition d'une « valeur impossible » :

| `inputs.type` | Valeur acceptée |
|---|---|
| contient `\\` | l'un des `type.split("\\")`, à l'identique |
| contient `/` sans `\\` | l'un des `type.split("/")`, à l'identique |
| `float` | un nombre analysable |
| autre | texte libre |

L'antislash **prime** sur la barre oblique : c'est la convention de
`documents.fields.type_instruction` et de `albert.grounding.policy_from_type`,
que la porte réemploie plutôt que de la réécrire. Il n'y a donc **aucune
métadonnée à ajouter** : `inputs.type` suffit, et le contrôle est complet.

Un même nom simplifié peut porter des types différents selon le kind : la
porte accepte alors la valeur si **au moins un** type déclaré l'admet, et
journalise la divergence. Refuser dans ce cas rendrait inécrivable un champ
parfaitement valide pour le kind qui nous intéresse.
"""

import json
import logging

from ..albert import grounding
from ..Database.BDD import database
from ..transversalite.catalogue import colonnes as colonnes_reservees
from ..Utils.Text import simplify
from . import provenance as prov
from .columns import colonnes_triplet

logger = logging.getLogger("pyabcd.enrichment")

# Motifs de refus — nommés, pour qu'un rapport puisse les compter.
REFUS_CHAMP_INCONNU = "champ absent de la table du parc"
REFUS_TRIPLET = "identifiant du triplet, non modifiable"
REFUS_TECHNIQUE = "colonne technique, non modifiable"
REFUS_INDICATEUR = "valeur calculée par la méthode, jamais écrite par un enrichissement"
REFUS_TRANSVERSAL = "colonne réservée, remplie par le Bilan thermique ou les Performances réelles"
REFUS_TYPE = "valeur non conforme au type du champ"
REFUS_VIDE = "valeur vide"
REFUS_SAISIE_HUMAINE = "une valeur saisie à la main occupe déjà ce champ"
REFUS_ORIGINE_INCONNUE = "une valeur d'origine inconnue occupe déjà ce champ"
#: Origine connue, mais qu'un enrichissement ne réécrit pas : document lu,
#: cartographie appliquée, classeur importé. Le motif **nomme** l'origine, et
#: ne la range pas avec les inconnues : un rapport qui dirait « origine
#: inconnue » d'une valeur dont la provenance porte le fichier, la page et la
#: citation serait faux, et ferait chercher un problème qui n'existe pas.
REFUS_ORIGINE_NON_REECRITE = "une valeur d'origine « {origine} » occupe déjà ce champ"


#: Les colonnes que seule la projection de la transversalité écrit.
COLONNES_RESERVEES = colonnes_reservees()

#: Colonnes de structure de la table d'un parc. Elles n'ont rien d'une donnée : `id`
#: écrit par `Bats.add_line` ferait même réécrire la ligne qu'il désigne.
COLONNES_TECHNIQUES = frozenset({"id", "batid", "groupids"})


class WriteGuard:
    """Porte d'écriture pour un groupe. À construire une fois par parcours.

    Tout l'état coûteux — colonnes de la table, types des inputs, noms des
    indicateurs — est chargé à la construction, parce qu'un parcours écrit des
    milliers de valeurs et que ces trois lectures ne changent pas en route.
    """

    def __init__(self, group_id, group_basename, *, colonnes, types_par_colonne,
                 colonnes_indicateurs, provenances=None):
        self.group_id = group_id
        self.group_basename = group_basename
        self.colonnes = set(colonnes)
        self.types_par_colonne = types_par_colonne
        self.colonnes_indicateurs = set(colonnes_indicateurs)
        self.triplet = colonnes_triplet()
        self._provenances = provenances if provenances is not None else {}
        #: Écritures effectuées, et refus avec leur motif — c'est le rapport.
        self.ecrites = []
        self.refusees = []

    # ------------------------------------------------------------------

    @classmethod
    def pour_groupe(cls, group_id, bat_ids=None):
        """Construit la porte en lisant la base."""
        groupes = database("usergroup").get_rows_from_attr("id", group_id)
        if not groupes or "tablename" not in groupes[0]:
            raise ValueError(f"Groupe {group_id} inconnu ou sans table")
        group_basename = groupes[0]["tablename"]

        colonnes = database(f"{group_basename}inputs").get_columns()
        kind_ids = _kinds_du_groupe(groupes[0])

        return cls(
            group_id,
            group_basename,
            colonnes=colonnes,
            types_par_colonne=_types_par_colonne(kind_ids),
            colonnes_indicateurs=_colonnes_indicateurs(kind_ids),
            provenances=prov.lire(group_basename, bat_ids or []),
        )

    # ------------------------------------------------------------------

    def valider(self, champ, valeur):
        """Le champ et la valeur sont-ils écrivables ? Rend `(ok, valeur, motif)`.

        `valeur` est rendue **canonisée** : l'option exacte pour une liste
        fermée, le nombre à séparateur décimal normalisé pour un `float`. On
        n'écrit jamais « oui » là où la liste dit « Oui ».
        """
        colonne = simplify(champ)

        if colonne not in self.colonnes:
            return False, None, REFUS_CHAMP_INCONNU
        if colonne in COLONNES_TECHNIQUES:
            return False, None, REFUS_TECHNIQUE
        if colonne in self.triplet:
            return False, None, REFUS_TRIPLET
        if colonne in self.colonnes_indicateurs:
            return False, None, REFUS_INDICATEUR
        if colonne in COLONNES_RESERVEES:
            return False, None, REFUS_TRANSVERSAL
        if valeur is None or str(valeur).strip() == "":
            return False, None, REFUS_VIDE

        types = self.types_par_colonne.get(colonne) or [""]
        for type_declare in types:
            ok, canonique = _conforme(valeur, type_declare)
            if ok:
                if len(types) > 1:
                    logger.debug(
                        "writeguard : champ %s déclaré avec %s types différents, "
                        "accepté sur %r", colonne, len(types), type_declare,
                    )
                return True, canonique, None

        return False, None, f"{REFUS_TYPE} ({' | '.join(t or 'str' for t in types)})"

    def peut_ecraser(self, bat_id, colonne, valeur_actuelle):
        """La valeur en place peut-elle être remplacée ? Rend `(ok, motif)`.

        Une case vide s'écrit toujours. Une case occupée ne se remplace que si
        sa provenance dit qu'elle vient d'un enrichissement. **Une valeur sans
        provenance connue est traitée comme humaine** : c'est le cas de tout
        ce qui a été saisi avant l'existence de la table, et le risque d'un
        faux positif est sans commune mesure avec celui d'effacer du travail.

        Les autres origines connues — document lu, cartographie appliquée,
        classeur importé — sont refusées elles aussi, mais **avec leur nom**.
        Un enrichissement n'a pas à passer devant une valeur lue dans le
        document de l'utilisateur, prouvée par sa citation ; et comme le
        chemin documentaire, lui, passe par `value_set`, une nouvelle
        extraction corrige bien la valeur. Seul l'automate est tenu à l'écart.
        """
        if valeur_actuelle is None or str(valeur_actuelle).strip() == "":
            return True, None

        origine = prov.origine(self._provenances.get(bat_id), colonne)
        if origine == prov.ORIGINE_ENRICHISSEMENT:
            return True, None
        if origine == prov.ORIGINE_MANUELLE:
            return False, REFUS_SAISIE_HUMAINE
        if origine:
            return False, REFUS_ORIGINE_NON_REECRITE.format(origine=origine)
        return False, REFUS_ORIGINE_INCONNUE

    # ------------------------------------------------------------------

    def ecrire_lot(self, bat_id, valeurs, provenances_par_champ, *, ligne_actuelle=None):
        """Écrit ce qui passe, refuse le reste, et rend le détail des deux.

        `valeurs` : `{nom de champ: valeur}`. `provenances_par_champ` :
        `{nom de champ: entree de provenance}`. `ligne_actuelle` est la ligne
        du bâtiment déjà lue par l'appelant — l'orchestrateur l'a en mémoire,
        et la relire ici ferait une requête par bâtiment pour rien.

        Rend `{"ecrites": {...}, "refusees": [{"champ", "valeur", "motif"}]}`.
        """
        ligne = ligne_actuelle if ligne_actuelle is not None else self._lire_ligne(bat_id)
        a_ecrire = {}
        provenance_a_ecrire = {}
        refus_du_lot = []

        for champ, valeur in (valeurs or {}).items():
            ok, canonique, motif = self.valider(champ, valeur)
            if not ok:
                refus_du_lot.append({"champ": champ, "valeur": valeur, "motif": motif})
                continue

            colonne = simplify(champ)
            ok, motif = self.peut_ecraser(bat_id, colonne, (ligne or {}).get(colonne))
            if not ok:
                refus_du_lot.append({"champ": champ, "valeur": canonique, "motif": motif})
                continue

            a_ecrire[colonne] = canonique
            provenance_a_ecrire[colonne] = (
                provenances_par_champ.get(champ)
                or prov.entree(prov.ORIGINE_ENRICHISSEMENT)
            )

        if a_ecrire:
            database(f"{self.group_basename}inputs").update_row(bat_id, a_ecrire)
            prov.ecrire(self.group_basename, {bat_id: provenance_a_ecrire})
            self.ecrites.append({"bat_id": bat_id, "valeurs": a_ecrire})

        for refus in refus_du_lot:
            self.refusees.append({"bat_id": bat_id, **refus})

        return {"ecrites": a_ecrire, "refusees": refus_du_lot}

    def _lire_ligne(self, bat_id):
        lignes = database(f"{self.group_basename}inputs").get_rows_from_attr("id", bat_id)
        return (lignes or [{}])[0]

    # ------------------------------------------------------------------

    def rapport(self):
        """Décompte des écritures et des refus, par motif."""
        par_motif = {}
        for refus in self.refusees:
            par_motif[refus["motif"]] = par_motif.get(refus["motif"], 0) + 1
        return {
            "batiments_ecrits": len({e["bat_id"] for e in self.ecrites}),
            "valeurs_ecrites": sum(len(e["valeurs"]) for e in self.ecrites),
            "valeurs_refusees": len(self.refusees),
            "refus_par_motif": par_motif,
        }


# ----------------------------------------------------------------------
# Conformité au type
# ----------------------------------------------------------------------

def _conforme(valeur, type_declare):
    """La valeur respecte-t-elle ce type ? Rend `(ok, valeur canonisée)`."""
    brut = str(valeur).strip()
    politique = grounding.policy_from_type(type_declare)

    if politique == grounding.CLOSED_LIST:
        options = grounding.options_from_type(type_declare)
        if not options:
            return False, None
        if brut in options:
            return True, brut
        # Tolérance de casse et d'accent, mais on rend l'option canonique :
        # « oui » saisi devient « Oui », jamais l'inverse.
        cible = grounding.normalize(brut)
        for option in options:
            if grounding.normalize(option) == cible:
                return True, option
        return False, None

    if politique == grounding.NUMERIC:
        nombre = grounding.as_number(brut)
        if nombre is None:
            return False, None
        # Un entier reste écrit sans décimale : « 1945 », pas « 1945.0 ».
        return True, str(int(nombre)) if nombre.is_integer() else str(nombre)

    return True, brut


# ----------------------------------------------------------------------
# Lectures de métadonnées
# ----------------------------------------------------------------------

def _kinds_du_groupe(ligne_groupe):
    """Kinds du groupe, d'après son champ `calculation`. Tous à défaut.

    Même convention que `value_datas_get.py` et `calculation_calculate.py` :
    `calculation` porte une liste JSON d'identifiants de kinds, et son absence
    signifie « tous ».
    """
    brut = ligne_groupe.get("calculation") or ""
    if brut:
        try:
            parsed = json.loads(brut)
            if isinstance(parsed, list) and parsed:
                return [int(x) for x in parsed]
        except Exception:
            logger.warning("writeguard : champ `calculation` du groupe illisible, tous les kinds retenus")
    return [k.get("id") for k in database("kind").get_all_rows() if k.get("id") is not None]


def _types_par_colonne(kind_ids):
    """`{colonne: [types déclarés]}` pour les inputs des kinds donnés."""
    DB_inputs = database("inputs")
    par_colonne = {}
    for kind_id in kind_ids:
        for ligne in DB_inputs.get_rows_from_attr("kind_id", kind_id) or []:
            nom = (ligne.get("name") or "").strip()
            if not nom:
                continue
            colonne = simplify(nom)
            type_declare = ligne.get("type") or ""
            types = par_colonne.setdefault(colonne, [])
            if type_declare not in types:
                types.append(type_declare)
    return par_colonne


def _colonnes_indicateurs(kind_ids):
    """Colonnes correspondant à des indicateurs calculés — jamais écrivables."""
    DB_indicators = database("indicators")
    colonnes = set()
    for kind_id in kind_ids:
        for ligne in DB_indicators.get_rows_from_attr("kind_id", kind_id) or []:
            nom = (ligne.get("name") or "").strip()
            if nom:
                colonnes.add(simplify(nom))
    return colonnes
