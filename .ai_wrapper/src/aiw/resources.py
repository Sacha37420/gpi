"""Documentation de la passerelle, une par famille -- la reference, et la seule.

Les prompts systeme des agents (`CLAUDE.md`, `AGENTS.md`,
`.github/copilot-instructions.md`) ne portent que le socle commun : ce qui est
coupe, les perimetres, les deux reflexes, la conduite face a une validation.
**Le detail de chaque famille vit ici**, dans `aiw/docs/<slug>.md`, et nulle
part ailleurs : trois copies d'un meme traite finissent par diverger, et c'est
arrive (la section PowerPoint d'`AGENTS.md` a decrit pendant des semaines un
outil retire).

Deux chemins d'acces au meme texte, parce que tous les clients MCP ne savent
pas lire une Resource :

- la **Resource** `aiw://docs/<slug>`, pour ceux qui la lisent ;
- l'**outil** `docs(famille, partie)`, pour tous les autres -- un outil, lui,
  est appele par n'importe quel client (`tools/docs_tools.py`).

Les noms d'outils y sont ecrits **sans prefixe** (`excel_write`) : c'est le nom
cote serveur. Chaque client l'expose a sa facon (`aiw_excel_write` sous Mistral
Vibe, `mcp__aiw__excel_write` sous Claude Code).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

#: Ou vivent les documents. Declares en `package-data` dans `pyproject.toml` :
#: sans cela, une installation qui n'est pas en mode editable les perdrait.
DOSSIER = Path(__file__).parent / "docs"

#: (slug, nom affiche, description courte). L'ordre est celui du sommaire :
#: le socle transverse d'abord, puis les familles dans l'ordre des prompts.
CATALOGUE: tuple[tuple[str, str, str], ...] = (
    ("perimetre", "Perimetres",
     "Ce qui est coupe, dossier du projet contre dossier autorise, politique, "
     "fichiers de secrets, lecture paginee."),
    ("methode", "Methode",
     "L'outil plutot que le script, le geste le plus complet plutot que la "
     "suite de petits gestes."),
    ("validation", "Validations et diagnostic",
     "Fenetres, refus, expiration, memorisation, autovalidation, codes "
     "d'erreur, outils de diagnostic."),
    ("navigateur", "Navigateur",
     "Cycle navigation-snapshot-action, controle delegue, dialogues natifs, "
     "telechargement depuis une visionneuse."),
    ("web", "Recuperation d'une URL",
     "web_fetch : GET seul, autorisation par hote, redirections et erreurs."),
    ("excel", "Excel",
     "Lecture/ecriture de classeurs, formules, extension de ligne, pieges "
     "de recalcul."),
    ("word", "Word",
     "Numerotation bloc/paragraphe, styles contre mise en forme directe, "
     "sections, figures, modeles."),
    ("powerpoint", "PowerPoint",
     "Plan d'ecriture, trames, transitions, chapitres, budget de texte, "
     "charte, contraste, style global."),
    ("office", "Office (transverse)",
     "Capacites Office reellement supportees, verification d'integrite OOXML."),
    ("pdf", "Transcription de PDF",
     "OCR facture a la page, cle d'API, score de confiance, cache."),
    ("pdfdoc", "Fabrication de PDF",
     "Document fabrique sur la machine, sans script ni action sortante ; "
     "matrice de portabilite des lecteurs."),
    ("commandes", "Commandes",
     "Execution confinee sans shell, quand un script est legitime."),
    ("analyse", "Analyse de donnees",
     "Explorer un jeu, puis tout calcul et tout rapport par un plan valide "
     "une fois."),
    ("cartographie", "Cartographie",
     "Description d'un fichier, chantier construit puis execute, CRS declare, "
     "aucune donnee fournie par l'agent."),
    ("figures", "Figures",
     "Graphiques, logigrammes, frises : aucun calcul integre, sources gravees, "
     "rendu sans reseau."),
    ("recettes", "Recettes",
     "Travail valide enregistre (analyse, cartographie, PowerPoint), rejoue sans "
     "agent : chemins relatifs, sources remplacables, erreurs."),
    ("signalement", "Signalement",
     "Remonter les defauts de la passerelle : six categories, chercher avant "
     "de publier."),
)

SLUGS: tuple[str, ...] = tuple(slug for slug, _nom, _description in CATALOGUE)


def contenu(slug: str) -> str:
    """Le texte complet d'une documentation."""
    return (DOSSIER / f"{slug}.md").read_text(encoding="utf-8")


def sections(texte: str) -> list[str]:
    """Les titres de deuxieme niveau d'un document, dans l'ordre."""
    return [ligne[3:].strip() for ligne in texte.splitlines() if ligne.startswith("## ")]


def partie(texte: str, cherche: str) -> str | None:
    """La section `## ...` dont le titre contient `cherche`, ou `None`.

    La recherche ignore la casse et les accents les plus courants : un agent
    qui ecrit « controle delegue » doit trouver « Le contrôle délégué ».
    """
    voulu = _plat(cherche)
    lignes = texte.splitlines()
    for debut, ligne in enumerate(lignes):
        if ligne.startswith("## ") and voulu in _plat(ligne):
            fin = next(
                (i for i in range(debut + 1, len(lignes)) if re.match(r"^#{1,2} ", lignes[i])),
                len(lignes),
            )
            return "\n".join(lignes[debut:fin]).strip() + "\n"
    return None


_SANS_ACCENT = str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc")


def _plat(texte: str) -> str:
    return texte.casefold().translate(_SANS_ACCENT)


#: Compatibilite : `server.py` et les tests lisent `(slug, nom, description,
#: contenu)`. Le contenu est lu au chargement, une fois.
FAMILIES: tuple[tuple[str, str, str, str], ...] = tuple(
    (slug, nom, description, contenu(slug)) for slug, nom, description in CATALOGUE
)


def register_docs(mcp: Any) -> tuple[str, ...]:
    """Enregistre une Resource par documentation, sous `aiw://docs/{slug}`."""
    for slug, nom, description, texte in FAMILIES:
        _register_one(mcp, slug, nom, description, texte)
    return SLUGS


def _register_one(mcp: Any, slug: str, nom: str, description: str, texte: str) -> None:
    uri = f"aiw://docs/{slug}"

    @mcp.resource(uri, name=nom, description=description, mime_type="text/markdown")
    def _lire() -> str:
        return texte


__all__ = ["CATALOGUE", "FAMILIES", "SLUGS", "contenu", "partie", "register_docs", "sections"]
