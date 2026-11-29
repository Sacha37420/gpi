"""Les consommations mesurées et théoriques : quel modèle, quelle année, quel
périmètre (transversalité, lot 8).

Module **pur**, comme `sondes` et pour la même raison. Trois règles, posées par
l'utilisateur le 2026-10-24 :

1. **Le modèle appliqué en dernier fait foi.** `{groupe}analysis_models` est clé
   par (compteur, type de climat, années de référence), automatique ou manuel,
   et chaque modèle a ses résultats pour les mêmes mois. Pour chaque compteur,
   seules comptent les lignes de `{groupe}analysis_results` de son application
   la plus récente (le `computed_at` le plus grand) : la consommation mesurée
   n'est ainsi comptée qu'une fois par mois, et la théorique et le gain sont
   ceux de ce modèle-là. Sommer toutes les lignes compterait la mesure autant
   de fois qu'il y a de modèles.
2. **L'année de travail est celle du périmètre.** Une colonne de bâtiment
   additionne l'année la plus récente des compteurs du bâtiment ; une colonne
   de site, l'année la plus récente des compteurs du site. Un compteur sans
   relevé cette année-là n'entre pas dans la somme, et n'est pas compté parmi
   les compteurs retenus.
3. **Un compteur de site ou ceux des bâtiments, jamais les deux.** Le niveau du
   compteur (`{groupe}meters.level`), et lui seul, définit son périmètre : un
   bâtiment additionne ses compteurs de niveau `batiment` ou `section` ; un site
   prend ses compteurs de niveau `site` s'il en a, et sinon ceux de ses
   bâtiments — additionner le compteur général et ses sous-compteurs compterait
   deux fois. Le pseudo-bâtiment que forme la section dégénérée d'un compteur
   de site reste sans valeur.

Tous fluides confondus (décision D9).
"""

from dataclasses import dataclass

from . import agregation as ag
from .sondes import NIVEAU_SITE, NIVEAUX_BATIMENT


@dataclass(frozen=True)
class LigneAnalyse:
    """Une ligne de `{groupe}analysis_results`."""

    meter_id: int
    bat_id: int
    work_year: int
    work_month: int
    actual_kwh: float
    theoretical_kwh: float
    gain_kwh: float
    computed_at: str
    model_id: int | None = None


@dataclass(frozen=True)
class Compteur:
    """Un compteur de `{groupe}meters` : sa ligne d'inputs et son niveau."""

    meter_id: int
    bat_id: int
    niveau: str


def dernieres_applications(lignes):
    """`{meter_id: [LigneAnalyse]}` — pour chaque compteur, les lignes du modèle
    appliqué en dernier, une par mois."""
    derniere = {}
    for ligne in lignes or ():
        courant = derniere.get(ligne.meter_id)
        if courant is None or ligne.computed_at > courant[0]:
            derniere[ligne.meter_id] = (ligne.computed_at, ligne.model_id)
    retenues = {}
    for ligne in lignes or ():
        if (ligne.computed_at, ligne.model_id) == derniere[ligne.meter_id]:
            par_mois = retenues.setdefault(ligne.meter_id, {})
            par_mois[(ligne.work_year, ligne.work_month)] = ligne
    return {meter_id: [par_mois[cle] for cle in sorted(par_mois)]
            for meter_id, par_mois in retenues.items()}


def _sommes(compteurs, applications):
    """Les colonnes d'un périmètre, depuis ses compteurs — sur l'année la plus
    récente qu'ils portent. `{}` s'ils n'ont aucun résultat."""
    lignes = [ligne for meter_id in compteurs for ligne in applications.get(meter_id, ())]
    if not lignes:
        return {}
    annee = max(ligne.work_year for ligne in lignes)
    de_l_annee = [ligne for ligne in lignes if ligne.work_year == annee]
    return {
        'conso_mesuree_kwh': ag.somme([ligne.actual_kwh for ligne in de_l_annee]),
        'conso_theorique_kwh': ag.somme([ligne.theoretical_kwh for ligne in de_l_annee]),
        'gain_kwh': ag.somme([ligne.gain_kwh for ligne in de_l_annee]),
        'compteurs_retenus': len({ligne.meter_id for ligne in de_l_annee}),
        'annee_travail': annee,
    }


def valeurs_de_consommation(groupement, compteurs, lignes):
    """Les clés de catalogue des consommations, par bâtiment et par site.

    Rend `(par_batiment, par_site)`, ces dernières sous leurs clés `site__…` :
    calculées ici, sur le périmètre du site (son année, ses compteurs de site ou
    à défaut ceux de ses bâtiments), et non agrégées depuis les bâtiments —
    `perimetres.valeurs_par_ligne` donne priorité à ce qui est fourni ici.
    """
    applications = dernieres_applications(lignes)
    cle_par_ligne = {}
    for cle, lignes_bat in groupement.batiments.items():
        for ligne in lignes_bat:
            cle_par_ligne[ligne.id] = cle
    for cle, lignes_pot in groupement.potentielles.items():
        for ligne in lignes_pot:
            cle_par_ligne.setdefault(ligne.id, cle)
    site_par_cle = {cle: site for site, cles in groupement.sites.items() for cle in cles}

    du_batiment, du_site, de_ses_batiments = {}, {}, {}
    for compteur in sorted(compteurs or (), key=lambda c: c.meter_id):
        cle = cle_par_ligne.get(compteur.bat_id)
        if cle is None:
            continue  # compteur rattaché à une ligne hors hiérarchie
        site = site_par_cle.get(cle)
        if compteur.niveau in NIVEAUX_BATIMENT:
            du_batiment.setdefault(cle, []).append(compteur.meter_id)
            if site is not None:
                de_ses_batiments.setdefault(site, []).append(compteur.meter_id)
        elif compteur.niveau == NIVEAU_SITE and site is not None:
            du_site.setdefault(site, []).append(compteur.meter_id)

    par_batiment = {cle: _sommes(du_batiment.get(cle, ()), applications)
                    for cle in groupement.batiments}
    par_site = {}
    for site in groupement.sites:
        valeurs = _sommes(du_site.get(site) or de_ses_batiments.get(site, ()), applications)
        par_site[site] = {f'site__{cle}': valeur for cle, valeur in valeurs.items()}
    return par_batiment, par_site
