"""Les quatre gardes du lot 0 de la refonte cartographique (to_do §2.2).

Ecrites **avant** le module qu'elles gouverneront : au lot 0, ce qui allait
devenir `aiw.mapping` (livre depuis sous le nom `aiw.mapping_refonte`, fusionne
dans `aiw.mapping` une fois la bascule terminee) ne portait encore aucune
classe `Carte`, aucun lecteur, aucun ecrivain, aucun outil MCP -- c'est le
lot 0 (« aucun code de traitement »). Chaque garde est donc exercee ici sur
des fixtures fabriquees dans ce fichier, jamais sur le module reel, sauf la
garde n3 qui se retourne aussi sur ce paquet lui-meme (a l'exclusion du
socle `primitives/`, qui ne suit pas le meme idiome -- voir le test dedie
plus bas) : c'est le seul moyen de prouver qu'une garde ecrite sur un
catalogue vide mord reellement, plutot que de passer au vert en ne
verifiant rien (le garde-fou que le to_do §2.2 demande sur chaque garde).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from aiw.errors import MappingError
from aiw.mapping import objects
from aiw.mapping.gardes import chemins, empreinte, hierarchie, schema

# ============================================================ garde n1 : schemas MCP


def test_detecte_un_parametre_de_geometrie_a_plat() -> None:
    schema_outil = {
        "type": "object",
        "properties": {"layer_id": {"type": "string"}, "geometrie": {"type": "object"}},
    }
    manquements = schema.verifier_schema_outil("map_op", schema_outil)
    assert any("geometrie" in m for m in manquements)


def test_detecte_une_geometrie_logee_un_cran_plus_bas() -> None:
    """Le cas precis que le lot diapositives a mesure avoir manque :
    un predicat qui ne descend pas dans `$defs`/`items` laisse passer une
    structure interdite un niveau plus bas."""
    schema_outil = {
        "type": "object",
        "properties": {
            "etapes": {
                "type": "array",
                "items": {
                    "$defs": {"Coup": {"type": "object", "properties": {"wkt": {"type": "string"}}}},
                    "$ref": "#/$defs/Coup",
                },
            }
        },
    }
    manquements = schema.verifier_schema_outil("map_plan_add", schema_outil)
    assert any("wkt" in m for m in manquements), (
        "la geometrie logee dans items.$defs doit etre vue, sinon la garde ne "
        "descend pas assez loin"
    )


def test_detecte_un_code_epsg_nu() -> None:
    schema_outil = {"type": "object", "properties": {"code_epsg": {"type": "string"}}}
    manquements = schema.verifier_schema_outil("map_load_file", schema_outil)
    assert any("code_epsg" in m for m in manquements)


def test_detecte_un_parametre_de_decoupage() -> None:
    schema_outil = {"type": "object", "properties": {"taille_tuile": {"type": "integer"}}}
    manquements = schema.verifier_schema_outil("map_load_file", schema_outil)
    assert any("taille_tuile" in m for m in manquements), (
        "le decoupage en sous-cartes est automatique et jamais expose (§4.1.1) : "
        "un parametre qui le nomme doit etre refuse"
    )


def test_detecte_une_emprise_en_tableau_nu() -> None:
    schema_outil = {
        "type": "object",
        "properties": {"extent": {"type": "array", "items": {"type": "number"}}},
    }
    manquements = schema.verifier_schema_outil("map_op", schema_outil)
    assert any("sans origine" in m for m in manquements)


def test_accepte_une_emprise_qui_exige_son_origine() -> None:
    schema_outil = {
        "type": "object",
        "properties": {
            "extent": {
                "type": "object",
                "properties": {"literal": {"type": "array"}, "origine": {"type": "string"}},
                "required": ["literal", "origine"],
            }
        },
    }
    manquements = schema.verifier_schema_outil("map_op", schema_outil)
    assert manquements == []


def test_detecte_un_dictionnaire_libre() -> None:
    schema_outil = {
        "type": "object",
        "properties": {"params": {"type": "object", "additionalProperties": True}},
    }
    manquements = schema.verifier_schema_outil("map_op", schema_outil)
    assert any("dictionnaire libre" in m for m in manquements)


def test_detecte_un_objet_sans_schema() -> None:
    schema_outil = {"type": "object", "properties": {"spec": {"type": "object"}}}
    manquements = schema.verifier_schema_outil("map_load_file", schema_outil)
    assert any("sans schema" in m for m in manquements)


def test_accepte_un_schema_propre() -> None:
    """Garde-fou sur la garde : elle ne doit pas refuser ce qui est correct."""
    schema_outil = {
        "type": "object",
        "properties": {
            "run_id": {"type": "string"},
            "layer_id": {"type": "string"},
            "spec": {
                "type": "object",
                "properties": {"couche": {"type": "string"}},
                "required": ["couche"],
            },
        },
    }
    assert schema.verifier_schema_outil("map_describe", schema_outil) == []


def test_sous_schemas_descend_reellement() -> None:
    """Garde-fou explicite sur `sous_schemas` : une boucle qui ne visite rien
    ferait passer toutes les gardes ci-dessus au vert sans raison."""
    profond = {"a": {"b": {"c": [{"d": {"type": "string"}}]}}}
    trouves = schema.sous_schemas(profond)
    assert any("d" in s for s in trouves), "le parcours n'a pas atteint le fond de la structure"
    assert len(trouves) >= 4


# ================================================== garde n2 : hierarchie de classes


class _CarteFactice:
    @objects.garantie
    def refuser_si_incoherent(self, motif: str) -> list[str]:
        return [f"incoherence : {motif}"]

    def __geometrie_brute(self) -> str:  # nom mangle deliberement, voir plus bas
        return "polygone brut"

    def action_publique(self) -> str:
        return self.__geometrie_brute()  # appel legitime, depuis l'interieur de la classe


class _FilleConforme(_CarteFactice):
    @objects.garantie
    def refuser_si_incoherent(self, motif: str) -> list[str]:
        base = super().refuser_si_incoherent(motif)
        return [*base, "verification supplementaire"]


class _FilleDefaillante(_CarteFactice):
    @objects.garantie
    def refuser_si_incoherent(self, motif: str) -> list[str]:
        # Affaiblit le refus de la classe mere sans le dire : ne fait rien.
        return []


class _FilleQuiN_herite_Que(_CarteFactice):
    """Ne redefinit rien : rien a verifier pour cette classe."""


def test_detecte_une_sous_classe_qui_affaiblit_un_refus() -> None:
    manquements = hierarchie.verifier_appels_super((_CarteFactice, _FilleDefaillante))
    assert any("_FilleDefaillante" in m for m in manquements), (
        "une sous-classe qui redefinit une methode @garantie sans appeler "
        "super() doit etre detectee -- c'est exactement l'interdit n10"
    )


def test_accepte_une_sous_classe_qui_appelle_super() -> None:
    manquements = hierarchie.verifier_appels_super((_CarteFactice, _FilleConforme))
    assert manquements == []


def test_ignore_une_sous_classe_qui_n_a_rien_redefini() -> None:
    manquements = hierarchie.verifier_appels_super((_CarteFactice, _FilleQuiN_herite_Que))
    assert manquements == []


def test_methodes_garanties_trouve_reellement_la_methode_marquee() -> None:
    """Garde-fou : si `@garantie` ne marquait rien, la garde precedente
    passerait toujours au vert, quoi qu'on ecrive dans les sous-classes."""
    trouvees = hierarchie.methodes_garanties(_CarteFactice)
    assert "refuser_si_incoherent" in trouvees


def _outil_fautif(carte: _CarteFactice) -> str:
    return carte._CarteFactice__geometrie_brute()  # noqa: SLF001 -- exactement ce qu'on refuse


def _outil_correct(carte: _CarteFactice) -> str:
    return carte.action_publique()


def test_detecte_un_acces_direct_a_une_methode_mangee() -> None:
    manquements = hierarchie.verifier_aucun_acces_mangle_hors_classe([_outil_fautif])
    assert manquements, "un outil qui ecrit le nom mangle en toutes lettres doit etre refuse"


def test_accepte_un_outil_qui_ne_touche_que_le_public() -> None:
    manquements = hierarchie.verifier_aucun_acces_mangle_hors_classe([_outil_correct])
    assert manquements == []


def test_carte_classes_porte_exactement_les_deux_classes_du_lot_1() -> None:
    """Le catalogue etait vide au lot 0 (comme celui de PowerPoint l'a ete a
    son lot 2) ; le lot 1 l'a peuple de CarteVecteur et CarteRaster, et
    d'elles seules -- aucune racine commune (decision du dossier B)."""
    from aiw.mapping.carte_raster import CarteRaster
    from aiw.mapping.carte_vecteur import CarteVecteur

    assert set(objects.carte_classes()) == {CarteVecteur, CarteRaster}


def test_garde_n2_ne_trouve_aucun_manquement_sur_le_catalogue_reel() -> None:
    """La garde s'applique desormais pour de vrai, pas seulement sur des
    classes fabriquees : aucune des deux classes reelles n'a de parent dans
    le catalogue, donc rien a verifier -- mais l'appel doit reussir sans
    lever, sur les objets reels."""
    assert hierarchie.verifier_appels_super(objects.carte_classes()) == []


# =================================================== garde n3 : chemins et gardiens


def _ecrire_module(tmp_path: Path, code: str) -> Path:
    chemin = tmp_path / "module_essai.py"
    chemin.write_text(textwrap.dedent(code), encoding="utf-8")
    return chemin


def test_detecte_tempfile_mkdtemp(tmp_path: Path) -> None:
    chemin = _ecrire_module(
        tmp_path,
        """
        import tempfile

        def f():
            return tempfile.mkdtemp()
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any("tempfile.mkdtemp" in m for m in manquements)


def test_detecte_open_nu(tmp_path: Path) -> None:
    chemin = _ecrire_module(
        tmp_path,
        """
        def f():
            with open("/tmp/x", "w") as h:
                h.write("y")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any("open() nu" in m for m in manquements)


def test_detecte_une_ecriture_sans_gardien(tmp_path: Path) -> None:
    chemin = _ecrire_module(
        tmp_path,
        """
        from pathlib import Path

        def f():
            Path("/tmp/x").write_text("y")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any("write_text" in m for m in manquements)


def test_accepte_une_ecriture_derivee_d_un_resolve(tmp_path: Path) -> None:
    """Garde-fou sur la garde : elle ne doit pas refuser l'idiome correct."""
    chemin = _ecrire_module(
        tmp_path,
        """
        def f(guard):
            cible = guard.resolve("sortie.txt")
            cible.write_text("y")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert manquements == []


def test_accepte_un_copy_qui_n_est_pas_shutil(tmp_path: Path) -> None:
    """Faux positif reel trouve en appliquant la garde au lot 2 :
    `frame.copy()` (pandas/geopandas) n'est pas `shutil.copy()`, et ne doit
    pas etre confondu avec lui au seul nom de methode."""
    chemin = _ecrire_module(
        tmp_path,
        """
        def f(frame):
            return frame.copy()
        """,
    )
    assert chemins.verifier_fichier(chemin) == []


def test_detecte_shutil_copy_vers_une_cible_non_gardee(tmp_path: Path) -> None:
    chemin = _ecrire_module(
        tmp_path,
        """
        import shutil

        def f(source_gardee):
            shutil.copy(source_gardee, "/tmp/ailleurs")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any("shutil.copy" in m for m in manquements)


def test_accepte_un_replace_qui_n_est_pas_celui_d_un_chemin(tmp_path: Path) -> None:
    """Faux positif reel trouve en appliquant la garde au lot 2 :
    `aires.replace(0, np.nan)` (une Series pandas, dans `densite`) n'est pas
    `Path.replace()`, et etait pourtant flague au seul nom de methode --
    meme defaut que `frame.copy()` confondu avec `shutil.copy()`."""
    chemin = _ecrire_module(
        tmp_path,
        """
        def f(aires):
            import numpy as np
            return aires.replace(0, np.nan)
        """,
    )
    assert chemins.verifier_fichier(chemin) == []


def test_accepte_un_rename_qui_n_est_pas_celui_d_un_chemin(tmp_path: Path) -> None:
    """Meme faux positif, pour l'autre nom ambigu : `DataFrame.rename()`."""
    chemin = _ecrire_module(
        tmp_path,
        """
        def f(frame):
            return frame.rename(columns={"a": "b"})
        """,
    )
    assert chemins.verifier_fichier(chemin) == []


def test_detecte_un_replace_sur_un_chemin_construit_sans_gardien(tmp_path: Path) -> None:
    """Le vrai positif que la restriction ne doit pas perdre : un `Path(...)`
    construit directement, jamais passe par un gardien, puis ecrit avec
    `.replace()`."""
    chemin = _ecrire_module(
        tmp_path,
        """
        from pathlib import Path

        def f():
            Path("/tmp/x").replace("/tmp/y")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any(".replace()" in m for m in manquements)


def test_detecte_un_rename_sur_un_chemin_construit_sans_gardien(tmp_path: Path) -> None:
    chemin = _ecrire_module(
        tmp_path,
        """
        from pathlib import Path

        def f():
            Path("/tmp/x").rename("/tmp/y")
        """,
    )
    manquements = chemins.verifier_fichier(chemin)
    assert any(".rename()" in m for m in manquements)


def test_verifier_paquet_sur_mapping_refonte_ne_leve_aucun_manquement() -> None:
    """Le paquet lot 0 s'applique la garde a lui-meme : c'est le seul moyen de
    savoir, avant tout code de traitement, qu'elle ne produira pas de faux
    positifs sur l'idiome reel du depot.

    Exclut `primitives/` (le socle repris de l'ancien `aiw/mapping/`, fusionne
    ici lors du regroupement des deux paquets) : ses fonctions recoivent des
    chemins deja resolus par leur appelant, un niveau que l'heuristique de
    cette garde -- qui ne voit qu'un `.resolve()` local a la meme fonction --
    ne peut pas remonter. L'exclusion est passee a `verifier_paquet()` pour ce
    seul test, plutot que d'elargir celle de la garde elle-meme.
    """
    racine = Path(__file__).resolve().parents[1] / "src" / "aiw" / "mapping"
    exclus = ("gardes", "primitives")
    parcourus = [
        f for f in racine.rglob("*.py") if not set(exclus) & set(f.relative_to(racine).parts)
    ]
    assert len(parcourus) >= 2, "garde-fou : la garde doit avoir reellement parcouru des fichiers"
    assert chemins.verifier_paquet(racine, exclus=exclus) == []


def test_alerte_si_le_dossier_de_travail_tombe_dans_le_projet(tmp_path: Path) -> None:
    projet = tmp_path / "depot"
    travail = projet / ".mapping-travail"
    travail.mkdir(parents=True)
    alerte = chemins.alerte_si_perimetre_contient_projet(travail, projet)
    assert alerte is not None
    assert "hors de la passerelle" in alerte


def test_pas_d_alerte_si_les_deux_dossiers_sont_disjoints(tmp_path: Path) -> None:
    projet = tmp_path / "depot"
    projet.mkdir()
    travail = tmp_path / "ailleurs" / ".mapping-travail"
    travail.mkdir(parents=True)
    assert chemins.alerte_si_perimetre_contient_projet(travail, projet) is None


def test_pas_d_alerte_quand_le_projet_est_indetermine(tmp_path: Path) -> None:
    """CLAUDE_PROJECT_DIR absent : etat indetermine, pas un risque confirme
    (voir la synthese, §6). La politique de repli est au lot 1, pas ici."""
    travail = tmp_path / ".mapping-travail"
    travail.mkdir()
    assert chemins.alerte_si_perimetre_contient_projet(travail, None) is None


# ==================================================== garde n4 : empreinte du chantier


def test_empreinte_est_stable_sur_la_meme_structure() -> None:
    structure = {"sources": ["a", "b"], "etapes": [{"operation": "tampon", "distance": 10}]}
    assert empreinte.empreinte_structure(structure) == empreinte.empreinte_structure(structure)


def test_empreinte_ignore_l_ordre_de_construction_des_cles() -> None:
    """La serialisation est canonique (cles triees) : deux structures logiquement
    identiques mais construites dans un ordre different rendent la meme empreinte."""
    a = {"b": 2, "a": 1}
    b = {}
    b["a"] = 1
    b["b"] = 2
    assert empreinte.empreinte_structure(a) == empreinte.empreinte_structure(b)


def test_empreinte_change_si_une_etape_est_ajoutee() -> None:
    avant = {"etapes": [{"operation": "tampon"}]}
    apres = {"etapes": [{"operation": "tampon"}, {"operation": "intersection"}]}
    assert empreinte.empreinte_structure(avant) != empreinte.empreinte_structure(apres)


def test_verifier_empreinte_leve_sur_toute_divergence() -> None:
    """**Le fait central de la garde n4.** Une etape inseree entre l'affichage
    et l'execution doit faire echouer l'execution, pas passer."""
    affiche = {"etapes": [{"operation": "tampon"}]}
    empreinte_affichee = empreinte.empreinte_structure(affiche)

    execute = {"etapes": [{"operation": "tampon"}, {"operation": "intersection_injectee"}]}
    with pytest.raises(MappingError, match="Empreinte de chantier invalide"):
        empreinte.verifier_empreinte(execute, empreinte_affichee)


def test_verifier_empreinte_accepte_une_structure_inchangee() -> None:
    structure = {"etapes": [{"operation": "tampon"}]}
    empreinte.verifier_empreinte(structure, empreinte.empreinte_structure(structure))
