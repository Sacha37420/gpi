"""`CarteGeree` : le découpage coupe, et ce qui est coupé se retrouve.

Aucune géométrie n'est fabriquée : la source est l'Afrique de Natural Earth,
écrite sur disque puis relue **par le gestionnaire lui-même** — c'est tout le
point de l'objet, il lit ce que personne d'autre n'a chargé. L'Afrique plutôt
que le monde entier parce que Natural Earth pousse l'Antarctique jusqu'à la
latitude -90, que la projection Web Mercator envoie à l'infini : une emprise
infinie ne dimensionne aucune grille, et le test mesurerait alors la
projection au lieu du découpage.

Les deux tests qui portent le reste sont ceux de la **conservation** :
`test_la_somme_d_un_additif_survit_a_la_decoupe` et
`test_les_parts_d_une_entite_somment_a_un`. Ce sont eux qui disent que
l'identifiant posé avant la coupe et la table d'attributs font ce pour quoi
ils existent — la refusion de l'écriture finale s'appuiera exactement dessus.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from aiw.errors import MappingError
from aiw.mapping import attributs as att
from aiw.mapping import carte_geree as cg
from aiw.mapping.attributs import (
    ADDITIF,
    FIXE,
    INTENSIF,
    NON_RECONSTITUABLE,
    Attribut,
    TableAttributs,
    type_canonique,
)
from aiw.mapping.carte_geree import (
    CHAMP_ID_ORIGINE,
    CHAMP_PART_MESURE,
    PORTEE_ENTITE,
    PORTEE_MORCEAU,
    CarteGeree,
    refusionner,
    table_de_sortie,
)
from aiw.mapping.crs import CodeEPSG
from aiw.mapping.operations_unaires import ResultatOperation
from aiw.security.paths import WorkspaceGuard

_DONNEES = Path(__file__).resolve().parent / "donnees"
_SHP = _DONNEES / "ne_110m_admin_0_countries.shp"

_SCHEMA = [
    {"name": "pop", "source_name": "POP_EST", "type": "nombre", "n_missing": 0},
    {"name": "dens", "source_name": "DENSITE", "type": "nombre", "n_missing": 0},
    {"name": "nom", "source_name": "ADMIN", "type": "texte", "n_missing": 0},
]


# --------------------------------------------------------------------- attributs


def test_les_quatre_comportements_sont_declares() -> None:
    assert att.TYPES == (FIXE, ADDITIF, INTENSIF, NON_RECONSTITUABLE)


@pytest.mark.parametrize("mot", ["non_reconstituable", "perimetre", "forme"])
def test_le_vocabulaire_de_l_irrecuperable_designe_le_meme_type(mot: str) -> None:
    assert type_canonique(mot) == NON_RECONSTITUABLE


@pytest.mark.parametrize(
    "mot", ["additif", "proportionnel_a_la_surface", "proportionnel", "extensif"]
)
def test_le_vocabulaire_de_la_surface_designe_le_meme_type(mot: str) -> None:
    """Quatre mots pour une seule chose. Refuser les trois autres ferait
    retomber le champ sur le defaut, donc sur une valeur recopiee au lieu
    d'etre repartie -- une faute silencieuse pour une question de vocabulaire."""
    assert type_canonique(mot) == ADDITIF


@pytest.mark.parametrize("mot", ["intensif", "densite", "taux", "moyenne"])
def test_le_vocabulaire_du_rapport_designe_le_meme_type(mot: str) -> None:
    assert type_canonique(mot) == INTENSIF


def test_un_type_mal_orthographie_est_refuse_et_nomme_le_champ() -> None:
    """Et surtout : il n'est **pas** rabattu sur le defaut. Un 'aditif' devenu
    silencieusement 'fixe' produirait exactement la faute que la declaration
    existe pour eviter."""
    with pytest.raises(MappingError) as exc:
        TableAttributs.depuis_schema(_SCHEMA, {"POP_EST": "aditif"})
    assert "POP_EST" in str(exc.value)


def test_un_champ_inconnu_est_refuse_en_listant_les_noms_reels() -> None:
    with pytest.raises(MappingError) as exc:
        TableAttributs.depuis_schema(_SCHEMA, {"POPEST": ADDITIF})
    message = str(exc.value)
    assert "POPEST" in message and "POP_EST" in message


def test_un_champ_non_declare_vaut_fixe() -> None:
    table = TableAttributs.depuis_schema(_SCHEMA)
    assert table.resume() == {"POP_EST": FIXE, "DENSITE": FIXE, "ADMIN": FIXE}


def test_la_decoupe_ne_distingue_que_deux_traitements_la_refusion_trois() -> None:
    """Le piege que la separation en trois types invite : croire qu'il y a
    trois traitements a la decoupe. Un `intensif` s'y recopie comme un `fixe`."""
    table = TableAttributs.depuis_schema(
        _SCHEMA, {"POP_EST": "proportionnel_a_la_surface", "DENSITE": "densite"}
    )
    assert table.additifs() == ("pop",)
    assert table.intensifs() == ("dens",)
    assert table.fixes() == ("nom",)
    assert set(table.recopies_a_la_decoupe()) == {"dens", "nom"}


# ------------------------------------------------------------------- fixtures I/O


@pytest.fixture(scope="module")
def afrique() -> gpd.GeoDataFrame:
    frame = gpd.read_file(str(_SHP))
    return frame[frame["CONTINENT"] == "Africa"].to_crs("EPSG:3857").reset_index(drop=True)


@pytest.fixture(scope="module")
def source(afrique: gpd.GeoDataFrame, tmp_path_factory: pytest.TempPathFactory) -> Path:
    chemin = tmp_path_factory.mktemp("source") / "afrique.gpkg"
    afrique.to_file(str(chemin), driver="GPKG")
    return chemin


#: Types declares une fois pour les deux chemins de decoupage : `POP_EST`
#: doit se repartir, `CONTINENT` se recopier.
_TYPES_AFRIQUE = {"POP_EST": "proportionnel_a_la_surface", "CONTINENT": "fixe"}


@pytest.fixture(scope="module")
def decoupee(
    afrique: gpd.GeoDataFrame,
    tmp_path_factory: pytest.TempPathFactory,
    request: pytest.FixtureRequest,
) -> CarteGeree:
    """Une carte reellement decoupee, **sans passer par la lecture en flux**.

    `CIBLE_ENTITES_PAR_TUILE` descend a 10 : sans cela, 51 pays tiennent dans
    une seule tuile et les tests verifieraient un decoupage qui n'a pas eu
    lieu.

    **Le chemin choisi compte.** Tout ce qui suit -- le parcours, le pic de
    chargement, la refusion, la conservation d'un additif -- porte sur une
    carte *decoupee*, pas sur la facon dont elle l'a ete. Batir cette fixture
    sur `depuis_fichier` la liait a `pyarrow`, et seize tests du coeur de la
    refonte se sautaient en silence sur une machine sans cette bibliotheque.
    La lecture en flux a son propre test, plus bas, et c'est lui seul qui doit
    dependre de pyarrow.
    """
    patch = pytest.MonkeyPatch()
    request.addfinalizer(patch.undo)
    patch.setattr(cg, "CIBLE_ENTITES_PAR_TUILE", 10)
    schema = [
        {"name": str(c), "source_name": str(c), "type": "texte", "n_missing": 0}
        for c in afrique.columns
        if c != afrique.geometry.name
    ]
    return CarteGeree.depuis_frame(
        afrique,
        gardien_travail=WorkspaceGuard(tmp_path_factory.mktemp("travail")),
        prefixe="afrique",
        layer_id="afrique",
        display_path="afrique.gpkg",
        crs=CodeEPSG.travail("EPSG:3857"),
        schema=schema,
        table=TableAttributs.depuis_schema(schema, _TYPES_AFRIQUE),
    )


def _tout(gere: CarteGeree) -> pd.DataFrame:
    return pd.concat(
        [gpd.read_file(str(s.chemin)) for s in gere.sous_cartes], ignore_index=True
    )


# ------------------------------------------------------------------ branche legere


def test_une_carte_legere_reste_en_une_seule_sous_carte(source: Path, tmp_path: Path) -> None:
    gere = CarteGeree.depuis_fichier(
        source,
        gardien_travail=WorkspaceGuard(tmp_path),
        prefixe="afrique",
        layer_id="afrique",
        display_path="afrique.gpkg",
        working_crs="EPSG:3857",
    )
    assert gere.est_decoupee is False
    assert len(gere.sous_cartes) == 1
    assert gere.sous_cartes[0].chemin.exists()
    # Les avertissements du lecteur -- Natural Earth porte une geometrie
    # invalide -- remontent et doivent remonter. Ce qui ne doit pas s'y
    # trouver, c'est un avertissement de decoupage : il n'y en a pas eu.
    assert not any("decoupe" in a for a in gere.warnings)


def test_une_carte_legere_porte_quand_meme_l_identifiant(source: Path, tmp_path: Path) -> None:
    """Le meme contrat des deux cotes de la bifurcation : la refusion finale
    ne doit pas avoir a demander si la carte a ete decoupee."""
    gere = CarteGeree.depuis_fichier(
        source,
        gardien_travail=WorkspaceGuard(tmp_path),
        prefixe="afrique",
        layer_id="afrique",
        display_path="afrique.gpkg",
        working_crs="EPSG:3857",
    )
    frame = gpd.read_file(str(gere.sous_cartes[0].chemin))
    assert frame[CHAMP_ID_ORIGINE].is_unique
    assert (frame[CHAMP_PART_MESURE] == 1.0).all()


@pytest.mark.parametrize("seuil_octets", [cg.SEUIL_LEGER_OCTETS, 0])
def test_une_table_a_colonnes_de_coordonnees_se_charge(
    tmp_path: Path, seuil_octets: int
) -> None:
    """Un CSV n'a aucune géométrie pour GDAL, donc aucune emprise : la mesure
    d'emprise préalable le refusait avant que le lecteur de tables ne construise
    ses points. Il doit se charger, et en mémoire même au-delà du seuil de
    découpage (`seuil_octets=0`) -- une table ne se lit pas en flux.

    Les coordonnées ne sont pas fabriquées : ce sont les points intérieurs des
    pays de Natural Earth, relus depuis la source des autres tests.
    """
    pays = gpd.read_file(str(_SHP)).to_crs("EPSG:4326")
    points = pays.geometry.representative_point()
    table = pd.DataFrame({"nom": pays["ADMIN"], "x": points.x, "y": points.y})
    csv = tmp_path / "points.csv"
    table.to_csv(csv, sep=";", index=False)

    gere = CarteGeree.depuis_fichier(
        csv,
        gardien_travail=WorkspaceGuard(tmp_path),
        prefixe="points",
        layer_id="points",
        display_path="points.csv",
        working_crs="EPSG:3857",
        spec={
            "separateur": ";",
            "colonne_abscisse": "x",
            "colonne_ordonnee": "y",
            "crs": {"code": "EPSG:4326", "origine": "utilisateur"},
        },
        seuil_octets=seuil_octets,
    )

    assert gere.est_decoupee is False
    assert gere.sous_cartes[0].n_entites == len(table)
    relue = gpd.read_file(str(gere.sous_cartes[0].chemin))
    assert set(relue.geom_type) == {"Point"}


# ------------------------------------------------------------------ branche lourde


def test_la_grille_produit_plusieurs_sous_cartes(decoupee: CarteGeree) -> None:
    assert decoupee.est_decoupee is True
    assert len(decoupee.sous_cartes) > 1
    assert all(s.chemin.exists() and s.n_entites > 0 for s in decoupee.sous_cartes)


def test_le_decoupage_coupe_au_lieu_de_dupliquer(
    decoupee: CarteGeree, afrique: gpd.GeoDataFrame
) -> None:
    """La difference qui porte tout le reste. Le total des morceaux depasse le
    nombre d'entites -- il y a bien eu coupe -- mais chaque morceau est
    entierement dans sa tuile, donc la memoire d'une sous-carte est bornee par
    la tuile et non par l'entite la plus etendue."""
    assert decoupee.n_entites > len(afrique)
    tout = _tout(decoupee)
    assert tout[CHAMP_ID_ORIGINE].nunique() == len(afrique)


def test_la_somme_d_un_additif_survit_a_la_decoupe(
    decoupee: CarteGeree, afrique: gpd.GeoDataFrame
) -> None:
    """`POP_EST` declare proportionnel a la surface : la somme des morceaux
    retombe sur la population de depart. Sans cette repartition, elle vaudrait
    autant de fois la population qu'il y a de morceaux."""
    assert _tout(decoupee)["POP_EST"].sum() == pytest.approx(
        afrique["POP_EST"].sum(), rel=1e-6
    )


def test_un_fixe_se_recopie_sans_etre_reparti(decoupee: CarteGeree) -> None:
    assert set(_tout(decoupee)["CONTINENT"].unique()) == {"Africa"}


def test_les_parts_d_une_entite_somment_a_un(decoupee: CarteGeree) -> None:
    """Le renseignement dont la refusion a besoin, verifie ici plutot que
    suppose la-bas : une entite coupee en trois porte trois parts dont le
    total vaut un."""
    parts = _tout(decoupee).groupby(CHAMP_ID_ORIGINE)[CHAMP_PART_MESURE].sum()
    assert parts.min() == pytest.approx(1.0, rel=1e-6)
    assert parts.max() == pytest.approx(1.0, rel=1e-6)


def test_le_decoupage_s_annonce_dans_les_avertissements(decoupee: CarteGeree) -> None:
    assert any("decoupe" in a for a in decoupee.warnings)


# ------------------------------------------------------------- la lecture en flux


def test_la_lecture_en_flux_decoupe_sans_charger_le_fichier(
    source: Path,
    afrique: gpd.GeoDataFrame,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**Le seul test qui dependte de pyarrow**, et le seul qui doive.

    C'est le chemin par lequel un GeoJSON plus gros que la memoire est
    decoupe : `pyogrio.open_arrow` rend des lots, l'identifiant est pose sur
    chaque lot **avant** la coupe, et la somme d'un champ additif doit
    retomber sur celle du fichier de depart. Sans pyarrow, ce chemin refuse a
    l'execution -- ce que ce saut signale alors franchement, au lieu de le
    laisser croire teste.
    """
    pytest.importorskip("pyarrow", reason="pyogrio.open_arrow exige pyarrow")
    monkeypatch.setattr(cg, "CIBLE_ENTITES_PAR_TUILE", 10)
    gere = CarteGeree.depuis_fichier(
        source,
        gardien_travail=WorkspaceGuard(tmp_path_factory.mktemp("flux")),
        prefixe="afrique_flux",
        layer_id="afrique_flux",
        display_path="afrique.gpkg",
        working_crs="EPSG:3857",
        types_attributs=_TYPES_AFRIQUE,
        seuil_octets=0,  # force la branche lourde sur un fichier qui tient en RAM
    )
    assert gere.est_decoupee is True
    assert len(gere.sous_cartes) > 1

    tout = _tout(gere)
    assert tout[CHAMP_ID_ORIGINE].nunique() == len(afrique)
    assert tout["POP_EST"].sum() == pytest.approx(afrique["POP_EST"].sum(), rel=1e-6)


# ------------------------------------------------------- chargement / dechargement


def test_rien_n_est_charge_avant_qu_une_emprise_le_reclame(decoupee: CarteGeree) -> None:
    """La proposition entiere de l'objet : il **possede** la carte sans la
    charger. Le decoupage vient de se terminer et la memoire est vide."""
    decoupee.decharger()
    assert decoupee.n_chargees == 0


def test_une_emprise_etroite_ne_charge_pas_toute_la_carte(decoupee: CarteGeree) -> None:
    decoupee.decharger()
    coin = decoupee.sous_cartes[0].tuile.bbox
    decoupee.charger(coin)
    assert 0 < decoupee.n_chargees < len(decoupee.sous_cartes)


def test_l_emprise_totale_charge_tout_et_rend_toutes_les_entites(
    decoupee: CarteGeree,
) -> None:
    decoupee.decharger()
    carte = decoupee.charger(decoupee.emprise())
    assert decoupee.n_chargees == len(decoupee.sous_cartes)
    assert len(carte.frame) == decoupee.n_entites
    decoupee.decharger()


def test_decharger_ne_retire_que_ce_qui_sort_de_l_emprise_gardee(
    decoupee: CarteGeree,
) -> None:
    """La moitie du contrat que reclame un parcours spatialement continu :
    avancer doit decharger une colonne et en charger une, pas tout relire."""
    decoupee.decharger()
    decoupee.charger(decoupee.emprise())
    gardee = decoupee.sous_cartes[0].tuile.bbox
    retirees = decoupee.decharger(sauf=gardee)
    assert retirees > 0
    assert decoupee.n_chargees == len(decoupee.sous_cartes_pour(gardee))
    decoupee.decharger()


def test_une_emprise_hors_de_la_carte_est_refusee(decoupee: CarteGeree) -> None:
    with pytest.raises(MappingError):
        decoupee.charger((1e12, 1e12, 1e12 + 1, 1e12 + 1))


# ------------------------------------------------------- le type des colonnes creees

_SCHEMA_SORTIE = [*_SCHEMA, {"name": "aire", "source_name": "aire", "type": "nombre",
                             "n_missing": 0}]


def test_une_colonne_creee_sans_type_declare_fait_echouer_l_etape() -> None:
    """**Le controle qui tient la consigne.** Une colonne dont on ignore le
    comportement au bord d'une tuile ne peut pas etre refusionnee : le refus a
    lieu avant que la colonne n'existe sur disque, pas a la sauvegarde."""
    table = TableAttributs.depuis_schema(_SCHEMA)
    with pytest.raises(MappingError) as exc:
        table_de_sortie(table, _SCHEMA, _SCHEMA_SORTIE, {}, operation="mesurer")
    assert "aire" in str(exc.value)


def test_un_type_declare_pour_une_colonne_inexistante_est_refuse() -> None:
    """Le controle joue dans les deux sens : sans cela, une faute de frappe
    laisserait la vraie colonne sans type et la declaration sans effet."""
    table = TableAttributs.depuis_schema(_SCHEMA)
    with pytest.raises(MappingError) as exc:
        table_de_sortie(
            table, _SCHEMA, _SCHEMA_SORTIE, {"aire": ADDITIF, "aiire": FIXE}, operation="mesurer"
        )
    assert "aiire" in str(exc.value)


def test_une_colonne_typee_entre_dans_la_table() -> None:
    table = TableAttributs.depuis_schema(_SCHEMA)
    sortie = table_de_sortie(
        table, _SCHEMA, _SCHEMA_SORTIE, {"aire": "proportionnel_a_la_surface"},
        operation="mesurer",
    )
    assert sortie.resume()["aire"] == ADDITIF
    assert "aire" in sortie.additifs()


# ------------------------------------------------------------------- la refusion


def _morceaux():
    """Deux morceaux d'une meme entite, de surfaces inegales (3/4 et 1/4).

    L'inegalite est le point : un `intensif` recolle par une moyenne simple
    donnerait le meme resultat qu'une moyenne ponderee sur des morceaux
    egaux, et le test ne prouverait rien."""
    import geopandas as gpd
    from shapely.geometry import box

    return gpd.GeoDataFrame(
        {
            CHAMP_ID_ORIGINE: [7, 7],
            CHAMP_PART_MESURE: [0.75, 0.25],
            "nom": ["Ville", "Ville"],
            "pop": [750.0, 250.0],
            "densite": [10.0, 2.0],
            "perimetre": [40.0, 20.0],
        },
        geometry=[box(0, 0, 3, 1), box(3, 0, 4, 1)],
        crs="EPSG:2154",
    )


_TABLE_REFUSION = TableAttributs(
    attributs=(
        Attribut(nom="nom", source_name="nom", type=FIXE),
        Attribut(nom="pop", source_name="pop", type=ADDITIF),
        Attribut(nom="densite", source_name="densite", type=INTENSIF),
        Attribut(nom="perimetre", source_name="perimetre", type=NON_RECONSTITUABLE),
    )
)


def test_la_refusion_somme_un_additif() -> None:
    recollee, _ = refusionner(_morceaux(), _TABLE_REFUSION)
    assert len(recollee) == 1
    assert float(recollee["pop"].iloc[0]) == pytest.approx(1000.0)


def test_la_refusion_pondere_un_intensif_par_la_surface() -> None:
    """0,75 x 10 + 0,25 x 2 = 8. Une moyenne simple donnerait 6, une somme 12 :
    les trois se distinguent, et c'est ce que ce test verifie."""
    recollee, _ = refusionner(_morceaux(), _TABLE_REFUSION)
    assert float(recollee["densite"].iloc[0]) == pytest.approx(8.0)


def test_la_refusion_vide_un_non_reconstituable_et_le_dit() -> None:
    """Un trou signale plutot qu'un nombre calcule sur des bords qui
    n'existaient pas avant la coupe."""
    import pandas as pd

    recollee, alertes = refusionner(_morceaux(), _TABLE_REFUSION)
    assert pd.isna(recollee["perimetre"].iloc[0])
    assert any("perimetre" in a for a in alertes)


def test_la_refusion_signale_un_fixe_discordant() -> None:
    frame = _morceaux()
    frame.loc[1, "nom"] = "Autre"
    _, alertes = refusionner(frame, _TABLE_REFUSION)
    assert any("fixe" in a and "nom" in a for a in alertes)


# ---------------------------------------------------------------------- le pilote


def _identite(morceau):
    """Une operation qui ne change rien : ce qui est mesure ici est le
    **parcours**, pas le calcul."""
    return ResultatOperation(frame=morceau.frame, schema=morceau.schema)


def test_le_parcours_par_morceau_ne_charge_jamais_tout(
    decoupee: CarteGeree, tmp_path: Path
) -> None:
    """**Le nombre qui distingue « ca a marche » de « tout a ete charge ».**
    Une operation de portee `morceau` ne voit qu'une sous-carte a la fois,
    quel que soit le nombre de sous-cartes."""
    decoupee.decharger()
    _, parcours = decoupee.appliquer(
        _identite,
        portee=PORTEE_MORCEAU,
        layer_id="copie",
        display_path="copie.gpkg",
        prefixe="copie",
        operation="identite",
    )
    assert parcours["sous_cartes_visitees"] == len(decoupee.sous_cartes)
    assert parcours["sous_cartes_chargees_au_pic"] == 1


def test_le_parcours_par_entite_charge_un_voisinage_borne(
    decoupee: CarteGeree, tmp_path: Path
) -> None:
    """Une portee `entite` recolle les morceaux avant d'agir : elle charge
    donc plus d'une sous-carte, mais jamais plus que neuf."""
    decoupee.decharger()
    _, parcours = decoupee.appliquer(
        _identite,
        portee=PORTEE_ENTITE,
        layer_id="recollee",
        display_path="recollee.gpkg",
        prefixe="recollee",
        operation="identite",
    )
    assert 1 < parcours["sous_cartes_chargees_au_pic"] <= 9


def test_le_parcours_conserve_la_somme_d_un_additif(
    decoupee: CarteGeree, afrique: gpd.GeoDataFrame, tmp_path: Path
) -> None:
    """Le test de bout en bout : decouper, parcourir, recoller. La population
    de depart doit se retrouver a l'arrivee."""
    decoupee.decharger()
    produite, _ = decoupee.appliquer(
        _identite,
        portee=PORTEE_MORCEAU,
        layer_id="aller_retour",
        display_path="aller_retour.gpkg",
        prefixe="aller_retour",
        operation="identite",
    )
    entiere = produite.pour_ecriture().frame
    assert len(entiere) == len(afrique)
    assert entiere["POP_EST"].sum() == pytest.approx(afrique["POP_EST"].sum(), rel=1e-6)


def test_les_champs_de_service_ne_sortent_pas(decoupee: CarteGeree) -> None:
    """`_id_origine` et `_part_mesure` sont des outils de la passerelle : les
    livrer ferait croire a des colonnes du jeu de donnees."""
    decoupee.decharger()
    colonnes = set(decoupee.pour_ecriture().frame.columns)
    assert CHAMP_ID_ORIGINE not in colonnes
    assert CHAMP_PART_MESURE not in colonnes


def test_une_portee_inconnue_est_refusee(decoupee: CarteGeree, tmp_path: Path) -> None:
    with pytest.raises(MappingError, match="Portée inconnue"):
        decoupee.appliquer(
            _identite,
            portee="au_hasard",
            layer_id="x",
            display_path="x.gpkg",
            prefixe="x",
        )
