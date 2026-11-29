"""
Rendre exploitable un lot d'erreurs d'import : les grouper par cause, dire
laquelle corriger d'abord, et traduire chaque message en geste concret dans le
fichier de l'utilisateur.

**Ce que l'IA apporte ici, et ce qu'elle n'apporte pas.** Elle ne devine
aucune cause : sur la surface la mieux outillée, `ExcelImportError` porte déjà
la feuille, la cellule, la formule *telle qu'écrite dans le fichier* et un
`hint` rédigé par un développeur qui connaissait le cas. Ce qui manque n'est
pas le diagnostic d'une erreur, c'est la lecture d'un lot de cent : quelles
erreurs n'en font qu'une, et par où commencer.

### Les trois règles propres à ce chantier

1. **Le `hint` humain prime, et ne se mélange pas avec la sortie du modèle.**
   Il est transmis au modèle comme donnée, mais il est **rendu à part**, sous
   `hints_humains`, verbatim. Les confondre ferait perdre la seule information
   dont la source est sûre. Un `geste` qui recopie un `hint` est signalé : à
   l'écran, il s'afficherait deux fois.
2. **Aucune correction automatique.** Ce module lit et explique ; il n'ouvre
   aucun fichier, n'écrit nulle part, et n'a aucun moyen de le faire. Un
   import corrigé en silence est pire qu'un import refusé : personne ne sait
   ce qui a été changé.
3. **Chaque erreur citée doit exister.** Les groupes désignent les erreurs par
   leur **indice**, jamais par leur texte : un indice se vérifie, un texte
   recopié se falsifie. L'énumération est fabriquée à l'appel (bornes
   `minimum`/`maximum`), et la vérification reprend le contrôle ensuite.

### Les cinq surfaces, telles qu'elles rapportent aujourd'hui

Relevé dans le code, et c'est ce qui dicte la normalisation : seule la
première est structurée, et les deux seules qui produisent un vrai *lot*
portent leur localisation **dans le texte** du message.

| Surface | Forme réelle de l'erreur | Lot ? |
| --- | --- | --- |
| `METHODE_CALCUL` (`/v1/calculationadd`) | `ExcelImportError` : message, feuille, cellule, formule, hint | non — le premier échec arrête l'import |
| `BATIMENTS_XLSX` (`/v1/bataddxlsx`, `/v1/batprocessall`) | chaînes libres `« Ligne 12: … »` | **oui**, une par ligne du classeur |
| `FORMULAIRES_JSON` (front) | chaîne libre par fichier | oui, un par fichier |
| `RELEVES_CAPTEURS` (`…importprocess`) | chaînes libres `« Compteur 'x' ref=y : … »`, rendues en `warnings` | **oui**, une par compteur |
| `CARTES_GEOJSON` (`/v1/mapadd`) | chaîne unique préfixée d'un code (`INVALID_JSON: …`) | non |

**La normalisation n'enlève jamais rien.** `localisation` est *ajoutée* par
lecture du préfixe quand il est reconnaissable ; `message` conserve le texte
d'origine entier. Un préfixe mal lu ne peut donc pas faire perdre de
l'information — au pire il n'ajoute rien.

**Ce qui resterait à faire côté endpoints**, et qui n'est pas de l'IA : sur
`/v1/mapadd`, les features écartées pour erreur de conversion de CRS sont
*ignorées en silence* (ajoutées à des `debug_messages`), et sur
`/v1/calculationadd` l'import s'arrête au premier échec. Aucune analyse, par
qui que ce soit, ne peut porter sur des erreurs qui ne sont pas collectées.
"""

import logging
import re

from ..albert import grounding
from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.prompts import SOCLE

logger = logging.getLogger("pyabcd.diagnostic")

#: Nombre d'erreurs réellement soumises. Au-delà, les suivantes sont rendues
#: **comptées et non analysées** plutôt que silencieusement ignorées : cent
#: erreurs tiennent dans un prompt, mille le feraient tronquer, et une
#: troncature est l'échec le plus coûteux (un JSON amputé passe pour un
#: résultat vide).
MAX_ERREURS = 150

#: Longueur retenue d'un message dans le prompt. Un message plus long est
#: coupé **pour le prompt seulement** : le texte entier reste dans la réponse,
#: et la source des contrôles d'ancrage est ce qui a été envoyé, pas l'original.
MAX_MESSAGE = 600

MAX_TOKENS = 3000

#: Les surfaces d'ingestion, et ce qu'une erreur y localise. La phrase entre
#: dans le prompt : « corrigez la cellule » n'a aucun sens pour un import de
#: relevés, et « la ligne du fichier » aucun pour un classeur de méthode.
SURFACES = {
    "METHODE_CALCUL": {
        "libelle": "import d'une méthode de calcul (classeur Excel de méthodologie)",
        "localise": (
            "Une erreur désigne une cellule d'une feuille du classeur, et porte "
            "souvent la formule telle qu'elle y est écrite. Le geste à décrire est "
            "une correction dans ce classeur, puis un nouvel import."
        ),
    },
    "BATIMENTS_XLSX": {
        "libelle": "import de bâtiments depuis un classeur Excel",
        "localise": (
            "Une erreur désigne une ligne du classeur, c'est-à-dire un bâtiment. Le "
            "geste à décrire est une correction de cette ligne — une colonne mal "
            "remplie, un identifiant du triplet absent ou en double."
        ),
    },
    "FORMULAIRES_JSON": {
        "libelle": "import de formulaires remplis hors ligne (fichiers JSON)",
        "localise": (
            "Une erreur désigne un fichier de formulaire. Le geste à décrire "
            "concerne ce fichier ou la saisie qui l'a produit."
        ),
    },
    "RELEVES_CAPTEURS": {
        "libelle": "import de relevés de capteurs",
        "localise": (
            "Une erreur désigne un compteur, par son type et sa référence. Le geste "
            "à décrire concerne la déclaration de ce compteur ou le fichier de "
            "relevés qui le nomme."
        ),
    },
    "CARTES_GEOJSON": {
        "libelle": "import d'un fond de carte GeoJSON",
        "localise": (
            "Une erreur désigne le fichier entier ou l'une de ses features. Le geste "
            "à décrire concerne la structure du GeoJSON : type de collection, "
            "géométries, système de coordonnées."
        ),
    },
}

#: `« Ligne 12: … »` — préfixe posé par `bat_add_xlsx` et `bat_process_all`.
_LIGNE = re.compile(r"^\s*Ligne\s+(\d+)\s*:\s*", re.IGNORECASE)

#: `« Compteur 'ELEC' ref='A12' : … »` — préfixe posé par `rp_import_process`.
_COMPTEUR = re.compile(r"^\s*(Compteur\s+.*?ref=\S+)\s*:\s*")

#: `« INVALID_JSON: … »` — code en tête des refus de `map_add`.
_CODE = re.compile(r"^\s*([A-Z][A-Z0-9_]{3,}):\s*")


ANALYSE_SYSTEM = SOCLE + """

---

Ta tâche : rendre exploitable un lot d'erreurs d'import en les regroupant par
cause, et dire par où commencer.

On te donne les erreurs numérotées, telles que la plateforme les a produites,
avec leur localisation et, quand elle existe, une suggestion de correction
déjà rédigée par l'équipe technique.

- « erreurs » ne contient que des INDICES d'erreurs qui t'ont été fournies.
  Jamais leur texte, jamais un indice que tu n'as pas vu.
- Une même erreur n'apparaît que dans un seul groupe. Si tu hésites, choisis
  le groupe dont la cause est la plus précise.
- « cause » dit ce qui est commun à ces erreurs, dans les termes du fichier de
  l'utilisateur. Deux erreurs ne se regroupent que si **corriger la cause
  corrigerait les deux**. Une erreur seule de son espèce fait un groupe d'une
  erreur : c'est une réponse juste, pas un échec.
- « geste » dit ce que l'utilisateur doit faire dans son fichier. Tu ne
  réécris jamais le fichier et tu ne proposes aucune valeur de donnée : tu
  dis où regarder et quoi corriger.
- Quand une suggestion technique est fournie pour une erreur, ne la recopie
  pas : elle sera affichée telle quelle à côté de ton groupe. Appuie-toi
  dessus, n'en fais pas ta phrase.
- « priorite » vaut 1 pour le groupe à corriger d'abord, puis 2, 3… Corriger
  d'abord ce qui débloque le plus d'erreurs, et avant tout ce qui ressemble à
  une cause structurelle (une feuille absente, une colonne manquante) plutôt
  qu'à une valeur isolée.
- Tu n'inventes aucune cause. Un message que tu ne comprends pas se range dans
  un groupe dont la cause dit qu'il demande l'avis d'un administrateur.
- Le « resume » ne contient aucun chiffre que tu aurais calculé : recopie les
  décomptes fournis."""


# ── Normalisation ────────────────────────────────────────────────────────────


def depuis_excel_import_error(erreur):
    """Normalise une `Excel.excel_import_errors.ExcelImportError`.

    C'est la seule erreur d'import déjà structurée du dépôt, et le modèle à
    suivre pour les autres surfaces : elle localise (feuille, cellule), montre
    la formule telle qu'écrite dans le fichier, et porte un `hint`.
    """
    return {
        "message": getattr(erreur, "message", None) or str(erreur),
        "feuille": getattr(erreur, "sheet", None),
        "cellule": getattr(erreur, "cell", None),
        "formule": getattr(erreur, "formula", None),
        "hint": getattr(erreur, "hint", None),
        "localisation": None,
    }


def depuis_message(texte):
    """Normalise une erreur rendue en chaîne libre.

    Le préfixe est **lu** pour en faire une localisation lisible par le
    modèle, et le texte d'origine est conservé entier dans `message` : une
    lecture ratée n'enlève donc jamais rien.
    """
    brut = str(texte or "").strip()
    localisation = None
    for motif, mise_en_forme in (
        (_LIGNE, lambda m: f"ligne {m.group(1)} du fichier"),
        (_COMPTEUR, lambda m: m.group(1)),
        (_CODE, lambda m: f"code {m.group(1)}"),
    ):
        trouve = motif.match(brut)
        if trouve:
            localisation = mise_en_forme(trouve)
            break
    return {
        "message": brut,
        "feuille": None,
        "cellule": None,
        "formule": None,
        "hint": None,
        "localisation": localisation,
    }


def normaliser(brut):
    """Normalise ce qu'on nous passe : exception, chaîne, ou dictionnaire.

    Un dictionnaire est accepté tel quel — c'est la forme que le frontend
    renvoie après un import — mais recopié clé par clé : une clé inconnue est
    écartée plutôt que relayée jusqu'au prompt.
    """
    if isinstance(brut, str):
        return depuis_message(brut)
    if isinstance(brut, dict):
        message = brut.get("message") or brut.get("error") or ""
        normalise = depuis_message(message)
        for interne, externes in (
            ("feuille", ("feuille", "sheet")),
            ("cellule", ("cellule", "cell")),
            ("formule", ("formule", "formula")),
            ("hint", ("hint", "suggestion")),
            ("localisation", ("localisation",)),
        ):
            for externe in externes:
                valeur = brut.get(externe)
                if valeur not in (None, ""):
                    normalise[interne] = str(valeur)
                    break
        return normalise
    return depuis_excel_import_error(brut)


# ── Schéma et message ────────────────────────────────────────────────────────


def groupes_schema(nombre):
    """Schéma de l'analyse, indices bornés au lot réellement soumis.

    `maximum` fait le travail d'une énumération sans l'écrire : `json_guard`
    refuse tout indice hors de `[0, nombre-1]`, donc un groupe ne peut
    désigner qu'une erreur qui existe.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["resume", "groupes"],
        "properties": {
            "resume": {"type": "string", "maxLength": 600},
            "groupes": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["cause", "erreurs", "geste"],
                    "properties": {
                        "cause": {"type": "string", "maxLength": 200},
                        "erreurs": {
                            "type": "array",
                            "minItems": 1,
                            "items": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": max(nombre - 1, 0),
                            },
                        },
                        "geste": {"type": "string", "maxLength": 300},
                        "priorite": {"type": "integer", "minimum": 1},
                    },
                },
            },
        },
    }


def construire_message(erreurs, surface):
    """Le message utilisateur — et la **source** des contrôles d'ancrage."""
    description = SURFACES.get(surface) or {}
    lignes = [
        f"Surface : {description.get('libelle') or surface}",
        description.get("localise") or "",
        "",
        f"Erreurs à analyser ({len(erreurs)}), numérotées de 0 à {len(erreurs) - 1} :",
    ]

    for indice, erreur in enumerate(erreurs):
        details = []
        emplacement = _emplacement(erreur)
        if emplacement:
            details.append(f"emplacement : {emplacement}")
        if erreur.get("formule"):
            details.append(f"formule dans le fichier : {erreur['formule']}")
        if erreur.get("hint"):
            details.append(f"suggestion de l'équipe technique : {erreur['hint']}")
        message = (erreur.get("message") or "")[:MAX_MESSAGE]
        lignes.append(f"[{indice}] {message}")
        lignes.extend(f"      {detail}" for detail in details)

    return "\n".join(ligne for ligne in lignes if ligne is not None)


def _emplacement(erreur):
    """Localisation lisible d'une erreur, quelle que soit la surface."""
    if erreur.get("feuille") and erreur.get("cellule"):
        return f"feuille « {erreur['feuille']} », cellule {erreur['cellule']}"
    if erreur.get("feuille"):
        return f"feuille « {erreur['feuille']} »"
    if erreur.get("cellule"):
        return f"cellule {erreur['cellule']}"
    return erreur.get("localisation")


# ── Analyse ──────────────────────────────────────────────────────────────────


def analyser(client, erreurs_brutes, *, surface, model=None):
    """Groupe un lot d'erreurs d'import par cause. Rend `(rapport, usage)`.

    `erreurs_brutes` : exceptions `ExcelImportError`, chaînes libres ou
    dictionnaires — `normaliser` s'en charge. `surface` est l'une des clés de
    `SURFACES` ; une surface inconnue est acceptée mais le prompt perd la
    phrase qui dit ce qu'une erreur y localise, et le rapport le signale.

    `rapport` porte toujours `appel_effectue`, et les erreurs normalisées sous
    `erreurs` — avec leur `hint` verbatim, que l'affichage doit montrer à part
    de la sortie du modèle.
    """
    erreurs = [normaliser(brut) for brut in erreurs_brutes or []]
    soumises = erreurs[:MAX_ERREURS]
    non_soumises = len(erreurs) - len(soumises)

    if not soumises:
        return _sans_appel("aucune erreur à analyser", erreurs), None

    avertissements = []
    if surface not in SURFACES:
        avertissements.append(
            f"surface « {surface} » inconnue : l'analyse a été demandée sans dire "
            "ce qu'une erreur localise sur cette surface"
        )
    if non_soumises:
        avertissements.append(
            f"{non_soumises} erreur(s) au-delà des {MAX_ERREURS} analysées : "
            "elles sont comptées, pas analysées. Corriger les causes rendues et "
            "relancer l'import en produira un lot plus court."
        )

    message = construire_message(soumises, surface)

    try:
        brut, usage, _ = chat_json(
            build_messages(ANALYSE_SYSTEM, message),
            schema=groupes_schema(len(soumises)),
            schema_name="analyse_erreurs_import",
            client=client,
            model=model,
            max_tokens=MAX_TOKENS,
        )
    except AlbertError as exc:
        logger.warning("analyse des erreurs d'import : %s (%s)", exc.code, exc.detail)
        raise

    rapport = _verifier(brut, soumises, message)
    rapport["erreurs"] = erreurs
    rapport["avertissements"] = avertissements + rapport["avertissements"]
    rapport["decomptes"]["erreurs_recues"] = len(erreurs)
    rapport["decomptes"]["erreurs_non_soumises"] = non_soumises
    return rapport, usage


def _verifier(brut, erreurs, source):
    """Les contrôles que le schéma ne fait pas."""
    nombres_source = grounding.numbers_in(source)

    groupes = []
    rejets = []
    avertissements = []
    deja_citees = {}

    for rang, groupe in enumerate(brut.get("groupes") or []):
        chemin = f"groupes[{rang}]"

        indices = []
        for indice in groupe.get("erreurs") or []:
            if not isinstance(indice, int) or isinstance(indice, bool) or not 0 <= indice < len(erreurs):
                rejets.append({
                    "quoi": chemin,
                    "motif": f"l'indice {indice} ne désigne aucune erreur fournie",
                })
                continue
            if indice in deja_citees:
                avertissements.append(
                    f"{chemin} : l'erreur {indice} est déjà dans le groupe "
                    f"« {deja_citees[indice]} » ; elle n'est comptée qu'une fois"
                )
                continue
            indices.append(indice)

        if not indices:
            rejets.append({
                "quoi": chemin,
                "motif": "aucune erreur fournie ne reste dans ce groupe",
            })
            continue

        texte = f"{groupe.get('cause') or ''}\n{groupe.get('geste') or ''}"
        inedits = sorted(grounding.numbers_in(texte) - nombres_source)
        if inedits:
            rejets.append({
                "quoi": chemin,
                "motif": "la cause ou le geste porte des nombres absents de la source "
                         f"({', '.join(_nombre(n) for n in inedits)}) : groupe écarté",
            })
            continue

        cause = groupe.get("cause") or ""
        for indice in indices:
            deja_citees[indice] = cause

        hints = []
        for indice in indices:
            hint = erreurs[indice].get("hint")
            if hint and hint not in hints:
                hints.append(hint)

        geste = groupe.get("geste") or ""
        if _recopie_un_hint(geste, hints):
            avertissements.append(
                f"{chemin} : le geste recopie une suggestion de l'équipe technique ; "
                "elle s'affichera deux fois, et sa provenance devient indistincte"
            )

        groupes.append({
            "cause": cause,
            "geste": geste,
            "priorite": groupe.get("priorite"),
            "erreurs": indices,
            # Verbatim, et à part : c'est la seule information dont la source
            # est sûre, elle ne se fond pas dans la prose du modèle.
            "hints_humains": hints,
        })

    groupes = sorted(groupes, key=_rang_de_priorite)
    non_couvertes = [i for i in range(len(erreurs)) if i not in deja_citees]

    resume = brut.get("resume") or ""
    inedits_resume = sorted(grounding.numbers_in(resume) - nombres_source)
    if inedits_resume:
        rejets.append({
            "quoi": "resume",
            "motif": "le résumé porte des nombres absents de la source "
                     f"({', '.join(_nombre(n) for n in inedits_resume)}) : écarté",
        })
        resume = None

    return {
        "appel_effectue": True,
        "resume": resume,
        "groupes": groupes,
        "rejets": rejets,
        "avertissements": avertissements,
        "decomptes": {
            "erreurs_analysees": len(erreurs),
            "groupes_retenus": len(groupes),
            # Un décompte, pas un échec : une erreur qu'aucun groupe ne couvre
            # reste affichée seule, avec son message et son hint.
            "erreurs_non_couvertes": non_couvertes,
        },
    }


def _rang_de_priorite(groupe):
    """Tri par priorité, stable, les groupes sans priorité à la fin.

    Le modèle numérote ; nous ordonnons. Deux groupes de même priorité
    gardent l'ordre rendu.
    """
    priorite = groupe.get("priorite")
    return priorite if isinstance(priorite, int) and not isinstance(priorite, bool) else 10**6


def _recopie_un_hint(geste, hints):
    """Le geste reprend-il un hint mot pour mot ?

    Comparaison normalisée (casse, accents, espaces) : c'est bien l'écho qu'on
    veut détecter, pas une coïncidence de ponctuation. Un hint de moins de 20
    caractères est ignoré — « Vérifiez la formule » se rencontrerait par
    hasard.
    """
    aiguille = grounding.normalize(geste)
    if not aiguille:
        return False
    return any(
        len(hint) >= 20 and grounding.normalize(hint) in aiguille
        for hint in hints
    )


def _nombre(valeur):
    return str(int(valeur)) if float(valeur).is_integer() else str(valeur)


def _sans_appel(motif, erreurs):
    return {
        "appel_effectue": False,
        "erreur": motif,
        "resume": None,
        "groupes": [],
        "erreurs": erreurs,
        "rejets": [],
        "avertissements": [],
        "decomptes": {"erreurs_recues": len(erreurs), "erreurs_non_soumises": 0},
    }
