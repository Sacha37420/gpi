"""Le plan d'analyse : declare en un bloc, calcule en entier, valide une fois.

Remplace le modele d'execution par `run_id` persistant entre appels
(to_do_analysis_refonte.md §2). Un plan declare ses **sources**, ses **etapes**
et sa **sortie** ; `construire()` l'execute reellement, en memoire, avant
qu'aucune fenetre ne s'ouvre ; le seul geste qui reste a valider est
l'ecriture du rapport deja assemble.

« Aucun calcul ne part avant validation » se lit « aucun effet n'atteint
l'utilisateur avant validation » : chaque etape tourne pour de vrai ici, et
c'est ce qui permet de montrer des chiffres reels plutot qu'une prevision.

Quatre regles portent ce fichier :

* **deux niveaux seulement** -- sources, puis etapes d'operation. CALCULATE et
  DQC sont des parametres d'une etape, jamais des etapes (§2.2) ;
* **une etape ne prend en entree que des sources**, jamais la sortie d'une
  autre etape : un modele, une partition, un automate sont des productions
  terminales, et aucune primitive ne sait reevaluer honnetement sur un pli un
  objet entraine sur l'ensemble complet (§1.3) ;
* **une seule structure canonique** nourrit le texte affiche et l'empreinte --
  jamais une reconstruction separee pour l'un ou pour l'autre ;
* **`resultats_rendus_a_l_agent` ne designe que des cles de premier niveau**
  du resume deja calcule (§2.4) : aucun chemin d'attribut, aucun `getattr` en
  chaine, rien qui ferait *sortir* la structure interne d'un objet Python.

Aucun objet de ce module ne porte de chemin resolu ni de gardien (danger n2) :
une source garde le chemin **tel que declare**, que le controleur resout a
chaque usage.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..config import AnalysisConfig
from ..empreinte import empreinte_structure, json_sur, verifier_empreinte
from ..errors import AnalysisError
from .plan_catalogue import (
    CATALOGUE,
    ContexteEtape,
    JeuEnMemoire,
    operation,
    verifier_coherence,
)
from .report import Document, e, nombre

#: Un nom de source ou d'etape sert d'ancre dans le rapport et de cle dans les
#: resultats rendus a l'agent : il n'est pas libre, et il n'est pas normalise
#: en silence -- le nom declare est celui qui revient.
_NOM_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

_HINT = (
    "Un plan d'analyse declare des sources, des etapes qui nomment leurs entrees parmi "
    "ces sources, et une sortie. analysis_plan_construire l'execute en entier avant que "
    "rien ne soit montre ; ajuster une etape, c'est rappeler cet outil avec le plan revise."
)

_HINT_EMPREINTE = (
    "Le plan a change entre son affichage et son execution. Rappelle "
    "analysis_plan_construire et recopie l'empreinte qu'il rend."
)


def _refuser(message: str) -> AnalysisError:
    return AnalysisError(message, hint=_HINT)


def _verifier_nom(nom: Any, quoi: str) -> str:
    if not isinstance(nom, str) or not _NOM_RE.match(nom):
        raise _refuser(
            f"{quoi} {nom!r} invalide : attendu des minuscules, chiffres, '_' ou '-', "
            "40 caracteres au plus, sans majuscule ni espace."
        )
    return nom


# ============================================================== declaration


@dataclass(frozen=True)
class SourcePlan:
    """Un fichier de l'utilisateur a lire. `chemin` est celui **declare**,
    relatif au dossier autorise -- jamais un chemin resolu."""

    nom: str
    chemin: str
    display_path: str
    spec: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _verifier_nom(self.nom, "Nom de source")
        if not isinstance(self.chemin, str) or not self.chemin.strip():
            raise _refuser(f"Source '{self.nom}' : `chemin` vide.")
        if not isinstance(self.spec, dict):
            raise _refuser(f"Source '{self.nom}' : `spec` doit etre un objet.")


@dataclass(frozen=True)
class EtapePlan:
    """Une operation du catalogue ferme, ses sources, ses parametres."""

    nom_sortie: str
    domaine: str
    operation: str
    entrees: tuple[str, ...]
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _verifier_nom(self.nom_sortie, "Nom d'etape")
        object.__setattr__(self, "entrees", tuple(self.entrees))
        if not isinstance(self.params, dict):
            raise _refuser(f"Etape '{self.nom_sortie}' : `params` doit etre un objet.")


@dataclass(frozen=True)
class DemandeResultats:
    """Les cles du resume d'une etape a rendre a l'agent."""

    etape: str
    champs: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "champs", tuple(self.champs))
        if not self.champs:
            raise _refuser(
                f"`resultats_rendus_a_l_agent` : aucune cle demandee pour '{self.etape}'."
            )
        for champ in self.champs:
            if not isinstance(champ, str) or not champ:
                raise _refuser(
                    f"`resultats_rendus_a_l_agent` : cle {champ!r} invalide pour "
                    f"'{self.etape}' -- une cle est une chaine non vide."
                )
        doublons = sorted({c for c in self.champs if self.champs.count(c) > 1})
        if doublons:
            raise _refuser(
                f"`resultats_rendus_a_l_agent` : cle(s) demandee(s) deux fois pour "
                f"'{self.etape}' : {', '.join(doublons)}."
            )


@dataclass(frozen=True)
class SortiePlan:
    """Le rapport a ecrire, et ce qui revient a l'agent."""

    rapport_chemin: str
    rapport_display_path: str
    resultats: tuple[DemandeResultats, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "resultats", tuple(self.resultats))
        if not isinstance(self.rapport_chemin, str) or not self.rapport_chemin.lower().endswith(
            ".html"
        ):
            raise _refuser(
                f"Le rapport doit etre un fichier .html, recu {self.rapport_chemin!r}."
            )


@dataclass(frozen=True)
class PlanAnalyse:
    """La declaration complete, validee **entierement a la construction**.

    Noms uniques, couples du catalogue ferme, arite par operation, parametres
    admis, entrees designant des sources, etapes demandees en sortie
    existantes : tout ce qui se verifie sans rien calculer est verifie ici,
    avant qu'aucun fichier ne soit lu. Ce qui depend du calcul -- la presence
    d'une cle dans un resume -- attend `construire()`.
    """

    sources: tuple[SourcePlan, ...]
    etapes: tuple[EtapePlan, ...]
    sortie: SortiePlan

    def __post_init__(self) -> None:
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "etapes", tuple(self.etapes))

        if not self.sources:
            raise _refuser("Un plan exige au moins une source.")
        if not self.etapes:
            raise _refuser(
                "Un plan exige au moins une etape : sans operation, il n'y a rien a rapporter."
            )

        sources: set[str] = set()
        for source in self.sources:
            if source.nom in sources:
                raise _refuser(f"Le nom '{source.nom}' est porte par plus d'une source.")
            sources.add(source.nom)

        etapes: dict[str, EtapePlan] = {}
        for etape in self.etapes:
            if etape.nom_sortie in sources or etape.nom_sortie in etapes:
                raise _refuser(
                    f"L'etape '{etape.nom_sortie}' porte un nom deja utilise par une source "
                    "ou une etape anterieure. Donne un `nom_sortie` distinct."
                )
            entree = operation(etape.domaine, etape.operation)

            if len(etape.entrees) != entree.arite:
                raise _refuser(
                    f"Etape '{etape.nom_sortie}' ({etape.domaine}/{etape.operation}) : "
                    f"{entree.arite} source(s) attendue(s), {len(etape.entrees)} donnee(s)."
                )
            if len(set(etape.entrees)) != len(etape.entrees):
                raise _refuser(
                    f"Etape '{etape.nom_sortie}' ({etape.domaine}/{etape.operation}) : la meme "
                    "source est nommee deux fois. Une operation a deux entrees en prend deux "
                    "distinctes ; si les deux signaux vivent dans un meme fichier, declare-le "
                    "deux fois sous deux noms."
                )
            for nom in etape.entrees:
                if nom in etapes:
                    anterieure = etapes[nom]
                    raise _refuser(
                        f"Etape '{etape.nom_sortie}' : '{nom}' est le resultat de l'operation "
                        f"{anterieure.domaine}/{anterieure.operation}, pas un jeu de donnees. "
                        "Aucune etape ne peut prendre en entree la production d'une autre "
                        "etape : un modele entraine sur l'ensemble ne se reevalue pas "
                        "honnetement sur un pli qu'il a vu."
                    )
                if nom not in sources:
                    raise _refuser(
                        f"Etape '{etape.nom_sortie}' : source '{nom}' inconnue. Sources "
                        f"declarees : {', '.join(sorted(sources))}."
                    )

            manquants = [p for p in entree.requis if p not in etape.params]
            if manquants:
                raise _refuser(
                    f"Etape '{etape.nom_sortie}' ({etape.domaine}/{etape.operation}) : "
                    f"parametre(s) obligatoire(s) absent(s) : {', '.join(manquants)}."
                )
            inconnus = sorted(p for p in etape.params if p not in entree.admis)
            if inconnus:
                raise _refuser(
                    f"Etape '{etape.nom_sortie}' ({etape.domaine}/{etape.operation}) : "
                    f"parametre(s) non prevu(s) : {', '.join(inconnus)}. Parametres admis : "
                    f"{', '.join(entree.admis)}."
                )
            etapes[etape.nom_sortie] = etape

        vues: set[str] = set()
        for demande in self.sortie.resultats:
            if demande.etape in vues:
                raise _refuser(
                    f"`resultats_rendus_a_l_agent` nomme l'etape '{demande.etape}' deux fois : "
                    "regroupe ses cles en une seule entree."
                )
            vues.add(demande.etape)
            if demande.etape not in etapes:
                raise _refuser(
                    f"`resultats_rendus_a_l_agent` nomme l'etape '{demande.etape}', absente du "
                    f"plan. Etapes declarees : {', '.join(etapes)}."
                )


# ============================================================ construction


@dataclass
class PlanConstruit:
    """Ce que le registre garde entre `construire` et `executer`.

    **Ni les jeux ni les objets-resultats ne sont gardes** : seulement le
    document deja rendu, la structure canonique, son empreinte et les
    resultats deja selectionnes. Un plan abandonne dans le registre coute la
    taille de son rapport, pas celle des milliers de modeles evalues pour le
    produire (§2.6).
    """

    plan: PlanAnalyse
    structure: dict[str, Any]
    empreinte: str
    html: str
    resultats: dict[str, dict[str, Any]]
    warnings: list[str]


def selectionner_resultats(
    resume: dict[str, Any], champs: tuple[str, ...], etape: str
) -> dict[str, Any]:
    """Les cles demandees du resume d'une etape -- une selection de cles, rien
    d'autre (§2.4, regle 1). Une cle absente du resume **reellement produit**
    est un refus qui liste les cles disponibles (regle 3)."""
    absentes = [champ for champ in champs if champ not in resume]
    if absentes:
        raise _refuser(
            f"`resultats_rendus_a_l_agent` : cle(s) {', '.join(absentes)} absente(s) du "
            f"resume de l'etape '{etape}'. Cles disponibles : {', '.join(resume)}."
        )
    return {champ: resume[champ] for champ in champs}


def _section_sources(document: Document, jeux: dict[str, JeuEnMemoire]) -> None:
    lignes = "".join(
        f'<tr><td class="texte">{e(nom)}</td><td class="texte">'
        f"{e(jeu.meta['display_path'])}</td><td>{nombre(jeu.schema['n_rows'])}</td>"
        f"<td>{nombre(len(jeu.schema['columns']))}</td>"
        f'<td class="texte">{e(str(jeu.meta["sha256"])[:16])}</td></tr>'
        for nom, jeu in jeux.items()
    )
    avertissements = "".join(
        f'<div class="reserve">{e(nom)} : {e(texte)}</div>'
        for nom, jeu in jeux.items()
        for texte in jeu.schema.get("warnings") or []
    )
    document.ajouter(
        "sources",
        "Sources",
        '<div class="defilant"><table><thead><tr><th class="texte sans-tri">Source</th>'
        '<th class="texte sans-tri">Fichier</th><th class="sans-tri">Lignes</th>'
        '<th class="sans-tri">Colonnes</th><th class="texte sans-tri">Empreinte</th></tr>'
        f"</thead><tbody>{lignes}</tbody></table></div>{avertissements}",
    )


def construire(
    plan: PlanAnalyse,
    jeux: dict[str, JeuEnMemoire],
    config: AnalysisConfig,
) -> PlanConstruit:
    """Execute chaque etape **pour de vrai**, dans l'ordre de declaration.

    Aucun rattrapage : une erreur d'une operation se propage et fait echouer
    le plan entier, sans rien laisser derriere (§2.5, tout ou rien). La
    section de rapport d'une etape est ecrite des que son calcul termine
    (§3.6), dans un `Document` unique file a travers tout le plan.
    """
    manquantes = [s.nom for s in plan.sources if s.nom not in jeux]
    if manquantes:
        raise _refuser(f"Source(s) non lue(s) : {', '.join(manquantes)}.")

    document = Document(
        titre="Plan d'analyse",
        # Un seul budget pour tout le plan : une etape sait ce qu'il reste
        # avant de produire une galerie de taille imprevisible.
        plafond_octets=config.max_html_bytes,
        meta=[
            ("sources", ", ".join(jeu.meta["display_path"] for jeu in jeux.values())),
            ("etapes", str(len(plan.etapes))),
            ("graine", str(config.random_seed)),
            ("produit le", datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ],
    )
    _section_sources(document, jeux)

    rapports: list[dict[str, Any]] = []
    resumes: dict[str, dict[str, Any]] = {}
    objets: dict[str, Any] = {}
    for etape in plan.etapes:
        entree = CATALOGUE[(etape.domaine, etape.operation)]
        resultat = entree.executer(
            ContexteEtape(
                nom_sortie=etape.nom_sortie,
                params=dict(etape.params),
                jeux=tuple(jeux[nom] for nom in etape.entrees),
                config=config,
            )
        )
        resultat.rapporter(document, theme=config.theme, plotly_js=config.plotly_js)
        objets[etape.nom_sortie] = resultat
        resumes[etape.nom_sortie] = json_sur(resultat.resume_agent())
        rapports.append(
            {
                "nom_sortie": etape.nom_sortie,
                "domaine": etape.domaine,
                "operation": etape.operation,
                "entrees": list(etape.entrees),
                "params": json_sur(etape.params),
                "report": json_sur(resultat.report()),
            }
        )

    # Ce qui ne se voit qu'en regardant deux etapes ensemble. Les objets ne
    # survivent pas a cette fonction : `PlanConstruit` ne garde que le rendu.
    coherence = verifier_coherence(plan.etapes, objets)
    del objets
    if coherence:
        document.ajouter(
            "coherence",
            "Coherence entre etapes",
            "".join(f'<div class="reserve">{e(texte)}</div>' for texte in coherence),
        )

    html, avertissements = document.rendre_verifie(
        theme=config.theme,
        max_html_bytes=config.max_html_bytes,
        warn_html_bytes=config.warn_html_bytes,
    )
    avertissements = [*coherence, *avertissements]

    resultats = {
        demande.etape: selectionner_resultats(
            resumes[demande.etape], demande.champs, demande.etape
        )
        for demande in plan.sortie.resultats
    }

    structure = json_sur(
        {
            "sources": [
                {
                    "nom": source.nom,
                    "display_path": source.display_path,
                    "sha256": jeux[source.nom].meta["sha256"],
                    "n_rows": jeux[source.nom].schema["n_rows"],
                    "n_columns": len(jeux[source.nom].schema["columns"]),
                    "spec": source.spec,
                    "warnings": list(jeux[source.nom].schema.get("warnings") or []),
                }
                for source in plan.sources
            ],
            "etapes": rapports,
            "sortie": {
                "rapport": plan.sortie.rapport_display_path,
                "sections": len(document.sections),
                "octets": len(html.encode("utf-8")),
                # Le document fait partie de ce qui a ete montre : un rapport
                # qui changerait sans que la structure change passerait sinon
                # la garde.
                "sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
                "warnings": avertissements,
            },
            "resultats": resultats,
        }
    )
    return PlanConstruit(
        plan=plan,
        structure=structure,
        empreinte=empreinte_structure(structure),
        html=html,
        resultats=structure["resultats"],
        warnings=avertissements,
    )


# ==================================================================== texte


def _valeur_courte(valeur: Any) -> str:
    if isinstance(valeur, float):
        return nombre(valeur)
    texte = str(valeur)
    return texte if len(texte) <= 80 else texte[:77] + "..."


def corps_plan(construit: PlanConstruit) -> str:
    """Le texte que la fenetre de validation montrera -- calcule sur
    `construit.structure`, la meme donnee que l'empreinte, jamais recalcule
    separement."""
    structure = construit.structure
    lignes: list[str] = ["Sources", ""]
    for source in structure["sources"]:
        lignes.append(
            f"  {source['nom']} : {source['display_path']} — {source['n_rows']} lignes, "
            f"{source['n_columns']} colonnes (empreinte {str(source['sha256'])[:16]})"
        )
        for avertissement in source["warnings"]:
            lignes.append(f"        - {avertissement}")

    lignes += ["", "Etapes", ""]
    for indice, etape in enumerate(structure["etapes"], start=1):
        entrees = " + ".join(etape["entrees"])
        lignes.append(
            f"  {indice}. {etape['domaine']}/{etape['operation']}({entrees}) -> "
            f"{etape['nom_sortie']}"
        )
        resume = etape["report"]["resume"]
        scalaires = [
            f"{cle} = {_valeur_courte(valeur)}"
            for cle, valeur in resume.items()
            if valeur is None or isinstance(valeur, str | int | float | bool)
        ]
        if scalaires:
            lignes.append("        " + ", ".join(scalaires[:12]))
        for avertissement in etape["report"]["warnings"]:
            lignes.append(f"        - {avertissement}")

    sortie = structure["sortie"]
    lignes += ["", "Sortie", ""]
    lignes.append(
        f"  {sortie['rapport']} — {sortie['sections']} sections, "
        f"{sortie['octets'] // 1024} Ko"
    )
    for avertissement in sortie["warnings"]:
        lignes.append(f"      - {avertissement}")
    if structure["resultats"]:
        lignes.append("  Rendus a l'agent :")
        for nom, champs in structure["resultats"].items():
            lignes.append(f"      {nom} : {', '.join(champs)}")
    return "\n".join(lignes)


# ================================================================ execution


def verifier_avant_ecriture(construit: PlanConstruit, empreinte_affichee: str) -> None:
    """La garde anti-rejeu : leve si la structure differe de celle dont
    `empreinte_affichee` a ete calculee. Appelee avant la fenetre **et** juste
    avant l'ecriture."""
    verifier_empreinte(
        construit.structure,
        empreinte_affichee,
        error=AnalysisError,
        quoi="plan d'analyse",
        hint=_HINT_EMPREINTE,
    )


__all__ = [
    "DemandeResultats",
    "EtapePlan",
    "PlanAnalyse",
    "PlanConstruit",
    "SortiePlan",
    "SourcePlan",
    "construire",
    "corps_plan",
    "selectionner_resultats",
    "verifier_avant_ecriture",
]
