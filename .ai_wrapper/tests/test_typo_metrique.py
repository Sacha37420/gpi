"""Le lecteur de police, eprouve sur des polices **fabriquees par le test**.

Aucun test d'ici ne lit `C:\\WINDOWS\\Fonts` : la suite doit passer sur une
integration continue Linux sans une seule police installee. Les polices sont
donc construites en `struct`, avec des chasses connues d'avance -- ce qui a
l'avantage de rendre les attendus exacts au lieu d'approximatifs.

Deux pieges du format sont couverts nommement, parce que ce sont eux qui font
qu'une metrique naive se trompe :

- **`unitsPerEm` = 1000** et non 2048. C'est le cas de Marianne, la police de
  l'Etat. Une implementation qui supposerait 2048 echoue ici d'un facteur 2,048 ;
- **une collection `.ttc`**, dont le second rang n'a pas les memes chasses que
  le premier.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from aiw.typo import Police, SfntError, collection_offsets, emu_en_points, points_en_emu
from aiw.typo.catalogue import Catalogue
from aiw.typo.regimes import (
    MESURES,
    ORIGINES,
    REGIMES,
    RESIDUS_DE_RENDU,
    SENS,
    incertitude_totale,
    refus_ferme,
    regime_pour,
)

# --------------------------------------------------------- fabrique d'une police


def _table_head(units_per_em: int) -> bytes:
    bloc = bytearray(54)
    struct.pack_into(">H", bloc, 18, units_per_em)
    struct.pack_into(">h", bloc, 50, 0)
    return bytes(bloc)


def _table_hhea(ascender: int, descender: int, line_gap: int, nb_metrics: int) -> bytes:
    bloc = bytearray(36)
    struct.pack_into(">h", bloc, 4, ascender)
    struct.pack_into(">h", bloc, 6, descender)
    struct.pack_into(">h", bloc, 8, line_gap)
    struct.pack_into(">H", bloc, 34, nb_metrics)
    return bytes(bloc)


def _table_maxp(nb_glyphes: int) -> bytes:
    bloc = bytearray(6)
    struct.pack_into(">H", bloc, 4, nb_glyphes)
    return bytes(bloc)


def _table_hmtx(chasses: list[int]) -> bytes:
    bloc = bytearray()
    for chasse in chasses:
        bloc += struct.pack(">Hh", chasse, 0)
    return bytes(bloc)


def _table_cmap(correspondance: dict[int, int]) -> bytes:
    """Un `cmap` format 4, un segment par caractere plus le terminateur."""
    codes = sorted(correspondance)
    segments = [(c, c, (correspondance[c] - c) & 0xFFFF) for c in codes]
    segments.append((0xFFFF, 0xFFFF, 1))
    nb = len(segments)
    seg_x2 = nb * 2

    sous = bytearray()
    sous += struct.pack(">HHH", 4, 0, 0)  # format, longueur (recalculee), langue
    sous += struct.pack(">HHHH", seg_x2, 0, 0, 0)
    for _debut, fin, _delta in segments:
        sous += struct.pack(">H", fin)
    sous += struct.pack(">H", 0)  # reservedPad
    for debut, _fin, _delta in segments:
        sous += struct.pack(">H", debut)
    for _debut, _fin, delta in segments:
        sous += struct.pack(">H", delta)
    for _ in segments:
        sous += struct.pack(">H", 0)  # idRangeOffset
    struct.pack_into(">H", sous, 2, len(sous))

    entete = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12)
    return bytes(entete + sous)


def _table_name(famille: str) -> bytes:
    chaine = famille.encode("utf-16-be")
    nb = 1
    debut_chaines = 6 + 12 * nb
    entete = struct.pack(">HHH", 0, nb, debut_chaines)
    enregistrement = struct.pack(">HHHHHH", 3, 1, 0x0409, 1, len(chaine), 0)
    return entete + enregistrement + chaine


def _table_os2(graisse: int, italique: bool) -> bytes:
    bloc = bytearray(96)
    struct.pack_into(">H", bloc, 0, 2)  # version 2 : sxHeight et sCapHeight existent
    struct.pack_into(">h", bloc, 2, 500)
    struct.pack_into(">H", bloc, 4, graisse)
    struct.pack_into(">H", bloc, 62, 0x01 if italique else 0x40)
    struct.pack_into(">h", bloc, 86, 500)
    struct.pack_into(">h", bloc, 88, 700)
    return bytes(bloc)


def _assembler(tables: dict[str, bytes], signature: bytes = b"\x00\x01\x00\x00") -> bytes:
    noms = sorted(tables)
    debut = 12 + 16 * len(noms)
    corps = bytearray()
    enregistrements = bytearray()
    for nom in noms:
        donnees = tables[nom]
        offset = debut + len(corps)
        enregistrements += struct.pack(">4sIII", nom.encode("latin-1"), 0, offset, len(donnees))
        corps += donnees
        while len(corps) % 4:
            corps += b"\x00"
    entete = struct.pack(">4sHHHH", signature, len(noms), 0, 0, 0)
    return bytes(entete + enregistrements + corps)


def fabriquer_police(
    chemin: Path,
    *,
    famille: str = "Essai",
    units_per_em: int = 2048,
    chasses: dict[str, int] | None = None,
    ascender: int = 1900,
    descender: int = -400,
    line_gap: int = 0,
    graisse: int = 400,
    italique: bool = False,
    signature: bytes = b"\x00\x01\x00\x00",
) -> Path:
    """Une police sfnt minimale mais valide, aux chasses connues."""
    chasses = chasses or {"a": 1000, "b": 1200, "i": 500}
    # Le glyphe 0 est `notdef` ; les caracteres commencent au glyphe 1.
    ordre = list(chasses)
    correspondance = {ord(c): rang + 1 for rang, c in enumerate(ordre)}
    largeurs = [0] + [chasses[c] for c in ordre]
    tables = {
        "head": _table_head(units_per_em),
        "hhea": _table_hhea(ascender, descender, line_gap, len(largeurs)),
        "maxp": _table_maxp(len(largeurs)),
        "hmtx": _table_hmtx(largeurs),
        "cmap": _table_cmap(correspondance),
        "name": _table_name(famille),
        "OS/2": _table_os2(graisse, italique),
    }
    chemin.write_bytes(_assembler(tables, signature))
    return chemin


# ------------------------------------------------------------------ le lecteur


def test_lit_les_chasses_d_une_police_fabriquee(tmp_path: Path) -> None:
    fichier = fabriquer_police(tmp_path / "essai.ttf", chasses={"a": 1024, "b": 512})
    police = Police(fichier)
    assert police.units_per_em == 2048
    assert police.chasse_unites(ord("a")) == 1024
    # 1024/2048 = un demi-em ; a 24 points, cela fait exactement 12 points.
    largeur, absents = police.largeur("a", 24.0)
    assert largeur == pytest.approx(12.0)
    assert absents == []


def test_units_per_em_1000_n_est_pas_suppose_a_2048(tmp_path: Path) -> None:
    """Le piege de Marianne : une chasse identique, une echelle differente.

    Une implementation qui supposerait 2048 rendrait ici 12 points au lieu de
    24,576 -- un facteur 2,048, sur la police de l'Etat.
    """
    fichier = fabriquer_police(
        tmp_path / "mille.otf", units_per_em=1000, chasses={"a": 1024}, signature=b"OTTO"
    )
    police = Police(fichier)
    assert police.units_per_em == 1000
    largeur, _ = police.largeur("a", 24.0)
    assert largeur == pytest.approx(1024 * 24.0 / 1000)


def test_une_police_cff_sans_glyf_est_lisible(tmp_path: Path) -> None:
    """Exiger `glyf` ecarterait Marianne, qui n'en a pas."""
    fichier = fabriquer_police(tmp_path / "cff.otf", signature=b"OTTO")
    police = Police(fichier)
    assert not police.a_glyf
    assert police.chasse_unites(ord("a")) is not None


def test_un_caractere_absent_est_signale_et_non_remplace(tmp_path: Path) -> None:
    """La regle qui prime : une largeur inconnue ne se comble pas.

    Marianne ne porte pas U+202F, l'espace fine insecable de la typographie
    francaise. Lui preter une chasse moyenne donnerait une largeur credible et
    fausse -- c'est exactement le defaut que ce module existe pour empecher.
    """
    fichier = fabriquer_police(tmp_path / "trou.ttf", chasses={"a": 1000})
    police = Police(fichier)
    largeur, absents = police.largeur("a\u202fa", 24.0)
    assert absents == ["\u202f"]
    # La largeur rendue est celle des caracteres connus : le manquant compte
    # pour rien, il ne compte pas pour une moyenne.
    assert largeur == pytest.approx(2 * 1000 * 24.0 / 2048)


def test_la_hauteur_de_ligne_vient_de_la_police(tmp_path: Path) -> None:
    """Un facteur constant de 1,2 se tromperait de 20 % entre deux polices reelles."""
    serree = Police(
        fabriquer_police(tmp_path / "serree.ttf", ascender=1600, descender=-400, line_gap=0)
    )
    aeree = Police(
        fabriquer_police(tmp_path / "aeree.ttf", ascender=2000, descender=-600, line_gap=240)
    )
    assert serree.facteur_hauteur_de_ligne == pytest.approx(2000 / 2048)
    assert aeree.facteur_hauteur_de_ligne == pytest.approx(2840 / 2048)
    assert aeree.facteur_hauteur_de_ligne > serree.facteur_hauteur_de_ligne


def _assembler_collection(polices: list[dict[str, bytes]]) -> bytes:
    """Une collection `.ttc` conforme.

    Le detail qui compte, et qu'une concatenation naive rate : dans une
    collection, les enregistrements de table portent des offsets **absolus dans
    le fichier entier**, et non relatifs au debut de chaque police. Coller deux
    polices autonomes bout a bout produit donc un fichier dont la seconde
    designe les tables de la premiere.
    """
    nb = len(polices)
    entete = 12 + 4 * nb
    repertoires = [12 + 16 * len(tables) for tables in polices]
    debuts_repertoires: list[int] = []
    position = entete
    for taille in repertoires:
        debuts_repertoires.append(position)
        position += taille

    corps = bytearray()
    corps_debut = position
    blocs: list[list[tuple[str, int, int]]] = []
    for tables in polices:
        placees: list[tuple[str, int, int]] = []
        for nom in sorted(tables):
            donnees = tables[nom]
            placees.append((nom, corps_debut + len(corps), len(donnees)))
            corps += donnees
            while len(corps) % 4:
                corps += b"\x00"
        blocs.append(placees)

    sortie = bytearray()
    sortie += struct.pack(">4sHHI", b"ttcf", 1, 0, nb)
    for debut in debuts_repertoires:
        sortie += struct.pack(">I", debut)
    for placees in blocs:
        sortie += struct.pack(">4sHHHH", b"\x00\x01\x00\x00", len(placees), 0, 0, 0)
        for nom, offset, longueur in placees:
            sortie += struct.pack(">4sIII", nom.encode("latin-1"), 0, offset, longueur)
    sortie += corps
    return bytes(sortie)


def _tables_simples(chasse: int) -> dict[str, bytes]:
    largeurs = [0, chasse]
    return {
        "head": _table_head(2048),
        "hhea": _table_hhea(1900, -400, 0, len(largeurs)),
        "maxp": _table_maxp(len(largeurs)),
        "hmtx": _table_hmtx(largeurs),
        "cmap": _table_cmap({ord("a"): 1}),
        "name": _table_name("Collection"),
        "OS/2": _table_os2(400, False),
    }


def test_une_collection_ttc_expose_ses_deux_polices(tmp_path: Path) -> None:
    """Cambria est une collection : confondre les rangs donnerait les chasses
    d'une graisse pour une autre."""
    collection = _assembler_collection([_tables_simples(1000), _tables_simples(2000)])
    fichier = tmp_path / "collection.ttc"
    fichier.write_bytes(collection)

    assert len(collection_offsets(collection)) == 2
    assert Police(fichier, 0).chasse_unites(ord("a")) == 1000
    assert Police(fichier, 1).chasse_unites(ord("a")) == 2000
    with pytest.raises(SfntError, match="hors de la collection"):
        Police(fichier, 2)


def test_un_fichier_qui_n_est_pas_une_police_est_refuse(tmp_path: Path) -> None:
    fichier = tmp_path / "pas_une_police.ttf"
    fichier.write_bytes(b"ceci n'est pas une police")
    with pytest.raises(SfntError):
        Police(fichier)


# ------------------------------------------------------------------ le catalogue


def test_le_catalogue_resout_une_famille_fabriquee(tmp_path: Path) -> None:
    fabriquer_police(tmp_path / "a.ttf", famille="Fictive", chasses={"a": 1000})
    fabriquer_police(
        tmp_path / "b.ttf", famille="Fictive", chasses={"a": 1000}, graisse=700
    )
    catalogue = Catalogue([tmp_path])

    maigre = catalogue.resoudre("Fictive")
    gras = catalogue.resoudre("Fictive", gras=True)
    assert maigre is not None and gras is not None
    assert not maigre.est_gras
    assert gras.est_gras
    # La casse ne doit pas faire manquer une famille : les chartes ecrivent
    # « Marianne », les fichiers declarent parfois autrement.
    assert catalogue.resoudre("fICTIVE") is not None


def test_une_famille_absente_rend_none_et_non_une_autre_police(tmp_path: Path) -> None:
    """Choisir une police de remplacement en silence se tromperait d'environ 20 %."""
    fabriquer_police(tmp_path / "a.ttf", famille="Fictive")
    catalogue = Catalogue([tmp_path])
    assert catalogue.resoudre("Marianne") is None
    assert catalogue.police("Marianne") is None


def test_le_catalogue_fonctionne_sans_aucune_police(tmp_path: Path) -> None:
    """Le cas de l'integration continue : rien d'installe, et rien ne casse."""
    catalogue = Catalogue([tmp_path])
    etat = catalogue.etat()
    assert etat["familles"] == 0
    assert catalogue.resoudre("Calibri") is None


def test_un_fichier_abime_ne_fait_pas_tomber_le_balayage(tmp_path: Path) -> None:
    (tmp_path / "abime.ttf").write_bytes(b"\x00\x01\x00\x00 tronque")
    fabriquer_police(tmp_path / "bonne.ttf", famille="Fictive")
    catalogue = Catalogue([tmp_path])
    assert catalogue.resoudre("Fictive") is not None
    assert catalogue.etat()["illisibles"] >= 1


# ------------------------------------------------------------------ les regimes


def test_les_regimes_sont_une_liste_fermee() -> None:
    """Contrat partage avec le lot PDF : une cinquieme valeur serait un regime
    dont personne ne connait l'incertitude."""
    assert REGIMES == ("mesure", "exact", "estime", "indisponible")
    for regime in MESURES.values():
        assert regime.nom in REGIMES
        assert regime.origine in ORIGINES
        assert regime.sens in (*SENS, None)


def test_aucun_regime_livre_ne_sous_estime() -> None:
    """Le critere qui a fait ecarter Pillow.

    Une metrique qui surestime est penible ; une metrique qui sous-estime promet
    qu'un texte tient alors qu'il debordera. Seule la seconde erreur se voit, et
    elle se voit a la projection.
    """
    fautifs = [r.origine for r in MESURES.values() if r.sens == "sous_estime"]
    assert not fautifs, f"regime(s) au mauvais sens d'erreur : {fautifs}"


def test_chaque_regime_porte_son_incertitude_et_sa_mention() -> None:
    for origine, regime in MESURES.items():
        assert regime.mention.strip(), f"{origine} sans mention"
        if regime.nom == "indisponible":
            assert regime.incertitude_relative_pct is None
        else:
            assert isinstance(regime.incertitude_relative_pct, float)


def test_exact_nomme_la_methode_et_non_la_marge() -> None:
    """Divergence trouvee par croisement entre deux lots, resolue sans arbitrage.

    `exact` signifie « mesure sur les tables de la police elle-meme, sans
    estimation ». La somme des chasses est exacte ; ce qui s'y ajoute depend du
    **format de rendu**, pas du regime. Rattacher 0,62 % au regime faisait dire
    a `exact` deux choses differentes selon le format.
    """
    assert MESURES["fichier_police"].incertitude_relative_pct == 0.0

    # OOXML : le crenage resserre le texte, la somme des chasses surestime.
    assert incertitude_totale("fichier_police", "ooxml") == 0.62
    # PDF : la position de chaque glyphe est ecrite par le producteur -- la
    # somme des chasses **est** l'avance. Zero, structurellement.
    assert incertitude_totale("fichier_police", "pdf") == 0.0


def test_une_methode_estimee_ne_compte_pas_le_rendu_deux_fois() -> None:
    """Les 40,37 % ont ete mesures contre un moteur de rendu reel : ils
    contiennent deja le residu de crenage. Les additionner le compterait deux
    fois."""
    assert incertitude_totale("chasses_generiques", "ooxml") == 40.37
    assert incertitude_totale("chasses_generiques", "pdf") == 40.37


def test_un_format_de_rendu_inconnu_retombe_sur_le_plus_severe() -> None:
    assert incertitude_totale("fichier_police", "inconnu") == RESIDUS_DE_RENDU["ooxml"]


def test_indisponible_n_a_pas_d_incertitude_totale() -> None:
    assert incertitude_totale("aucune") is None


def test_la_durete_du_refus_suit_le_regime() -> None:
    """Refuser sur une estimation a plus ou moins 40 % bloquerait des textes
    qui tiennent ; laisser passer sur une mesure exacte laisserait deborder."""
    assert refus_ferme("exact") and refus_ferme("mesure")
    assert not refus_ferme("estime")
    assert not refus_ferme("indisponible")


def test_une_origine_inconnue_retombe_sur_indisponible() -> None:
    assert regime_pour("inventee").nom == "indisponible"


def test_les_constantes_partagees_sont_reexportees_et_non_recopiees() -> None:
    """Comparaison d'**identite**, et non de valeur.

    Une constante partagee entre deux lots se recopie facilement -- et une copie
    dans un ordre different passerait une comparaison de valeurs tout en faisant
    diverger les deux familles. Le pilote du lot PDF s'en est apercu sur
    `REGIMES` apres l'avoir duplique. `is` fait echouer la redeclaration.
    """
    import aiw.typo as paquet
    import aiw.typo.regimes as module

    assert paquet.REGIMES is module.REGIMES
    assert paquet.ORIGINES is module.ORIGINES
    assert paquet.SENS is module.SENS
    assert paquet.MESURES is module.MESURES
    assert paquet.TOLERANCE_EMU == module.TOLERANCE_EMU


def test_les_conversions_d_unites_sont_stables() -> None:
    assert points_en_emu(1.0) == 12_700
    assert emu_en_points(12_700) == pytest.approx(1.0)
    assert points_en_emu(emu_en_points(914_400)) == 914_400
