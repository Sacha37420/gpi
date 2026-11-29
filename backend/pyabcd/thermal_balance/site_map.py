"""Carte des flux d'un site : les bâtiments étudiés, dans un repère commun,
sous une seule légende (transversalité, lot 7 ; cadrage § 6.4).

Sans base ni modèle : `assemble` reçoit les études déjà lues (`services` les
lit) et rend ce que la page affiche. Quatre obstacles, quatre règles :

1. **Chaque étude a son repère** (`georef_*`, fixé à la génération de son
   environnement). Chaque sommet passe du repère de son étude à (lat, lon) par
   `geodata.latlon_from_local_xy` — rotation comprise —, puis au repère du site
   par `geodata.local_xy` : est / nord, origine au repère de la première étude
   retenue. En Z, l'altitude absolue `z + georef_ground_z`, ramenée au sol le
   plus bas du site. **Un bâtiment sans altitude de sol est écarté, et nommé** :
   posé à z = 0, il flotterait ou s'enterrerait.
2. **Le volume.** Chaque carte enregistrée est déjà allégée au-delà de
   `VIEW_MAX_TRIANGLES` (`calculation.lighten_flux`) ; le site a son propre
   plafond, `SITE_MAX_TRIANGLES`. Une carte enregistrée ne se réallège pas sans
   l'enveloppe qui l'a produite : les bâtiments qui le dépasseraient sont
   écartés, dans l'ordre des identifiants, **et nommés**.
3. **Une seule légende** : `calculation.flux_scale` recalculée sur la
   concaténation des valeurs et des aires — jamais les échelles par bâtiment,
   sans quoi deux couleurs identiques ne diraient pas le même flux.
4. **L'absence se dit.** Chaque bâtiment du site est rendu avec son état :
   montré (et périmé ou non), ou écarté avec sa raison — sans étude, sans
   résultat, sans maillage, sans repère, sans altitude, au-delà du plafond.
"""

from . import geodata
from .building_config import VIEW_MAX_TRIANGLES
from .calculation import flux_scale

#: Plafond de triangles de la carte d'un site. Deux cartes de bâtiment au
#: plafond ; ordre de grandeur à confirmer par la mesure, comme
#: `VIEW_MAX_TRIANGLES` (200 000 triangles en JSON font tomber la page).
SITE_MAX_TRIANGLES = 2 * VIEW_MAX_TRIANGLES

SANS_ETUDE = "Aucune étude thermique pour ce bâtiment."
SANS_RESULTAT = "L'étude n'a pas de résultat : lancez son calcul."
SANS_MAILLAGE = "Le résultat ne porte pas de maillage : relancez son calcul."
SANS_REPERE = "L'environnement n'a pas de repère géographique : générez-le."
SANS_ALTITUDE = ("L'altitude du sol de l'environnement est inconnue : le bâtiment ne peut pas être "
                 "posé à la bonne hauteur parmi les autres.")
AU_DELA_DU_PLAFOND = ("La carte du site atteint son plafond de {plafond} triangles : ce bâtiment "
                      "({triangles} triangles) n'y est pas montré.")


def _raison_d_ecarter(etude):
    """Pourquoi ce bâtiment ne peut pas figurer sur la carte, ou `None`."""
    if etude.get('study_id') is None:
        return SANS_ETUDE
    if etude.get('flux') is None:
        return SANS_RESULTAT
    if not (etude['flux'].get('mesh') or {}).get('triangles'):
        return SANS_MAILLAGE
    if etude.get('georef_lat') is None or etude.get('georef_lon') is None:
        return SANS_REPERE
    if etude.get('georef_ground_z') is None:
        return SANS_ALTITUDE
    return None


def _vers_le_site(etude, origine, sol):
    """Les sommets d'une étude dans le repère du site."""
    lat0, lon0 = etude['georef_lat'], etude['georef_lon']
    nord = etude.get('georef_north_offset_deg') or 0.0
    dz = etude['georef_ground_z'] - sol
    sommets = []
    for x, y, z in etude['flux']['mesh']['vertices']:
        lat, lon = geodata.latlon_from_local_xy(x, y, lat0, lon0, nord)
        est, nord_m = geodata.local_xy(lat, lon, *origine)
        sommets.append([round(est, 3), round(nord_m, 3), round(z + dz, 3)])
    return sommets


def assemble(etudes, plafond=SITE_MAX_TRIANGLES):
    """La carte d'un site. **Pur.**

    `etudes` : un dictionnaire par bâtiment du site, dans l'ordre d'affichage —
    `id_batiment`, `study_id` (ou `None`), `flux` (`ThermalResult.triangle_flux`
    ou `None`), `stale`, `computed_at`, `georef_lat`, `georef_lon`,
    `georef_north_offset_deg`, `georef_ground_z`.
    """
    candidates, ecartes = [], []
    for etude in etudes:
        raison = _raison_d_ecarter(etude)
        if raison:
            ecartes.append({'id_batiment': etude['id_batiment'], 'raison': raison})
        else:
            candidates.append(etude)

    retenues, total = [], 0
    for etude in candidates:
        n = len(etude['flux']['mesh']['triangles'])
        if total + n > plafond:
            ecartes.append({'id_batiment': etude['id_batiment'],
                            'raison': AU_DELA_DU_PLAFOND.format(plafond=plafond, triangles=n)})
            continue
        retenues.append(etude)
        total += n

    vide = {'vertices': [], 'triangles': [], 'groups': [], 'area_m2': [],
            'winter': {'values': [], 'scale': flux_scale([], [])},
            'summer': {'values': [], 'scale': flux_scale([], [])},
            'adiabatic': [], 'appendage': [], 'buildings': [], 'excluded': ecartes,
            'aggregated': False, 'unit': 'kWh/m²'}
    if not retenues:
        return vide

    origine = (retenues[0]['georef_lat'], retenues[0]['georef_lon'])
    sol = min(etude['georef_ground_z'] for etude in retenues)
    carte = dict(vide)
    for cle in ('vertices', 'triangles', 'groups', 'area_m2', 'adiabatic', 'appendage'):
        carte[cle] = []
    hiver, ete, batiments = [], [], []
    for etude in retenues:
        flux = etude['flux']
        mesh = flux['mesh']
        decalage_s, decalage_t = len(carte['vertices']), len(carte['triangles'])
        carte['vertices'].extend(_vers_le_site(etude, origine, sol))
        carte['triangles'].extend([a + decalage_s, b + decalage_s, c + decalage_s]
                                  for a, b, c in mesh['triangles'])
        n = len(mesh['triangles'])
        carte['groups'].extend((mesh.get('groups') or [None] * n)[:n])
        carte['area_m2'].extend((flux.get('area_m2') or [0.0] * n)[:n])
        hiver.extend((flux.get('winter_out_kwh_m2') or [0.0] * n)[:n])
        ete.extend((flux.get('summer_in_kwh_m2') or [0.0] * n)[:n])
        carte['adiabatic'].extend(i + decalage_t for i in flux.get('adiabatic') or ())
        carte['appendage'].extend(i + decalage_t for i in flux.get('appendage') or ())
        carte['aggregated'] = carte['aggregated'] or bool(flux.get('aggregated'))
        batiments.append({
            'id_batiment': etude['id_batiment'], 'study_id': etude['study_id'],
            'first_triangle': decalage_t, 'triangles': n,
            'stale': bool(etude.get('stale')), 'computed_at': etude.get('computed_at'),
            'aggregated': flux.get('aggregated'),
        })

    exclus = sorted(set(carte['adiabatic']) | set(carte['appendage']))
    carte['winter'] = {'values': hiver, 'scale': flux_scale(hiver, carte['area_m2'], exclus)}
    carte['summer'] = {'values': ete, 'scale': flux_scale(ete, carte['area_m2'], exclus)}
    carte['buildings'] = batiments
    return carte
