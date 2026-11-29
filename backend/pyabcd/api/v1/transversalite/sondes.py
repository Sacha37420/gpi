"""Les degrés-heures mesurés : quels paramètres, quelles sondes, quel périmètre.

Module **pur**, comme `perimetres` et pour la même raison : un minimum calculé
sur la mauvaise liste de sondes est un chiffre présentable et faux, qui ne se
voit pas sur une base de production mais se voit sur trois sondes écrites à la
main.

**Le dernier calcul fait foi, sonde par sonde** (D6, précisée le 2026-10-24).
`{groupe}degree_hours_results` est clé par `(meter_id, mode, t_ref, year_month)`,
et un calcul de `rp_degree_hours` porte sur une **sélection** de sondes
(`meter_ids` est obligatoire). La projection retient donc, pour chaque sonde et
chaque mode, sa propre exécution la plus récente — le `computed_at` le plus
grand — et n'en garde que les lignes : un calcul relancé sur les sondes d'un
bâtiment ne retire rien aux autres. Les paramètres d'un périmètre sont ceux de
ses sondes **s'ils concordent** (`agregation.identique`) : deux températures de
référence, ou deux périodes, laissent ces colonnes vides — les DH n'y seraient
pas comparables. Un mois qu'une exécution antérieure avait couvert mais que la
dernière n'a pas recalculé n'est **pas** repris : la période doit décrire
exactement ce que la somme additionne.

**Le niveau de la sonde, et lui seul, définit le périmètre.** L'import de
performance réelle crée une ligne d'inputs par entité, en remplissant les
niveaux manquants par repli (`rp_import_process._get_or_create_bat_id`) : une
sonde posée au niveau du site est donc rattachée à une **section dégénérée**,
nommée comme son site, qui forme à elle seule un bâtiment. Prendre le triplet
pour vérité ferait de cette mesure globale le résultat d'un pseudo-bâtiment, et
la somme du site la compterait deux fois. D'où :

- périmètre d'un **bâtiment** : les sondes de ses lignes dont le niveau est
  `batiment` ou `section` ;
- périmètre d'un **site** : celles de tous ses bâtiments, **plus** celles de
  niveau `site` rattachées à l'une de ses lignes.

Un pseudo-bâtiment ne portant qu'une sonde de site reste donc sans valeur, ce
qui est correct, et `PR Sondes hors du bâtiment` dit à l'échelle du site que
l'agrégat mêle une mesure globale à des mesures de bâtiment.

**Les sondes extérieures sont écartées** (décision du 2026-10-24).
`rp_degree_hours` ne filtre aujourd'hui que `meter_type == 'temperature'` et
ignore `is_exterior` : dilué dans une somme, le défaut passe inaperçu ; dans un
**maximum**, il *est* le résultat — en mode chauffage, une sonde de façade à
5 °C accumule plus de dix fois les degrés-heures d'un local à 18 °C. La
correction de l'endpoint lui-même a été décidée ; ici, elles sont écartées et
comptées.

**La moyenne ne se moyenne pas** : elle est recalculée depuis les valeurs des
sondes du périmètre, jamais depuis les moyennes des bâtiments. C'est pour cela
que ce module rend les **valeurs** d'un périmètre, et laisse `agregation` les
réduire.
"""

from dataclasses import dataclass

from . import agregation as ag

#: Niveaux de `{groupe}meters.level` qui décrivent l'intérieur d'un bâtiment.
NIVEAUX_BATIMENT = frozenset({'batiment', 'section'})

#: Le niveau d'une mesure qui porte sur un site entier.
NIVEAU_SITE = 'site'

MODE_CHAUFFAGE = 'heating'
MODE_REFROIDISSEMENT = 'cooling'

#: Mode de `rp_degree_hours` → préfixe des clés du catalogue.
CLE_PAR_MODE = {
    MODE_CHAUFFAGE: 'chauffage',
    MODE_REFROIDISSEMENT: 'refroidissement',
}


#: Tests qualité qui comptent pour chaque mode. **Miroir** de
#: `rp_degree_hours._QUALITY_CHECKS` (qui tire les décorateurs DRF) : un test
#: le compare à sa source. Une sonde recalée en hiver reste bonne en été.
CONTROLES_PAR_MODE = {
    MODE_CHAUFFAGE: frozenset({'data_duration_days_cold', 'max_gap_hours_cold'}),
    MODE_REFROIDISSEMENT: frozenset({'data_duration_days_hot', 'max_gap_hours_hot'}),
}

#: Formes que peut prendre un « faux » dans la colonne `is_valid`.
_FAUX_TEXTUEL = frozenset({'false', 'f', '0', 'no', 'non'})

#: Formes que peut prendre un « vrai » dans la colonne `is_exterior`.
_VRAI_TEXTUEL = frozenset({'true', 't', '1', 'yes', 'oui'})


def est_exterieure(valeur):
    """La colonne `is_exterior` d'un compteur dit-elle « extérieure » ?

    Une seule lecture pour deux appelants — `rp_degree_hours`, qui écarte ces
    sondes de son calcul, et la projection, qui les écarte de ses périmètres :
    les deux doivent s'accorder sur ce que « extérieure » veut dire, sans quoi
    le chiffre affiché et le chiffre projeté divergeraient sans raison visible.

    Écrite en booléen par `rp_import_process._get_or_create_meter`, donc en
    BOOLEAN sur une table née de ce chemin — mais une table créée autrement a pu
    la porter en TEXT, et `'false'` y serait vrai au sens de Python. Les deux
    formes sont donc lues, comme le fait le reste de la couche base devant une
    colonne promue en TEXT.
    """
    if isinstance(valeur, str):
        return valeur.strip().lower() in _VRAI_TEXTUEL
    return bool(valeur)


@dataclass(frozen=True)
class LigneDH:
    """Une ligne de `{groupe}degree_hours_results`."""

    meter_id: int
    mode: str
    t_ref: float
    year_month: str
    dh: float
    computed_at: str


@dataclass(frozen=True)
class LigneQualite:
    """Une ligne de `{groupe}quality_results`."""

    meter_id: int
    year: int
    check_name: str
    is_valid: object


@dataclass(frozen=True)
class Execution:
    """La dernière exécution d'une sonde pour un mode : ses paramètres, sa
    période et son total."""

    t_ref: float
    debut: str
    fin: str
    calcule_le: str
    total: float

    @property
    def annees(self):
        return range(int(self.debut[:4]), int(self.fin[:4]) + 1)


@dataclass(frozen=True)
class Sonde:
    """Une sonde de température, telle que `{groupe}meters` la décrit.

    `bat_id` est l'identifiant de la **ligne d'inputs** à laquelle la sonde est
    rattachée ; `niveau` est la colonne `level`, seule vérité sur la portée de
    la mesure.
    """

    meter_id: int
    bat_id: int
    niveau: str
    exterieure: bool = False
    ecartee: bool = False


@dataclass(frozen=True)
class Mesures:
    """Ce qu'un périmètre a retenu, et ce qu'il a écarté.

    `valeurs` : une par sonde retenue, dans l'ordre des sondes — ce sont les
    valeurs **élémentaires**, les seules depuis lesquelles une moyenne a un
    sens. `ecartees` : sondes extérieures ou recalées par le contrôle qualité.
    `hors_batiment` : le périmètre inclut une sonde de niveau `site`.
    `retenues_ids` : les `meter_id` retenus, dans l'ordre de `valeurs` — pour
    lire les paramètres de leurs exécutions.
    """

    valeurs: tuple = ()
    ecartees: int = 0
    hors_batiment: bool = False
    retenues_ids: tuple = ()


def dernieres_executions(lignes):
    """`{mode: {meter_id: Execution}}` — pour chaque sonde et chaque mode, sa
    dernière exécution.

    Un mode qu'aucune sonde n'a calculé est absent du résultat : il n'a pas de
    paramètres par défaut, et inventer 19 °C serait affirmer sans source.
    """
    derniere = {}
    for ligne in lignes or ():
        cle = (ligne.mode, ligne.meter_id)
        courant = derniere.get(cle)
        if courant is None or ligne.computed_at > courant[0]:
            derniere[cle] = (ligne.computed_at, ligne.t_ref)

    retenues = {}
    for ligne in lignes or ():
        cle = (ligne.mode, ligne.meter_id)
        calcule_le, t_ref = derniere[cle]
        if ligne.computed_at == calcule_le and ligne.t_ref == t_ref:
            retenues.setdefault(cle, []).append(ligne)

    executions = {}
    for (mode, meter_id), lignes_sonde in retenues.items():
        mois = sorted(ligne.year_month for ligne in lignes_sonde)
        executions.setdefault(mode, {})[meter_id] = Execution(
            t_ref=lignes_sonde[0].t_ref, debut=mois[0], fin=mois[-1],
            calcule_le=lignes_sonde[0].computed_at,
            total=sum(float(ligne.dh) for ligne in lignes_sonde),
        )
    return executions


def _batiment_par_ligne(groupement):
    """`{id de ligne: clé du bâtiment}`, lignes réelles et potentielles."""
    par_ligne = {}
    for cle, lignes in groupement.batiments.items():
        for ligne in lignes:
            par_ligne[ligne.id] = cle
    for cle, lignes in groupement.potentielles.items():
        for ligne in lignes:
            par_ligne.setdefault(ligne.id, cle)
    return par_ligne


def repartir(groupement, sondes, totaux):
    """Les mesures par bâtiment et par site. Rend `(par_batiment, par_site)`.

    `totaux` : `{meter_id: valeur}`. Une sonde sans total n'est ni retenue ni
    écartée — elle n'a simplement pas de mesure sur la période.
    """
    par_cle = _batiment_par_ligne(groupement)
    site_par_cle = {cle: site for site, cles in groupement.sites.items() for cle in cles}

    valeurs_bat, ecartees_bat, ids_bat = {}, {}, {}
    valeurs_site, ecartees_site, globales_site, ids_site = {}, {}, {}, {}

    for sonde in sorted(sondes or (), key=lambda item: item.meter_id):
        cle = par_cle.get(sonde.bat_id)
        if cle is None:
            continue  # sonde rattachée à une ligne hors hiérarchie
        site = site_par_cle.get(cle)

        if sonde.exterieure or sonde.ecartee:
            if sonde.niveau in NIVEAUX_BATIMENT:
                ecartees_bat[cle] = ecartees_bat.get(cle, 0) + 1
            if site is not None:
                ecartees_site[site] = ecartees_site.get(site, 0) + 1
            continue

        if sonde.meter_id not in totaux:
            continue
        valeur = totaux[sonde.meter_id]

        if sonde.niveau in NIVEAUX_BATIMENT:
            valeurs_bat.setdefault(cle, []).append(valeur)
            ids_bat.setdefault(cle, []).append(sonde.meter_id)
            if site is not None:
                valeurs_site.setdefault(site, []).append(valeur)
                ids_site.setdefault(site, []).append(sonde.meter_id)
        elif sonde.niveau == NIVEAU_SITE and site is not None:
            # La mesure porte sur le site entier : elle n'appartient à aucun
            # bâtiment, pas même à celui que son triplet dégénéré désigne.
            valeurs_site.setdefault(site, []).append(valeur)
            ids_site.setdefault(site, []).append(sonde.meter_id)
            globales_site[site] = True

    par_batiment = {
        cle: Mesures(valeurs=tuple(valeurs_bat.get(cle, ())),
                     ecartees=ecartees_bat.get(cle, 0),
                     retenues_ids=tuple(ids_bat.get(cle, ())))
        for cle in set(valeurs_bat) | set(ecartees_bat)
    }
    par_site = {
        site: Mesures(valeurs=tuple(valeurs_site.get(site, ())),
                      ecartees=ecartees_site.get(site, 0),
                      hors_batiment=globales_site.get(site, False),
                      retenues_ids=tuple(ids_site.get(site, ())))
        for site in set(valeurs_site) | set(ecartees_site)
    }
    return par_batiment, par_site


def statistiques(mesures, mode):
    """Les clés de catalogue d'un périmètre, pour un mode.

    Min, moyenne et maximum sont tirés des valeurs **élémentaires** du
    périmètre — c'est la seule façon d'avoir une moyenne juste, celle des
    moyennes des bâtiments étant fausse dès qu'ils ne portent pas le même
    nombre de sondes.
    """
    suffixe = CLE_PAR_MODE[mode]
    valeurs = mesures.valeurs if mesures is not None else ()
    retenues = len(ag.nombres(valeurs))
    return {
        f'dh_{suffixe}_min': ag.minimum(valeurs),
        f'dh_{suffixe}_moy': ag.moyenne(valeurs),
        f'dh_{suffixe}_max': ag.maximum(valeurs),
        f'sondes_retenues_{suffixe}': retenues,
        f'sondes_ecartees_{suffixe}': mesures.ecartees if mesures is not None else 0,
    }


# ── Le contrôle qualité ───────────────────────────────────────────────────────

def _invalide(valeur):
    """`is_valid` dit-il « invalide » ? Même lecture que le `is_valid = false`
    de `rp_degree_hours._filter_by_quality` : un `NULL` n'est pas un échec."""
    if isinstance(valeur, str):
        return valeur.strip().lower() in _FAUX_TEXTUEL
    return valeur is False


def recalees(lignes_qualite, mode, annees):
    """Les `meter_id` recalés pour un mode sur les années données.

    Même règle que `rp_degree_hours._filter_by_quality`, pour que le chiffre
    projeté soit celui que la page affiche : une sonde est recalée dès qu'un
    test pertinent pour le mode est invalide sur l'une des années, et une sonde
    **sans** donnée de qualité ne l'est pas.
    """
    controles = CONTROLES_PAR_MODE.get(mode, frozenset())
    annees = {int(annee) for annee in annees}
    return frozenset(
        ligne.meter_id for ligne in lignes_qualite or ()
        if ligne.check_name in controles and int(ligne.year) in annees
        and _invalide(ligne.is_valid)
    )


# ── L'assemblage : ce que la performance réelle donne à la projection ─────────

def recalees_par_sonde(lignes_qualite, mode, executions):
    """Les sondes recalées pour un mode, chacune sur les années de **sa**
    dernière exécution — même règle que `recalees`."""
    return frozenset(
        meter_id for meter_id, execution in executions.items()
        if meter_id in recalees(lignes_qualite, mode, execution.annees)
    )


def parametres_du_perimetre(mesures, executions, mode):
    """Les paramètres d'un périmètre, lus sur les exécutions de ses sondes
    retenues : communs, ou vides. Rien si aucune sonde n'est retenue — une
    température de référence au-dessus de trois DH vides ne décrirait rien."""
    retenues = [executions[i] for i in (mesures.retenues_ids if mesures else ()) if i in executions]
    if not retenues:
        return {}
    suffixe = CLE_PAR_MODE[mode]
    return {
        f't_ref_{suffixe}': ag.identique([e.t_ref for e in retenues]),
        f'periode_debut_{suffixe}': ag.identique([e.debut for e in retenues]),
        f'periode_fin_{suffixe}': ag.identique([e.fin for e in retenues]),
    }


def _date_du_perimetre(mesures, executions):
    """La plus ancienne des dernières exécutions retenues : tous les DH du
    périmètre sont au moins aussi récents."""
    return ag.min_texte([executions[i].calcule_le for i in (mesures.retenues_ids if mesures else ())
                         if i in executions])


def valeurs_de_performance(groupement, sondes, lignes_dh, lignes_qualite=()):
    """Les clés de catalogue des degrés-heures, par bâtiment et par site.

    Rend `(par_batiment, par_site)` : `{clé du bâtiment: {clé: valeur}}` et
    `{site: {clé: valeur}}`, ces dernières déjà sous leurs clés `site__…`.

    **Les colonnes de site sont calculées ici, sur le périmètre du site**, et
    non agrégées depuis les bâtiments par `perimetres` : la moyenne du site
    n'est pas la moyenne des moyennes, et une sonde de niveau `site` n'entre
    dans aucun bâtiment. `perimetres.valeurs_par_ligne` donne priorité à ce qui
    est fourni ici.

    Chaque mode est traité à part, et chaque sonde avec sa propre dernière
    exécution — période, température de référence, années du contrôle
    qualité. Un mode jamais calculé est absent : ses colonnes restent vides,
    aucune n'est mise à zéro.
    """
    par_mode = dernieres_executions(lignes_dh)
    par_batiment = {cle: {} for cle in groupement.batiments}
    par_site = {site: {} for site in groupement.sites}
    dates_bat, dates_site, hors_batiment = {}, {}, {}

    for mode, executions in sorted(par_mode.items()):
        if mode not in CLE_PAR_MODE:
            continue  # un mode que le catalogue ne connaît pas
        exclues = recalees_par_sonde(lignes_qualite, mode, executions)
        sondes_du_mode = [
            Sonde(meter_id=s.meter_id, bat_id=s.bat_id, niveau=s.niveau,
                  exterieure=s.exterieure, ecartee=s.ecartee or s.meter_id in exclues)
            for s in sondes or ()
        ]
        mesures_bat, mesures_site = repartir(
            groupement, sondes_du_mode, {i: e.total for i, e in executions.items()})

        for cle in groupement.batiments:
            mesures = mesures_bat.get(cle)
            par_batiment[cle].update(statistiques(mesures, mode))
            par_batiment[cle].update(parametres_du_perimetre(mesures, executions, mode))
            date = _date_du_perimetre(mesures, executions)
            if date:
                dates_bat.setdefault(cle, []).append(date)
        for site in groupement.sites:
            mesures = mesures_site.get(site)
            valeurs = {**statistiques(mesures, mode), **parametres_du_perimetre(mesures, executions, mode)}
            par_site[site].update({f'site__{cle}': valeur for cle, valeur in valeurs.items()})
            date = _date_du_perimetre(mesures, executions)
            if date:
                dates_site.setdefault(site, []).append(date)
                hors_batiment[site] = hors_batiment.get(site, False) or mesures.hors_batiment

    for cle, dates in dates_bat.items():
        par_batiment[cle]['pr_date_calcul'] = ag.min_texte(dates)
    for site, dates in dates_site.items():
        par_site[site]['site__pr_date_calcul'] = ag.min_texte(dates)
        par_site[site]['sondes_hors_batiment'] = ag.OUI if hors_batiment[site] else ag.NON
    return par_batiment, par_site
