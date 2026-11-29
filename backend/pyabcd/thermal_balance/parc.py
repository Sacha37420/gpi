"""Orchestration du parc (lot 9) : mappage des inputs du groupe vers les
données du modèle, et pipeline sur tous les bâtiments.

Trois responsabilités :

- **configuration** (`validate_config`, `input_columns`, `distinct_combos`) :
  la configuration d'orchestration d'un groupe (`tb_parc_config`) — par cible
  du modèle, une constante ou un mappage de combinaisons d'inputs vers une
  valeur (D14 étendue) — un discret tel quel, un numérique par ses **classes
  de seuils**, chaque input avec son **défaut** pour les valeurs
  manquantes ; la source météo ; les défauts (paramètres bâtiment,
  consignes, génération). La page énumère les combinaisons **réellement
  présentes** dans le parc, jamais le produit cartésien ;
- **évaluation** (`evaluate`) : pour un bâtiment, les paramètres et les
  consignes qui résultent des défauts et du mappage, avec la source de chaque
  choix — c'est ce que le rapport du pipeline consigne ;
- **pipeline** (`start_run`, `run_pipeline`) : une tâche de **groupe**
  (`tb_parc_run`, D15) qui enchaîne pour chaque bâtiment, en série : étude,
  environnement, sélection automatique (`propose_selection`, enfin appliquée),
  configuration, météo (après la génération — elle dépend de `georef`),
  consignes, calcul. Les erreurs sont consignées par bâtiment et n'arrêtent
  pas le parc ; l'arrêt demandé prend effet à la fin du bâtiment en cours.

**Mode « compléter » (D16, simplifié à l'écriture)** : chaque étape n'est
exécutée que si elle manque ou est périmée — une étape existante n'est
**jamais réécrite**, donc une étude affinée à la main (lot 8) survit au
passage suivant sans qu'aucune comptabilité d'horodatages soit nécessaire.
« Tout refaire » reprend chaque étape depuis la génération, mappage compris.

Même exclusion mutuelle que les tâches d'étude : un seul travail lourd à la
fois sur la plateforme, sous le même verrou consultatif (`jobs._LOCK_KEY`),
et `jobs.launch` refuse tant qu'un passage de parc est actif.

Lecture du parc par `django.db.connection`, comme `sites.py` (jamais par le
DAO, qui avale ses erreurs) ; imports de `pyabcd.api` différés, comme partout
(voir `cleanup._schema`).
"""
import copy
import json
import logging
import math
import re
import threading
import time

from django.db import connection, transaction
from django.utils import timezone

from ..models import (
    ThermalBuilding, ThermalEnvironment, ThermalParcConfig, ThermalParcRun, ThermalResult, ThermalStudy,
)
from . import building_config as bc
from . import calculation, scene_objects as so, services, sites, studies, weather
from .cleanup import _inputs_table, _schema, _table_exists
from .jobs import _LOCK_KEY, _stale_limit, ACTIVE_STATUSES, JobBusy, STALE_MESSAGE, StudyGone, active_job
from .services import ServiceError
from .sites import _columns, _ends_with_pot, _existing_columns, _key, group_tablename

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 60

# Cibles du mappage (D14) : les clés de DEFAULT_PARAMS aplaties (la
# ventilation par champ), les deux consignes. `overrides` ne se mappe pas :
# une surcharge par façade est un geste d'affinage à l'unité (lot 8).
MAPPABLE_TARGETS = (
    'glazing_pct', 'protected_pct', 'glazing_model_id', 'wall_model_id', 'roof_model_id',
    'floor_model_id', 'ventilation.mode', 'ventilation.rate_vol_h', 'ventilation.flow_m3h',
    'ventilation.heat_recovery', 'c_vol_j_m3k', 'internal_gains_w_m2', 'reference_area_m2',
    'max_edge_m', 'heating_setpoint_c', 'cooling_setpoint_c',
    # Lot 11 : le sol se mappe aussi (type, couplage, vide, enterrement).
    'soil_type', 'ground_coupling', 'crawl_height_m', 'crawl_vent_vol_h',
    'crawl_wall_model_id', 'buried_depth_m',
)
MAX_MAPPING_INPUTS = 3
MAX_MAPPING_ROWS = 500
MAX_THRESHOLDS = 8
COMBOS_LIMIT = 200

# Une pause entre bâtiments : la génération et la météo interrogent des
# services publics (IGN, PVGIS, Open-Meteo), un parc ne doit pas les marteler.
PAUSE_BETWEEN_BUILDINGS_S = 1.0

_IDENTIFIER = re.compile(r'^[a-z0-9_]+$')


# ── Inputs du groupe ───────────────────────────────────────────────────────────

def is_discrete(type_text):
    """Un input entre TEL QUEL dans une combinaison s'il est discret (D14) :
    à choix (valeurs encodées dans `type`, séparées par / ou \\), texte,
    entier ou booléen — jamais une photo. Un numérique continu entre par ses
    **seuils** (D14 étendue), pas tel quel."""
    t = (type_text or '').strip()
    if not t:
        return False
    if t.lower() in ('float', 'photo'):
        return False
    if t.lower() in ('str', 'int', 'bool'):
        return True
    return '/' in t or '\\' in t


def is_numeric(type_text):
    """Un input se découpe en plages par des seuils (D14 étendue) s'il est
    numérique : flottant ou entier."""
    return (type_text or '').strip().lower() in ('float', 'int')


def as_number(value_text):
    """Nombre lu d'une valeur d'input, ou None si elle n'en est pas un.

    Même tolérance que `bin_index` — virgule décimale, espaces en séparateurs
    de milliers —, écrite ici en retirant TOUT caractère d'espacement plutôt
    qu'une liste d'espaces littéraux : fine, insécable, insécable étroite, et
    celles qu'un copier-coller apportera demain."""
    try:
        text = ''.join(ch for ch in str(value_text) if not ch.isspace())
        number = float(text.replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def quantile_thresholds(values, classes=3, max_thresholds=None):
    """Seuils qui découpent `values` en `classes` classes d'effectifs voisins.

    **Pourquoi le serveur calcule les seuils.** Un seuil est un nombre. Le
    faire choisir par un modèle de langue violerait le premier interdit du
    socle (aucun chiffre produit par le modèle) et rendrait un découpage de
    classes dépendant d'un tirage. Un quantile de la distribution observée est
    objectif, reproductible, et se relit : c'est ce que l'agent de mappage
    reçoit, et ce que l'utilisateur voit dans le formulaire.

    Les quantiles sont arrondis à trois chiffres significatifs — « 1 230 »
    plutôt que « 1 234,567 » : un seuil se lit dans un libellé de classe
    (« 500 – 2000 »), et un seuil illisible rend la table du mappage
    incompréhensible. L'arrondi peut confondre deux quantiles : les doublons
    sont retirés, et un découpage qui n'a plus de seuil rend [].

    Rend [] quand il n'y a pas de quoi découper — moins de deux valeurs
    numériques distinctes, ou tous les quantiles confondus. C'est un résultat,
    et l'appelant écarte alors l'input plutôt que d'inventer un seuil.
    """
    plafond = MAX_THRESHOLDS if max_thresholds is None else max_thresholds
    numbers = sorted(n for n in (as_number(v) for v in values or ()) if n is not None)
    if len(numbers) < 2 or numbers[0] == numbers[-1]:
        return []
    parts = max(2, min(int(classes), plafond + 1))
    out = []
    for rank in range(1, parts):
        position = (len(numbers) - 1) * rank / parts
        low = int(position)
        high = min(low + 1, len(numbers) - 1)
        value = numbers[low] + (numbers[high] - numbers[low]) * (position - low)
        value = _round_significant(value, 3)
        # Un seuil au minimum ouvre une classe vide, un seuil au-dessus du
        # maximum en ferme une : ni l'un ni l'autre ne découpe quoi que ce soit.
        if numbers[0] < value <= numbers[-1] and value not in out:
            out.append(value)
    return out


def _round_significant(value, digits):
    if value == 0:
        return 0.0
    magnitude = math.floor(math.log10(abs(value)))
    factor = 10 ** (digits - 1 - magnitude)
    rounded = round(value * factor) / factor
    # `round(x, n)` évite un 1230.0000000000002 après la division.
    return round(rounded, max(0, digits - 1 - magnitude))


def bin_index(value_text, thresholds):
    """Classe d'une valeur numérique parmi les seuils (croissants) : 0 sous le
    premier, i dans [seuils[i−1], seuils[i][, len(seuils) au-delà du dernier
    (borne basse incluse). None si la valeur ne se lit pas comme un nombre.
    C'est l'INDICE qui entre dans la clef de combinaison — stable quel que
    soit le format d'affichage des bornes."""
    try:
        # Saisies à la française tolérées : virgule décimale, espaces (fines ou
        # insécables comprises) en séparateurs de milliers.
        text = str(value_text).strip().replace(' ', '').replace(' ', '').replace(' ', '')
        number = float(text.replace(',', '.'))
    except (TypeError, ValueError):
        return None
    if number != number or number in (float('inf'), float('-inf')):
        return None
    index = 0
    for threshold in thresholds:
        if number >= threshold:
            index += 1
        else:
            break
    return index


def bin_label(index, thresholds):
    """Libellé lisible d'une classe : « < t₀ », « t₀ – t₁ », « ≥ tₙ »."""
    def fmt(t):
        return f"{t:g}"
    if index <= 0:
        return f"< {fmt(thresholds[0])}"
    if index >= len(thresholds):
        return f"≥ {fmt(thresholds[-1])}"
    return f"{fmt(thresholds[index - 1])} – {fmt(thresholds[index])}"


def input_columns(group_id, with_help=False):
    """Inputs du groupe exploitables par le mappage : l'union des inputs de ses
    kinds (comme `v1/valuedatas`), dédoublonnée par nom, restreinte aux
    colonnes réellement présentes dans la table d'inputs — identifiants et
    coordonnées exclus. Rend [{'name', 'col', 'type', 'discrete', 'numeric',
    'choices'}].

    `with_help` ajoute `help` : le SENS du champ, en texte. Hors par défaut, et
    c'est voulu — la page du parc ne l'affiche pas, et l'aide des 372 inputs
    pèse plus que tout le reste de la réponse. L'agent de mappage, lui, en a
    besoin : un champ ne se devine pas à son nom (doc 04, § 3.1).
    """
    from ..api.v1.Utils.Text import simplify  # différé : voir cleanup._schema()
    if with_help:
        # Même extraction que la lecture de documents : l'encadré de l'aide,
        # ou l'aide entière à défaut. Jamais deux implémentations de ça.
        from ..api.v1.documents.fields import help_text
    tablename = group_tablename(group_id)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT calculation FROM {_schema()}.usergroup WHERE id = %s", [group_id])
        row = cursor.fetchone()
    # Même sémantique que `v1/valuedatas` (value_datas_get.py) : la liste de
    # kinds du groupe ne restreint que si elle est une liste JSON non vide ;
    # un `calculation` vide, illisible ou vide de kinds — le cas de la
    # plupart des groupes réels — retombe sur l'union de TOUS les kinds.
    # Rendre une liste vide ici affichait « aucun input exploitable » sur des
    # groupes qui en sont pleins (corrigé le 2026-10-06).
    try:
        parsed = json.loads((row and row[0]) or '')
        kinds = [int(k) for k in parsed] if isinstance(parsed, list) and parsed else None
    except (TypeError, ValueError):
        kinds = None
    with connection.cursor() as cursor:
        if kinds is None:
            cursor.execute(f"SELECT name, type, help FROM {_schema()}.inputs ORDER BY id")
        else:
            cursor.execute(
                f"SELECT name, type, help FROM {_schema()}.inputs WHERE kind_id = ANY(%s) ORDER BY id",
                [kinds],
            )
        rows = cursor.fetchall()
    names = _columns()
    reserved = set(names.values())
    existing = _existing_columns(tablename)
    out, seen = [], set()
    for name, type_text, help_html in rows:
        col = simplify(name)
        if col in seen or col in reserved:
            continue
        seen.add(col)
        t = (type_text or '').strip()
        # Même découpe que le Tableau de données (table.component.html) :
        # antislash prioritaire, sinon barre oblique.
        if '\\' in t:
            choices = [c for c in t.split('\\') if c]
        elif '/' in t:
            choices = [c for c in t.split('/') if c]
        else:
            choices = None
        entry = {
            'name': name, 'col': col, 'type': t, 'discrete': is_discrete(t),
            'numeric': is_numeric(t), 'choices': choices,
            # Comme le Tableau de données, un input dont la colonne physique
            # n'existe pas (encore) dans la table du groupe est proposé quand
            # même — il se lit vide, et le défaut d'input s'y applique.
            'present': col in existing,
        }
        if with_help:
            entry['help'] = help_text(help_html or '')
        out.append(entry)
    return out


# ── Inputs d'une règle (D14 étendue) ───────────────────────────────────────────

def _input_spec(entry):
    """Forme normalisée d'un input de règle : {'col', 'thresholds', 'default'}.

    Accepte la forme historique (une chaîne, l'input discret tel quel) comme
    la forme étendue (un objet avec seuils et défaut) — les configurations
    enregistrées avant l'extension restent lisibles telles quelles."""
    if isinstance(entry, str):
        return {'col': entry, 'thresholds': None, 'default': None}
    return {
        'col': str(entry.get('col') or ''),
        'thresholds': entry.get('thresholds') or None,
        'default': entry.get('default'),
    }


def _validate_input_spec(label, entry, available_cols):
    """Contrôle un input de règle. available_cols : {col: {'discrete',
    'numeric'}}. Rend la forme normalisée ; lève ServiceError."""
    spec = _input_spec(entry)
    col = spec['col']
    info = available_cols.get(col)
    if info is None:
        raise ServiceError(f"{label} : colonne d'input inconnue « {col} ».")
    thresholds = spec['thresholds']
    if thresholds is not None:
        if not info.get('numeric'):
            raise ServiceError(
                f"{label} : des seuils ne se posent que sur un input numérique — « {col} » ne l'est pas."
            )
        if not isinstance(thresholds, list) or not (1 <= len(thresholds) <= MAX_THRESHOLDS):
            raise ServiceError(f"{label} : de 1 à {MAX_THRESHOLDS} seuils pour « {col} ».")
        cleaned = []
        for raw in thresholds:
            if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != raw:
                raise ServiceError(f"{label} : seuil illisible pour « {col} » ({raw!r}).")
            cleaned.append(float(raw))
        if any(b <= a for a, b in zip(cleaned, cleaned[1:])):
            raise ServiceError(f"{label} : seuils strictement croissants attendus pour « {col} ».")
        spec['thresholds'] = cleaned
    elif not info.get('discrete'):
        raise ServiceError(
            f"{label} : l'input « {col} » n'est pas discret — un numérique continu entre par des "
            "seuils (classes de valeurs), pas tel quel (D14)."
        )
    if spec['default'] is not None and not isinstance(spec['default'], (str, int, float, bool)):
        raise ServiceError(f"{label} : défaut d'input scalaire attendu pour « {col} ».")
    return spec


def _part_for(spec, distinct_values):
    """Part de clef d'un input pour UN bâtiment, d'après les valeurs
    distinctes de ses sections. Rend (part, motif) — motif non None quand la
    combinaison ne peut pas se résoudre (la règle retombe alors sur SON
    défaut) :

    - valeurs toutes absentes → le **défaut de l'input** s'y substitue s'il
      est défini (D14 étendue), sinon motif « valeur manquante » ;
    - avec seuils : chaque valeur est classée, et des sections qui tombent
      dans la MÊME classe ne divergent pas — 1 200 et 1 250 m² entre les
      mêmes seuils sont d'accord ;
    - sans seuils : des valeurs distinctes divergent, comme avant."""
    col = spec['col']
    values = [v for v in (distinct_values or []) if v is not None]
    if not values:
        if spec['default'] is None:
            return None, f"valeur manquante pour « {col} » (aucun défaut d'input)"
        values = [str(spec['default'])]
    if spec['thresholds']:
        bins = {bin_index(v, spec['thresholds']) for v in values}
        if None in bins:
            bad = next(v for v in values if bin_index(v, spec['thresholds']) is None)
            return None, f"valeur non numérique pour « {col} » (« {bad} »)"
        if len(bins) > 1:
            return None, f"sections divergentes sur « {col} » (classes de seuils différentes)"
        return str(bins.pop()), None
    if len(set(values)) > 1:
        return None, f"sections divergentes sur « {col} »"
    return values[0], None


def _inputs_sql_parts(group_id, cols):
    """(table, clause « potentielles », colonnes d'identifiants, expressions
    de lecture) — contrôles communs des lectures du parc.

    Un nom de `cols` n'est interpolé dans la requête que s'il est une colonne
    réelle de la table ; sinon son expression vaut `NULL` — même sémantique
    que le Tableau de données, qui affiche vide un input dont la colonne
    n'existe pas (encore). C'est aussi ce qui rend le pipeline robuste à un
    mappage enregistré sur une colonne disparue : valeur manquante, défauts,
    jamais un refus."""
    tablename = group_tablename(group_id)
    table = _inputs_table(tablename)
    if table is None or not _table_exists(table):
        raise ServiceError(f"La table d'inputs du groupe {group_id} est introuvable.")
    names = _columns()
    existing = _existing_columns(tablename)
    for required in ('site', 'batiment'):
        if names[required] not in existing:
            raise ServiceError(
                f"La table d'inputs du groupe n'a pas de colonne {names[required]} : ses bâtiments "
                "ne peuvent pas être identifiés."
            )
    exprs = [
        _key(col) if _IDENTIFIER.match(str(col)) and col in existing else 'NULL'
        for col in cols
    ]
    section = names['section'] if names['section'] in existing else 'NULL'
    potential = (
        f"({_ends_with_pot(names['site'])} AND {_ends_with_pot(names['batiment'])} "
        f"AND {_ends_with_pot(section)})"
    )
    return table, potential, names, exprs


def distinct_combos(group_id, specs):
    """Combinaisons réellement présentes dans le parc pour des inputs de règle
    (D14 étendue) — jamais le produit cartésien. `specs` : liste normalisée
    de {'col', 'thresholds', 'default'}.

    Chaque ligne (potentielles exclues) est traduite comme l'évaluation la
    traduira : valeur absente remplacée par le **défaut de l'input** s'il est
    défini, valeur numérique classée par les **seuils**. Rend (combos,
    tronqué) ; chaque combo porte :

    - `key` : la clef que la table du mappage emploiera (None quand la ligne
      ne se résout pas — valeur manquante sans défaut, non numérique — et
      retombera donc sur le défaut de la règle) ;
    - `values` : les libellés à afficher (valeur, ou plage « t₀ – t₁ »,
      ou ∅) ;
    - `count` : le nombre de lignes."""
    if not specs:
        return [], False
    cols = [spec['col'] for spec in specs]
    table, potential, _names, exprs = _inputs_sql_parts(group_id, cols)
    selected = ', '.join(exprs)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {selected} FROM {table} WHERE NOT {potential}")
        rows = cursor.fetchall()

    counted = {}
    for row in rows:
        parts, labels = [], []
        for spec, value in zip(specs, row):
            if value is None and spec['default'] is not None:
                value = str(spec['default'])
            if value is None:
                parts.append(None)
                labels.append('∅')
            elif spec['thresholds']:
                index = bin_index(value, spec['thresholds'])
                if index is None:
                    parts.append(None)
                    labels.append(f"non numérique ({value})")
                else:
                    parts.append(str(index))
                    labels.append(bin_label(index, spec['thresholds']))
            else:
                parts.append(value)
                labels.append(value)
        resolvable = all(p is not None for p in parts)
        key = combo_key(parts) if resolvable else None
        bucket = counted.setdefault((key, tuple(labels)), {'key': key, 'values': list(labels), 'count': 0})
        bucket['count'] += 1

    combos = sorted(counted.values(), key=lambda c: (-c['count'], c['values']))
    truncated = len(combos) > COMBOS_LIMIT
    return combos[:COMBOS_LIMIT], truncated


def read_building_values(group_id, cols):
    """Valeurs de chaque colonne pour chaque bâtiment, lues sur SES lignes
    (sections) : la liste ORDONNÉE des valeurs distinctes — une liste d'un
    élément dit des sections unanimes, None y marque une section sans valeur.
    C'est `_part_for` qui tranche ensuite, règle par règle : avec des seuils,
    deux sections dans la même classe ne divergent pas.
    Rend {(id_site, id_batiment): {col: [valeurs]}}."""
    if not cols:
        return {}
    table, potential, names, exprs = _inputs_sql_parts(group_id, cols)
    selected = ', '.join([_key(names['site']), _key(names['batiment']), *exprs])
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {selected} FROM {table} WHERE NOT {potential}")
        rows = cursor.fetchall()
    out = {}
    for row in rows:
        id_site, id_batiment = row[0], row[1]
        if id_site is None or id_batiment is None:
            continue
        entry = out.setdefault((id_site, id_batiment), {})
        for col, value in zip(cols, row[2:]):
            values = entry.setdefault(col, [])
            if value not in values:
                values.append(value)
    return out


def mapping_columns(mapping):
    """Colonnes d'inputs que le mappage emploie, dédoublonnées, ordonnées.
    Accepte les deux formes d'input (chaîne ou objet, D14 étendue)."""
    cols = []
    for rule in mapping.values():
        for entry in rule.get('inputs') or ():
            col = _input_spec(entry)['col']
            if col and col not in cols:
                cols.append(col)
    return cols


# ── Configuration ──────────────────────────────────────────────────────────────

def combo_key(values):
    """Clef d'une combinaison : tableau JSON compact (séparateurs sans
    espace), identique à `JSON.stringify` côté page — c'est ce qui permet au
    mappage rempli à l'écran d'être relu ici à l'identique. Les valeurs sont
    des textes normalisés (ou null pour une valeur absente)."""
    return json.dumps([v if v is None else str(v) for v in values],
                      ensure_ascii=False, separators=(',', ':'))


def _scalar(value, target):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ServiceError(f"Mappage de « {target} » : valeur scalaire attendue ({value!r}).")


def validate_config(raw, available_cols, catalogue):
    """Contrôle une configuration d'orchestration (D13/D14) et la rend
    normalisée : {'mapping', 'weather', 'defaults'}. Lève ServiceError.

    available_cols : {col: {'discrete', 'numeric', …}} — les colonnes
    d'inputs du groupe (`input_columns`).
    Les valeurs des règles ne sont contrôlées ici que dans leur forme : la
    validation complète (bornes, modèles du catalogue) se fait bâtiment par
    bâtiment, par `building_config.validate_params`, et le rapport du
    pipeline porte le refus."""
    if not isinstance(raw, dict):
        raise ServiceError("Configuration attendue sous forme d'objet.")

    defaults_in = raw.get('defaults')
    if not isinstance(defaults_in, dict):
        raise ServiceError("`defaults` requis : paramètres bâtiment par défaut, consignes, génération.")
    try:
        building = bc.validate_params(
            {k: v for k, v in defaults_in.items() if k in bc.DEFAULT_PARAMS}, catalogue)
    except bc.ConfigError as exc:
        raise ServiceError(f"Défauts du bâtiment : {exc}") from exc
    heating, cooling = weather.validate_setpoints(
        defaults_in.get('heating_setpoint_c'), defaults_in.get('cooling_setpoint_c'))
    try:
        radius = float(defaults_in.get('radius_m', 100))
    except (TypeError, ValueError):
        raise ServiceError("Rayon de génération illisible.") from None
    if not (services.RADIUS_MIN_M <= radius <= services.RADIUS_MAX_M):
        raise ServiceError(
            f"Rayon de génération : entre {services.RADIUS_MIN_M} et {services.RADIUS_MAX_M} m."
        )
    defaults = {
        **building,
        'heating_setpoint_c': heating,
        'cooling_setpoint_c': cooling,
        'radius_m': radius,
        'include_vegetation': bool(defaults_in.get('include_vegetation', True)),
        'include_terrain': bool(defaults_in.get('include_terrain', True)),
    }

    weather_in = raw.get('weather') or {}
    source = weather_in.get('source') or weather.SOURCE_TMY
    if source not in weather.SOURCE_LABELS:
        raise ServiceError(f"Source météo inconnue : « {source} ».")
    weather_conf = {'source': source, 'start_date': None, 'end_date': None}
    if source == weather.SOURCE_ARCHIVE:
        # La forme et l'ordre ici ; les bornes complètes au lancement
        # (`weather.fetch_params`), comme pour une étude seule.
        start = weather._parse_date(weather_in.get('start_date'), "Date de début")
        end = weather._parse_date(weather_in.get('end_date'), "Date de fin")
        if end < start:
            raise ServiceError("La date de fin précède la date de début.")
        weather_conf['start_date'], weather_conf['end_date'] = start.isoformat(), end.isoformat()

    mapping_in = raw.get('mapping') or {}
    if not isinstance(mapping_in, dict):
        raise ServiceError("`mapping` : objet {cible: règle} attendu.")
    mapping = {}
    for target, rule in mapping_in.items():
        if target not in MAPPABLE_TARGETS:
            raise ServiceError(
                f"Cible de mappage inconnue : « {target} » (admises : {', '.join(MAPPABLE_TARGETS)})."
            )
        if not isinstance(rule, dict):
            raise ServiceError(f"Mappage de « {target} » : objet attendu.")
        if 'inputs' not in rule:
            if 'value' not in rule:
                raise ServiceError(f"Mappage de « {target} » : `value` (constante) ou `inputs` + `table`.")
            mapping[target] = {'value': _scalar(rule['value'], target)}
            continue
        inputs = rule.get('inputs')
        if not isinstance(inputs, list) or not (1 <= len(inputs) <= MAX_MAPPING_INPUTS):
            raise ServiceError(f"Mappage de « {target} » : de 1 à {MAX_MAPPING_INPUTS} inputs.")
        specs = [_validate_input_spec(f"Mappage de « {target} »", entry, available_cols)
                 for entry in inputs]
        table = rule.get('table')
        if not isinstance(table, dict) or len(table) > MAX_MAPPING_ROWS:
            raise ServiceError(
                f"Mappage de « {target} » : table de combinaisons attendue (au plus {MAX_MAPPING_ROWS})."
            )
        mapping[target] = {
            'inputs': specs,
            'table': {str(k): _scalar(v, target) for k, v in table.items()},
            'default': _scalar(rule.get('default'), target),
        }
    return {'mapping': mapping, 'weather': weather_conf, 'defaults': defaults}


# ── Évaluation pour un bâtiment ────────────────────────────────────────────────

def _set_target(params, setpoints, target, value):
    if target in ('heating_setpoint_c', 'cooling_setpoint_c'):
        setpoints[target] = value
    elif target.startswith('ventilation.'):
        params['ventilation'][target.split('.', 1)[1]] = value
    else:
        params[target] = value


def evaluate(mapping, defaults, values_by_col):
    """Paramètres bâtiment et consignes d'UN bâtiment : les défauts, puis les
    règles du mappage. values_by_col : {col: [valeurs distinctes des
    sections]} (voir `read_building_values`). Rend (params_bruts, setpoints,
    notes) — une note par cible mappée, avec la source retenue : 'constante',
    'mappage', 'defaut' (combinaison irrésoluble ou absente de la table, avec
    le pourquoi), 'defaut_global' (la règle n'a pas de défaut : la valeur des
    défauts du groupe reste en place).

    D14 étendue : chaque input de règle porte ses propres seuils (un
    numérique entre par sa classe) et son propre défaut (substitué à une
    valeur manquante) — voir `_part_for`."""
    params = copy.deepcopy({k: v for k, v in defaults.items() if k in bc.DEFAULT_PARAMS})
    setpoints = {'heating_setpoint_c': defaults['heating_setpoint_c'],
                 'cooling_setpoint_c': defaults['cooling_setpoint_c']}
    notes = []
    for target in sorted(mapping):
        rule = mapping[target]
        if 'inputs' not in rule:
            _set_target(params, setpoints, target, rule['value'])
            notes.append({'target': target, 'source': 'constante', 'value': rule['value']})
            continue
        specs = [_input_spec(entry) for entry in rule['inputs']]
        parts, why = [], None
        for spec in specs:
            part, problem = _part_for(spec, values_by_col.get(spec['col']))
            if problem is not None:
                why = problem
                break
            parts.append(part)
        if why is not None:
            value, source = rule.get('default'), 'defaut'
        else:
            key = combo_key(parts)
            if key in rule['table']:
                value, source = rule['table'][key], 'mappage'
            else:
                value, source = rule.get('default'), 'defaut'
                why = f"combinaison absente de la table ({key})"
        if value is None:
            notes.append({'target': target, 'source': 'defaut_global', 'value': None,
                          **({'why': why} if why else {})})
            continue
        _set_target(params, setpoints, target, value)
        notes.append({'target': target, 'source': source, 'value': value,
                      **({'why': why} if why else {})})
    return params, setpoints, notes


# ── Passages du pipeline ───────────────────────────────────────────────────────

def active_run():
    """Le passage qui tient le verrou, ou None — même règle d'ancienneté que
    `jobs.active_job`."""
    return (
        ThermalParcRun.objects
        .filter(status__in=ACTIVE_STATUSES, updated_at__gte=_stale_limit())
        .order_by('created_at')
        .first()
    )


def describe_run(run):
    """État d'un passage tel que la page le lit ; un passage perdu est rendu
    en erreur sans être réécrit, comme `jobs.describe`."""
    if run is None:
        return None
    status, message = run.status, run.message
    if run.status in ACTIVE_STATUSES and run.updated_at < _stale_limit():
        status, message = ThermalParcRun.ERROR, STALE_MESSAGE
    return {
        'id': run.pk,
        'group_id': run.group_id,
        'status': status,
        'mode': run.mode,
        'progress': run.progress,
        'message': message,
        'report': run.report or {},
        'stop_requested': run.stop_requested,
        'created_by': run.created_by,
        'created_at': run.created_at.isoformat(),
        'updated_at': run.updated_at.isoformat(),
    }


def start_run(group_id, mode, created_by=''):
    """Enregistre un passage et le démarre après commit (D15).

    Lève ServiceError (mode ou configuration manquante) ou `jobs.JobBusy` —
    un passage de parc et une tâche d'étude s'excluent mutuellement, sous le
    même verrou consultatif que `jobs.launch`."""
    if mode not in (ThermalParcRun.MODE_COMPLETE, ThermalParcRun.MODE_REDO):
        raise ServiceError(f"Mode inconnu : « {mode} » (attendu "
                           f"{ThermalParcRun.MODE_COMPLETE} ou {ThermalParcRun.MODE_REDO}).")
    if not ThermalParcConfig.objects.filter(group_id=group_id).exists():
        raise ServiceError(
            "Aucune configuration d'orchestration pour ce groupe : enregistrez le mappage, la "
            "météo et les défauts avant de lancer le pipeline."
        )
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_KEY])
        busy = active_job()
        if busy is not None:
            raise JobBusy(busy)
        running = active_run()
        if running is not None:
            raise JobBusy(running)
        ThermalParcRun.objects.filter(status__in=ACTIVE_STATUSES).update(
            status=ThermalParcRun.ERROR, message=STALE_MESSAGE, updated_at=timezone.now(),
        )
        run = ThermalParcRun.objects.create(group_id=group_id, mode=mode, created_by=created_by or '')
    transaction.on_commit(lambda: _start_thread(run.pk))
    return run


def request_stop(group_id):
    """Demande l'arrêt du passage actif du groupe : il s'arrête à la fin du
    bâtiment en cours. Rend le passage, ou None s'il n'y en a pas."""
    run = active_run()
    if run is None or run.group_id != group_id:
        return None
    ThermalParcRun.objects.filter(pk=run.pk).update(stop_requested=True, updated_at=timezone.now())
    run.refresh_from_db()
    return run


def _start_thread(run_id):
    threading.Thread(target=_thread_main, args=(run_id,), name=f'tb-parc-{run_id}', daemon=True).start()


def _thread_main(run_id):
    stop = threading.Event()
    threading.Thread(target=_heartbeat, args=(run_id, stop), name=f'tb-parc-beat-{run_id}',
                     daemon=True).start()
    try:
        execute_run(run_id)
    finally:
        stop.set()
        connection.close()


def _heartbeat(run_id, stop):
    try:
        while not stop.wait(HEARTBEAT_SECONDS):
            try:
                ThermalParcRun.objects.filter(pk=run_id, status__in=ACTIVE_STATUSES).update(
                    updated_at=timezone.now(),
                )
            except Exception:
                logger.warning("Bilan thermique : battement du passage de parc %s en échec.",
                               run_id, exc_info=True)
    finally:
        connection.close()


def _set_run(run_id, **fields):
    return ThermalParcRun.objects.filter(pk=run_id).update(updated_at=timezone.now(), **fields)


def execute_run(run_id):
    """Exécute un passage et tient `tb_parc_run` à jour. Synchrone : appelé par
    le thread en production, directement par les tests."""
    run = ThermalParcRun.objects.filter(pk=run_id).first()
    if run is None:
        return
    _set_run(run_id, status=ThermalParcRun.RUNNING, progress=0, message='')
    try:
        report = run_pipeline(run)
    except Exception as exc:
        logger.exception("Bilan thermique : passage de parc %s en échec", run_id)
        _set_run(run_id, status=ThermalParcRun.ERROR, message=str(exc) or type(exc).__name__)
        return
    _set_run(run_id, status=ThermalParcRun.DONE, progress=100, report=report,
             message=report['summary']['message'])


class _StepHandle:
    """Ce que les corps de tâche d'étude (génération, météo, calcul) attendent
    d'un `jobs.JobHandle`, rejoué sur un passage de parc : l'avancement fin
    d'une étape ne s'écrit pas — le passage avance par bâtiment — mais
    l'abandon sur étude supprimée est conservé. `job_id` : lu par
    `calculation.run_calculation` pour tracer la tâche ; ici le passage."""

    def __init__(self, run_id, study_id):
        self.job_id = None
        self.run_id = run_id
        self.study_id = study_id

    def study_exists(self):
        return ThermalStudy.objects.filter(pk=self.study_id).exists()

    def ensure_study(self):
        if not self.study_exists():
            raise StudyGone()

    def progress(self, percent, message=None):
        if not ThermalParcRun.objects.filter(pk=self.run_id).exists():
            raise StudyGone()


def _building_entry(id_site, id_batiment):
    return {
        'id_site': id_site,
        'id_batiment': id_batiment,
        'status': 'traite',
        'steps': {},
        'sources': [],
        'warnings': [],
        'error': None,
        'indicators': None,
        'duration_s': None,
    }


def _result_indicators(study):
    row = ThermalResult.objects.filter(study=study).values('indicators', 'stale', 'computed_at').first()
    if row is None:
        return None
    keys = ('heating_kwh', 'cooling_kwh', 'heating_kwh_m2', 'cooling_kwh_m2', 't_air_max_b_c')
    out = {k: (row['indicators'] or {}).get(k) for k in keys}
    out['stale'] = row['stale']
    out['computed_at'] = row['computed_at'].isoformat() if row['computed_at'] else None
    return out


def _process_building(run, config, id_site, id_batiment, values):
    """Toutes les étapes d'un bâtiment, dans l'ordre du parcours. Rend
    l'entrée du rapport ; n'élève que ce qui doit arrêter le parc (rien :
    les erreurs d'un bâtiment sont consignées dans son entrée)."""
    entry = _building_entry(id_site, id_batiment)
    redo = run.mode == ThermalParcRun.MODE_REDO
    defaults = config['defaults']
    started = time.monotonic()
    try:
        study, _building_desc, _sync = studies.open_study(
            run.group_id, id_site, id_batiment, created_by=run.created_by)
        handle = _StepHandle(run.pk, study.pk)

        # Environnement — fixe le repère (`georef`), requis par la météo.
        facts = calculation.prerequisite_facts(study)
        if redo or not facts['environment']:
            params = services.generation_params(
                study, defaults['radius_m'], defaults['include_vegetation'], defaults['include_terrain'])
            services.run_generation(handle, params)
            study.refresh_from_db()
            entry['steps']['environnement'] = 'fait'
        else:
            entry['steps']['environnement'] = 'garde'

        # Sélection automatique (D2 : la proposition, enfin appliquée).
        facts = calculation.prerequisite_facts(study)
        if redo or not facts['building_validated']:
            env = ThermalEnvironment.objects.get(study=study)
            proposal = so.propose_selection(env.scene_objects)
            if not proposal['object_ids']:
                entry['status'] = 'sans_batiment'
                entry['steps']['selection'] = 'aucun bâtiment proposé'
                entry['warnings'].append(
                    "Aucune emprise ne contient le point moyen, et aucune à moins de "
                    f"{proposal['nearest_max_m']:g} m : bâtiment à valider à la main."
                )
                return entry
            services.select_building(study, proposal['object_ids'])
            entry['steps']['selection'] = (
                f"fait — {len(proposal['object_ids'])} objet(s), graine « {proposal['mode']} »"
            )
            if proposal['mode'] == 'nearest':
                entry['warnings'].append(
                    "Aucune emprise ne contient le point moyen : bâtiment le plus proche retenu, à "
                    f"{proposal['seed_distance_m']:.1f} m — à vérifier."
                )
            if proposal['capped']:
                entry['warnings'].append(
                    "Sélection automatique plafonnée : des bâtiments accolés ont été laissés de côté."
                )
        else:
            entry['steps']['selection'] = 'garde'

        # Configuration — mappage > suggestion BD TOPO > défauts (D16).
        raw_params, setpoints, notes = evaluate(
            config['mapping'], defaults, values.get((id_site, id_batiment), {}))
        facts = calculation.prerequisite_facts(study)
        if redo or not facts['building_configured']:
            building = ThermalBuilding.objects.defer('sun_visibility').get(study=study)
            suggestion = services.suggest_models((building.base_envelope or {}).get('info'))
            for key in ('wall_model_id', 'roof_model_id', 'floor_model_id'):
                if key not in config['mapping'] and suggestion and suggestion.get(key):
                    raw_params[key] = suggestion[key]
                    notes.append({'target': key, 'source': 'suggestion_bdtopo', 'value': suggestion[key]})
            services.configure_building(study, raw_params)
            entry['steps']['configuration'] = 'fait'
            entry['sources'] = notes
        else:
            entry['steps']['configuration'] = 'garde'

        # Météo — au centre du repère, donc après la génération. Une série qui
        # ne vaut plus pour le repère (cap, point) est récupérée de nouveau.
        facts = calculation.prerequisite_facts(study)
        frame = facts.get('frame') or {}
        if redo or not facts['has_series'] or not frame.get('matches', True):
            wparams = weather.fetch_params(
                study, config['weather']['source'],
                config['weather']['start_date'], config['weather']['end_date'])
            weather.run_fetch(handle, wparams)
            entry['steps']['meteo'] = 'fait'
        else:
            entry['steps']['meteo'] = 'garde'

        if redo or not facts['setpoints']:
            weather.set_setpoints(study, setpoints['heating_setpoint_c'], setpoints['cooling_setpoint_c'])
            entry['steps']['consignes'] = 'fait'
        else:
            entry['steps']['consignes'] = 'garde'

        # Calcul — relit les prérequis, comme `tb_run`.
        facts = calculation.prerequisite_facts(study)
        missing = calculation.missing_prerequisites(facts)
        if missing:
            entry['status'] = 'erreur'
            entry['error'] = calculation.refusal_message(missing)
            return entry
        result = ThermalResult.objects.filter(study=study).values('stale').first()
        if redo or result is None or result['stale']:
            calculation.run_calculation(handle, projeter=False)
            entry['steps']['calcul'] = 'fait'
        else:
            entry['steps']['calcul'] = 'garde'

        if study.needs_review:
            entry['warnings'].append("Étude « à revoir » : " + (study.review_reason or '').split('\n')[0])
        entry['indicators'] = _result_indicators(study)
        if all(state == 'garde' for state in entry['steps'].values()):
            entry['status'] = 'a_jour'
    except StudyGone:
        entry['status'] = 'erreur'
        entry['error'] = "Étude supprimée pendant le passage."
    except (ServiceError, bc.ConfigError, sites.GroupNotFound, sites.InputsUnavailable,
            studies.BuildingNotFound) as exc:
        entry['status'] = 'erreur'
        entry['error'] = str(exc)
    except Exception as exc:  # noqa: BLE001 — une erreur d'un bâtiment n'arrête pas le parc (D15)
        logger.exception("Bilan thermique : pipeline du groupe %s, bâtiment %s/%s en échec",
                         run.group_id, id_site, id_batiment)
        entry['status'] = 'erreur'
        entry['error'] = str(exc) or type(exc).__name__
    finally:
        entry['duration_s'] = round(time.monotonic() - started, 1)
    return entry


def run_pipeline(run):
    """Corps d'un passage : tous les bâtiments du groupe, en série, rapport
    écrit au fil de l'eau (la page lit l'avancement bâtiment par bâtiment)."""
    config_row = ThermalParcConfig.objects.filter(group_id=run.group_id).first()
    if config_row is None:
        raise ServiceError("La configuration d'orchestration du groupe a disparu.")
    config = {'mapping': config_row.mapping or {}, 'weather': config_row.weather or {},
              'defaults': config_row.defaults or {}}
    if not config['defaults']:
        raise ServiceError("Configuration d'orchestration sans défauts : enregistrez-la de nouveau.")

    listing = sites.list_buildings(run.group_id)
    buildings = [(site['id_site'], b['id_batiment'])
                 for site in listing['sites'] for b in site['buildings']]
    values = read_building_values(run.group_id, mapping_columns(config['mapping']))

    entries = []
    stopped = False
    total = len(buildings)
    for index, (id_site, id_batiment) in enumerate(buildings):
        current = ThermalParcRun.objects.filter(pk=run.pk).values('stop_requested').first()
        if current is None:
            raise StudyGone()
        if current['stop_requested']:
            stopped = True
            entries.extend({**_building_entry(s, b), 'status': 'non_traite',
                            'steps': {}, 'duration_s': 0.0}
                           for s, b in buildings[index:])
            break
        _set_run(run.pk, progress=int(100.0 * index / total) if total else 100,
                 message=f"Bâtiment {index + 1}/{total} — {id_site} / {id_batiment}")
        entries.append(_process_building(run, config, id_site, id_batiment, values))
        _set_run(run.pk, report=_report(entries, total, stopped=False, done=False))
        if index + 1 < total:
            time.sleep(PAUSE_BETWEEN_BUILDINGS_S)

    report = _report(entries, total, stopped=stopped, done=True)
    report['projection'] = project_group(run.group_id)
    return report


def project_group(group_id):
    """Projette tout le groupe dans le parc (transversalité), **une seule fois**
    à la fin du passage — chaque calcul l'a sautée (`projeter=False`), sans quoi
    quatre-vingts bâtiments déclencheraient quatre-vingts projections et autant
    de recalculs. Arrêté ou non, le passage projette ce qu'il a calculé. Import
    différé, échec non bloquant : il s'ajoute au rapport, il ne lève pas."""
    from ..api.v1.transversalite.projection import projeter_sans_echec

    rapport, avertissement = projeter_sans_echec(group_id, contexte="passage de parc")
    return {'rapport': rapport, 'avertissement': avertissement}


def _report(entries, total, stopped, done):
    counts = {}
    for entry in entries:
        counts[entry['status']] = counts.get(entry['status'], 0) + 1
    treated = counts.get('traite', 0)
    up_to_date = counts.get('a_jour', 0)
    errors = counts.get('erreur', 0)
    message = (f"{treated} bâtiment(s) traité(s), {up_to_date} à jour, {errors} en erreur"
               + (f", {counts.get('sans_batiment', 0)} sans bâtiment proposé"
                  if counts.get('sans_batiment') else '')
               + (" — passage arrêté à la demande." if stopped else "."))
    return {
        'buildings': entries,
        'summary': {'total': total, 'counts': counts, 'message': message,
                    'stopped': stopped, 'done': done},
    }
