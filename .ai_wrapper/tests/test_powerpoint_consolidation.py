"""La consolidation : `pptx_inspect` et `pptx_op`, et ce qu'elle ne doit pas perdre.

Seize outils unitaires sont devenus deux gestes a operation nommee. L'echange
n'est acceptable qu'a trois conditions, et chacune a son test ici :

1. **aucun refus n'est perdu.** Une union discriminee doit refuser une operation
   inconnue, une valeur hors bornes et un parametre obligatoire absent **avant**
   que le corps de l'outil ne s'execute -- donc avant toute fenetre de
   validation, sur un document encore ferme ;
2. **la memorisation reste etroite.** « Ne plus me demander » porte sur *ce
   fichier et cette operation*. C'est la fusion qui creait le risque : un outil
   a douze operations dont la clef serait le seul chemin accorderait onze gestes
   qu'on n'a pas lus ;
3. **une omission reste une omission.** Trois operations laissent le controleur
   appliquer sa propre regle quand une taille manque -- taille native d'une
   image, 0,4 pouce par ligne d'un tableau. Transmettre `None` a la place
   remplacerait cette regle par du vide, **sans que l'apercu le montre**.

Les descriptions unifiees ont leur propre test : elles sont la contrepartie
documentaire de la fusion, et une unification qui laisserait un champ decrit
pour un seul de ses emplois serait pire que les quatre descriptions d'avant.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pydantic import TypeAdapter, ValidationError

from aiw.runtime import Runtime
from aiw.server import build_server
from aiw.tools._common import document_session_key
from aiw.tools.powerpoint_models import (
    OMETTRE_SI_NUL,
    OPERATIONS_DE_PAQUET,
    VERS_LE_CONTROLEUR,
    NiveauDeLecture,
    OperationPowerPoint,
)


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "deck.pptx"
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[1])
    # Un titre reel, et non une diapositive vide : `replace_text` **refuse** une
    # recherche sans occurrence, plutot que de laisser croire a une
    # modification silencieuse. Un deck vide ferait donc echouer les tests de
    # clef de session pour une raison qui n'a rien a voir avec eux.
    diapositive.shapes.title.text = "Titre temoin"
    # Une seconde diapositive : `move_slide` refuse un deplacement vers la
    # position deja occupee, ce qui est le bon comportement et rend un deck a
    # une seule diapositive inutilisable pour le tester.
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(chemin))
    return chemin


_operations = TypeAdapter(OperationPowerPoint)
_niveaux = TypeAdapter(NiveauDeLecture)


# ------------------------- 0. la traversee complete, que rien ne verifiait
#
# **Ce bloc existe parce que tout le reste du fichier passait au vert sur des
# outils entierement casses.** Les autres tests valident les modeles (pydantic
# en direct) et les apercus (le controleur en direct). Aucun n'appelait l'outil
# **par le chemin MCP**, et c'est la que le defaut vivait : `guarded()` recopie
# les parametres dans le journal d'audit, qui les serialise en JSON ; une
# operation pydantic n'est pas serialisable, et `json.dumps` levait **apres**
# que le travail a ete fait.
#
# `pptx_charte` portait le meme defaut **depuis le lot 2**, livre et coche vert
# avec seize tests. La lecon n'est pas « il manquait un test » mais : *un etage
# qu'aucun test ne traverse est un etage dont on ne sait rien*, quel que soit le
# nombre de tests des etages voisins.


async def test_chaque_outil_pptx_repond_par_le_chemin_mcp(
    runtime: Runtime, deck: Path
) -> None:
    """Les deux gestes consolides fonctionnent **appeles comme un agent les appelle**."""
    mcp = build_server(runtime)
    appels = [
        ("pptx_inspect", {"path": deck.name, "niveau": {"niveau": "structure"}}),
        ("pptx_inspect", {"path": deck.name, "niveau": {"niveau": "mises_en_page"}}),
        ("pptx_inspect", {"path": deck.name, "niveau": {"niveau": "contenu", "start": 0}}),
        ("pptx_inspect", {"path": deck.name, "niveau": {"niveau": "figures"}}),
        (
            # `pptx_op` a ete retire : l'ecriture passe desormais par le plan.
            "pptx_plan_add",
            {
                "path": deck.name,
                "etapes": [{"operation": "ecrire_notes", "slide_index": 0, "text": "N"}],
            },
        ),
        (
            "pptx_charte",
            {"path": deck.name, "params": {"operation": "fond", "role_de_theme": "accent1"}},
        ),
    ]
    for nom, arguments in appels:
        resultat = await mcp.call_tool(nom, arguments)
        contenu = getattr(resultat, "content", None) or []
        assert contenu, f"{nom} n'a rien rendu"


async def test_un_parametre_pydantic_est_journalisable(runtime: Runtime, deck: Path) -> None:
    """Le journal d'audit doit pouvoir ecrire ce que l'outil a recu.

    Contre-epreuve du correctif : on verifie que la **valeur reelle** part au
    journal, et non un `repr()` de secours. Un journal qui perdrait les
    parametres ne remplirait plus sa fonction -- repondre a « qu'est-ce que tu
    as fait ? ».
    """
    mcp = build_server(runtime)
    await mcp.call_tool(
        "pptx_plan_add",
        {
            "path": deck.name,
            "etapes": [{"operation": "ecrire_notes", "slide_index": 0, "text": "Temoin"}],
        },
    )
    dernieres = runtime.audit.tail(5)
    ligne = next(e for e in dernieres if e.get("tool") == "pptx_plan_add")
    params = ligne.get("params") or {}
    assert params.get("path") == deck.name
    etapes = params.get("etapes")
    assert isinstance(etapes, list) and etapes, f"les etapes ne sont pas depliees : {etapes!r}"
    assert etapes[0]["operation"] == "ecrire_notes"
    assert etapes[0]["text"] == "Temoin"
    # Et le tout doit se serialiser : c'est ce que fait le journal.
    json.dumps(params, ensure_ascii=False)


# ------------------------------------------------- 1. aucun refus n'est perdu


def test_une_operation_inconnue_est_refusee_avant_tout_effet() -> None:
    """Le catalogue est ferme, et il l'est **dans le schema**."""
    with pytest.raises(ValidationError):
        _operations.validate_python({"operation": "supprimer_le_fichier"})


def test_un_parametre_obligatoire_absent_est_refuse() -> None:
    """`supprimer_diapositive` sans index ne doit pas atteindre le controleur."""
    with pytest.raises(ValidationError) as refus:
        _operations.validate_python({"operation": "supprimer_diapositive"})
    assert "slide_index" in str(refus.value)


def test_une_valeur_hors_bornes_est_refusee() -> None:
    """Un index negatif, une largeur nulle : les bornes survivent a la fusion.

    C'est le point que la consolidation pouvait faire perdre sans bruit. Un
    geste a operation nommee qui accepterait un dictionnaire libre rendrait le
    meilleur score aux deux compteurs en supprimant exactement ces refus.
    """
    with pytest.raises(ValidationError):
        _operations.validate_python({"operation": "supprimer_diapositive", "slide_index": -1})
    with pytest.raises(ValidationError):
        _operations.validate_python(
            {
                "operation": "ajouter_bloc_de_texte",
                "slide_index": 0,
                "text": "x",
                "width_inches": 0,
            }
        )


def test_un_niveau_de_lecture_inconnu_est_refuse() -> None:
    with pytest.raises(ValidationError):
        _niveaux.validate_python({"niveau": "tout"})


def test_la_pagination_n_existe_que_pour_le_contenu() -> None:
    """`start` sur `structure` est refuse plutot qu'ignore en silence.

    Un enum simple (`niveau="structure"`, plus un `start` facultatif) aurait ete
    plus compact. Il aurait aussi accepte `start` la ou il ne veut rien dire, et
    un parametre accepte sans effet est un parametre dont l'agent croira qu'il a
    agi.
    """
    assert _niveaux.validate_python({"niveau": "contenu", "start": 3}).start == 3
    with pytest.raises(ValidationError):
        _niveaux.validate_python({"niveau": "structure", "start": 3})


def test_toutes_les_operations_du_catalogue_sont_validables() -> None:
    """La table de correspondance et l'union decrivent le meme catalogue.

    Sans ce test, une operation ajoutee a l'union sans entree dans
    `VERS_LE_CONTROLEUR` leverait un `KeyError` **apres** la validation, donc
    au moment de l'appel reel.
    """
    # **Deux unions depuis le retrait de `pptx_op`** : celles que le plan sait
    # enchainer, et les deux gestes de paquet qui ne s'y melangent pas. La table
    # de correspondance couvre les deux, et c'est leur reunion qu'elle doit
    # decrire exactement -- ni plus (une operation sans variante), ni moins (une
    # variante qui leverait un `KeyError` a l'appel).
    from aiw.tools.powerpoint_models import OperationDeFigure

    noms_de_l_union: set[str] = set()
    for union in (OperationPowerPoint, OperationDeFigure):
        for variante in union.__args__[0].__args__:  # type: ignore[attr-defined]
            noms_de_l_union.add(variante.model_fields["operation"].default)
    assert noms_de_l_union == set(VERS_LE_CONTROLEUR), (
        f"union sans correspondance : {sorted(noms_de_l_union - set(VERS_LE_CONTROLEUR))} ; "
        f"correspondance sans variante : {sorted(set(VERS_LE_CONTROLEUR) - noms_de_l_union)}"
    )
    assert set(VERS_LE_CONTROLEUR.values()) >= OPERATIONS_DE_PAQUET


# ------------------------------------- 2. la memorisation reste etroite


def test_la_clef_de_session_distingue_les_operations(runtime: Runtime, deck: Path) -> None:
    """Critere de livraison : la clef porte le fichier **et** le geste.

    Deux operations sur le meme fichier ne doivent pas partager une
    memorisation. C'est sur un outil a douze operations que la condition compte
    vraiment : accorder un remplacement de texte n'accorde pas une pose de
    graphique.
    """
    controleur = runtime.powerpoint()
    notes = controleur.preview_edit(deck.name, "set_notes", {"slide_index": 0, "text": "a"})
    texte = controleur.preview_edit(
        deck.name,
        "replace_text",
        {"search": "Titre", "replace": "Intitule", "match_case": True},
    )
    clef_notes = document_session_key(notes)
    clef_texte = document_session_key(texte)
    assert clef_notes and clef_texte
    assert clef_notes != clef_texte, (
        "deux gestes de nature differente partagent une memorisation : "
        f"{clef_notes!r}"
    )
    assert clef_notes.endswith("::set_notes")


def test_toutes_les_operations_rendent_une_clef_distincte(
    runtime: Runtime, deck: Path
) -> None:
    """Aucune paire d'operations ne se confond dans la memorisation.

    Le test precedent n'en compare que deux : il passerait si dix des douze
    operations rendaient la meme clef.
    """
    controleur = runtime.powerpoint()
    charges: dict[str, dict[str, Any]] = {
        "set_notes": {"slide_index": 0, "text": "a"},
        "replace_text": {"search": "Titre", "replace": "Intitule", "match_case": True},
        "add_slide": {"layout": 1, "title": "t", "body": ""},
        "delete_slide": {"slide_index": 0},
        "move_slide": {"slide_index": 0, "vers": 1},
    }
    clefs = set()
    for operation, params in charges.items():
        apercu = controleur.preview_edit(deck.name, operation, params)
        clefs.add(document_session_key(apercu))
    assert len(clefs) == len(charges), f"clefs confondues : {sorted(clefs)}"


# --------------------------------- 3. une omission reste une omission


def test_une_largeur_omise_n_est_pas_transmise() -> None:
    """`None` et « absent » ne veulent pas dire la meme chose au controleur.

    Pour une image, une largeur absente conserve la taille native ; un `None`
    transmis tel quel la remplacerait. L'ecart ne se verrait pas dans l'apercu,
    qui montrerait une image -- mais pas sa taille attendue.
    """
    operation = _operations.validate_python(
        {"operation": "ajouter_image", "slide_index": 0, "image_path": "logo.png"}
    )
    charge = operation.model_dump()
    assert charge["width_inches"] is None
    params = {
        cle: valeur
        for cle, valeur in charge.items()
        if not (valeur is None and cle in OMETTRE_SI_NUL)
    }
    assert "width_inches" not in params
    assert "image_path" in params


def test_une_largeur_fournie_est_bien_transmise() -> None:
    """Le contre-exemple : sans lui, un filtre trop large passerait le test."""
    operation = _operations.validate_python(
        {
            "operation": "ajouter_image",
            "slide_index": 0,
            "image_path": "logo.png",
            "width_inches": 3.5,
        }
    )
    charge = operation.model_dump()
    params = {
        cle: valeur
        for cle, valeur in charge.items()
        if not (valeur is None and cle in OMETTRE_SI_NUL)
    }
    assert params["width_inches"] == 3.5


# ------------------------------------- les descriptions unifiees


async def test_chaque_champ_homonyme_n_a_qu_une_description(runtime: Runtime) -> None:
    """La contrepartie documentaire de la fusion, verifiee sur l'instance.

    Avant consolidation, `width_inches` portait **quatre** descriptions
    distinctes sur cinq emplois, `slide_index` **trois** sur dix. Les fondre
    etait la condition posee a la consolidation. Ce test la rend permanente :
    un champ homonyme redecrit localement le ferait echouer.
    """
    outils = await build_server(runtime).list_tools()
    schema = next(
        (getattr(o, "input_schema", None) or {}) for o in outils if o.name == "pptx_plan_add"
    )
    defs = schema.get("$defs") or {}
    assert defs, "le schema de pptx_plan_add ne porte aucun $defs : rien n'est mesure."

    descriptions: dict[str, set[str]] = {}
    for corps in defs.values():
        for champ, sous in (corps.get("properties") or {}).items():
            if "description" in sous:
                descriptions.setdefault(champ, set()).add(sous["description"])

    multiples = {c: d for c, d in descriptions.items() if len(d) > 1}
    assert not multiples, (
        "champ(s) homonyme(s) a plusieurs descriptions : "
        + ", ".join(f"{c} ({len(d)})" for c, d in sorted(multiples.items()))
    )


async def test_les_descriptions_partagees_ne_sont_ecrites_qu_une_fois(
    runtime: Runtime,
) -> None:
    """Elles vivent en `$defs`, pas recopiees dans chaque variante.

    Ce n'est pas de l'esthetique de schema : recopiees, les six descriptions
    unifiees pesaient 5 649 c. pour 966 c. de texte distinct -- **4 683 c. de
    pure redite, un quart du schema**. `TypeAliasType` les hisse en `$defs`
    sans etage d'appel supplementaire et sans toucher aux defauts.
    """
    outils = await build_server(runtime).list_tools()
    schema = next(
        (getattr(o, "input_schema", None) or {}) for o in outils if o.name == "pptx_plan_add"
    )
    brut = json.dumps(schema, ensure_ascii=False)
    for alias in ("IndexDeDiapositive", "Largeur", "BordGauche", "TextePose"):
        assert f'"{alias}"' in brut, f"{alias} n'est pas hisse en $defs"
    # La description de l'index de diapositive est portee par dix operations.
    # Elle ne doit apparaitre qu'une fois dans tout le schema.
    assert brut.count("Index de la diapositive visee") == 1, (
        "la description partagee est recopiee : la factorisation ne s'applique plus."
    )


async def test_les_defauts_survivent_a_la_factorisation(runtime: Runtime) -> None:
    """Le point qui avait fait ecarter un modele imbrique, verifie ici.

    Un `$ref` partage n'a de valeur que s'il laisse chaque operation garder son
    propre defaut. Une largeur uniformisee a 8 pouces changerait silencieusement
    un graphique, et rien dans le fichier produit ne le dirait.
    """
    outils = await build_server(runtime).list_tools()
    schema = next(
        (getattr(o, "input_schema", None) or {}) for o in outils if o.name == "pptx_plan_add"
    )
    defs = schema["$defs"]
    assert defs["AjouterBlocDeTexte"]["properties"]["width_inches"]["default"] == 8.0
    # `AjouterGraphique` vit desormais dans `pptx_figure_op` : les deux gestes de
    # paquet ont quitte le plan. La verification porte donc sur **les deux**
    # schemas -- c'est la meme largeur partagee, et elle doit garder deux
    # defauts distincts de part et d'autre.
    figures = next(
        (getattr(o, "input_schema", None) or {})
        for o in outils
        if o.name == "pptx_figure_op"
    )
    assert figures["$defs"]["AjouterGraphique"]["properties"]["width_inches"]["default"] == 6.0
    assert defs["AjouterTableau"]["properties"]["top_inches"]["default"] == 1.5
    assert defs["AjouterBlocDeTexte"]["properties"]["top_inches"]["default"] == 1.0
    # Et l'optionalite, elle aussi, reste propre a l'operation.
    assert defs["AjouterImage"]["properties"]["width_inches"]["default"] is None
