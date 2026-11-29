"""
Les cibles du mappage d'orchestration, avec leur **sens** et leur espace de
valeurs.

**Pourquoi ce fichier existe.** `parc.MAPPABLE_TARGETS` donne des noms —
`c_vol_j_m3k`, `ground_coupling`, `ventilation.mode`. Un nom ne dit pas ce que
la grandeur est, dans quelle unité, ni ce qu'une valeur haute veut dire pour le
calcul. C'est exactement la leçon payée au § 3.1 du document 04 : sans le sens,
un modèle range une valeur juste dans le mauvais champ, et l'erreur est
indétectable en aval puisque la valeur est plausible. Le `sense` de chaque
cible est donc la pièce centrale du prompt, pas une décoration.

**Pourquoi il ne lit aucune borne lui-même.** Les bornes vivent dans
`thermal_balance.building_config` et `thermal_balance.weather`, qui chargent
shapely, numpy et la pile du bilan thermique. Ce module reçoit donc le
dictionnaire `bounds` que les endpoints servent déjà à la page
(`tb_building_get.bounds()` + `weather.bounds()`) : **une seule source de
vérité**, et un module d'agent qui se teste sans base ni géométrie. Une borne
absente retombe sur un repli explicite, et la cible reste proposable.

**Pourquoi une cible dont l'espace ne se ferme pas est RETIRÉE.** Un
identifiant de paroi ou un type de sol se recopient d'une liste ; sans cette
liste, l'énumération du schéma ne peut rien fermer et le modèle peut inventer
un identifiant qui n'existe pas. Mieux vaut ne pas proposer la cible que la
proposer sans garde-fou — c'est le même choix que `display.agent`.
"""

#: Modes de ventilation (`building_config.DEFAULT_PARAMS['ventilation']`).
VENTILATION_MODES = ('rate', 'flow')

#: Cibles mappables, dans l'ordre de lecture de la page. Les clés sont celles
#: de `parc.MAPPABLE_TARGETS` ; l'endpoint vérifie qu'aucune n'a divergé.
#:
#: `kind` vaut 'number' (bornes), 'enum' (valeurs fermées) ou 'model'
#: (identifiant du catalogue des parois, vitré ou opaque).
TARGETS = {
    'glazing_pct': {
        'label': "Vitrage (%)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'glazing_pct_max', 'max': 100.0,
        'sense': (
            "Part de la surface de CHAQUE façade exposée qui est vitrée, en pourcentage. "
            "Jusqu'à 60 % les baies sont des fenêtres types réparties une rangée par étage ; "
            "au-delà c'est une trame de façade rideau. Un mur mitoyen ne reçoit jamais de baie. "
            "C'est le paramètre le plus sensible du modèle : il fait les apports solaires ET "
            "les déperditions, un vitrage isolant beaucoup moins qu'un mur."
        ),
    },
    'protected_pct': {
        'label': "Vitrage protégé (%)",
        'kind': 'number',
        'min': 0.0, 'max': 100.0,
        'sense': (
            "Part du vitrage qui ne reçoit PAS le rayonnement solaire direct, parce qu'une "
            "protection fixe l'arrête (brise-soleil, casquette, store permanent). Le diffus "
            "reste entier. 0 signifie aucune protection, 100 un vitrage entièrement masqué du "
            "direct. Ce n'est ni un facteur solaire de vitrage, ni un volet manœuvrable."
        ),
    },
    'glazing_model_id': {
        'label': "Type de vitrage",
        'kind': 'model', 'glazing': True,
        'sense': (
            "Identifiant du modèle de paroi VITRÉE au catalogue (composition de couches : "
            "simple, double, triple, avec ou sans couche peu émissive). Il porte la physique du "
            "vitrage ; tu ne le choisis que parmi les identifiants fournis."
        ),
    },
    'wall_model_id': {
        'label': "Modèle de murs",
        'kind': 'model', 'glazing': False,
        'sense': (
            "Identifiant du modèle de paroi OPAQUE au catalogue, appliqué aux murs extérieurs "
            "(et aux appendices). Il porte les couches, donc l'isolation et l'inertie. "
            "L'année de construction, le mode constructif ou une rénovation connue sont les "
            "indices habituels — mais c'est le catalogue qui nomme ce qui existe."
        ),
    },
    'roof_model_id': {
        'label': "Modèle de toiture",
        'kind': 'model', 'glazing': False,
        'sense': "Identifiant du modèle de paroi opaque appliqué à la toiture.",
    },
    'floor_model_id': {
        'label': "Modèle de plancher bas",
        'kind': 'model', 'glazing': False,
        'sense': (
            "Identifiant du modèle de paroi opaque appliqué au plancher bas, celui qui touche "
            "le sol ou le vide sanitaire."
        ),
    },
    'ventilation.mode': {
        'label': "Ventilation — mode",
        'kind': 'enum', 'values': VENTILATION_MODES,
        'sense': (
            "Comment la ventilation est décrite : « rate » par un taux de renouvellement "
            "d'air en volumes par heure, « flow » par un débit en m³/h. Le mode choisi décide "
            "lequel des deux autres champs est lu — mapper un débit sans mettre le mode à "
            "« flow » n'a aucun effet."
        ),
    },
    'ventilation.rate_vol_h': {
        'label': "Ventilation — taux (vol/h)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'vent_rate_max_vol_h', 'max': 10.0,
        'sense': (
            "Renouvellement d'air en volumes du bâtiment par heure. Lu seulement en mode "
            "« rate ». Ordre de grandeur : quelques dixièmes pour un bâtiment fermé, plus pour "
            "un local très ventilé. Comprend infiltrations et ventilation mécanique confondues : "
            "le modèle n'a qu'une zone."
        ),
    },
    'ventilation.flow_m3h': {
        'label': "Ventilation — débit (m³/h)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'vent_flow_max_m3h', 'max': 1000000.0,
        'sense': "Débit d'air neuf en m³/h. Lu seulement en mode « flow ».",
    },
    'ventilation.heat_recovery': {
        'label': "Ventilation — récupération",
        'kind': 'number',
        'min': 0.0, 'max_key': 'heat_recovery_max', 'max': 0.95,
        'sense': (
            "Rendement de récupération de chaleur sur l'air extrait, entre 0 et 0,95 — une "
            "FRACTION, pas un pourcentage. 0 : aucune récupération (ventilation simple flux ou "
            "naturelle). Une double flux avec échangeur se situe vers 0,7 à 0,85."
        ),
    },
    'c_vol_j_m3k': {
        'label': "Capacité volumique (J/(m³·K))",
        'kind': 'number',
        'min_key': 'c_vol_min', 'min': 1000.0, 'max_key': 'c_vol_max', 'max': 100000.0,
        'sense': (
            "Capacité thermique volumique de l'air intérieur ET de ce qu'il échange vite "
            "(mobilier, cloisons légères), en J/(m³·K). L'air seul vaut environ 1 200, qui est "
            "le défaut. Ce n'est PAS l'inertie des parois : celle-là est portée par leurs "
            "couches, dans le catalogue. Monter cette valeur lisse les pointes de température."
        ),
    },
    'internal_gains_w_m2': {
        'label': "Apports internes (W/m²)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'gains_max_w_m2', 'max': 50.0,
        'sense': (
            "Chaleur dégagée en permanence à l'intérieur par les occupants, l'éclairage et les "
            "équipements, en W par m² de surface de référence. Constant à toute heure : le "
            "modèle n'a pas d'horaire d'occupation. Une école et un gymnase n'ont pas la même "
            "densité d'occupation, c'est le sens de cette cible."
        ),
    },
    'reference_area_m2': {
        'label': "Surface de référence (m²)",
        'kind': 'number',
        'min': 0.01, 'max_key': 'reference_area_max_m2', 'max': 1000000.0,
        'sense': (
            "Surface qui sert de dénominateur aux ratios (kWh/m²) et de base aux apports "
            "internes, en m². Si elle n'est pas renseignée, elle est ESTIMÉE par emprise × "
            "niveaux : ne la mappe que depuis une surface du parc dont tu es sûr qu'elle "
            "désigne la même chose, jamais depuis une surface de parcelle ou de terrain."
        ),
    },
    'max_edge_m': {
        'label': "Maille maximale (m)",
        'kind': 'number',
        'min_key': 'max_edge_min_m', 'min': 0.5, 'max_key': 'max_edge_max_m', 'max': 50.0,
        'sense': (
            "Longueur maximale du côté d'un triangle du maillage, en mètres. Réglage de "
            "PRÉCISION DE CALCUL, pas une donnée du bâtiment : plus fin veut dire plus juste et "
            "plus lent, et un maillage trop fin fait refuser le calcul au plafond de triangles. "
            "Ne le mappe sur un input que si cet input décrit la taille du bâtiment."
        ),
    },
    'heating_setpoint_c': {
        'label': "Consigne de chaud (°C)",
        'kind': 'number',
        'min_key': 'heating_min_c', 'min': 5.0, 'max_key': 'heating_max_c', 'max': 30.0,
        'sense': (
            "Température d'air en dessous de laquelle le besoin de chauffage est compté, en °C. "
            "Elle doit rester INFÉRIEURE à la consigne de froid. Un local peu chauffé (entrepôt, "
            "gymnase) et un local tertiaire n'ont pas la même consigne."
        ),
    },
    'cooling_setpoint_c': {
        'label': "Consigne de froid (°C)",
        'kind': 'number',
        'min_key': 'cooling_min_c', 'min': 15.0, 'max_key': 'cooling_max_c', 'max': 40.0,
        'sense': (
            "Température d'air au-dessus de laquelle le besoin de refroidissement est compté, "
            "en °C. Elle doit rester SUPÉRIEURE à la consigne de chaud. Elle ne dit pas que le "
            "bâtiment est climatisé : le calcul rend un besoin, pas une installation."
        ),
    },
    'soil_type': {
        'label': "Type de sol",
        'kind': 'enum', 'values_key': 'soil_types',
        'sense': (
            "Nature du terrain sous le bâtiment, prise dans un catalogue fermé : elle fixe la "
            "conductivité du sol, donc les déperditions par le plancher bas. À recopier parmi "
            "les identifiants fournis."
        ),
    },
    'ground_coupling': {
        'label': "Couplage du plancher bas",
        'kind': 'enum', 'values_key': 'ground_couplings',
        'sense': (
            "Comment le plancher bas touche le terrain : « terre_plein » (dalle sur terre-plein, "
            "méthode ISO) ou « vide_sanitaire » (espace ventilé sous le plancher). Le choix "
            "change le modèle de déperdition, et « vide_sanitaire » rend utiles la hauteur du "
            "vide et sa ventilation."
        ),
    },
    'crawl_height_m': {
        'label': "Hauteur du vide sanitaire (m)",
        'kind': 'number',
        'min_key': 'crawl_height_min_m', 'min': 0.2,
        'max_key': 'crawl_height_max_m', 'max': 2.0,
        'sense': (
            "Hauteur libre du vide sanitaire, en mètres. N'a de sens que si le couplage du "
            "plancher est « vide_sanitaire »."
        ),
    },
    'crawl_vent_vol_h': {
        'label': "Ventilation du vide sanitaire (vol/h)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'crawl_vent_max_vol_h', 'max': 20.0,
        'sense': (
            "Renouvellement d'air du vide sanitaire, en volumes par heure. Plus il est ventilé, "
            "plus le vide est proche de la température extérieure. N'a de sens qu'avec un vide "
            "sanitaire."
        ),
    },
    'crawl_wall_model_id': {
        'label': "Modèle du mur du vide sanitaire",
        'kind': 'model', 'glazing': False,
        'sense': (
            "Identifiant du modèle de paroi opaque des murs périphériques du vide sanitaire. "
            "N'a de sens qu'avec un vide sanitaire."
        ),
    },
    'buried_depth_m': {
        'label': "Profondeur enterrée (m)",
        'kind': 'number',
        'min': 0.0, 'max_key': 'buried_max_m', 'max': 10.0,
        'sense': (
            "Hauteur de mur enterrée, en mètres, comptée depuis le pied du bâtiment et "
            "appliquée à TOUTES les façades. Aucune baie n'est posée sous cette cote, et le "
            "taux de vitrage se cherche sur la surface restante. 0 : rien d'enterré. Un "
            "bâtiment entièrement enterré est refusé."
        ),
    },
}


def _number_bound(spec, key, bounds, default_key):
    """Borne d'une cible numérique : celle que le serveur applique vraiment
    (`bounds`), sinon le repli déclaré ici. Jamais une valeur inventée."""
    name = spec.get(key)
    if name and isinstance(bounds, dict):
        value = bounds.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return float(spec[default_key])


def _enum_values(spec, bounds):
    """Valeurs admises d'une cible à liste fermée, ou None si on ne peut pas
    les établir — la cible est alors retirée, jamais proposée ouverte."""
    if 'values' in spec:
        return [str(v) for v in spec['values']]
    raw = (bounds or {}).get(spec.get('values_key'))
    if not isinstance(raw, (list, tuple)) or not raw:
        return None
    out = []
    for item in raw:
        if isinstance(item, dict):
            key = item.get('id')
            if key is None:
                return None
            out.append(str(key))
        elif isinstance(item, str):
            out.append(item)
        else:
            return None
    return out or None


def _enum_labels(spec, bounds):
    """Libellés des valeurs d'une liste fermée, pour le prompt — « argile »
    plutôt que « clay ». {} quand le catalogue n'en porte pas."""
    raw = (bounds or {}).get(spec.get('values_key'))
    if not isinstance(raw, (list, tuple)):
        return {}
    return {str(i['id']): str(i.get('label') or i['id'])
            for i in raw if isinstance(i, dict) and i.get('id') is not None}


def _model_ids(spec, walls):
    """Identifiants du catalogue des parois pour cette cible (vitrées ou
    opaques), ou None si le catalogue manque."""
    if not isinstance(walls, dict) or not walls:
        return None
    wanted = bool(spec.get('glazing'))
    ids = sorted(int(i) for i, row in walls.items()
                 if bool((row or {}).get('is_glazing')) is wanted)
    return ids or None


def resolve(bounds=None, walls=None, only=None):
    """Cibles proposables à l'agent, avec leur espace de valeurs **fermé**.

    `bounds` : les bornes servies par les endpoints (`tb_building_get.bounds()`
    et `weather.bounds()` réunis). `walls` : le catalogue des parois
    ({id: {'name', 'is_glazing'}}). `only` : restriction à un sous-ensemble de
    noms de cibles (ce que `parc.MAPPABLE_TARGETS` admet réellement).

    Rend {cible: {'label', 'sense', 'kind', …}} : pour 'number' `min` et `max`,
    pour 'enum' `values` (et `labels`), pour 'model' `ids` et `names`. Une
    cible dont l'espace ne se ferme pas est **absente** du résultat.
    """
    keep = None if only is None else {str(t) for t in only}
    out = {}
    for target, spec in TARGETS.items():
        if keep is not None and target not in keep:
            continue
        resolved = {'label': spec['label'], 'sense': spec['sense'], 'kind': spec['kind']}
        if spec['kind'] == 'number':
            lo = _number_bound(spec, 'min_key', bounds, 'min')
            hi = _number_bound(spec, 'max_key', bounds, 'max')
            if hi <= lo:
                continue
            resolved['min'], resolved['max'] = lo, hi
        elif spec['kind'] == 'enum':
            values = _enum_values(spec, bounds)
            if not values:
                continue
            resolved['values'] = values
            resolved['labels'] = _enum_labels(spec, bounds)
        else:
            ids = _model_ids(spec, walls)
            if not ids:
                continue
            resolved['ids'] = ids
            resolved['names'] = {i: str((walls[i] or {}).get('name') or i)
                                 for i in ids if i in walls}
        out[target] = resolved
    return out


def missing_senses(mappable):
    """Cibles que le serveur accepte mais dont ce catalogue ne dit pas le sens.

    Ce n'est pas une erreur : la cible reste mappable à la main, l'agent ne la
    propose simplement pas. Mais c'est à DIRE, sinon une cible ajoutée au
    pipeline sans son sens disparaîtrait de l'agent sans que personne le voie.
    """
    return sorted({str(t) for t in (mappable or ())} - set(TARGETS))
