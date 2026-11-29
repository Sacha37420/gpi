"""La grille de tuiles : elle partitionne l'emprise, exactement.

**Ce fichier a changé de sujet, et c'est le sujet qui a changé.** Il éprouvait
une infrastructure de découpage par **duplication** — une entité entière
recopiée dans chaque tuile qu'elle touche, puis dédoublonnée au réassemblage —
qui n'a jamais eu d'appelant et qui a été retirée. `CarteGeree` **coupe** au
lieu de dupliquer, parce que c'est la seule des deux stratégies qui borne
réellement la mémoire.

Ce qui reste à éprouver ici est la propriété dont dépend tout le reste :
**les tuiles pavent l'emprise sans trou ni recouvrement.** Un trou perdrait
des entités en silence ; un recouvrement les compterait deux fois, et la
somme d'un champ additif ne retomberait plus sur l'originale. Les deux se
verraient à la refusion et nulle part avant.

Sur les 177 pays réels de Natural Earth — des géométries complexes, dont
plusieurs traversent plusieurs cases à cette taille de grille.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest

from aide_cartes import geree
from aiw.mapping.carte_geree import _grille_pour
from aiw.mapping.sous_cartes import Tuile

_SHP = Path(__file__).resolve().parent / "donnees" / "ne_110m_admin_0_countries.shp"
_EMPRISE = (0.0, 0.0, 100.0, 60.0)


def test_les_tuiles_pavent_l_emprise_sans_trou() -> None:
    """La somme des aires des tuiles vaut celle de l'emprise. Un trou la
    rendrait plus petite -- et perdrait des entites sans rien dire."""
    tuiles = _grille_pour(_EMPRISE, n_entites=400_000)
    aire = sum((t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]) for t in tuiles)
    attendue = (_EMPRISE[2] - _EMPRISE[0]) * (_EMPRISE[3] - _EMPRISE[1])
    assert aire == pytest.approx(attendue, rel=1e-12)


def test_les_tuiles_ne_se_recouvrent_pas() -> None:
    """Un recouvrement compterait deux fois les entites de la zone commune :
    la somme d'un champ additif ne retomberait plus sur l'originale."""
    tuiles = _grille_pour(_EMPRISE, n_entites=400_000)
    for i, a in enumerate(tuiles):
        for b in tuiles[i + 1 :]:
            commun_x = min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])
            commun_y = min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
            assert commun_x <= 0 or commun_y <= 0, f"{a.bbox} recoupe {b.bbox}"


def test_les_tuiles_de_bord_atteignent_exactement_les_bornes() -> None:
    """Sans cela, l'accumulation en virgule flottante laisse un lisere de
    quelques nanometres hors grille -- assez pour qu'une entite du bord perde
    un eclat de surface, donc pour que ses parts ne somment plus a un."""
    tuiles = _grille_pour(_EMPRISE, n_entites=400_000)
    assert min(t.bbox[0] for t in tuiles) == _EMPRISE[0]
    assert min(t.bbox[1] for t in tuiles) == _EMPRISE[1]
    assert max(t.bbox[2] for t in tuiles) == _EMPRISE[2]
    assert max(t.bbox[3] for t in tuiles) == _EMPRISE[3]


def test_une_emprise_degeneree_rend_une_seule_tuile() -> None:
    """Une couche a une seule entite ponctuelle n'a ni largeur ni hauteur :
    la division par zero se refuse par une tuile unique, pas par une erreur."""
    assert len(_grille_pour((5.0, 5.0, 5.0, 5.0), n_entites=1_000_000)) == 1


def test_la_grille_se_dimensionne_sur_le_nombre_d_entites() -> None:
    """Le critere est le nombre d'entites, pas une distance : 10 km decoupent
    une region en plusieurs tuiles et une commune en aucune, alors qu'un
    nombre d'entites vise donne une grille comparable d'un fichier a l'autre."""
    petite = _grille_pour(_EMPRISE, n_entites=10)
    grande = _grille_pour(_EMPRISE, n_entites=1_000_000)
    assert len(petite) == 1
    assert len(grande) > len(petite)


def test_une_carte_reelle_se_decoupe_en_tuiles_disjointes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La meme propriete, sur la grille reellement posee par le gestionnaire
    au lieu d'une emprise choisie : l'Afrique, decoupee pour de bon."""
    from aiw.mapping import carte_geree as cg

    monkeypatch.setattr(cg, "CIBLE_ENTITES_PAR_TUILE", 10)
    frame = gpd.read_file(str(_SHP))
    frame = frame[frame["CONTINENT"] == "Africa"].to_crs("EPSG:3857").reset_index(drop=True)
    gestionnaire = geree(frame, tmp_path, layer_id="afrique", crs="EPSG:3857")

    boites = [s.tuile.bbox for s in gestionnaire.sous_cartes]
    assert len(boites) > 1
    for i, a in enumerate(boites):
        for b in boites[i + 1 :]:
            commun_x = min(a[2], b[2]) - max(a[0], b[0])
            commun_y = min(a[3], b[3]) - max(a[1], b[1])
            assert commun_x <= 0 or commun_y <= 0


def test_une_tuile_elargie_ne_retrecit_jamais() -> None:
    """Une marge negative retrecirait la zone de recherche d'une jointure au
    plus proche, et rendrait un « aucun voisin » qui ne dirait rien du terrain."""
    tuile = Tuile(colonne=0, ligne=0, bbox=(0.0, 0.0, 10.0, 10.0))
    assert tuile.elargie(-5.0) == tuile.bbox
    assert tuile.elargie(2.0) == (-2.0, -2.0, 12.0, 12.0)
