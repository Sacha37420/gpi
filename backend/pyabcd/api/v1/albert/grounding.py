"""
Ancrage des réponses dans leur source — le contrôle que le schéma ne fait pas.

Une sortie structurée garantit la **forme**, jamais la **vérité**. Un modèle
peut rendre un JSON irréprochable où la commune a été déduite d'un code
postal, la surface arrondie « au plausible », l'année d'un diagnostic
confondue avec celle de construction. Ces valeurs-là entrent en base sans
qu'aucune erreur ne se déclenche, et elles en ressortent dans un calcul de
vulnérabilité.

Ce module vérifie donc, après coup, que **chaque valeur retenue se lit dans
la source**. Trois régimes, selon ce que le champ autorise :

- `verbatim` — la valeur doit apparaître dans le texte source. Comparaison
  insensible à la casse, aux accents et aux espaces multiples, parce qu'un
  OCR écrit « BOULEVARD SAINT-GERMAIN » là où la base a « Boulevard
  Saint-Germain ».
- `numeric` — un nombre de même valeur doit apparaître dans la source. On ne
  compare pas des chaînes : « 1 234,5 », « 1234.50 » et « 1234,5 » sont le
  même nombre, et l'exiger à la virgule près rejetterait des extractions
  justes. En revanche « 12 » ne vaut pas « 120 ».
- `closed_list` — la valeur doit être l'une des options du champ, à
  l'identique. L'ancrage textuel ne s'applique pas : « Oui », « Partiel » ou
  « Toiture terrasse » sont des choix de l'évaluateur à la lecture du
  document, ils n'y figurent pas forcément mot pour mot. Le contrôle porte
  alors sur l'appartenance à la liste, qui est tout aussi contraignante.

Ce qui est rejeté n'est pas effacé en silence : `filter_values` rend les
valeurs écartées **avec leur motif**, pour que l'interface puisse les montrer
comme propositions non vérifiées plutôt que les perdre. Une valeur juste
qu'on ne sait pas prouver reste une information utile — à condition de ne
jamais la présenter comme établie.
"""

import html
import re
import unicodedata

VERBATIM = "verbatim"
NUMERIC = "numeric"
CLOSED_LIST = "closed_list"

#: Séparateurs de milliers entre deux chiffres : espace, espace insécable,
#: espace insécable fine, apostrophe. Retirés avant toute lecture de nombre.
_THOUSANDS = re.compile(r"(?<=\d)[   '](?=\d)")

#: Nombre décimal, point comme séparateur (après normalisation des virgules).
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")

_SPACES = re.compile(r"\s+")

#: Balises produites par l'OCR et par `documents.bureautique`. La liste est
#: fermée : « <15 ans » est une valeur, pas une balise.
_MARKUP = re.compile(
    r"</?(?:table|thead|tbody|tfoot|caption|tr|td|th|p|div|span|br|ul|ol|li|h[1-6]"
    r"|b|i|u|em|strong|sub|sup)\b[^<>]*>",
    re.IGNORECASE,
)

#: Cases vides en fin de ligne de tableau. Elles restent visibles dans le
#: passage comparé : sans cela, « Surface | (vide) » suivi de la ligne « Année |
#: 1939 » se lirait « Surface Année 1939 », et un libellé sans valeur semblerait
#: porter celle de la ligne suivante.
_TRAILING_EMPTY_CELLS = re.compile(r"(?:<t[dh]\b[^<>]*>\s*</t[dh]>\s*)+</tr>", re.IGNORECASE)
_EMPTY_CELL_TOKEN = "cellulevide"

_NOT_WORD = re.compile(r"[\W_]+")


def normalize(text):
    """Minuscules, sans accents, espaces réduits à un seul.

    Même principe que `_normalize_for_distance` de `mistral_pdf_process.py`,
    augmenté de la réduction des espaces : un OCR en colonnes insère des
    espaces et des sauts de ligne que la base n'a pas.
    """
    decompose = unicodedata.normalize("NFKD", (text or "").strip().lower())
    sans_accent = "".join(c for c in decompose if not unicodedata.combining(c))
    return _SPACES.sub(" ", sans_accent)


def strip_markup(text):
    """Texte lisible d'un passage : balises retirées, entités HTML décodées."""
    return _SPACES.sub(" ", html.unescape(_MARKUP.sub(" ", text or ""))).strip()


def normalize_passage(text):
    """Forme de comparaison d'une citation et du document qu'elle cite.

    Un tableau arrive au modèle en HTML : libellé et valeur y sont dans deux
    cellules, et une citation qui contient les deux ne peut pas coïncider
    caractère pour caractère avec la source, sauf à recopier les balises. On
    compare donc la suite des **mots**, dans l'ordre. Ni un mot, ni un chiffre,
    ni leur ordre ne sont assouplis ; seuls disparaissent ce qui sépare les
    cellules et la ponctuation qu'un modèle met à la place (« : », « | »).
    """
    marque = _TRAILING_EMPTY_CELLS.sub(f" {_EMPTY_CELL_TOKEN} ", text or "")
    return _NOT_WORD.sub(" ", normalize(strip_markup(marque))).strip()


def policy_from_type(type_str):
    """Régime d'ancrage déduit du champ `type` de la table `inputs`.

    La convention de pyabcd est celle de `_type_instruction`
    (`mistral_pdf_process.py`) : un antislash — ou, plus anciennement, une
    barre oblique — sépare les options d'une liste fermée ; sinon le type est
    classique (`float`, `str`). On la relit ici plutôt que de l'importer, pour
    que la couche Albert reste utilisable hors du contexte des `inputs`.
    """
    brut = (type_str or "").strip()
    if "\\" in brut or "/" in brut:
        return CLOSED_LIST
    if brut.lower() in ("float", "int", "integer", "number"):
        return NUMERIC
    return VERBATIM


def options_from_type(type_str):
    """Options d'une liste fermée, dans l'ordre où le champ les déclare."""
    brut = (type_str or "").strip()
    separateur = "\\" if "\\" in brut else "/"
    return [o.strip() for o in brut.split(separateur) if o.strip()]


def numbers_in(source):
    """Tous les nombres lisibles dans un texte, séparateurs français compris."""
    texte = _THOUSANDS.sub("", source or "")
    # La virgule décimale devient un point, mais seulement entre deux
    # chiffres : « Paris, 75 » ne doit pas produire « Paris.75 ».
    texte = re.sub(r"(?<=\d),(?=\d)", ".", texte)
    valeurs = set()
    for brut in _NUMBER.findall(texte):
        try:
            valeurs.add(float(brut))
        except ValueError:  # pragma: no cover - le motif garantit la conversion
            continue
    return valeurs


def as_number(value):
    """Lit une valeur comme nombre, virgule décimale et espaces admis. `None` sinon."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    texte = _THOUSANDS.sub("", str(value or "").strip())
    texte = re.sub(r"(?<=\d),(?=\d)", ".", texte)
    try:
        return float(texte)
    except (TypeError, ValueError):
        return None


def is_grounded(value, source, *, policy=VERBATIM, options=None, tolerance=0.0):
    """La valeur est-elle justifiée par la source ? Rend `(bool, motif)`.

    Le motif est `None` quand la valeur est retenue, et dit sinon pourquoi
    elle est écartée — c'est lui qui sera montré à l'utilisateur.
    """
    if value in (None, ""):
        return False, "valeur vide"

    if policy == CLOSED_LIST:
        choix = options or []
        if not choix:
            return False, "liste fermée sans options déclarées"
        if str(value) in choix:
            return True, None
        # Tolérance de casse et d'accent seulement : on rend l'option
        # canonique, jamais une approximation de l'option.
        cible = normalize(value)
        for option in choix:
            if normalize(option) == cible:
                return True, None
        return False, f"« {value} » hors de la liste fermée du champ"

    if policy == NUMERIC:
        nombre = as_number(value)
        if nombre is None:
            return False, f"« {value} » n'est pas un nombre"
        presents = numbers_in(source)
        if tolerance:
            if any(abs(nombre - candidat) <= tolerance for candidat in presents):
                return True, None
        elif nombre in presents:
            return True, None
        return False, f"le nombre {value} ne figure pas dans le document"

    aiguille = normalize(value)
    if not aiguille:
        return False, "valeur vide après normalisation"
    if aiguille in normalize(source):
        return True, None
    return False, f"« {value} » ne figure pas littéralement dans le document"


def filter_values(values, source, *, policies=None, options=None, tolerance=0.0):
    """Trie des valeurs extraites en retenues / écartées.

    `values` est le dictionnaire rendu par le modèle, déjà restreint aux
    champs autorisés (cf. `restrict_to_allowed`). `policies` et `options`
    associent à chaque nom de champ son régime et, pour une liste fermée, ses
    options ; un champ absent de `policies` est traité en `verbatim`, qui est
    le régime le plus exigeant — un oubli de configuration resserre le
    contrôle au lieu de le relâcher.

    Rend `(retenues, ecartees)` où `ecartees` est une liste de
    `{"name", "value", "reason"}`, dans l'ordre d'arrivée.
    """
    policies = policies or {}
    options = options or {}
    retenues = {}
    ecartees = []

    for nom, valeur in (values or {}).items():
        regime = policies.get(nom, VERBATIM)
        ok, motif = is_grounded(
            valeur,
            source,
            policy=regime,
            options=options.get(nom),
            tolerance=tolerance,
        )
        if ok:
            retenues[nom] = valeur
        else:
            ecartees.append({"name": nom, "value": valeur, "reason": motif})

    return retenues, ecartees


def restrict_to_allowed(values, allowed_names, *, simplify=None):
    """Ne garde que les champs réellement proposés au modèle.

    Premier filet, repris de `mistral_pdf_process.py` : un modèle qui invente
    un nom de champ invente probablement aussi sa valeur, et un nom inconnu ne
    correspond à aucune colonne. La comparaison passe par `simplify` — la
    normalisation du backend, à passer par l'appelant pour ne pas créer de
    dépendance de la couche Albert vers `Utils.Text` — afin qu'une simple
    variation de casse ou d'accent ne fasse pas perdre une valeur juste.

    Rend `(retenues_sous_leur_nom_canonique, noms_rejetes)`.
    """
    cle = simplify or (lambda x: normalize(x))
    canoniques = {cle(nom): nom for nom in allowed_names}
    retenues = {}
    rejetes = []
    for nom, valeur in (values or {}).items():
        canonique = canoniques.get(cle(nom))
        if canonique is None:
            rejetes.append(nom)
            continue
        retenues[canonique] = valeur
    return retenues, rejetes
