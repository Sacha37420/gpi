"""Outils de fabrication de PDF interactifs : l'etat, et ce qui est livrable.

Deux outils ici, et aucun n'ecrit. Ils repondent aux deux questions qu'un agent
se pose **avant** de promettre un document interactif :

- « le module fonctionne-t-il sur ce poste ? » -- et `pdfdoc_status` repond meme
  quand rien n'est installe, en donnant la commande exacte. C'est son role : un
  outil d'etat qui refuserait faute de dependances ne dirait plus rien a celui
  qui cherche precisement ce qui lui manque ;
- « ce que je m'apprete a promettre survit-il au lecteur du destinataire ? » --
  et c'est `pdfdoc_capabilities`, **l'outil le plus important de cette
  famille**. Sans lui, un agent promet un PDF interactif et decouvre apres coup
  ce que le lecteur d'en face en fait.
"""

from __future__ import annotations

from typing import Any

from ..config import pdfdoc_scratch_root
from ..pdfdoc import INSTALL_COMMAND, missing_pdfdoc_dependencies, pdfdoc_available
from ..pdfdoc.portability import (
    CAPACITES,
    VERDICTS,
    ce_qui_n_est_pas_possible,
    verdicts_par_famille,
)
from ..pdfdoc.scratch import ScratchSpace, count_and_size
from ..pdfdoc.verify import CLES_BANNIES
from ..runtime import Runtime
from ..security.scratch import PDFDOC_SCRATCH_HINT, PDFDOC_SCRATCH_ZONE
from ._common import guarded

#: Les outils reellement exposes par cette famille, dans l'ordre ou on les
#: emploie. **L'outil d'etat vient en tete**, comme dans les quatre autres
#: familles a temporaire. Cette liste est annoncee par `pdfdoc_status`, et un
#: test la compare aux outils reellement enregistres : un outil annonce mais
#: absent est exactement ce qui pousse un modele a inventer un appel, puis a
#: broder sur son resultat.
AVAILABLE_TOOLS: tuple[str, ...] = ("pdfdoc_status", "pdfdoc_capabilities")


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "pdfdoc_status")
    async def pdfdoc_status() -> dict[str, Any]:
        """Etat du module de fabrication de PDF. Lecture seule, aucune validation.

        **A appeler en premier.** Repond meme quand rien n'est installe, et donne
        alors la commande exacte a faire lancer par l'utilisateur -- il n'y a pas
        de chemin par lequel l'agent puisse l'installer lui-meme.

        Annonce les outils **reellement disponibles** : n'en invente pas.
        """
        manquantes = missing_pdfdoc_dependencies()
        racine = pdfdoc_scratch_root()
        executions: list[dict[str, Any]] = []
        if racine.exists():
            espace = ScratchSpace(runtime.pdfdoc_scratch_guard())
            for info in espace.list_runs():
                fichiers, octets = count_and_size(info.path)
                executions.append(
                    {
                        "run_id": info.run_id,
                        "cree_le": info.created_at,
                        "fichiers": fichiers,
                        "octets": octets,
                    }
                )

        reglages = runtime.config.pdfdoc
        return {
            "actif": reglages.enabled,
            "dependances": {
                "presentes": pdfdoc_available(),
                "manquantes": manquantes,
                "commande": INSTALL_COMMAND if manquantes else None,
                "role": (
                    "reportlab ecrit le document et genere lui-meme les flux"
                    " d'apparence des champs ; pypdf relit les octets produits."
                ),
            },
            "outils_disponibles": list(AVAILABLE_TOOLS),
            "temporaire": {
                "racine": str(racine),
                "zone": PDFDOC_SCRATCH_ZONE,
                "retention_heures": reglages.retention_hours,
                "purge_apres_export": False,
                "motif": (
                    "Un jeu de documents se produit en serie pour un meme dossier :"
                    " deposer le troisieme sur douze ne doit pas emporter les neuf"
                    " autres. C'est la retention qui reprend la place."
                ),
                "executions": executions,
                "note": PDFDOC_SCRATCH_HINT,
            },
            "plafonds": {
                "pages": reglages.max_pages,
                "champs": reglages.max_champs,
                "signets": reglages.max_signets,
                "profondeur_signets": reglages.max_profondeur_signets,
            },
            "regles": [
                "Un document fabrique ici ne fait rien d'autre que s'afficher et se"
                " remplir : ni script, ni action sortante, ni soumission.",
                "Il ne fait que ce que les lecteurs courants savent tous rendre."
                " Appelle pdfdoc_capabilities avant de promettre une capacite.",
            ],
        }

    @mcp.tool()
    @guarded(runtime, "pdfdoc_capabilities")
    async def pdfdoc_capabilities() -> dict[str, Any]:
        """Ce qui est livrable dans un PDF interactif -- et ce qui ne l'est pas, avec la raison.

        **A consulter avant de promettre une capacite a l'utilisateur.** Porte la
        matrice de portabilite : pour chaque capacite, ce que chacun des trois
        moteurs en fait, et un verdict parmi trois -- `socle` (les trois la
        rendent), `degrade_annonce` (rendue par certains, ignoree sans dommage
        par les autres) et `ecartee` (elle casse quelque part, ou n'a pas de
        repli).

        `ce_qui_n_est_pas_possible` n'est pas une liste de regrets : c'est la
        reponse a donner, avec sa raison. Un refus dont on ignore le motif se
        represente trois mois plus tard.

        **La colonne Acrobat est documentaire, sans exception** : il ne
        s'automatise pas ici. Un verdict `socle` signifie « verifie a la source
        sur PDFium et PDF.js, presume sur Acrobat ».
        """
        reglages = runtime.config.pdfdoc
        return {
            "verdicts": list(VERDICTS),
            "resume": verdicts_par_famille(),
            "capacites": [
                {
                    "identifiant": c.identifiant,
                    "famille": c.famille,
                    "intitule": c.intitule,
                    "pdfium": c.pdfium,
                    "pdfjs": c.pdfjs,
                    "acrobat": c.acrobat,
                    "verdict": c.verdict,
                    "motif": c.motif,
                    "reserve": c.reserve,
                    "source": c.source,
                    "non_verifie": list(c.non_verifie),
                }
                for c in CAPACITES
            ],
            "ce_qui_n_est_pas_possible": ce_qui_n_est_pas_possible(),
            "cles_bannies": list(CLES_BANNIES),
            "moteurs": {
                "pdfium": "Chrome, Edge et les derives Chromium -- le plus probable.",
                "pdfjs": "Firefox. Ses ecarts sont documentes dans son depot.",
                "acrobat": (
                    "Non automatisable ici : tout ce qui le concerne est documentaire,"
                    " jamais constate."
                ),
                "reserve": (
                    "Trois moteurs mais quatre applications : Edge partage PDFium avec"
                    " Chrome sans partager sa visionneuse, et la moitie des lignes"
                    " depend de l'application et non du moteur."
                ),
            },
            "contraste": {
                "seuil_texte": reglages.contraste_texte,
                "seuil_grand_texte": reglages.contraste_grand_texte,
                "grand_texte_pt": reglages.grand_texte_pt,
                "arrondi": "Aucun : 4,49:1 ne satisfait pas 4,5:1.",
                "reserve": (
                    "Ces seuils ne sont PAS sources a une norme applicable au PDF."
                    " WCAG 2.2 vise le web ; PDF/UA ne porte aucune regle de couleur ;"
                    " et le seuil que le RGAA applique a un document passe par une"
                    " liste que la passerelle n'a pas lue. Le module refuse donc sur"
                    " un seuil emprunte, et il le dit."
                ),
                "portee": (
                    "Le refus porte sur ce que le module ecrit lui-meme. Une couleur"
                    " venue d'un theme ou d'un fichier que nous n'avons pas choisi est"
                    " rendue en constat, pas en refus."
                ),
            },
            "accessibilite": {
                "balisage": (
                    "Non produit par ce module : l'arbre de structure n'est pas un"
                    " objectif de ce lot."
                ),
                "identifiant_pdf_ua": (
                    "Jamais pose. Les validateurs ne verifient que la presence et la"
                    " syntaxe de la declaration, jamais qu'elle est tenue."
                ),
                "repli": (
                    "Pour une diffusion soumise au RGAA, le critere 13.3 offre trois"
                    " sorties equivalentes, dont une version HTML accessible du meme"
                    " contenu."
                ),
            },
            "regle": (
                "Le module n'ecrit que ce que les trois moteurs savent tous rendre."
                " Ce qui n'est porte que par certains est soit ecarte, soit livre avec"
                " sa degradation annoncee a l'endroit ou on l'emploie."
            ),
        }
