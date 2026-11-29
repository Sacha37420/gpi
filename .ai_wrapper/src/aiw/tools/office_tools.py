"""Outils transverses aux trois formats Office : ce qui est possible, ce qui est sain.

Deux outils seulement, et aucun n'ecrit. Ils repondent aux deux questions qu'un
agent se pose avant et apres avoir touche a un document :

- **avant** : « est-ce que je sais faire ce qu'on me demande ? » -- et la reponse
  honnete comporte une liste de ce qui n'est **pas** possible, avec sa raison.
  Sans elle, l'agent essaie, echoue, et conclut a une panne la ou il s'agit d'un
  refus delibere ;
- **apres** : « ce que je viens d'ecrire tient-il debout ? » -- parce qu'un
  document OOXML incoherent ne leve aucune erreur. Word l'ouvre « en le
  reparant », c'est-a-dire en supprimant ce qui cloche, sans le dire.

Ils sont ranges a part plutot que dupliques en `word_*` et `pptx_*` : les
invariants sont les memes des deux cotes, et deux copies auraient fini par
diverger.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from ..office import contraste, provenance, styles_globaux
from ..office.charts import CHART_TYPES
from ..office.ns import IMAGE_SUFFIXES, NATIVE_IMAGE_SUFFIXES
from ..office.sections import FIELD_TOKENS, PAGE_SIZES, PLACES
from ..office.verify import verify_file
from ..runtime import Runtime
from ..typo.regimes import REGIMES
from ._common import guarded

VERIFIABLE_SUFFIXES = (".docx", ".pptx", ".xlsx")


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "office_capabilities")
    async def office_capabilities() -> dict[str, Any]:
        """Ce que la passerelle sait faire sur un document Office -- et ce qu'elle refuse.

        Lecture seule, ne demande aucun dossier autorise. **A consulter avant de
        promettre une figure a l'utilisateur.**

        La partie `non_implemente` n'est pas une liste de regrets : c'est la
        reponse a donner, avec sa raison. Une figure moderne -- SVG, modele 3D,
        SmartArt -- tient dans plusieurs parties liees par des identifiants
        propres a la version d'Office qui l'a ecrite. La passerelle ne les
        fabrique pas, parce qu'un identifiant approche produit un document ou
        Word supprime la figure a l'ouverture, sans message. Elle sait en
        revanche les **inventorier, extraire et copier** depuis un document qui
        en contient deja : ce sont precisement les gestes qui n'inventent rien.
        """
        return {
            "images": {
                "insertion": list(IMAGE_SUFFIXES),
                "insertion_taille_native": list(NATIVE_IMAGE_SUFFIXES),
                "insertion_taille_imposee": [".emf", ".wmf"],
                "extraction": "tout format present dans le document, sans restriction",
                "note": (
                    "Un `.emf` ou un `.wmf` s'insere, mais ses dimensions ne sont pas"
                    " lisibles ici : il faut donner largeur ET hauteur."
                ),
            },
            "graphiques": {
                "types": sorted(CHART_TYPES),
                "note": (
                    "Le graphique est natif : ses donnees partent avec lui dans un"
                    " classeur embarque, et restent modifiables dans Word ou PowerPoint."
                ),
            },
            "figures_transplantables": (
                "image, graphique, SmartArt, modele 3D, tableau -- depuis un .docx ou"
                " un .pptx, dans les deux sens. La copie reprend le sous-graphe reel de"
                " parties du document source."
            ),
            "mise_en_page": {
                "formats_de_page": sorted(PAGE_SIZES),
                "emplacements_en_tete_pied": list(PLACES),
                "jetons_de_champ": sorted(FIELD_TOKENS),
            },
            "modeles": (
                "Un modele se capture depuis un document source de meme type et porte"
                " sa couche de style, jamais son texte. Il s'applique a un document"
                " neuf ou a un document deja redige -- dans ce second cas, le taux de"
                " recouvrement des styles est calcule et affiche avant la validation."
            ),
            "typographie": {
                "contraste": {
                    "seuil_applique": contraste.SEUIL_APPLIQUE,
                    "seuil_de_la_norme_grand_texte": contraste.CONTRASTE_AA_GRAND_TEXTE,
                    "statut": (
                        "4,5:1 est plus severe que WCAG 2.2, qui demande 3:1 au-dela de"
                        " 18 points : c'est une position prise pour la projection, pas"
                        " un chiffre source a une norme."
                    ),
                    "borne": (
                        "Refus sur ce que la passerelle pose elle-meme (un fond par"
                        " pptx_charte) ; constat sur ce qui vient du modele. Couleur"
                        " nuancee, degrade ou image : non calculable, jamais un nombre."
                    ),
                },
                "budget_de_texte": {
                    "regimes": list(REGIMES),
                    "note": (
                        "`exact` quand la police du theme est installee sur la machine,"
                        " `estime` sinon (la largeur est alors surestimee). Aucune"
                        " police de remplacement n'est mesuree a sa place. Un"
                        " debordement est un constat rendu avant la fenetre, jamais"
                        " un refus."
                    ),
                },
                "styles_globaux": {
                    "catalogue": styles_globaux.styles_disponibles(),
                    "ecartes": dict(styles_globaux.ECARTES),
                },
            },
            "non_implemente": dict(provenance.NOT_IMPLEMENTED),
            "regle": (
                "Aucun identifiant OOXML n'est ecrit sans avoir ete lu dans un fichier"
                " reel ou dans une bibliotheque installee. Le registre de provenance"
                " est verifie par un test, pas seulement enonce."
            ),
        }

    @mcp.tool()
    @guarded(runtime, "office_verify")
    async def office_verify(
        path: Annotated[
            str,
            Field(description="Chemin .docx, .pptx ou .xlsx relatif au dossier autorise."),
        ],
    ) -> dict[str, Any]:
        """Verifie la coherence structurelle d'un document. Lecture seule.

        **A appeler apres une suite de modifications**, en particulier apres
        avoir copie une figure, applique un modele ou defini des styles. Un
        document OOXML incoherent ne leve aucune erreur a l'ecriture : c'est
        Word qui, a l'ouverture, supprime ce qui cloche sans prevenir.

        Ce qui est controle : toute reference de relation employee dans le XML
        est declaree, toute relation vise une partie qui existe, toute partie a
        un type de contenu, deux dessins ne partagent pas un identifiant, et les
        elements dont le schema impose la place y sont. Le document est en outre
        rouvert avec la bibliotheque de haut niveau.

        Les manquements sont classes : une **erreur** signifie que le document
        sera repare ou refuse ; une **reserve** qu'il s'ouvrira mais que quelque
        chose n'est pas propre -- typiquement un media que le document porte sans
        l'afficher.

        « conforme » ne veut pas dire « valide au sens du schema XSD » : la
        passerelle n'embarque pas les schemas d'ISO 29500. Elle verifie les
        invariants qu'aucune bibliotheque ne verifie et qui, eux, cassent en
        silence.
        """
        target = runtime.guard().resolve(
            path, must_exist=True, must_be_file=True, allowed_suffixes=VERIFIABLE_SUFFIXES
        )
        report = await asyncio.to_thread(verify_file, target)
        return {"path": runtime.guard().display(Path(target)), **report}
