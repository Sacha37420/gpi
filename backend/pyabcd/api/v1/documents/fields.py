"""
Champs proposés à une extraction documentaire, et ce qu'ils autorisent.

Deux rôles. D'abord bâtir la liste soumise au modèle — l'évaluation
administrative d'abord, parce que c'est elle qui porte les champs
identifiants d'un bâtiment, puis les autres méthodes, dédoublonnées par nom
simplifié. Ensuite traduire le champ `type` de la table `inputs` en deux
choses : une **instruction** lisible par un modèle, et une **politique de
vérification** pour `albert.grounding`.

Ces deux traductions partent du même texte et ne doivent pas divergir : si le
prompt annonce une liste fermée, c'est l'appartenance à cette liste qui est
contrôlée au retour. `type_instruction` et `grounding_policies` lisent donc le
`type` avec la même convention — antislash, à défaut barre oblique.
"""

import html as html_lib
import logging
import re

from ..albert import grounding
from ..Database.BDD import database
from ..Utils.identifiants import L_identifiants
from ..Utils.Text import simplify

logger = logging.getLogger("pyabcd.albert")

#: Noms de la méthode administrative, du plus récent au plus ancien. Les
#: migrations IDF l'ont renommée ; l'ancien nom reste reconnu pour les bases
#: qui ne les ont pas reçues.
KIND_ADMIN_NAMES = ("IDF Administrative", "Evaluation Administrative")

#: Longueur à laquelle l'aide d'un champ est coupée dans le prompt. 372 champs
#: existent au total : au-delà de cette borne, le catalogue mangerait la
#: fenêtre de contexte au détriment du document lui-même.
HELP_CHARS = 400

#: Plancher de réduction. En dessous, l'aide ne dit plus rien d'utile et il
#: vaut mieux la retirer franchement que la laisser mutilée.
HELP_CHARS_MIN = 120

_DIV_OUVRANT = re.compile(
    r"<div\b[^>]*\bclass\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)[^>]*>", re.IGNORECASE
)
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_LI = re.compile(r"<li\b[^>]*>", re.IGNORECASE)
_FIN_DE_BLOC = re.compile(r"</(p|div|li|ul|ol|h[1-6]|tr|table)\s*>", re.IGNORECASE)
_BALISE = re.compile(r"<[^>]+>")
_ESPACES = re.compile(r"[ \t  ]+")


def type_instruction(type_str):
    """
    Traduit le champ `type` d'un input en instruction lisible pour un modèle.
    Priorité : "\\" (liste) > "/" (liste) > type classique tel quel.
    """
    type_str = (type_str or "").strip()
    if not type_str:
        return "type classique : str (texte libre)"
    if "\\" in type_str:
        options = [o.strip() for o in type_str.split("\\") if o.strip()]
        return f"liste fermée, valeurs possibles : {options}"
    if "/" in type_str:
        options = [o.strip() for o in type_str.split("/") if o.strip()]
        return f"liste fermée, valeurs possibles : {options}"
    return f"type classique : {type_str}"


def admin_kind_id():
    """Identifiant du kind administratif, sous son nom actuel ou historique.

    `None` s'il est absent.
    """
    db_kind = database("kind")
    for nom in KIND_ADMIN_NAMES:
        rows = db_kind.get_rows_where([["name", "=", nom]])
        if rows:
            return rows[0]["id"]
    return None


def collect_fields(kind_id_admin):
    """
    Construit la liste des champs à proposer au modèle :
    - d'abord les inputs de la méthode administrative (priorité)
    - puis les inputs de toutes les autres méthodes, dédoublonnés par nom simplifié
    Le triplet d'identifiants (Id Site / Id Batiment / Id Section) est exclu :
    sa modification est interdite (cf value_set.py) et il est traité à part ("triplets").
    """
    DB_inputs = database("inputs")
    DB_kind = database("kind")

    triplet_simpl = {simplify(x) for x in L_identifiants}
    seen = set()
    fields = []

    def _add_rows(rows):
        for row in sorted(rows, key=lambda r: r.get("id", 0)):
            name = (row.get("name") or "").strip()
            if not name:
                continue
            simp = simplify(name)
            if simp in triplet_simpl or simp in seen:
                continue
            seen.add(simp)
            fields.append({
                "name": name,
                "type": row.get("type", "") or "",
                # L'aide est ce qui donne son SENS au champ. Sans elle, un
                # modèle ne dispose que du nom — et « Surface (SDP en m²) »
                # contre « Surface de la parcelle » ne se départagent pas sur
                # le nom. Voir `help_text`.
                "help": row.get("help", "") or "",
            })

    _add_rows(DB_inputs.get_rows_from_attr("kind_id", kind_id_admin))

    for kind in DB_kind.get_all_rows():
        kid = kind.get("id")
        if kid == kind_id_admin:
            continue
        _add_rows(DB_inputs.get_rows_from_attr("kind_id", kid))

    return fields


def restrict_to_columns(fields, colonnes, *, exclues=()):
    """Champs dont la colonne existe réellement dans la table d'un parc.

    `collect_fields` rend les inputs de **toutes** les méthodes — 372 champs —
    là où la table d'un groupe n'en porte qu'une part. Soumettre les autres
    coûte deux fois : des jetons pour une valeur qu'on ne pourra pas écrire, et
    de la justesse, parce que trois « Surface… » issues de trois méthodes se
    présentent alors ensemble au modèle et se confondent.

    `colonnes` est l'ensemble des colonnes de la table, déjà simplifiées —
    c'est ce que rend `get_columns()`. `exclues` retire en plus des colonnes
    qu'une autre mécanique remplit (les colonnes réservées à la
    transversalité, par exemple).
    """
    retenus = []
    for champ in fields:
        colonne = simplify(champ["name"])
        if colonne in colonnes and colonne not in exclues:
            retenus.append(champ)
    return retenus


def colonnes_du_groupe(group_id):
    """Colonnes de la table d'inputs du groupe, déjà simplifiées."""
    groupes = database("usergroup").get_rows_from_attr("id", group_id)
    if not groupes or "tablename" not in groupes[0]:
        return set()
    return set(database(f"{groupes[0]['tablename']}inputs").get_columns())


def admin_names(kind_id_admin):
    """Noms des champs de l'évaluation administrative, dans l'ordre de la table."""
    DB_inputs = database("inputs")
    admin_rows = sorted(DB_inputs.get_rows_from_attr("kind_id", kind_id_admin), key=lambda r: r.get("id", 0))
    return [r["name"] for r in admin_rows if r.get("name")]


def grounding_policies(fields):
    """Politiques et options d'ancrage, par nom de champ.

    Rend `(policies, options)`, à passer tels quels à
    `grounding.filter_values`. Un champ absent de `policies` y serait traité
    en `verbatim`, le régime le plus strict ; on les renseigne tous malgré
    tout, pour qu'un champ numérique soit bien comparé comme un nombre et pas
    comme une chaîne — « 1 234,5 » et « 1234.5 » ne se ressemblent pas, et
    valent le même nombre.
    """
    policies = {}
    options = {}
    for champ in fields:
        nom = champ["name"]
        brut = champ.get("type") or ""
        policies[nom] = grounding.policy_from_type(brut)
        if policies[nom] == grounding.CLOSED_LIST:
            options[nom] = grounding.options_from_type(brut)
    return policies, options


def _encadre(fragment):
    """Contenu du premier `<div class='encadre'>` de l'aide. `None` s'il n'y en a pas.

    L'aide d'un champ est du HTML. Quand elle porte un encadré, c'est lui qui
    contient l'explication utile — une question en gras (« Quel est le nom de
    l'établissement ? ») suivie de sa réponse — le reste étant du contexte, des
    sous-listes de scénarios ou des renvois. C'est donc l'encadré qu'on
    privilégie, et l'aide entière à défaut.

    Les `div` sont comptés pour trouver la fermeture correspondante : une
    expression régulière s'arrêterait au premier `</div>`, qui peut être celui
    d'un `div` imbriqué, et couperait l'explication en deux.
    """
    fragment = fragment or ""
    for ouvrant in _DIV_OUVRANT.finditer(fragment):
        classes = ouvrant.group(1).strip("\"'").lower().split()
        if "encadre" not in classes:
            continue
        profondeur = 1
        i = ouvrant.end()
        while i < len(fragment):
            prochain_ouvre = fragment.find("<div", i)
            prochaine_ferme = fragment.find("</div", i)
            if prochaine_ferme == -1:
                # Encadré jamais refermé : on prend tout ce qui suit plutôt que
                # de rendre None, l'explication est là même si le HTML est sale.
                return fragment[ouvrant.end():]
            if prochain_ouvre != -1 and prochain_ouvre < prochaine_ferme:
                profondeur += 1
                i = prochain_ouvre + 4
                continue
            profondeur -= 1
            if profondeur == 0:
                return fragment[ouvrant.end():prochaine_ferme]
            i = prochaine_ferme + 5
        return fragment[ouvrant.end():]
    return None


def strip_html(fragment):
    """Texte lisible d'un fragment HTML, structure des listes préservée.

    Les fins de bloc et les `<br>` deviennent des sauts de ligne, les `<li>`
    des tirets : une aide à puces reste lisible comme une énumération, ce qui
    compte quand elle liste des cas (« Donnée de la collectivité »,
    « Identifiant complet du bâtiment »...).
    """
    texte = _BR.sub("\n", fragment or "")
    texte = _LI.sub("\n- ", texte)
    texte = _FIN_DE_BLOC.sub("\n", texte)
    texte = _BALISE.sub(" ", texte)
    texte = html_lib.unescape(texte)
    lignes = [_ESPACES.sub(" ", ligne).strip() for ligne in texte.split("\n")]
    return "\n".join(ligne for ligne in lignes if ligne)


def help_text(raw, *, max_chars=HELP_CHARS):
    """Sens du champ, en texte : l'encadré de l'aide, ou l'aide entière à défaut.

    Coupé à `max_chars` sur une frontière de mot, avec une marque explicite :
    une aide tronquée au milieu d'un mot se lit comme une donnée corrompue.
    `max_chars=0` rend la chaîne vide, ce qui sert au repli de
    `prompt_catalogue` quand le catalogue ne tient pas dans la fenêtre.
    """
    if not max_chars:
        return ""
    encadre = _encadre(raw)
    texte = strip_html(encadre if encadre is not None else raw)
    if len(texte) <= max_chars:
        return texte
    coupe = texte.rfind(" ", 0, max_chars)
    if coupe < max_chars * 0.6:
        coupe = max_chars
    return texte[:coupe].rstrip() + " […]"


def _lignes_catalogue(fields, help_chars):
    lignes = []
    for champ in fields:
        ligne = f'- "{champ["name"]}" ({type_instruction(champ.get("type"))})'
        sens = help_text(champ.get("help"), max_chars=help_chars)
        if sens:
            # L'aide est aplatie sur une ligne : le catalogue reste une liste
            # d'éléments d'un niveau, sans quoi une aide à puces se confondrait
            # avec les champs voisins.
            ligne += "\n  Sens du champ : " + sens.replace("\n", " · ")
        lignes.append(ligne)
    return lignes


def prompt_catalogue(fields, *, help_chars=HELP_CHARS, budget_chars=None):
    """Liste des champs telle qu'elle est écrite dans le prompt.

    Par champ : son nom exact entre guillemets — isolé ainsi parce que le
    modèle doit le recopier à l'identique —, l'instruction de type, et le
    **sens du champ** tiré de son aide.

    `budget_chars` borne la taille du catalogue. 372 champs existent au total :
    avec toute leur aide, le catalogue peut dépasser la fenêtre d'un modèle
    modeste et évincer le document qu'il s'agit de lire. L'aide est donc
    réduite de moitié tant que le budget n'est pas tenu, puis retirée en
    dernier recours — et ce retrait est journalisé, parce qu'il dégrade la
    compréhension des champs et doit se voir.
    """
    lignes = _lignes_catalogue(fields, help_chars)
    if not budget_chars:
        return "\n".join(lignes)

    courant = help_chars
    while sum(len(l) + 1 for l in lignes) > budget_chars and courant > HELP_CHARS_MIN:
        courant = max(HELP_CHARS_MIN, courant // 2)
        lignes = _lignes_catalogue(fields, courant)

    if sum(len(l) + 1 for l in lignes) > budget_chars:
        logger.warning(
            "albert catalogue : %s champs ne tiennent pas en %s caractères même avec "
            "une aide réduite à %s ; le sens des champs est retiré du prompt, "
            "l'extraction sera moins sûre. Restreindre les kinds ou épingler un "
            "modèle à plus grande fenêtre.",
            len(fields), budget_chars, HELP_CHARS_MIN,
        )
        lignes = _lignes_catalogue(fields, 0)
    elif courant != help_chars:
        logger.info(
            "albert catalogue : aide réduite à %s caractères par champ pour tenir "
            "en %s caractères (%s champs)",
            courant, budget_chars, len(fields),
        )

    return "\n".join(lignes)
