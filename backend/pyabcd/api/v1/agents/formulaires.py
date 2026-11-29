"""
L'assistant « Formulaires » de la page de paramétrage : l'organisation des
formulaires de saisie (`usergroup.formtemplate`) — sections, sous-sections et
champs rangés dans chacune.

**Des gestes, pas un texte à réécrire.** Comme l'assistant « Page carte » pour
les règles des fonds, celui-ci ne régénère pas l'organisation d'un bloc : il
décrit des gestes (créer une section, y ranger des champs, renommer, déplacer…),
que ce module applique un à un contre ce qui existe. Un champ inconnu du groupe,
une section introuvable sont des **refus motivés**, rendus au modèle et à
l'utilisateur ; les autres gestes restent applicables. Le résultat passe ensuite
le gardien du serveur (`display.organisation_formulaire.verifier`), celui-là
même qui juge un enregistrement fait à la main.

**Lire, puis proposer : rien n'est écrit.** La proposition est posée dans
l'éditeur du bloc 6, sans être enregistrée : l'utilisateur la juge, puis
enregistre lui-même.

Ce module lit la base à la demande et une fois par tour : les imports sont faits
dans les fonctions, pour que les tests, qui remplissent la mémoire du tour,
n'aient besoin d'aucune base.
"""

import copy
import unicodedata

from ..display import organisation_formulaire as of
from ..Utils.Text import simplify
from .outils import DefinitionAgent, Outil, ResultatOutil
from .templates import template_en_cours, template_initial

FORMULAIRES = "formulaires"

MAX_GESTES = 60
MAX_CHAMPS_PAR_GESTE = 300
LIMITE_CHAMPS = 300
LONGUEUR_NOM = 300

STATUT_PROPOSE = "proposé, en attente de validation par l'utilisateur"


# ── Ce qui existe, lu une fois par tour ──────────────────────────────────────


def lire_champs(group_row):
    """Les champs saisissables du groupe, dans l'ordre des méthodes puis des `id`,
    chacun avec la méthode qui le déclare en premier. Les identifiants (site,
    bâtiment, section) n'y sont pas : le formulaire les montre toujours en tête,
    ils ne se rangent pas."""
    from ..Database.BDD import database
    from ..endpoints.groups.group_catalogue import kind_ids_du_groupe
    from ..Utils.identifiants import L_identifiants

    identifiants = {simplify(n) for n in L_identifiants}
    noms_methodes = {k.get("id"): k.get("name") for k in database("kind").get_all_rows() or []}
    DB = database("inputs")
    champs, vus = [], set()
    for kind_id in kind_ids_du_groupe(group_row):
        for ligne in sorted(DB.get_rows_from_attr("kind_id", kind_id) or [], key=lambda l: l.get("id") or 0):
            nom = (ligne.get("name") or "").strip()
            if not nom or nom in vus or simplify(nom) in identifiants:
                continue
            vus.add(nom)
            champs.append({"nom": nom, "methode": noms_methodes.get(kind_id) or "Autres",
                           "type": ligne.get("type") or "str"})
    return champs


def champs_du_tour(tour):
    if "champs_formulaire" not in tour.memoire:
        tour.memoire["champs_formulaire"] = lire_champs(tour.group_row)
    return tour.memoire["champs_formulaire"]


def _organisation(tour):
    """L'organisation dont part le geste suivant : la dernière proposée, sinon
    celle de l'éditeur (modifications non enregistrées comprises), sinon
    l'enregistrée. Toujours une copie, jamais `None`."""
    courant = template_en_cours(tour, FORMULAIRES)
    if not isinstance(courant, dict) or not isinstance(courant.get("sections"), list):
        return {"sections": []}
    return copy.deepcopy(courant)


def _ranges(organisation):
    """{nom de champ: (section, sous-section ou None)}."""
    ou = {}
    for s in organisation["sections"]:
        for nom in s.get("champs") or []:
            ou[nom] = (s.get("titre"), None)
        for ss in s.get("sous_sections") or []:
            for nom in ss.get("champs") or []:
                ou[nom] = (s.get("titre"), ss.get("titre"))
    return ou


def organisation_automatique(champs):
    """Ce que le formulaire montre sans réglage : une section par méthode, et
    une sous-section par cotation (« COTATION X », « Commentaires COTATION X »,
    « Alerte COTATION X »)."""
    import re
    motif = re.compile(r"^(?:Commentaires |Alerte )?COTATION (.+)$", re.IGNORECASE)
    sections = []
    for c in champs:
        section = next((s for s in sections if s["titre"] == c["methode"]), None)
        if section is None:
            section = {"titre": c["methode"], "champs": [], "sous_sections": []}
            sections.append(section)
        m = motif.match(c["nom"])
        if m:
            titre = f"Cotation {m.group(1)}"
            ss = next((x for x in section["sous_sections"] if x["titre"] == titre), None)
            if ss is None:
                ss = {"titre": titre, "champs": []}
                section["sous_sections"].append(ss)
            ss["champs"].append(c["nom"])
        else:
            section["champs"].append(c["nom"])
    return {"sections": sections}


# ── Lecture ──────────────────────────────────────────────────────────────────


def _lire_organisation(arguments, tour):
    organisation = _organisation(tour)
    champs = champs_du_tour(tour)
    ranges = _ranges(organisation)
    connus = {c["nom"] for c in champs}
    if not organisation["sections"]:
        return ResultatOutil(True, {
            "personnalisee": False,
            "note": ("Aucune organisation réglée : le formulaire montre l'organisation automatique "
                     "(une section par méthode, les cotations sous un bouton). « modifier_organisation » "
                     "avec le geste « partir_de_l_automatique » la recopie pour la réorganiser."),
            "champs_du_groupe": len(champs),
        }, "Organisation automatique")
    plan = []
    for s in organisation["sections"]:
        plan.append({
            "titre": s.get("titre"),
            "champs": s.get("champs") or [],
            "sous_sections": [{"titre": ss.get("titre"), "champs": ss.get("champs") or []}
                              for ss in s.get("sous_sections") or []],
        })
    non_ranges = [c["nom"] for c in champs if c["nom"] not in ranges]
    return ResultatOutil(True, {
        "personnalisee": True,
        "sections": plan,
        "champs_non_ranges": len(non_ranges),
        "apercu_non_ranges": non_ranges[:40],
        "champs_inconnus_du_groupe": sorted(n for n in ranges if n not in connus),
        "section_des_non_ranges": of.SECTION_RESTE,
    }, f"{len(plan)} section(s), {len(non_ranges)} champ(s) non rangé(s)")


def _lister_champs(arguments, tour):
    recherche = _cle(arguments.get("recherche"))
    seulement_non_ranges = bool(arguments.get("non_ranges"))
    ranges = _ranges(_organisation(tour))
    trouves = []
    for c in champs_du_tour(tour):
        if recherche and recherche not in _cle(c["nom"]) and recherche not in _cle(c["methode"]):
            continue
        if seulement_non_ranges and c["nom"] in ranges:
            continue
        place = ranges.get(c["nom"])
        trouves.append({
            "nom": c["nom"],
            "methode": c["methode"],
            "type": "liste fermée" if "\\" in c["type"] or "/" in c["type"] else c["type"],
            "range_dans": (" › ".join(t for t in place if t) if place else None),
        })
    limite = min(arguments.get("limite") or LIMITE_CHAMPS, LIMITE_CHAMPS)
    return ResultatOutil(True, {
        "total": len(trouves), "champs": trouves[:limite], "tronque": len(trouves) > limite,
    }, f"{len(trouves)} champ(s) trouvé(s)")


# ── Gestes ───────────────────────────────────────────────────────────────────


class _Refus(Exception):
    pass


def _trouver_section(organisation, titre):
    cible = _cle(titre)
    for s in organisation["sections"]:
        if s.get("titre") == titre:
            return s
    trouves = [s for s in organisation["sections"] if _cle(s.get("titre")) == cible]
    if len(trouves) == 1:
        return trouves[0]
    existantes = ", ".join(f"« {s.get('titre')} »" for s in organisation["sections"]) or "aucune"
    raise _Refus(f"section « {titre} » introuvable (sections : {existantes})")


def _trouver_sous_section(section, titre):
    sous = section.setdefault("sous_sections", [])
    for ss in sous:
        if ss.get("titre") == titre:
            return ss
    trouves = [ss for ss in sous if _cle(ss.get("titre")) == _cle(titre)]
    if len(trouves) == 1:
        return trouves[0]
    existantes = ", ".join(f"« {ss.get('titre')} »" for ss in sous) or "aucune"
    raise _Refus(f"sous-section « {titre} » introuvable dans « {section.get('titre')} » "
                 f"(sous-sections : {existantes})")


def _liste_cible(organisation, geste):
    section = _trouver_section(organisation, geste.get("section"))
    if geste.get("sous_section"):
        return _trouver_sous_section(section, geste["sous_section"]).setdefault("champs", [])
    return section.setdefault("champs", [])


def _cle(nom):
    """Nom comparable : accents retirés **avant** `simplify` (qui supprime une
    lettre accentuée au lieu de la garder : « Bâti » y devient « bti »), et
    exposants ramenés à leur chiffre — « m² » et « m2 » désignent la même
    unité, et un modèle écrit souvent la seconde."""
    texte = (nom or "").replace("²", "2").replace("³", "3")
    texte = "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")
    return simplify(texte)


def _resoudre_champ(nom, champs):
    """Le nom exact d'un champ du groupe : tel quel, sinon par nom simplifié
    s'il n'y a qu'un candidat. Jamais une approximation plus large — ranger un
    autre champ que celui demandé serait pire qu'un refus."""
    noms = [c["nom"] for c in champs]
    if nom in noms:
        return nom
    candidats = [n for n in noms if _cle(n) == _cle(nom)]
    if len(candidats) == 1:
        return candidats[0]
    proches = [n for n in noms if _cle(nom) and _cle(nom) in _cle(n)][:5]
    suggestion = f" — champs proches : {', '.join(proches)}" if proches else ""
    raise _Refus(f"« {nom} » n'est un champ d'aucune méthode du groupe{suggestion}")


def _retirer_partout(organisation, nom):
    for s in organisation["sections"]:
        if nom in (s.get("champs") or []):
            s["champs"].remove(nom)
        for ss in s.get("sous_sections") or []:
            if nom in (ss.get("champs") or []):
                ss["champs"].remove(nom)


def _position(liste, position):
    """Index d'insertion pour une position 1-based ; à la fin par défaut."""
    if position is None:
        return len(liste)
    return max(0, min(int(position) - 1, len(liste)))


def _appliquer_geste(organisation, geste, champs):
    """Applique un geste, rend la phrase qui le dit. Lève `_Refus`."""
    nature = geste.get("geste")
    if nature == "partir_de_l_automatique":
        organisation["sections"] = organisation_automatique(champs)["sections"]
        return (f"Organisation automatique recopiée : {len(organisation['sections'])} section(s), "
                "une par méthode, les cotations en sous-sections")

    if nature == "creer_section":
        titre = (geste.get("titre") or "").strip()
        if not titre:
            raise _Refus("une section a besoin d'un titre")
        if any(s.get("titre") == titre for s in organisation["sections"]):
            raise _Refus(f"la section « {titre} » existe déjà")
        organisation["sections"].insert(_position(organisation["sections"], geste.get("position")),
                                        {"titre": titre, "champs": [], "sous_sections": []})
        return f"Section « {titre} » créée"

    if nature == "creer_sous_section":
        section = _trouver_section(organisation, geste.get("section"))
        titre = (geste.get("titre") or "").strip()
        if not titre:
            raise _Refus("une sous-section a besoin d'un titre")
        sous = section.setdefault("sous_sections", [])
        if any(ss.get("titre") == titre for ss in sous):
            raise _Refus(f"la sous-section « {titre} » existe déjà dans « {section['titre']} »")
        sous.insert(_position(sous, geste.get("position")), {"titre": titre, "champs": []})
        return f"Sous-section « {titre} » créée dans « {section['titre']} »"

    if nature == "renommer":
        nouveau = (geste.get("nouveau") or "").strip()
        if not nouveau:
            raise _Refus("le nouveau titre est vide")
        section = _trouver_section(organisation, geste.get("section"))
        if geste.get("sous_section"):
            ss = _trouver_sous_section(section, geste["sous_section"])
            ancien, ss["titre"] = ss["titre"], nouveau
            return f"Sous-section « {ancien} » renommée « {nouveau} »"
        ancien, section["titre"] = section["titre"], nouveau
        return f"Section « {ancien} » renommée « {nouveau} »"

    if nature == "supprimer":
        section = _trouver_section(organisation, geste.get("section"))
        if geste.get("sous_section"):
            ss = _trouver_sous_section(section, geste["sous_section"])
            section["sous_sections"].remove(ss)
            return (f"Sous-section « {ss['titre']} » supprimée ; ses {len(ss.get('champs') or [])} "
                    f"champ(s) retournent dans « {of.SECTION_RESTE} »")
        organisation["sections"].remove(section)
        n = len(section.get("champs") or []) + sum(len(x.get("champs") or []) for x in section.get("sous_sections") or [])
        return f"Section « {section['titre']} » supprimée ; ses {n} champ(s) retournent dans « {of.SECTION_RESTE} »"

    if nature == "deplacer":
        section = _trouver_section(organisation, geste.get("section"))
        if geste.get("position") is None:
            raise _Refus("« position » est attendue pour déplacer")
        if geste.get("sous_section"):
            ss = _trouver_sous_section(section, geste["sous_section"])
            section["sous_sections"].remove(ss)
            section["sous_sections"].insert(_position(section["sous_sections"], geste["position"]), ss)
            return f"Sous-section « {ss['titre']} » déplacée en position {geste['position']}"
        organisation["sections"].remove(section)
        organisation["sections"].insert(_position(organisation["sections"], geste["position"]), section)
        return f"Section « {section['titre']} » déplacée en position {geste['position']}"

    if nature in ("ranger", "retirer"):
        demandes = geste.get("champs") or []
        if not demandes:
            raise _Refus("aucun champ nommé")
        noms, refus = [], []
        for nom in demandes:
            try:
                exact = _resoudre_champ(nom, champs)
            except _Refus as exc:
                refus.append(str(exc))
                continue
            if exact not in noms:
                noms.append(exact)
        if not noms:
            raise _Refus(" ; ".join(refus))
        if nature == "retirer":
            for nom in noms:
                _retirer_partout(organisation, nom)
            phrase = f"{len(noms)} champ(s) retirés, rangés désormais dans « {of.SECTION_RESTE} »"
        else:
            liste = _liste_cible(organisation, geste)
            for nom in noms:
                _retirer_partout(organisation, nom)
            index = _position(liste, geste.get("position"))
            liste[index:index] = noms
            lieu = " › ".join(t for t in (geste.get("section"), geste.get("sous_section")) if t)
            phrase = f"{len(noms)} champ(s) rangés dans « {lieu} » : {', '.join(noms[:8])}" + \
                     ("…" if len(noms) > 8 else "")
        if refus:
            phrase += f" (écartés : {' ; '.join(refus)})"
        return phrase

    raise _Refus(f"geste inconnu : {nature!r}")


def _diff(avant, apres):
    """Ce qui change, section par section, pour le panneau."""
    titres_avant = [s.get("titre") for s in (avant or {}).get("sections") or []]
    titres_apres = [s.get("titre") for s in apres.get("sections") or []]
    par_titre_avant = {s.get("titre"): s for s in (avant or {}).get("sections") or []}
    modifies = []
    for s in apres.get("sections") or []:
        a = par_titre_avant.get(s.get("titre"))
        if a is not None and a != s:
            modifies.append(s.get("titre"))
    communs_avant = [t for t in titres_avant if t in titres_apres]
    communs_apres = [t for t in titres_apres if t in titres_avant]
    return {
        "ajoutes": [t for t in titres_apres if t not in titres_avant],
        "retires": [t for t in titres_avant if t not in titres_apres],
        "modifies": modifies,
        "grille_modifiee": communs_avant != communs_apres,
    }


def _modifier_organisation(arguments, tour):
    champs = champs_du_tour(tour)
    organisation = _organisation(tour)
    changements, refus = [], []
    for i, geste in enumerate((arguments.get("gestes") or [])[:MAX_GESTES]):
        try:
            changements.append(_appliquer_geste(organisation, geste, champs))
        except _Refus as exc:
            refus.append({"geste": i, "motif": str(exc)})

    donnees = {"changements": changements, "refus": refus}
    if not changements:
        donnees["statut"] = "aucun changement retenu"
        return ResultatOutil(False, donnees, f"Aucun changement retenu, {len(refus)} geste(s) refusé(s)")

    # Le même gardien que pour un enregistrement fait à la main.
    erreurs, avertissements = of.verifier(organisation, [c["nom"] for c in champs])
    if erreurs:
        donnees.update(statut="refusé par la validation du serveur", erreurs=erreurs)
        return ResultatOutil(False, donnees, "Proposition refusée par la validation")

    tour.memoire["template"] = organisation
    donnees.update(statut=STATUT_PROPOSE, avertissements=avertissements)
    proposition = {
        "type": "template",
        "titre": "Organisation des formulaires",
        "template_type": FORMULAIRES,
        "template": organisation,
        "refuse": None,
        "commentaire": "",
        "changements": changements,
        "refus": [f"Geste {r['geste'] + 1} : {r['motif']}" for r in refus],
        "erreurs": [],
        "avertissements": avertissements,
        "diff": _diff(template_initial(tour, FORMULAIRES), organisation),
    }
    return ResultatOutil(True, donnees, f"{len(changements)} changement(s) proposé(s), {len(refus)} refusé(s)",
                         propositions=[proposition])


# ── Outils et définition ─────────────────────────────────────────────────────


def _chaine(longueur=LONGUEUR_NOM, minimum=1):
    return {"type": "string", "minLength": minimum, "maxLength": longueur}


GESTE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["geste"],
    "properties": {
        "geste": {"type": "string", "enum": [
            "partir_de_l_automatique", "creer_section", "creer_sous_section", "renommer",
            "supprimer", "deplacer", "ranger", "retirer",
        ]},
        "titre": _chaine(of.MAX_TITRE),
        "section": _chaine(of.MAX_TITRE),
        "sous_section": _chaine(of.MAX_TITRE),
        "nouveau": _chaine(of.MAX_TITRE),
        "position": {"type": "integer", "minimum": 1, "maximum": 1000},
        "champs": {"type": "array", "items": _chaine(), "maxItems": MAX_CHAMPS_PAR_GESTE},
    },
}


def outils(_tour=None):
    return [
        Outil(
            nom="lire_organisation",
            description=("Lit l'organisation des formulaires affichée dans l'éditeur, modifications non "
                         "enregistrées comprises : sections, sous-sections, champs rangés, et combien de "
                         "champs du groupe ne sont rangés nulle part."),
            parametres={"type": "object", "additionalProperties": False, "properties": {}},
            executer=_lire_organisation,
            libelle=lambda a: "Lecture de l'organisation des formulaires",
        ),
        Outil(
            nom="lister_champs",
            description=("Liste les champs saisissables du groupe, avec la méthode qui les déclare et "
                         "l'endroit où ils sont rangés ; filtre par un mot du nom ou de la méthode, ou "
                         "sur les seuls champs non rangés."),
            parametres={
                "type": "object", "additionalProperties": False,
                "properties": {
                    "recherche": {"type": "string", "maxLength": 100},
                    "non_ranges": {"type": "boolean"},
                    "limite": {"type": "integer", "minimum": 1, "maximum": LIMITE_CHAMPS},
                },
            },
            executer=_lister_champs,
            libelle=lambda a: (f"Recherche des champs « {a['recherche']} »" if a.get("recherche")
                               else "Lecture des champs du groupe"),
        ),
        Outil(
            nom="modifier_organisation",
            description=(
                "Prépare une organisation modifiée par une suite de gestes, appliqués dans l'ordre : "
                "partir_de_l_automatique ; creer_section {titre, position?} ; creer_sous_section "
                "{section, titre, position?} ; renommer {section, sous_section?, nouveau} ; supprimer "
                "{section, sous_section?} ; deplacer {section, sous_section?, position} ; ranger "
                "{champs, section, sous_section?, position?} — un champ déjà rangé ailleurs y est "
                "déplacé ; retirer {champs}. Les positions comptent à partir de 1. Rien n'est "
                "appliqué : l'utilisateur valide."
            ),
            parametres={
                "type": "object", "additionalProperties": False, "required": ["gestes"],
                "properties": {"gestes": {"type": "array", "items": GESTE, "minItems": 1, "maxItems": MAX_GESTES}},
            },
            executer=_modifier_organisation,
            libelle=lambda a: "Préparation de la nouvelle organisation",
        ),
    ]


CONSIGNE = (
    "Tu aides un administrateur à organiser les formulaires de saisie de son parc : des sections, "
    "des sous-sections, et les champs des méthodes du groupe rangés dans chacune. Une organisation "
    "enregistrée remplace l'organisation automatique du formulaire (une section par méthode) ; un "
    f"champ rangé nulle part reste saisissable, dans une dernière section « {of.SECTION_RESTE} ». "
    "Lis l'organisation avant d'en parler. Pour une question, réponds. Pour un changement, appelle "
    "« modifier_organisation » avec des gestes qui nomment les champs EXACTS trouvés par "
    "« lister_champs » et les sections telles que « lire_organisation » les donne. Pour regrouper "
    "des champs par thème, cherche-les par mot-clé et vérifie leur nom avant de les ranger : ne "
    "range jamais un champ dont tu n'es pas sûr. Un champ ne figure qu'à un seul endroit : le "
    "ranger ailleurs le déplace. Résume ensuite les changements, les gestes écartés et leur motif, "
    "et les avertissements — en particulier le nombre de champs laissés dans "
    f"« {of.SECTION_RESTE} ». Les identifiants (site, bâtiment, section) ne se rangent pas : le "
    "formulaire les montre toujours en tête. Rappelle que rien n'est enregistré tant que "
    "l'administrateur n'a pas cliqué sur « Enregistrer » dans le bloc."
)


def _message_contexte(tour):
    organisation = _organisation(tour)
    etat = (f"Une organisation de {len(organisation['sections'])} section(s) est affichée dans l'éditeur."
            if organisation["sections"] else
            "Aucune organisation n'est réglée : le formulaire utilise l'organisation automatique.")
    return (f"Parc : {tour.group_row.get('name')}. {etat} "
            f"{len(champs_du_tour(tour))} champs saisissables dans les méthodes du groupe.")


DEFINITION = DefinitionAgent(
    id=FORMULAIRES,
    titre="Formulaires",
    description="Répond à vos questions sur l'organisation des formulaires de saisie et prépare les "
                "sections, sous-sections et rangements demandés.",
    page="parametrage",
    exemples=(
        "Comment le formulaire est-il organisé aujourd'hui ?",
        "Pars de l'organisation automatique et regroupe tous les champs de surface dans une section « Bâti ».",
        "Crée une section « Énergie » avec les consommations, et une sous-section « Réseaux de chaleur ».",
        "Quels champs ne sont rangés nulle part ?",
    ),
    consigne=CONSIGNE,
    autorise=lambda autorisation, group_id: autorisation.admin() and autorisation.group(group_id),
    outils=outils,
    message_contexte=_message_contexte,
)
