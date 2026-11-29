"""Ombrage précalculé en binaire (lot 13, D26) — `tb_shading`.

Jusqu'au lot 12, l'ombrage d'une étude était un JSON dans la ligne du
bâtiment (`ThermalBuilding.sun_visibility`) : une liste par triangle, par
azimut, par élévation. À 20 000 triangles et 15°, 3,4 millions de valeurs ; à
200 000 triangles et 2,5°, plus d'un milliard — intenable. Ici :

- **format** : archive numpy compressée (`np.savez_compressed`), un tableau
  par grandeur — visibilité en `int8` (0/1) ou `float16` (fraction derrière la
  végétation), facteurs en `float32` ; les cases que le soleil ne visite pas
  restent à 0, ce que la compression réduit presque à rien. `meta` porte le
  numéro de format (`FORMAT`), les axes, le pas, la lecture, les comptes ;
- **lecture paresseuse** : la ligne `tb_shading` n'est lue que par le calcul,
  jamais avec le bâtiment ;
- **migration à la première lecture** : un ombrage JSON d'avant le lot 13 est
  converti, enregistré ici, et vidé de la ligne du bâtiment.

`pack` / `unpack` sont purs (testés sans base) ; `save` / `load` touchent la
base. La fraîcheur d'un ombrage reste `ThermalBuilding.sun_visibility_stale`.
"""
import io

import numpy as np

FORMAT = 1

# Grandeurs rangées dans l'archive, et leur type au stockage.
_ARRAYS = {
    'per_triangle': None,                 # int8 ou float16, selon la grille
    'sky_view_factor': np.float32,
    'ground_reflect_factor': np.float32,
    'back_per_triangle': None,
    'back_sky_view_factor': np.float32,
    'back_ground_reflect_factor': np.float32,
}
# Ce qui n'est pas un tableau : rangé dans `meta`.
_META_KEYS = ('azimuths_deg', 'elevations_deg', 'lookup', 'grid_step_deg', 'latitude_deg',
              'cells_computed', 'cells_total')


class ShadingStoreError(ValueError):
    pass


def _visibility_array(values):
    array = np.asarray(values)
    if array.dtype in (np.int8, np.float16):
        return array
    if array.size == 0 or np.all(np.mod(array, 1) == 0):
        return array.astype(np.int8)
    return array.astype(np.float16)


def pack(grid):
    """(octets, meta) d'un ombrage tel que le rend `simulation.compute_shading`
    (listes ou tableaux)."""
    arrays = {}
    for key, dtype in _ARRAYS.items():
        values = grid.get(key)
        if values is None:
            continue
        arrays[key] = _visibility_array(values) if dtype is None else np.asarray(values, dtype=dtype)
    if 'per_triangle' not in arrays:
        raise ShadingStoreError("Ombrage sans grille de visibilité : rien à enregistrer.")
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **arrays)
    data = buffer.getvalue()
    meta = {key: grid.get(key) for key in _META_KEYS if grid.get(key) is not None}
    meta.update({
        'format': FORMAT,
        'n_triangles': int(arrays['per_triangle'].shape[0]),
        'n_back': int(arrays['back_per_triangle'].shape[0]) if 'back_per_triangle' in arrays else 0,
        'bytes': len(data),
        'raw_bytes': int(sum(a.nbytes for a in arrays.values())),
    })
    return data, meta


def unpack(data, meta):
    """Ombrage au format que lit `run_building_simulation` — tableaux numpy
    gardés dans leur type compact. Lève ShadingStoreError sur un format
    inconnu."""
    if (meta or {}).get('format') != FORMAT:
        raise ShadingStoreError(f"Format d'ombrage inconnu : {(meta or {}).get('format')!r}.")
    with np.load(io.BytesIO(bytes(data)), allow_pickle=False) as archive:
        grid = {key: archive[key] for key in archive.files}
    grid.update({key: meta[key] for key in _META_KEYS if key in meta})
    return grid


def save(study, grid):
    """Enregistre l'ombrage de l'étude (remplace le précédent). Rend meta."""
    from ..models import ThermalShading

    data, meta = pack(grid)
    ThermalShading.objects.update_or_create(study=study, defaults={'data': data, 'meta': meta})
    return meta


def load(study):
    """Ombrage enregistré de l'étude, ou None. Un ombrage JSON d'avant le
    lot 13 (`ThermalBuilding.sun_visibility`) est converti à cette première
    lecture, enregistré ici, puis vidé de la ligne du bâtiment — sans toucher
    sa date de modification (ce n'est pas une modification du bâtiment)."""
    from ..models import ThermalBuilding, ThermalShading

    row = ThermalShading.objects.filter(study=study).only('data', 'meta').first()
    if row is not None:
        try:
            return unpack(row.data, row.meta)
        except (ShadingStoreError, ValueError, OSError):
            # Illisible : traité comme absent, l'ombrage sera recalculé.
            return None
    legacy = (ThermalBuilding.objects.filter(study=study)
              .values_list('sun_visibility', flat=True).first())
    if not legacy or not legacy.get('per_triangle'):
        return None
    try:
        save(study, legacy)
    except ShadingStoreError:
        return None
    ThermalBuilding.objects.filter(study=study).update(sun_visibility={})
    row = ThermalShading.objects.filter(study=study).only('data', 'meta').first()
    return unpack(row.data, row.meta) if row is not None else None
