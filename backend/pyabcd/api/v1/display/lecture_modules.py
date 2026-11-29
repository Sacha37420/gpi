"""Ce que contient chaque bloc de module, et rien de plus.

Module **pur** : ni Django, ni base, ni requête. Il reçoit des données déjà
lues — lignes de table, charges utiles des modules métier — et rend la forme
exacte que l'endpoint transmet. `capacites` dit *quels* blocs sont ouverts ;
ce module dit *ce qu'il y a dedans*.

**Pourquoi tailler, plutôt que faire passer tel quel.** Les modules métier ont
déjà des fonctions de description complètes : `calculation.describe_results`,
`weather.describe_weather`, `services.describe_environment`. Les rendre à
l'identique serait un gain de lignes et une perte de contrôle, pour deux
raisons :

1. **Elles en disent plus que le bloc ne demande.** `describe_results` porte un
   `params` qui décrit le solveur — maillage, nœuds, consignes intérieures,
   grille du sol, seuils. Un membre du groupe qui voit un flux par paroi n'a
   pas à recevoir le réglage du pas de grille : le bloc ouvre une **grandeur**,
   pas le dossier de calcul. Tailler est la seule façon de rendre cette limite
   vérifiable, et un test peut alors nommer la clé qui ne doit pas sortir.
2. **Elles parlent la langue du solveur, pas celle du parc.** Les
   degrés-heures sont stockés imbriqués
   (`indicators['degree_hours']['26']['total_ch']`) et le catalogue les nomme
   `dh_26`. C'est ici que l'aplatissement a lieu, une fois, pour que le
   template, la colonne du parc et l'export disent le même mot.

**Le `-1` du contrôle qualité.** C'est la question à laquelle `_valeurs_par_batiment`
répond, et elle mérite d'être posée en clair. Un bâtiment dont les capteurs
échouent au contrôle qualité **sur les années de sa propre analyse** n'a pas un
gain nul : il n'a pas de gain lisible. Le compter zéro tirerait la moyenne du
parc vers le bas ; l'écarter en silence laisserait croire que le parc est plus
petit qu'il n'est. La plateforme a déjà une convention pour cela — `-1` vaut
« incomplet », et les statistiques le comptent à part
(`stats_get_data.categories.incomplets`) sans le faire entrer dans les
quartiles. Ce module la reprend telle quelle. Le `-1` **ne touche jamais le
parc** : il vit dans la réponse de l'endpoint, le temps d'un affichage, et
disparaît avec elle. Rien n'est écrit, aucune colonne n'est modifiée.
"""

# ── Quelles vérifications gardent quel usage ─────────────────────────────────
#
# Le contrôle qualité produit dix vérifications, mais toutes ne gardent pas
# tous les usages : un trou dans la période chaude ne dit rien d'un gain de
# chauffage, et une consommation par m² hors bornes ne dit rien d'un
# degré-heure. Les deux entrées de degrés-heures sont le **miroir** de
# `rp_degree_hours._QUALITY_CHECKS` ; `coherence_des_checks()` le vérifie, et un
# test échoue si les deux fichiers divergent. Sans ce contrôle, un ajout de
# vérification côté module laisserait le récapitulatif du tableau de bord
# décrire un contrôle qui n'est plus celui qui s'applique.

USAGE_GAINS = "gains"
USAGE_DH_CHAUFFAGE = "dh_heating"
USAGE_DH_REFROIDISSEMENT = "dh_cooling"

CHECKS_PAR_USAGE = {
    # Une analyse de performance ajuste un modèle sur des consommations : ce
    # sont les quatre vérifications qui portent sur elles.
    USAGE_GAINS: (
        "electricity_monthly_coverage",
        "heating_or_dju_check",
        "consumption_per_m2",
        "monthly_nonneg",
    ),
    USAGE_DH_CHAUFFAGE: ("data_duration_days_cold", "max_gap_hours_cold"),
    USAGE_DH_REFROIDISSEMENT: ("data_duration_days_hot", "max_gap_hours_hot"),
}

#: Valeur qui dit « cette grandeur n'est pas lisible pour ce bâtiment ».
#: Convention de la plateforme, pas une invention de ce module : voir
#: `stats_get_data._query_param_stats`, qui l'exclut des quartiles et la compte
#: dans `categories.incomplets`.
INCOMPLET = -1


#: Les quatre grandeurs d'une distribution de gains, et les trois statistiques
#: d'une distribution de degrés-heures. **Déclarées ici et consommées par
#: l'endpoint**, pour qu'un test puisse vérifier qu'elles couvrent ce que le
#: schéma propose. Sans ce verrou, un élément réglé sur `gain_pct` ou sur la
#: statistique `moy` afficherait un graphique vide, sans erreur et sans message
#: pour dire pourquoi — c'est exactement l'écart qui existait avant.
GRANDEURS_GAINS = ("gain_kwh", "gain_pct", "conso_mesuree_kwh", "conso_theorique_kwh")

STATS_DH = ("min", "moy", "max")


def statistique_dh(nom, sommes):
    """Une des trois statistiques de degrés-heures sur les sondes d'un bâtiment.

    Jamais leur somme : additionner les degrés-heures de deux pièces ne décrit
    rien. `min` est la sonde la moins sollicitée, `max` la plus, `moy` leur
    moyenne — les trois règles du catalogue (`transversalite.catalogue.STATS_DH`).
    """
    if not sommes:
        return None
    if nom == "min":
        return round(min(sommes), 3)
    if nom == "max":
        return round(max(sommes), 3)
    if nom == "moy":
        return round(sum(sommes) / len(sommes), 3)
    raise ValueError(f"statistique de degrés-heures inconnue : {nom!r}")


def coherence_avec_le_schema():
    """Les écarts entre ce que l'endpoint calcule et ce que le schéma propose.

    Rendu plutôt que levé, pour qu'un test le nomme. Vide = tout réglage légal
    d'un élément de module trouve des données dans la réponse. C'est le contrôle
    qui manquait : un schéma peut proposer un réglage que personne ne sert, et
    rien dans le code ne s'en plaint.
    """
    from . import schemas

    ecarts = []
    for ici, la_bas, quoi in (
        (GRANDEURS_GAINS, schemas.GRANDEURS_GAINS_PR, "grandeurs de gains"),
        (STATS_DH, schemas.STATS_DH_PR, "statistiques de degrés-heures"),
    ):
        manquants = sorted(set(la_bas) - set(ici))
        if manquants:
            ecarts.append(f"{quoi} proposées par le schéma et non calculées : {manquants}")
        en_trop = sorted(set(ici) - set(la_bas))
        if en_trop:
            ecarts.append(f"{quoi} calculées et non proposées : {en_trop}")
    return ecarts


def coherence_des_checks():
    """Les écarts entre `CHECKS_PAR_USAGE` et le module qui applique le filtre.

    Rendu plutôt que levé, pour qu'un test le nomme. Vide = les deux fichiers
    sont d'accord. L'import est différé : ce module est pur, et le charger ne
    doit pas tirer Django.
    """
    try:
        from ..endpoints.real_performances.rp_degree_hours import _QUALITY_CHECKS
    except Exception as erreur:  # pragma: no cover - dépend de l'environnement
        return [f"module des degrés-heures illisible : {erreur}"]

    ecarts = []
    attendus = {
        "heating": set(CHECKS_PAR_USAGE[USAGE_DH_CHAUFFAGE]),
        "cooling": set(CHECKS_PAR_USAGE[USAGE_DH_REFROIDISSEMENT]),
    }
    for mode, checks in attendus.items():
        a_eux = set(_QUALITY_CHECKS.get(mode, ()))
        if checks != a_eux:
            ecarts.append(
                f"degrés-heures « {mode} » : ici {sorted(checks)}, "
                f"dans rp_degree_hours {sorted(a_eux)}"
            )
    return ecarts


# ── Le contrôle qualité, lu par compteur et par année ────────────────────────


def echecs_par_compteur(lignes_qualite, verifications=None):
    """`{meter_id: {annee: [verification en échec, ...]}}`.

    `lignes_qualite` : les lignes de `{g}quality_results`, telles que
    `rp_quality_results_get` les lit (`meter_id`, `year`, `check_name`,
    `is_valid`). `verifications` restreint aux vérifications d'un usage ;
    `None` les prend toutes.

    Une ligne valide n'est pas enregistrée : ce dictionnaire ne porte que des
    échecs, et l'absence d'un compteur veut dire « aucun échec connu », ce qui
    n'est **pas** la même chose que « testé et bon ». La différence est portée
    par `compteurs_testes`, pas par celui-ci.
    """
    retenues = set(verifications) if verifications is not None else None
    echecs = {}
    for ligne in lignes_qualite:
        if not isinstance(ligne, dict):
            continue
        check = ligne.get("check_name")
        if retenues is not None and check not in retenues:
            continue
        if ligne.get("is_valid"):
            continue
        meter_id = ligne.get("meter_id")
        annee = ligne.get("year")
        if meter_id is None or annee is None:
            continue
        echecs.setdefault(meter_id, {}).setdefault(int(annee), []).append(check)
    return echecs


def compteurs_testes(lignes_qualite, verifications=None):
    """`{meter_id: {annee, ...}}` — ce qui a été **testé**, échec ou non.

    Indispensable pour distinguer « passe le contrôle » de « n'a jamais été
    contrôlé ». Les deux sont lisibles sur un parc réel, et les confondre
    gonfle le fiable d'exactement les bâtiments dont on ne sait rien.
    """
    retenues = set(verifications) if verifications is not None else None
    testes = {}
    for ligne in lignes_qualite:
        if not isinstance(ligne, dict):
            continue
        if retenues is not None and ligne.get("check_name") not in retenues:
            continue
        meter_id = ligne.get("meter_id")
        annee = ligne.get("year")
        if meter_id is None or annee is None:
            continue
        testes.setdefault(meter_id, set()).add(int(annee))
    return testes


def passe_le_controle(meter_id, annees, echecs, testes):
    """Ce compteur passe-t-il le contrôle sur **ces** années ?

    Rend `True` (passe), `False` (échoue) ou `None` (jamais testé sur ces
    années). Trois états et non deux : c'est la distinction qui permet au
    récapitulatif de dire « il reste tant de fiable » sans compter dans le
    fiable ce qui n'a pas été regardé.

    Même règle que `rp_degree_hours._filter_by_quality` : un seul échec sur une
    seule des années suffit à écarter le compteur. Un modèle ajusté sur 2021 et
    appliqué à 2023 est faux si l'un des deux est mauvais.
    """
    annees = {int(a) for a in annees}
    if not annees:
        return None
    par_annee = echecs.get(meter_id, {})
    if any(par_annee.get(annee) for annee in annees):
        return False
    vues = testes.get(meter_id, set())
    if not (annees & vues):
        return None
    return True


# ── Récapitulatif du contrôle qualité, à l'échelle du parc ───────────────────


def recap_dqc(lignes_qualite, bat_par_compteur, bat_ids):
    """Le récapitulatif demandé : combien d'échecs à chaque étape, et ce qu'il
    reste de fiable.

    `bat_par_compteur` : `{meter_id: bat_id}`. `bat_ids` : la population du
    filtre final — seule population admise (voir
    `schemas.POPULATION_FILTRE_FINAL`).

    Chaque étape rend **trois** nombres et non un seul : testés, en échec, et
    bâtiments touchés. Un compteur en échec et un bâtiment en échec ne se
    comptent pas pareil — un bâtiment à six compteurs dont un échoue compte une
    fois dans « bâtiments touchés » et une fois sur six dans « compteurs en
    échec ». Donner le seul taux de compteurs laisserait croire qu'un parc est
    sain alors que ses bâtiments sont tous entamés.
    """
    population = {int(b) for b in bat_ids}
    compteurs = {
        meter_id: bat_id
        for meter_id, bat_id in bat_par_compteur.items()
        if bat_id is not None and int(bat_id) in population
    }
    lignes = [
        ligne for ligne in lignes_qualite
        if isinstance(ligne, dict) and ligne.get("meter_id") in compteurs
    ]

    etapes = []
    for usage, verifications in CHECKS_PAR_USAGE.items():
        for verification in verifications:
            du_check = [ligne for ligne in lignes if ligne.get("check_name") == verification]
            testes = {ligne["meter_id"] for ligne in du_check if ligne.get("meter_id") is not None}
            en_echec = {
                ligne["meter_id"] for ligne in du_check
                if ligne.get("meter_id") is not None and not ligne.get("is_valid")
            }
            etapes.append({
                "verification": verification,
                "usage": usage,
                "compteurs_testes": len(testes),
                "compteurs_en_echec": len(en_echec),
                "batiments_en_echec": len({compteurs[m] for m in en_echec}),
            })

    # Ce qu'il reste de fiable, usage par usage : un bâtiment est fiable pour un
    # usage si au moins un de ses compteurs passe toutes les vérifications de
    # cet usage, sur au moins une année. « Au moins un compteur » et non
    # « tous » : un bâtiment porte souvent un compteur de gaz impeccable et un
    # sous-compteur d'éclairage douteux, et le second n'interdit pas de lire le
    # premier.
    fiable = {}
    for usage, verifications in CHECKS_PAR_USAGE.items():
        echecs = echecs_par_compteur(lignes, verifications)
        vus = compteurs_testes(lignes, verifications)
        bons, mauvais, inconnus = set(), set(), set()
        for meter_id, bat_id in compteurs.items():
            annees = vus.get(meter_id, set())
            verdict = passe_le_controle(meter_id, annees, echecs, vus)
            if verdict is True:
                bons.add(int(bat_id))
            elif verdict is False:
                mauvais.add(int(bat_id))
            else:
                inconnus.add(int(bat_id))
        fiable[usage] = {
            "batiments_fiables": len(bons),
            "batiments_en_echec": len(mauvais - bons),
            "batiments_non_testes": len(inconnus - bons - mauvais),
        }

    return {
        "population": {
            "batiments": len(population),
            "batiments_avec_compteur": len({int(b) for b in compteurs.values()}),
            "compteurs": len(compteurs),
        },
        "etapes": etapes,
        "fiable": fiable,
    }


# ── Distributions recoupées par le contrôle qualité ──────────────────────────


def valeurs_par_batiment(valeurs, annees_par_batiment, echecs, testes,
                         exclure_dqc_invalide=True):
    """`{bat_id: valeur}`, où une valeur non lisible vaut `INCOMPLET` (-1).

    `valeurs` : `{bat_id: nombre}` — la grandeur déjà agrégée par bâtiment.
    `annees_par_batiment` : `{bat_id: {(meter_id, annee), ...}}` — les couples
    compteur/année sur lesquels la valeur de ce bâtiment repose. C'est ce qui
    rend la réponse exacte : le contrôle est évalué **sur les périodes de
    l'analyse de ce bâtiment-là**, pas sur un calendrier commun.

    `exclure_dqc_invalide=False` rend les valeurs telles quelles : l'option
    existe parce qu'un administrateur peut vouloir voir le parc avant
    recoupement, et le gardien avertit quand elle est absente du template.
    """
    sortie = {}
    for bat_id, valeur in valeurs.items():
        bat_id = int(bat_id)
        if not exclure_dqc_invalide:
            sortie[bat_id] = valeur
            continue
        couples = annees_par_batiment.get(bat_id) or set()
        par_compteur = {}
        for meter_id, annee in couples:
            par_compteur.setdefault(meter_id, set()).add(int(annee))
        if not par_compteur:
            sortie[bat_id] = INCOMPLET
            continue
        verdicts = [
            passe_le_controle(meter_id, annees, echecs, testes)
            for meter_id, annees in par_compteur.items()
        ]
        # Un seul compteur en échec suffit : la valeur du bâtiment est la somme
        # de ses compteurs, et une somme dont un terme est faux est fausse.
        # Un compteur jamais testé rend aussi la somme illisible — on ne peut
        # pas affirmer fiable ce qu'on n'a pas regardé.
        sortie[bat_id] = valeur if all(v is True for v in verdicts) else INCOMPLET
    return sortie


def distribution(valeurs, bins=20):
    """Les bins d'un histogramme, et les comptes qui vont avec.

    Même forme que `stats_get_distrib` — `bin_start`, `bin_end`, un compte —
    pour que le même composant de graphique lise les deux sans adaptateur. Mais
    le calcul est fait ici, en Python, parce que ces grandeurs ne sont **pas**
    des colonnes du parc : il n'y a pas de table sur laquelle lancer
    `WIDTH_BUCKET`.

    Les `-1` sont comptés à part et n'entrent dans aucun bin, ni dans les
    quartiles : c'est la règle de `stats_get_data`, reprise ici pour que les
    deux chemins ne racontent pas deux parcs différents.
    """
    bins = max(2, min(int(bins), 200))
    nombres = [float(v) for v in valeurs if isinstance(v, (int, float))]
    incomplets = sum(1 for v in nombres if v == INCOMPLET)
    retenues = sorted(v for v in nombres if v != INCOMPLET)

    resume = {
        "count": len(nombres),
        "valid_count": len(retenues),
        "incomplets": incomplets,
    }
    if not retenues:
        return {"bins": [], "range": {"min": 0, "max": 0}, **resume,
                "min": None, "max": None, "mean": None,
                "median": None, "q1": None, "q3": None}

    bas, haut = retenues[0], retenues[-1]
    if bas >= haut:
        haut = bas + 1.0
    largeur = (haut - bas) / bins
    comptes = [0] * bins
    for valeur in retenues:
        index = min(int((valeur - bas) / largeur), bins - 1)
        comptes[index] += 1

    return {
        "bins": [
            {"bin_start": round(bas + i * largeur, 6),
             "bin_end": round(bas + (i + 1) * largeur, 6),
             "count": comptes[i]}
            for i in range(bins)
        ],
        "range": {"min": bas, "max": haut},
        **resume,
        "min": bas,
        "max": haut,
        "mean": round(sum(retenues) / len(retenues), 6),
        "median": _quantile(retenues, 0.5),
        "q1": _quantile(retenues, 0.25),
        "q3": _quantile(retenues, 0.75),
    }


def _quantile(triees, fraction):
    """Interpolation linéaire, comme `PERCENTILE_CONT` de PostgreSQL.

    Reprendre sa convention et non celle de `statistics.quantiles` est
    volontaire : une boîte à moustaches du parc et une boîte à moustaches d'un
    bloc de module s'affichent côte à côte, et deux définitions de quartile
    donneraient deux boîtes différentes sur les mêmes bâtiments.
    """
    if not triees:
        return None
    if len(triees) == 1:
        return triees[0]
    position = fraction * (len(triees) - 1)
    bas = int(position)
    haut = min(bas + 1, len(triees) - 1)
    reste = position - bas
    return round(triees[bas] + (triees[haut] - triees[bas]) * reste, 6)


# ── Bilan thermique : ce qui sort d'un résultat, et ce qui n'en sort pas ─────

#: Les clés de `ThermalResult.indicators` reprises telles quelles. `balance_a`,
#: `balance_b`, `degree_hours` et `solar_transmitted_by_facade_kwh` n'y sont
#: pas : les trois premières sont traitées à part, la dernière décrit une
#: protection solaire par façade, qui relève de la page du module et non d'une
#: fiche.
INDICATEURS_REPRIS = (
    "heating_kwh",
    "cooling_kwh",
    "heating_kwh_m2",
    "cooling_kwh_m2",
    "heating_kwh_b",
    "reference_area_m2",
    "reference_area_estimated",
    "t_air_max_a_c",
    "t_air_max_b_c",
)


def besoins(payload):
    """Le bloc `bt.besoins` : indicateurs aplatis, bilan par poste, péremption.

    `payload` : ce que rend `calculation.describe_results(study)`, ou `None`
    quand aucun calcul n'a abouti — cas courant, pas une erreur : un parc a
    toujours des bâtiments sans étude.

    Les degrés-heures sont **aplatis** sous les noms du catalogue (`dh_26`,
    `dh_28`) : voir l'en-tête de ce fichier et `schemas.INDICATEURS_BT`.
    """
    if not isinstance(payload, dict):
        return None
    indicateurs_bruts = payload.get("indicators") or {}
    indicateurs = {
        cle: indicateurs_bruts.get(cle)
        for cle in INDICATEURS_REPRIS
        if cle in indicateurs_bruts
    }
    for seuil, mesure in (indicateurs_bruts.get("degree_hours") or {}).items():
        if isinstance(mesure, dict) and "total_ch" in mesure:
            indicateurs[f"dh_{seuil}"] = mesure["total_ch"]
    return {
        "indicateurs": indicateurs,
        "bilan": payload.get("balance"),
        "computed_at": payload.get("computed_at"),
        "perime": bool(payload.get("stale")),
        "motifs_peremption": payload.get("stale_reasons") or [],
        "avertissements": payload.get("warnings") or [],
    }


def flux(payload):
    """Le bloc `bt.flux` : les deux saisons, leur échelle et le maillage.

    Les deux saisons et non celle que l'élément demande : le maillage est la
    part lourde et il est commun, si bien que rendre l'hiver seul ne
    diviserait pas le poids par deux. En échange, un élément réglé sur la
    bascule n'a pas besoin d'un second appel.

    `params` du résultat n'est pas repris : ce bloc ouvre un flux, pas le
    réglage du solveur qui l'a produit.
    """
    if not isinstance(payload, dict):
        return None
    brut = payload.get("flux")
    if not isinstance(brut, dict):
        return None
    return {
        "unit": brut.get("unit"),
        "winter": brut.get("winter"),
        "summer": brut.get("summer"),
        "adiabatic": brut.get("adiabatic"),
        "appendage": brut.get("appendage"),
        "area_m2": brut.get("area_m2"),
        "mesh": brut.get("mesh"),
        "perime": bool(payload.get("stale")),
    }


def sol(payload):
    """Le bloc `bt.sol` : la colonne de sol et sa convergence.

    Lu sur `params['ground']`, la seule clé de `params` qu'un bloc ouvre — et
    elle est ouverte parce que c'est **le** résultat de la température du sol :
    il n'existe nulle part ailleurs.
    """
    if not isinstance(payload, dict):
        return None
    ground = (payload.get("params") or {}).get("ground")
    if not isinstance(ground, dict):
        return None
    return {"ground": ground, "perime": bool(payload.get("stale"))}


def meteo(info):
    """Le bloc `bt.meteo` : le résumé et les trois courbes journalières.

    `info` : `ThermalWeather.fetch_info`. La **série horaire** n'en sort
    jamais — 8 760 points par bâtiment, dont une fiche ne fait rien, et que
    `describe_weather` ne rend déjà pas.
    """
    if not isinstance(info, dict):
        return None
    daily = info.get("daily") or {}
    return {
        "summary": info.get("summary"),
        "daily": {cle: daily.get(cle) for cle in ("dates", "t_min", "t_mean", "t_max")
                  if cle in daily},
        "source": info.get("source"),
        "source_label": info.get("source_label"),
        "fetched_at": info.get("fetched_at"),
        "avertissements": info.get("warnings") or [],
    }


def meteo_du_parc(resumes, bins=20):
    """Le bloc `parc.bt.meteo` : la distribution de chaque grandeur du résumé.

    `resumes` : `[{bat_id, summary}, ...]` — un résumé par bâtiment calculé.
    Les grandeurs sont celles de `schemas.GRANDEURS_METEO_BT`.

    Aucun recoupement par le contrôle qualité ici : ce contrôle porte sur des
    capteurs de performance réelle, et une série météo n'en vient pas. Un
    bâtiment sans série n'est pas compté `-1`, il est simplement absent — et le
    nombre de bâtiments sans série est rendu, pour que la page puisse le dire
    plutôt que de laisser croire que le parc entier est décrit.
    """
    grandeurs = ("t_mean_c", "t_min_c", "t_max_c", "ghi_kwh_m2", "days")
    par_grandeur = {grandeur: [] for grandeur in grandeurs}
    avec_serie = 0
    for entree in resumes:
        resume = (entree or {}).get("summary")
        if not isinstance(resume, dict):
            continue
        avec_serie += 1
        for grandeur in grandeurs:
            valeur = resume.get(grandeur)
            if isinstance(valeur, (int, float)):
                par_grandeur[grandeur].append(valeur)
    return {
        "population": {"batiments": len(resumes), "batiments_avec_serie": avec_serie},
        "distributions": {
            grandeur: distribution(valeurs, bins)
            for grandeur, valeurs in par_grandeur.items()
        },
    }


# ── Performance réelle : relevés ─────────────────────────────────────────────


def totaux_mensuels(lignes):
    """`[{meter_id, year, month, value}]` — les relevés agrégés par mois.

    C'est l'enveloppe rendue quand aucun élément ne demande le brut. Une fiche
    montre une courbe de douze points par an ; transmettre le pas de dix
    minutes pour la tracer, c'est transmettre cinquante mille points pour en
    dessiner douze.
    """
    totaux = {}
    for ligne in lignes:
        if not isinstance(ligne, dict):
            continue
        meter_id = ligne.get("meter_id")
        horodatage = ligne.get("dt") or ligne.get("datetime") or ligne.get("ts")
        valeur = ligne.get("value")
        if meter_id is None or not isinstance(valeur, (int, float)):
            continue
        cle = _annee_mois(horodatage)
        if cle is None:
            continue
        totaux[(meter_id, *cle)] = totaux.get((meter_id, *cle), 0.0) + float(valeur)
    return [
        {"meter_id": meter_id, "year": annee, "month": mois, "value": round(somme, 3)}
        for (meter_id, annee, mois), somme in sorted(totaux.items())
    ]


#: Le motif d'exclusion d'une sonde extérieure. **Miroir** de
#: `rp_degree_hours._MOTIF_EXTERIEURE`, abrégé pour une fiche : la phrase
#: complète y occuperait trois lignes. Le fond est le même, et il doit l'être —
#: deux explications différentes pour une même exclusion feraient douter de
#: laquelle s'applique.
MOTIF_SONDE_EXTERIEURE = (
    "sonde extérieure : elle accumule plusieurs fois plus qu'une sonde "
    "intérieure et écraserait toute lecture"
)


def sondes_ecartees(compteurs, lignes_qualite, modes=("heating", "cooling")):
    """Les sondes qu'un calcul de degrés-heures écarte, et pourquoi.

    Rend `{mode: [{meter_id, motifs}, ...]}`.

    **Pourquoi ce bloc existe.** Un total de degrés-heures sans le compte des
    sondes écartées se lit comme s'il portait sur toutes les sondes du
    bâtiment. Or le calcul en écarte deux familles, pour deux raisons
    différentes, et un lecteur ne peut pas les deviner :

    - les sondes **extérieures**, parce que les degrés-heures réglementaires
      décrivent le confort intérieur ;
    - les sondes que le **contrôle qualité** invalide sur les années
      concernées — et pas les mêmes selon le mode : un trou dans la période
      chaude écarte une sonde du refroidissement, pas du chauffage
      (`CHECKS_PAR_USAGE`).

    `compteurs` : les lignes de `{g}meters` du bâtiment, telles que
    `rp_meters_get` les rend (`id`, `is_exterior`).
    """
    usages = {"heating": USAGE_DH_CHAUFFAGE, "cooling": USAGE_DH_REFROIDISSEMENT}
    sortie = {}
    for mode in modes:
        verifications = CHECKS_PAR_USAGE[usages[mode]]
        echecs = echecs_par_compteur(lignes_qualite, verifications)
        ecartees = []
        for compteur in compteurs:
            meter_id = compteur.get("id")
            if meter_id is None:
                continue
            motifs = []
            if compteur.get("is_exterior"):
                motifs.append(MOTIF_SONDE_EXTERIEURE)
            for annee, checks in sorted((echecs.get(meter_id) or {}).items()):
                motifs.append(
                    f"contrôle qualité {annee} : {', '.join(sorted(c for c in checks if c))}"
                )
            if motifs:
                ecartees.append({"meter_id": meter_id, "motifs": motifs})
        sortie[mode] = ecartees
    return sortie


def derniers_mois(totaux, max_mois):
    """Les `max_mois` derniers mois **de chaque compteur**.

    Borner la liste entière par sa queue serait plus court et faux : les totaux
    sont triés par compteur puis par date, si bien que la queue d'une liste de
    six compteurs est faite des mois du sixième. Le bâtiment montrerait une
    courbe complète pour un compteur et rien pour les cinq autres, sans qu'un
    message le dise.
    """
    max_mois = max(1, int(max_mois))
    par_compteur = {}
    for ligne in totaux:
        par_compteur.setdefault(ligne["meter_id"], []).append(ligne)
    gardes = []
    for lignes in par_compteur.values():
        gardes.extend(sorted(lignes, key=lambda l: (l["year"], l["month"]))[-max_mois:])
    return sorted(gardes, key=lambda l: (l["meter_id"], l["year"], l["month"]))


def _annee_mois(horodatage):
    """`(annee, mois)` depuis un horodatage, quelle que soit sa forme.

    Les relevés arrivent tantôt en `datetime`, tantôt en texte selon le pilote
    et le chemin d'import. Lire les dix premiers caractères du texte marche
    pour `YYYY-MM-DD…`, qui est la seule forme que l'import écrit.
    """
    if horodatage is None:
        return None
    annee = getattr(horodatage, "year", None)
    mois = getattr(horodatage, "month", None)
    if annee is not None and mois is not None:
        return int(annee), int(mois)
    texte = str(horodatage)
    if len(texte) < 7 or texte[4] != "-":
        return None
    try:
        return int(texte[:4]), int(texte[5:7])
    except ValueError:
        return None
