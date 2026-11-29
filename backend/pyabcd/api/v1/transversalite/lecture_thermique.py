"""Ce qu'un résultat d'étude thermique donne au parc : les clés du catalogue.

Module **pur**. Il reçoit les deux dictionnaires de `ThermalResult`
(`indicators` et `triangle_flux`) et rend `{clé du catalogue: valeur}` — rien
d'autre. Il n'importe pas `thermal_balance`, qui tire numpy, trimesh et le
solveur : les trois constantes et la règle de famille dont il a besoin y sont
**recopiées**, et un test les compare à l'original dès que l'environnement
complet le permet. C'est le même compromis que pour `SEUILS_DH_C`, et la même
parade.

**Les deux saisons et les deux lectures.** Le solveur rend, par triangle, le
flux sortant de l'hiver et le flux entrant de l'été, en kWh/m² de triangle. On
en tire quatre grandeurs par saison, et chacune répond à une question
différente : le **total** (combien le bâtiment perd), la **moyenne surfacique**
pondérée par l'aire (comment se comporte son enveloppe), le **maximum**
surfacique (où est son point faible) et la **répartition par famille** (d'où
cela vient). Les trois premières s'additionnent ou se comparent entre
bâtiments ; la quatrième est ce qui rend le chiffre actionnable.

**Les exclusions sont celles de la légende.** Un triangle mitoyen
(adiabatique) et un appendice valent zéro par construction : les compter comme
des flux nuls tirerait la moyenne vers le bas et ferait croire à une enveloppe
performante. `thermal_balance.calculation.flux_scale` les écarte déjà de
l'échelle des couleurs ; les écarter ici aussi est la condition pour que le
chiffre et la carte racontent la même histoire.

**Le piège de la carte allégée, et pourquoi le maximum s'y refuse.** Au-delà de
`VIEW_MAX_TRIANGLES`, `calculation.lighten_flux` remplace les flux par leur
moyenne PAR GROUPE sur un maillage plus grossier, et le signale par
`aggregated`. Les totaux et les moyennes pondérées survivent à cette
opération — elle conserve l'aire et le flux total de chaque groupe — mais le
**maximum** ne survit pas : le triangle le plus chaud d'une façade y est noyé
dans la moyenne de sa façade. Ce module rend donc `None` pour les deux maxima
dès que la carte est agrégée, plutôt qu'un chiffre affadi dont personne ne
saurait qu'il l'est.

**Conséquence sur le branchement, à ne pas manquer** : appelé sur un
`ThermalResult` déjà enregistré, ce module voit la carte TELLE QU'ELLE EST
STOCKÉE, donc allégée pour les gros bâtiments. Pour que les maxima existent, il
faut l'appeler dans `calculation.run_calculation` **avant** `lighten_flux`, et
ranger ce qu'il rend avec le résultat. Tant que ce branchement n'est pas fait,
les maxima seront absents sur les bâtiments au-delà du plafond de vue.
"""

import math

from . import agregation as ag
from . import catalogue as cat

#: Tolérance de bouclage du bilan. Miroir de
#: `thermal_balance.calculation.BALANCE_TOLERANCE`.
TOLERANCE_BOUCLAGE = 0.001

#: Les six postes du bilan de la passe A, et la clé du catalogue qui les porte.
#: Miroir de `thermal_balance.calculation.BALANCE_ROWS`, dont l'ordre et les
#: noms de champs sont la source.
POSTES = {
    'envelope_kwh': 'bilan_parois',
    'solar_transmitted_kwh': 'bilan_solaire',
    'frames_kwh': 'bilan_cadres',
    'ventilation_kwh': 'bilan_ventilation',
    'internal_gains_kwh': 'bilan_apports_internes',
    'hvac_kwh': 'bilan_hvac',
}

#: Familles de parois du catalogue, et les préfixes de groupe qui y mènent.
#: Miroir de `thermal_balance.building_config.family_of`, à une différence
#: près, voulue : cette fonction rend `None` pour les portes (`porte_*`) et
#: range à part les protections solaires et les appendices. Ici, tout ce qui
#: n'est ni mur, ni vitrage, ni toiture, ni plancher tombe dans « autres
#: parois » — une porte est bien une paroi en contact avec l'air, et sans ce
#: sixième bac elle disparaîtrait de la répartition sans que la somme le dise.
FAMILLE_AUTRES = 'autres'


def famille_de(groupe):
    """La famille de paroi d'un groupe de triangles, au sens du catalogue."""
    groupe = groupe or ''
    if groupe.startswith('vitrage_'):
        return 'vitrage'
    if groupe.startswith('mur_'):
        return 'mur'
    if groupe.startswith('toiture'):
        return 'toiture'
    if groupe == 'sol':
        return 'sol'
    return FAMILLE_AUTRES


def _nombre(valeur):
    """La valeur si c'est un nombre fini, `None` sinon. Une absence reste une
    absence : jamais zéro."""
    retenues = ag.nombres([valeur])
    return retenues[0] if retenues else None


def _oui_non(valeur):
    """Un booléen rendu dans la forme des listes fermées du catalogue."""
    if valeur is None:
        return None
    return ag.OUI if valeur else ag.NON


def valeurs_depuis_indicateurs(indicateurs):
    """Les clés du catalogue que porte `ThermalResult.indicators`."""
    indicateurs = indicateurs or {}
    valeurs = {
        'heating_kwh': _nombre(indicateurs.get('heating_kwh')),
        'cooling_kwh': _nombre(indicateurs.get('cooling_kwh')),
        'heating_kwh_b': _nombre(indicateurs.get('heating_kwh_b')),
        'reference_area_m2': _nombre(indicateurs.get('reference_area_m2')),
        'heating_kwh_m2': _nombre(indicateurs.get('heating_kwh_m2')),
        'cooling_kwh_m2': _nombre(indicateurs.get('cooling_kwh_m2')),
        't_air_max_a_c': _nombre(indicateurs.get('t_air_max_a_c')),
        't_air_max_b_c': _nombre(indicateurs.get('t_air_max_b_c')),
        'reference_area_estimated': _oui_non(indicateurs.get('reference_area_estimated')),
    }

    degres = indicateurs.get('degree_hours') or {}
    for seuil in cat.SEUILS_DH_C:
        etiquette = f"{seuil:g}"
        mesure = degres.get(etiquette) or {}
        valeurs[f'dh_{etiquette}'] = _nombre(mesure.get('total_ch'))

    bilan = indicateurs.get('balance_a') or {}
    for champ, cle in POSTES.items():
        valeurs[cle] = _nombre(bilan.get(champ))
    valeurs['bilan_boucle'] = _oui_non(_boucle(bilan))
    return valeurs


def _boucle(bilan):
    """Le bilan de la passe A se referme-t-il dans la tolérance ?

    Même calcul que `thermal_balance.calculation.balance_table` : l'erreur de
    bouclage rapportée à la somme des postes en valeur absolue. Un bilan qui ne
    boucle pas signale un défaut du CALCUL, pas du bâtiment — d'où une colonne
    pour le dire. `None` quand il n'y a pas de quoi conclure, et non « Oui » :
    l'absence de preuve n'est pas une preuve.
    """
    erreur = _nombre((bilan or {}).get('closure_error_kwh'))
    if erreur is None:
        return None
    echelle = math.fsum(abs(v) for v in ag.nombres([bilan.get(c) for c in POSTES]))
    if echelle <= 0:
        return None
    return abs(erreur) / echelle <= TOLERANCE_BOUCLAGE


# ── Les flux par triangle et par saison ───────────────────────────────────────

#: Par saison : la clé du tableau de flux, et les clés du catalogue qu'elle
#: alimente (total, moyenne surfacique, maximum surfacique, préfixe des
#: familles).
SAISONS = (
    ('winter_out_kwh_m2', 'perte_hiver_kwh', 'perte_hiver_kwh_m2_moy',
     'perte_hiver_kwh_m2_max', 'perte_hiver_{famille}_kwh'),
    ('summer_in_kwh_m2', 'apport_ete_kwh', 'apport_ete_kwh_m2_moy',
     'apport_ete_kwh_m2_max', 'apport_ete_{famille}_kwh'),
)


def triangles_retenus(flux):
    """Les index des triangles qui comptent : ni mitoyens, ni appendices.

    Les deux exclusions sont celles de `flux_scale` : un mitoyen est
    adiabatique et un appendice n'a aucun lien avec l'air, leur flux est nul
    par construction, et les compter comme nuls ferait croire à une enveloppe
    plus performante qu'elle n'est.
    """
    flux = flux or {}
    aires = flux.get('area_m2') or []
    exclus = set(flux.get('adiabatic') or ()) | set(flux.get('appendage') or ())
    return tuple(
        i for i in range(len(aires))
        if i not in exclus and _nombre(aires[i]) is not None and _nombre(aires[i]) > 0
    )


def valeurs_depuis_flux(flux):
    """Les clés du catalogue que portent les flux par triangle.

    Rend aussi `heures_hiver` et `heures_ete`, qui disent sur combien d'heures
    simulées chaque saison porte : une série trouée en donne moins que
    l'attendu, et un flux saisonnier ne se lit pas sans cela.
    """
    flux = flux or {}
    retenus = triangles_retenus(flux)
    aires = flux.get('area_m2') or []
    groupes = (flux.get('mesh') or {}).get('groups') or []
    agrege = bool(flux.get('aggregated'))

    valeurs = {
        'heures_hiver': _nombre(flux.get('winter_hours')),
        'heures_ete': _nombre(flux.get('summer_hours')),
        'surface_active_m2': ag.somme([aires[i] for i in retenus]) if retenus else None,
    }

    for champ, cle_total, cle_moyenne, cle_max, gabarit in SAISONS:
        par_triangle = flux.get(champ) or []
        energies, surfaces, par_famille = [], [], {}
        for i in retenus:
            if i >= len(par_triangle):
                continue
            densite = _nombre(par_triangle[i])
            aire = _nombre(aires[i])
            if densite is None or aire is None:
                continue
            energie = densite * aire
            energies.append(energie)
            surfaces.append(aire)
            famille = famille_de(groupes[i] if i < len(groupes) else None)
            par_famille[famille] = par_famille.get(famille, 0.0) + energie

        valeurs[cle_total] = ag.somme(energies)
        valeurs[cle_moyenne] = ag.ratio_de_sommes(energies, surfaces)

        # Le maximum ne survit pas à l'allègement de la carte : le triangle le
        # plus sollicité y est noyé dans la moyenne de son groupe. Trois cas,
        # dans cet ordre : un maximum POSÉ par le calcul avant l'allègement
        # fait foi (deux lignes à ajouter dans `run_calculation`, cf. § 13 du
        # cadrage) ; sinon, sur une carte agrégée, on ne dit rien plutôt qu'un
        # chiffre affadi ; sinon on le calcule sur les triangles retenus.
        pose = _nombre(flux.get(f'{champ}_max'))
        if pose is not None:
            valeurs[cle_max] = pose
        elif agrege:
            valeurs[cle_max] = None
        else:
            valeurs[cle_max] = ag.maximum(
                [par_triangle[i] for i in retenus if i < len(par_triangle)])

        for famille, _designation in cat.FAMILLES_FLUX:
            cle = gabarit.format(famille=famille)
            # Zéro et non `None` quand le bâtiment n'a pas cette famille : un
            # bâtiment sans vitrage perd bien zéro par ses vitrages, et c'est
            # la condition pour que les cinq familles bouclent sur le total.
            # `None` est réservé au cas où il n'y a AUCUN flux à lire.
            valeurs[cle] = par_famille.get(famille, 0.0) if energies else None

    return valeurs


def bouclage_des_familles(valeurs, catalogue=None):
    """Les familles se somment-elles au total ? Rend la liste des écarts.

    Contrôle de cohérence, et non de physique : si une famille de parois
    n'était pas prévue par `famille_de`, elle disparaîtrait de la répartition
    sans que rien ne le dise. Le catalogue déclare ce bouclage
    (`Entree.bouclage`) ; cette fonction le vérifie sur des valeurs produites.

    Rend `[{cle, total, somme_des_familles, ecart}]` — vide quand tout boucle.
    """
    par_cle = cat.par_cle(catalogue)
    ecarts = []
    for entree in (catalogue if catalogue is not None else cat.CATALOGUE):
        if not entree.bouclage or entree.cle not in valeurs:
            continue
        total = _nombre(valeurs.get(entree.cle))
        if total is None:
            continue
        familles = [valeurs.get(cle) for cle in entree.bouclage if cle in par_cle]
        somme = ag.somme(familles)
        if somme is None:
            continue
        # Tolérance relative : les flux sont des sommes de milliers de produits,
        # et l'égalité stricte n'a pas de sens en virgule flottante.
        if abs(somme - total) > max(abs(total), 1.0) * 1e-9:
            ecarts.append({'cle': entree.cle, 'total': total,
                           'somme_des_familles': somme, 'ecart': somme - total})
    return ecarts


def valeurs_du_resultat(indicateurs, flux, perime=False, calcule_le=None):
    """Tout ce qu'un résultat d'étude donne au parc, prêt pour `perimetres`.

    Rend `{clé du catalogue: valeur}`, les colonnes de service comprises. La
    couverture n'est pas posée ici : c'est `perimetres` qui la calcule, parce
    qu'elle dépend de la péremption **et** de la présence du résultat.
    """
    valeurs = valeurs_depuis_indicateurs(indicateurs)
    valeurs.update(valeurs_depuis_flux(flux))
    valeurs['resultat_perime'] = ag.OUI if perime else ag.NON
    valeurs['bt_date_calcul'] = calcule_le
    return valeurs
