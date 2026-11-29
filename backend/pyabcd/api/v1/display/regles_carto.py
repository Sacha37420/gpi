# -*- coding: utf-8 -*-
"""
Règles cartographiques du template de page carte (`$.regles`) — vérification.

Une règle dit ce qu'un **attribut** d'un fond (une carte GeoJSON importée, une
couche WFS) écrit dans une **donnée d'entrée** du parc, et comment ce fond se
colore. **C'est elle qui fait une carte de la page carte** : un fond seul n'y
apparaît pas, chaque règle y est une entrée, sous son `nom`. Un même fond peut
donc donner plusieurs cartes, une par règle.

- `nom` : le nom de la carte dans la liste. Absent, un nom provisoire est
  calculé (`entrees_de_la_liste`) — celui du fond, suivi de la donnée écrite
  quand le fond a plusieurs règles ;
- `source`, `attribut` → `cible` : remplace l'ancienne convention, où la carte
  écrivait son attribut `value` dans la donnée qui portait son nom. `cible` est
  facultative : sans elle, la règle ne fait qu'afficher et colorer le fond, et
  « Appliquer » n'écrit rien ;
- `correspondances` : valeur lue → valeur écrite (`null` = ignorer), sur la
  logique de l'import de bâtiments ;
- `representation` : la colorvalue de chaque valeur écrite, de 0 à 4, -1 pour
  « hors échelle ». En liste, la valeur de rang i vaut `i × 4 / (n − 1)` ; en
  nombre, `(v − min) / (max − min) × 4`, inversée sur demande en `4 − cv`.

C'est le frontend qui applique une règle (`regles-carto.ts`) ; ce module dit
seulement si elle est enregistrable. **Erreur** quand la règle écrirait une
valeur fausse ou serait ambiguë ; **avertissement** quand elle est seulement
incomplète — un formulaire à moitié rempli doit pouvoir s'enregistrer, et la
page carte refuse d'appliquer une règle incomplète.

Module pur, comme tout `display/` : ni base, ni requête.
"""
import math
import re

from ..albert.json_guard import validate

#: Types scalaires des données d'entrée. Tout autre type contenant `\` ou `/`
#: est une liste de possibilités (`faible\moyen\fort`), lue comme le fait
#: l'import de bâtiments (`getSetTypeValues`).
TYPES_SCALAIRES = ("float", "int", "str")

MAX_REGLES = 200
MAX_CORRESPONDANCES = 500
MAX_VALEURS_ECHELLE = 500
LONGUEUR_VALEUR = 200
#: Longueur d'un nom de carte dans la liste.
LONGUEUR_NOM = 120

_CORRESPONDANCE = {
    "type": "object",
    "required": ["lue", "ecrite"],
    "additionalProperties": False,
    "properties": {
        "lue": {"type": "string", "maxLength": LONGUEUR_VALEUR},
        "ecrite": {"type": ["string", "null"], "maxLength": LONGUEUR_VALEUR},
    },
}

_VALEURS = {
    "type": "array",
    "items": {"type": "string", "maxLength": LONGUEUR_VALEUR},
    "maxItems": MAX_VALEURS_ECHELLE,
}

#: Une valeur par rang de l'échelle, dans l'ordre ; les valeurs `hors_echelle`
#: valent -1. On range l'ORDRE et non les colorvalues : c'est la formule qui
#: les donne, et un glisser-déposer n'a qu'à échanger deux rangs.
REPRESENTATION_LISTE = {
    "type": "object",
    "required": ["mode", "ordre", "hors_echelle"],
    "additionalProperties": False,
    "properties": {
        "mode": {"const": "liste"},
        "ordre": _VALEURS,
        "hors_echelle": _VALEURS,
    },
}

REPRESENTATION_NUMERIQUE = {
    "type": "object",
    "required": ["mode", "min", "max", "inverse"],
    "additionalProperties": False,
    "properties": {
        "mode": {"const": "numerique"},
        "min": {"type": "number"},
        "max": {"type": "number"},
        "inverse": {"type": "boolean"},
    },
}

REPRESENTATIONS = {"liste": REPRESENTATION_LISTE, "numerique": REPRESENTATION_NUMERIQUE}

#: Le schéma d'une règle. La représentation n'y est vérifiée que pour son
#: `mode` : la forme complète l'est ensuite selon ce mode, pour que l'erreur
#: nomme la propriété fautive plutôt qu'un « aucune branche anyOf ».
#:
#: `source`, `attribut` et `cible` acceptent la chaîne vide : c'est l'état
#: d'une règle qu'on vient d'ajouter (avertissement, pas refus) — et, pour
#: `cible`, celui d'une règle qui ne fait qu'afficher.
REGLE_CARTE = {
    "type": "object",
    "required": ["id", "source", "attribut", "cible", "type_cible", "representation"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string", "minLength": 1, "maxLength": 64},
        "nom": {"type": "string", "maxLength": LONGUEUR_NOM},
        "source": {"type": "string", "maxLength": 200},
        "attribut": {"type": "string", "maxLength": 200},
        "cible": {"type": "string", "maxLength": 200},
        "type_cible": {"type": "string", "maxLength": 4000},
        "correspondances": {
            "type": "array",
            "items": _CORRESPONDANCE,
            "maxItems": MAX_CORRESPONDANCES,
        },
        "representation": {
            "type": "object",
            "required": ["mode"],
            "properties": {"mode": {"type": "string", "enum": sorted(REPRESENTATIONS)}},
        },
    },
}

REGLES_CARTE = {"type": "array", "items": REGLE_CARTE, "maxItems": MAX_REGLES}

#: Une règle par défaut qu'un groupe a retirée pour lui seul, nommée par sa
#: clé (fond, donnée) — ou, pour une règle qui n'écrit rien, (fond, nom) : `cible`
#: vide et `nom` (cf. `cle_de_regle`). Les règles par défaut elles-mêmes ne sont
#: pas touchées : elles valent toujours pour les autres groupes.
RETRAIT_REGLE_DEFAUT = {
    "type": "object",
    "required": ["source", "cible"],
    "additionalProperties": False,
    "properties": {
        "source": {"type": "string", "maxLength": 200},
        "cible": {"type": "string", "maxLength": 200},
        "nom": {"type": "string", "maxLength": 200},
    },
}

REGLES_DEFAUT_RETIREES = {"type": "array", "items": RETRAIT_REGLE_DEFAUT, "maxItems": MAX_REGLES}

_NOMBRE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def nombre_de(valeur):
    """La valeur comme nombre, ou `None`.

    **Copie de `endpoints/maps/map_lots.nombre_de`**, et non un import : ce
    paquet est pur, et `endpoints` charge des modules qui ne le sont pas. Un
    test vérifie que les deux lisent les mêmes nombres.
    """
    if isinstance(valeur, bool) or valeur is None:
        return None
    if isinstance(valeur, (int, float)):
        nombre = float(valeur)
        return nombre if math.isfinite(nombre) else None
    if isinstance(valeur, str):
        texte = valeur.strip().replace(",", ".")
        if _NOMBRE.match(texte):
            nombre = float(texte)
            return nombre if math.isfinite(nombre) else None
    return None


def valeurs_du_type(type_donnee):
    """Les possibilités d'un type liste, ou `[]` pour un type scalaire."""
    if not isinstance(type_donnee, str) or not type_donnee or type_donnee in TYPES_SCALAIRES:
        return []
    if "\\" in type_donnee:
        return type_donnee.split("\\")
    if "/" in type_donnee:
        return type_donnee.split("/")
    return []


def mode_attendu(type_donnee):
    """La représentation que le type commande : un nombre se gradue, le reste se range."""
    return "numerique" if type_donnee in ("float", "int") else "liste"


def _texte(valeur):
    return valeur.strip() if isinstance(valeur, str) else ""


# ── Clé, règles effectives, noms de la liste ─────────────────────────────────
#
# Copies de `cleDeRegle`, `reglesEffectives` et `entreesDeLaListe`
# (regles-carto.ts) : la page carte et le paramétrage nomment les cartes, le
# gardien vérifie le sommaire qui les range. Un écart ferait avertir sur des
# noms que la page affiche bel et bien.


def cle_de_regle(regle):
    """La clé d'une règle, ou d'un retrait : `(fond, donnée écrite)`.

    Une règle qui n'écrit rien n'a pas de donnée pour la distinguer des autres
    règles du même fond : sa clé est `(fond, "@" + nom)`, à défaut de nom son
    attribut. C'est cette clé qui est unique, qui fait qu'une règle du groupe
    remplace une règle par défaut, et qu'un retrait désigne.
    """
    source = _texte(regle.get("source"))
    cible = _texte(regle.get("cible"))
    if cible:
        return (source, cible)
    return (source, "@" + (_texte(regle.get("nom")) or _texte(regle.get("attribut"))))


def retrait_de(regle):
    """Le retrait qui écarte cette règle par défaut, pour un groupe."""
    source, partie = cle_de_regle(regle)
    if partie.startswith("@"):
        return {"source": source, "cible": "", "nom": partie[1:]}
    return {"source": source, "cible": partie}


def regles_effectives(regles, defauts, retirees):
    """Les règles qui valent pour un groupe : `[{"regle", "origine"}]`.

    Les siennes, puis les règles par défaut qu'il n'a ni remplacées (même clé)
    ni retirées.
    """
    siennes = [r for r in regles or [] if isinstance(r, dict)]
    prises = {cle_de_regle(r) for r in siennes if _texte(r.get("source"))}
    ecartees = {cle_de_regle(r) for r in retirees or [] if isinstance(r, dict)}
    communes = [d for d in defauts or [] if isinstance(d, dict)
                and cle_de_regle(d) not in prises and cle_de_regle(d) not in ecartees]
    return ([{"regle": r, "origine": "groupe"} for r in siennes]
            + [{"regle": d, "origine": "defaut"} for d in communes])


def nom_provisoire(regle, effectives):
    """Le nom d'une règle qui n'en porte pas : son fond, suivi de la donnée écrite
    (ou de l'attribut) quand le fond a plusieurs règles.

    C'est aussi ce qui garde valides les sommaires écrits avant les noms : ils
    citent des noms de fonds, et la règle unique d'un fond en reprend le nom.
    """
    source = _texte(regle.get("source"))
    meme_fond = sum(1 for e in effectives if _texte(e["regle"].get("source")) == source)
    if meme_fond <= 1:
        return source or "(sans fond)"
    return f"{source} › {_texte(regle.get('cible')) or _texte(regle.get('attribut')) or '?'}"


def entrees_de_la_liste(effectives):
    """Les cartes de la page carte : `[{"nom", "regle", "origine"}]`, noms uniques.

    Le nom est celui de la règle, sinon son nom provisoire. Deux cartes ne
    portent jamais le même nom dans la liste — la sélection se fait par lui :
    une règle par défaut homonyme est suffixée « (par défaut) », puis toute
    homonymie restante d'un rang « (2) », « (3) »…
    """
    entrees = [
        {"nom": _texte(e["regle"].get("nom")) or nom_provisoire(e["regle"], effectives),
         "regle": e["regle"], "origine": e["origine"]}
        for e in effectives
    ]
    comptes = {}
    for entree in entrees:
        comptes[entree["nom"]] = comptes.get(entree["nom"], 0) + 1
    for entree in entrees:
        if comptes[entree["nom"]] > 1 and entree["origine"] == "defaut":
            entree["nom"] = f"{entree['nom']} (par défaut)"
    vus = {}
    for entree in entrees:
        rang = vus.get(entree["nom"], 0) + 1
        vus[entree["nom"]] = rang
        if rang > 1:
            entree["nom"] = f"{entree['nom']} ({rang})"
    return entrees


def noms_des_cartes(template, defauts):
    """Les noms de la liste des cartes d'un groupe (sans l'entrée LCZ)."""
    template = template if isinstance(template, dict) else {}
    effectives = regles_effectives(template.get("regles"), defauts, template.get("regles_defaut_retirees"))
    return [e["nom"] for e in entrees_de_la_liste(effectives)]


def verifier_regles(template, *, colonnes=None, cartes=None):
    """Vérifie `$.regles`. Rend `(erreurs, avertissements)`.

    `colonnes` et `cartes` : comme pour le reste du template, une donnée ou un
    fond inconnu n'est qu'un **avertissement** — un groupe mêle plusieurs
    kinds, et un fond peut être importé après l'écriture de la règle.
    """
    regles = template.get("regles") if isinstance(template, dict) else None
    if not isinstance(regles, list):
        return [], []

    erreurs = []
    avertissements = []
    ids = {}
    couples = {}
    noms = {}
    sources_par_cible = {}

    for rang, regle in enumerate(regles):
        chemin = f"$.regles[{rang}]"
        if not isinstance(regle, dict):
            continue

        identifiant = regle.get("id")
        if isinstance(identifiant, str):
            if identifiant in ids:
                erreurs.append(f"{chemin}.id : « {identifiant} » déjà porté par $.regles[{ids[identifiant]}]")
            else:
                ids[identifiant] = rang

        source = _texte(regle.get("source"))
        attribut = _texte(regle.get("attribut"))
        cible = _texte(regle.get("cible"))
        type_cible = regle.get("type_cible") if isinstance(regle.get("type_cible"), str) else ""
        # Sans donnée écrite, la règle ne fait qu'afficher : ce n'est pas un manque.
        manques = [nom for nom, valeur in (("source", source), ("attribut", attribut)) if not valeur]
        if manques:
            avertissements.append(
                f"{chemin} : règle incomplète ({', '.join(manques)}) ; la carte ne s'affichera pas "
                "et « Appliquer » l'ignorera"
            )

        # Le nom est celui de la carte dans la liste : deux règles du groupe ne
        # le partagent pas. Un nom absent est remplacé par un nom provisoire,
        # que la liste rend unique elle-même.
        nom = _texte(regle.get("nom"))
        if nom:
            if nom in noms:
                erreurs.append(
                    f"{chemin}.nom : « {nom} » déjà porté par $.regles[{noms[nom]}] ; "
                    "deux cartes de la liste porteraient le même nom"
                )
            else:
                noms[nom] = rang

        if source and cartes is not None and source not in cartes:
            avertissements.append(
                f"{chemin}.source : « {source} » ne figure pas parmi les fonds enregistrés ; "
                "la règle restera sans effet tant que ce fond n'est pas importé"
            )
        if cible and colonnes is not None and cible not in colonnes:
            avertissements.append(
                f"{chemin}.cible : « {cible} » ne figure pas parmi les données d'entrée connues "
                "du groupe ; « Appliquer » l'ignorera pour les parcs qui n'en disposent pas"
            )

        # Deux règles pour le même couple (fond, donnée) : laquelle écrirait ?
        # C'est aussi la clé qui fait qu'une règle de groupe remplace une règle
        # par défaut — elle doit donc être unique. Une règle qui n'écrit rien a
        # pour clé son nom (à défaut, son attribut) : deux d'entre elles sur le
        # même fond se distinguent par là.
        if source and (cible or attribut or nom):
            couple = cle_de_regle(regle)
            if couple in couples:
                if cible:
                    erreurs.append(
                        f"{chemin} : $.regles[{couples[couple]}] écrit déjà « {cible} » depuis "
                        f"« {source} » ; une seule règle par couple (fond, donnée)"
                    )
                else:
                    erreurs.append(
                        f"{chemin} : $.regles[{couples[couple]}] affiche déjà « {source} » sous la "
                        f"même clé (« {couple[1][1:]} ») ; nommez différemment deux règles qui "
                        "n'écrivent rien"
                    )
            else:
                couples[couple] = rang
            if cible:
                sources_par_cible.setdefault(cible, []).append(source)

        possibilites = valeurs_du_type(type_cible)
        erreurs += _verifier_correspondances(regle.get("correspondances"), chemin, type_cible,
                                             possibilites, cible)
        e, a = _verifier_representation(regle.get("representation"), chemin, type_cible,
                                        possibilites, cible)
        erreurs += e
        avertissements += a

    for cible, sources in sources_par_cible.items():
        if len(set(sources)) > 1:
            avertissements.append(
                f"$.regles : « {cible} » est écrite par {len(set(sources))} fonds "
                f"({', '.join(sorted(set(sources)))}) ; « Appliquer toutes les cartes » "
                "garderait la valeur de la dernière appliquée"
            )

    return erreurs, avertissements


# ── Règles par défaut ────────────────────────────────────────────────────────
#
# Communes à tous les groupes, rangées avec leur fond (registre `map`, colonne
# `regles_defaut`) : supprimer un fond emporte ses règles par défaut. Pour un
# groupe, une règle à lui sur le même couple (fond, donnée) remplace la règle
# par défaut — pour lui seul ; et il peut en retirer une sans la redéfinir
# (`$.regles_defaut_retirees`). Une règle ne devient règle par défaut que par
# un geste explicite : rien ne remonte d'un groupe en silence.


def identifiant_regle_defaut(source, cible):
    """Un identifiant stable, propre au couple (fond, donnée).

    Une règle de groupe s'appelle `regle-N` ; les deux listes sont fusionnées
    sur la page carte, et deux identifiants égaux y désigneraient deux règles.
    """
    import hashlib

    empreinte = hashlib.sha1(f"{source}\x1f{cible}".encode("utf-8")).hexdigest()[:12]
    return f"defaut-{empreinte}"


def verifier_regle_defaut(regle, *, cartes=None):
    """Une règle qu'on ajoute aux règles par défaut. Rend `(erreurs, avertissements)`.

    Plus exigeant qu'une règle de groupe : une règle par défaut **incomplète**
    est refusée. Un groupe peut garder une règle à moitié faite le temps de la
    finir ; une règle par défaut s'impose à tous, et une règle incomplète n'y
    ferait rien d'autre qu'occuper une clé.
    """
    if not isinstance(regle, dict):
        return ["$.regle : une règle doit être un objet JSON"], []
    erreurs = validate(regle, REGLE_CARTE, "$.regle")
    # La donnée écrite reste facultative : une règle par défaut peut ne faire
    # qu'afficher. Mais si elle écrit, son type doit être connu.
    requis = ("source", "attribut", "type_cible") if _texte(regle.get("cible")) else ("source", "attribut")
    manques = [nom for nom in requis if not _texte(regle.get(nom))]
    if manques:
        erreurs.append(f"$.regle : une règle par défaut doit être complète (manque {', '.join(manques)})")
    e, a = verifier_regles({"regles": [regle]}, colonnes=None, cartes=cartes)
    renommer = lambda messages: [m.replace("$.regles[0]", "$.regle", 1) for m in messages]  # noqa: E731
    # La règle incomplète est déjà dite en erreur ci-dessus.
    a = [m for m in a if "règle incomplète" not in m]
    return erreurs + renommer(e), renommer(a)


def ranger_regle_defaut(existantes, regle):
    """Les règles par défaut d'un fond, `regle` ajoutée — ou remplaçant celle
    de même clé (même donnée écrite ; même nom pour une règle qui n'écrit
    rien). Rend `(règles, remplacée)`.

    L'identifiant est réécrit (`identifiant_regle_defaut`), et la liste triée
    par clé : deux enregistrements de la même règle donnent la même liste.
    """
    gardees = [r for r in (existantes or []) if isinstance(r, dict)]
    partie = cle_de_regle(regle)[1]
    autres = [r for r in gardees if cle_de_regle(r)[1] != partie]
    rangee = dict(regle, id=identifiant_regle_defaut(regle.get("source"), partie))
    return sorted(autres + [rangee], key=lambda r: cle_de_regle(r)[1]), len(autres) != len(gardees)


def retirer_regle_defaut(existantes, cible, nom=None):
    """Les règles par défaut d'un fond sans celle de cette clé : la donnée écrite,
    ou le nom d'une règle qui n'écrit rien. Rend `(règles, retirée)`."""
    gardees = [r for r in (existantes or []) if isinstance(r, dict)]
    partie = _texte(cible) or "@" + _texte(nom)
    restantes = [r for r in gardees if cle_de_regle(r)[1] != partie]
    return restantes, len(restantes) != len(gardees)


def _verifier_correspondances(correspondances, chemin, type_cible, possibilites, cible):
    if not isinstance(correspondances, list):
        return []
    erreurs = []
    lues = {}
    numerique = type_cible in ("float", "int")
    for rang, paire in enumerate(correspondances):
        ici = f"{chemin}.correspondances[{rang}]"
        if not isinstance(paire, dict):
            continue
        lue = paire.get("lue")
        ecrite = paire.get("ecrite")
        if isinstance(lue, str):
            if lue in lues:
                erreurs.append(f"{ici}.lue : « {lue} » déjà traduite en {chemin}.correspondances[{lues[lue]}]")
            else:
                lues[lue] = rang
        if not isinstance(ecrite, str):
            continue
        if possibilites and ecrite not in possibilites:
            erreurs.append(
                f"{ici}.ecrite : « {ecrite} » n'est pas une possibilité de « {cible} » "
                f"({', '.join(possibilites[:8])}{'…' if len(possibilites) > 8 else ''})"
            )
        elif numerique and nombre_de(ecrite) is None:
            erreurs.append(f"{ici}.ecrite : « {ecrite} » n'est pas un nombre, et « {cible} » en attend un")
        elif type_cible == "int" and not float(nombre_de(ecrite)).is_integer():
            erreurs.append(f"{ici}.ecrite : « {ecrite} » n'est pas entier, et « {cible} » attend un entier")
    return erreurs


def _verifier_representation(representation, chemin, type_cible, possibilites, cible):
    if not isinstance(representation, dict):
        return [], []
    ici = f"{chemin}.representation"
    mode = representation.get("mode")
    schema = REPRESENTATIONS.get(mode)
    if schema is None:
        # Le mode hors liste est déjà dit par le schéma de la règle.
        return [], []

    erreurs = validate(representation, schema, ici)
    avertissements = []

    if type_cible and mode != mode_attendu(type_cible):
        erreurs.append(
            f"{ici}.mode : « {mode} » pour une donnée de type « {type_cible[:40]} » ; "
            f"ce type se représente en « {mode_attendu(type_cible)} »"
        )

    if mode == "numerique":
        bas, haut = representation.get("min"), representation.get("max")
        if all(isinstance(b, (int, float)) and not isinstance(b, bool) for b in (bas, haut)):
            if bas > haut:
                erreurs.append(f"{ici} : min ({bas}) supérieur à max ({haut})")
            elif bas == haut:
                avertissements.append(
                    f"{ici} : min et max égaux ({bas}) ; toute la carte aura la même couleur"
                )
        return erreurs, avertissements

    ordre = representation.get("ordre")
    hors = representation.get("hors_echelle")
    if not isinstance(ordre, list) or not isinstance(hors, list):
        return erreurs, avertissements
    ordre = [v for v in ordre if isinstance(v, str)]
    hors = [v for v in hors if isinstance(v, str)]

    vus = set()
    for valeur in ordre:
        if valeur in vus:
            erreurs.append(f"{ici}.ordre : « {valeur} » y figure deux fois ; elle aurait deux couleurs")
        vus.add(valeur)
    communes = sorted(set(ordre) & set(hors))
    if communes:
        erreurs.append(
            f"{ici} : {', '.join(communes[:5])} à la fois sur l'échelle et hors échelle"
        )
    if possibilites:
        etrangeres = [v for v in ordre + hors if v not in possibilites]
        if etrangeres:
            erreurs.append(
                f"{ici} : {', '.join(sorted(set(etrangeres))[:5])} ne sont pas des possibilités "
                f"de « {cible} »"
            )
        oubliees = [p for p in possibilites if p not in vus and p not in hors]
        if oubliees:
            avertissements.append(
                f"{ici} : {', '.join(oubliees[:5])}{'…' if len(oubliees) > 5 else ''} ni sur "
                "l'échelle ni hors échelle ; ces valeurs seront grises"
            )
    if not ordre:
        avertissements.append(f"{ici}.ordre : aucune valeur sur l'échelle ; tout le fond sera gris")
    return erreurs, avertissements
