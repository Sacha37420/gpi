"""
Météo des performances réelles — logique pure.

Aucun import Django, aucune base, aucun réseau : ce module se teste sans
serveur (`test_rp_meteo.py`, lancé par `backend/run_pure_tests.py`).
`rp_weather.py` et `rp_climate_monthly_set.py` ne gardent que l'orchestration
— lire les bâtiments, interroger Open-Meteo, écrire les relevés.

**Les degrés jours.** Convention Météo-France : la température moyenne du jour
est la demi-somme du minimum et du maximum, et

    DJU (chauffage)       = max(0, base_dju − T_moy)
    DJF (refroidissement) = max(0, T_moy − base_djf)

Bases par défaut : **18 °C** pour les DJU — la base de référence des DJU
publiés en France —, **24 °C** pour les DJF : au-dessous d'une moyenne
journalière de 24 °C, la climatisation d'un bâtiment tertiaire courant reste
marginale, et une base plus basse rendrait DJU et DJF presque parfaitement
anti-corrélés, ce que la régression à deux variables ne supporte pas
(`rp_regression.bivariate_regression`). Les deux bases se règlent bâtiment par
bâtiment.

**Quels compteurs climatiques pour un bâtiment.** Un bâtiment prend d'abord
SES compteurs DJU/DJF (ceux rattachés à sa ligne d'inputs — c'est ce que le
module météo écrit), à défaut ceux de niveau `site` de son site (une station
importée comme donnée extérieure), à défaut tous ceux du site — le
comportement historique de l'analyse, gardé pour ne rien retirer aux groupes
qui s'en servaient.

**Modifier un mois de DJU.** Les relevés sont journaliers et le tableau
montre des sommes mensuelles : porter un mois à une nouvelle valeur, c'est
multiplier chacun de ses relevés par le même facteur (répartition uniforme si
tous valaient zéro). Aucun relevé n'est créé : un mois sans relevé ne se
modifie pas, il se calcule ou s'importe.
"""
import calendar
import datetime

DEFAUT_BASE_DJU = 18.0
DEFAUT_BASE_DJF = 24.0

# Bornes de saisie des bases : de quoi couvrir les usages (DJU base 15 à 20,
# DJF base 18 à 26) sans laisser passer une faute de frappe.
BASE_DJU_MIN, BASE_DJU_MAX = 5.0, 30.0
BASE_DJF_MIN, BASE_DJF_MAX = 10.0, 35.0

# Open-Meteo Archive (réanalyse ERA5) : mêmes bornes que le bilan thermique
# (`thermal_balance.weather`) — l'archive commence en 1940 et paraît avec
# quelques jours de retard.
ARCHIVE_FIRST_DATE = datetime.date(1940, 1, 1)
ARCHIVE_DELAY_DAYS = 7

#: `meter_ref` des compteurs DJU/DJF que le module météo écrit : il les
#: distingue des DJU importés d'un fichier, qui portent une référence vide ou
#: celle du fichier, et c'est par elle qu'il retrouve les siens pour les
#: remplacer.
REF_METEO = 'meteo'

NIVEAU_SITE = 'site'
NIVEAU_BATIMENT = 'batiment'
NIVEAU_SECTION = 'section'


# ---------------------------------------------------------------------------
# Degrés jours
# ---------------------------------------------------------------------------

def degres_jours(t_min, t_max, base_dju=DEFAUT_BASE_DJU, base_djf=DEFAUT_BASE_DJF):
    """(DJU, DJF) d'un jour, méthode Météo-France : T_moy = (T_min + T_max) / 2."""
    t_moy = (float(t_min) + float(t_max)) / 2.0
    return max(0.0, base_dju - t_moy), max(0.0, t_moy - base_djf)


def serie_degres_jours(dates, t_min, t_max, base_dju=DEFAUT_BASE_DJU, base_djf=DEFAUT_BASE_DJF):
    """Série journalière → liste de `(date_iso, dju, djf)` et nombre de jours sautés.

    Un jour dont le minimum ou le maximum manque (bord de la couverture de
    l'archive) est sauté plutôt qu'inventé, et compté.
    """
    serie = []
    manquants = 0
    for i, jour in enumerate(dates or []):
        lo = t_min[i] if i < len(t_min) else None
        hi = t_max[i] if i < len(t_max) else None
        if lo is None or hi is None:
            manquants += 1
            continue
        dju, djf = degres_jours(lo, hi, base_dju, base_djf)
        serie.append((str(jour)[:10], round(dju, 3), round(djf, 3)))
    return serie, manquants


def valider_bases(base_dju, base_djf):
    """Bases contrôlées, en float. Lève ValueError avec un message lisible."""
    def _nombre(valeur, libelle, lo, hi):
        if isinstance(valeur, bool) or valeur is None or valeur == '':
            raise ValueError(f"{libelle} requise (°C).")
        try:
            nombre = float(str(valeur).replace(',', '.'))
        except (TypeError, ValueError):
            raise ValueError(f"{libelle} illisible : « {valeur} ».") from None
        if nombre != nombre or not (lo <= nombre <= hi):
            raise ValueError(f"{libelle} : entre {lo:g} et {hi:g} °C.")
        return round(nombre, 2)
    return (_nombre(base_dju, "Base DJU", BASE_DJU_MIN, BASE_DJU_MAX),
            _nombre(base_djf, "Base DJF", BASE_DJF_MIN, BASE_DJF_MAX))


# ---------------------------------------------------------------------------
# Bâtiments, coordonnées, périodes
# ---------------------------------------------------------------------------

def coordonnees(latitude, longitude):
    """(lat, lon) en degrés décimaux, ou None si l'une manque ou est hors bornes.

    Hors bornes vaut absent : une latitude de 480 n'est pas un point, et
    l'interroger ferait répondre Open-Meteo par une erreur moins claire.
    """
    try:
        lat = float(str(latitude).replace(',', '.'))
        lon = float(str(longitude).replace(',', '.'))
    except (TypeError, ValueError):
        return None
    if lat != lat or lon != lon:
        return None
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None
    return lat, lon


def niveau_de_ligne(id_site, id_batiment, id_section):
    """Niveau d'un compteur posé sur une ligne d'inputs.

    L'import remplit les niveaux manquants par repli (`id_batiment` ← `id_site`,
    `id_section` ← `id_batiment`) : un identifiant égal à celui du dessus ne
    désigne donc pas un niveau de plus.
    """
    site = (id_site or '').strip()
    bat = (id_batiment or '').strip()
    sec = (id_section or '').strip()
    if sec and sec != bat and sec != site:
        return NIVEAU_SECTION
    if bat and bat != site:
        return NIVEAU_BATIMENT
    return NIVEAU_SITE


def periode_archive(dt_min, dt_max, aujourd_hui):
    """Période à demander à l'archive pour couvrir [dt_min, dt_max].

    Rend `(debut, fin)` en `date`, bornée au premier jour de l'archive et à
    `aujourd_hui − ARCHIVE_DELAY_DAYS` ; None si rien ne reste à couvrir.
    """
    if dt_min is None or dt_max is None:
        return None
    debut = max(_date(dt_min), ARCHIVE_FIRST_DATE)
    fin = min(_date(dt_max), aujourd_hui - datetime.timedelta(days=ARCHIVE_DELAY_DAYS))
    if debut > fin:
        return None
    return debut, fin


def _date(valeur):
    if isinstance(valeur, datetime.datetime):
        return valeur.date()
    if isinstance(valeur, datetime.date):
        return valeur
    return datetime.date.fromisoformat(str(valeur)[:10])


# ---------------------------------------------------------------------------
# Compteurs climatiques d'un bâtiment
# ---------------------------------------------------------------------------

def compteurs_climat(bat_id, id_site, compteurs):
    """Identifiants des compteurs climatiques (d'UN type : DJU ou DJF) qui
    servent à un bâtiment, dans l'ordre de préférence décrit en tête de module.

    `compteurs` : lignes au format de l'API (`meter_id`, `bat_id`, `id_site`,
    `level`), toutes du même type.
    """
    propres = [m for m in compteurs if m.get('bat_id') == bat_id]
    if propres:
        return sorted(m['meter_id'] for m in propres)
    site = (id_site or '')
    du_site = [m for m in compteurs if (m.get('id_site') or '') == site]
    de_niveau_site = [m for m in du_site if m.get('level') == NIVEAU_SITE]
    if de_niveau_site:
        return sorted(m['meter_id'] for m in de_niveau_site)
    return sorted(m['meter_id'] for m in du_site)


# ---------------------------------------------------------------------------
# Modification d'un mois
# ---------------------------------------------------------------------------

def repartir_total(valeurs, total):
    """Nouvelles valeurs des relevés d'un mois pour que leur somme vaille `total`.

    Proportionnelle quand la somme actuelle est non nulle ; uniforme sinon.
    Lève ValueError sans relevé (rien à modifier) ou pour un total négatif
    (des degrés jours ne le sont jamais).
    """
    valeurs = [float(v) for v in valeurs]
    if not valeurs:
        raise ValueError("aucun relevé sur ce mois : rien à modifier")
    total = float(total)
    if total < 0:
        raise ValueError("un total de degrés jours ne peut pas être négatif")
    somme = sum(valeurs)
    if somme > 0:
        facteur = total / somme
        return [v * facteur for v in valeurs]
    part = total / len(valeurs)
    return [part for _ in valeurs]


def bornes_du_mois(annee, mois):
    """`(debut, fin)` au format des relevés, inclusifs : 'AAAA-MM-01 00:00:00'
    et 'AAAA-MM-JJ 23:59:59'."""
    dernier = calendar.monthrange(annee, mois)[1]
    return f"{annee:04d}-{mois:02d}-01 00:00:00", f"{annee:04d}-{mois:02d}-{dernier:02d} 23:59:59"
