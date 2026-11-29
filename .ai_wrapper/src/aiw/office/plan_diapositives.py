"""Le plan PowerPoint : empiler des etapes, les faire relire, puis les jouer.

C'est la reponse a la moitie du probleme que la consolidation ne traitait pas.
Reduire la surface MCP fait economiser du contexte ; cela ne fait economiser
**aucune fenetre**. Or vingt fenetres d'affilee, ce sont vingt fenetres
approuvees sans etre lues -- un defaut aussi reel qu'un debordement de texte, et
moins visible, puisque chaque fenetre prise isolement etait correcte.

Un plan de quinze etapes ouvre **une** fenetre, qui montre ce que les quinze
changent.

## Le precedent : `map_plan_*`, et les trois points ou l'on s'en ecarte

**Note de 2026-09-24** : `map_op`/`map_plan_*`, le precedent decrit ci-dessous,
ont ete retires lors de la bascule vers le chantier cartographique
(to_do_map_refonte.md §7, lot 6) et n'existent plus. Le raisonnement qui suit
reste la justification historique des choix de *ce* module (PowerPoint) --
poses a une epoque ou ce precedent existait encore -- et n'a pas besoin d'etre
reecrit pour rester vrai : c'est la comparaison qui est maintenant a lire au
passe, pas la conclusion qu'elle a produite.

La cartographie avait pose la grammaire, et on l'avait suivie : `add` verifie
la forme sans rien executer, `show` rend le plan en clair, `run` execute. Un
lot qui inventerait une quatrieme grammaire pour une famille voisine ferait
exactement ce que le socle cherche a eviter.

Trois divergences, et chacune tient a une difference de nature du temporaire :

1. **`run` ouvre toujours une fenetre.** En cartographie, elle ne s'ouvre que si
   une etape fait entrer une valeur que personne n'a lue -- parce que `map_op`
   n'ecrit que dans un temporaire qui appartient au module : un plan sans
   litteral n'a **rien** a soumettre. Ici, **chaque etape ecrit dans le document
   de l'utilisateur**. La fenetre ne porte pas sur la provenance des valeurs,
   elle porte sur l'ecriture elle-meme, et il n'existe donc pas de plan
   « non sensible ».
2. **`run` est tout ou rien.** En cartographie, un plan s'arrete a la premiere
   etape en echec et **conserve ce qui a abouti** : les couches produites vivent
   dans un temporaire, elles sont inspectables et jetables. Ici, un plan a
   moitie joue laisserait **le document de l'utilisateur a moitie modifie**,
   alors que l'apercu qu'il a valide en decrivait la totalite. Appliquer la
   moitie de ce qui a ete approuve est pire que de ne rien appliquer. Toutes les
   etapes sont donc jouees **en memoire**, et le fichier n'est enregistre que si
   elles aboutissent toutes.
3. **`show` rend l'effet, pas la liste des appels.** En cartographie, `show`
   rend les operations et leurs parametres, parce que c'est la lignee qui porte
   la verification. Ici, `show` **simule** le plan et rend ce que chaque etape
   change. La raison est directe : `show` remplace les quinze fenetres, donc ce
   qu'on y lit est tout ce que l'utilisateur verra du travail. Quinze lignes
   « operation `set_text` sur la diapositive 4 » ne valent rien ; « diapositive 4,
   titre : "Ancien" -> "Nouveau" » se verifie.

De cette troisieme divergence decoule une propriete a ne pas perdre : **`show`
et `run` simulent par le meme chemin**. Ce que l'un affiche est ce que l'autre
executera, et non une description ecrite a cote qui pourrait deriver.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..errors import DocumentError

#: Forme d'un identifiant de plan. Il se cite dans des messages et dans des
#: appels : il ne peut pas etre libre.
PLAN_ID_PATTERN = re.compile(r"^pp\d{2}$")

#: Au-dela, un plan cesse d'etre relisible par l'humain qui doit le valider --
#: et c'est sa relecture, pas sa longueur, qui fait la garantie. Le plafond de
#: la cartographie est 40 ; celui-ci est plus bas parce qu'une etape de document
#: rend plusieurs lignes d'effet la ou une operation de couche en rend une.
MAX_ETAPES = 25


@dataclass
class EtapeDePlan:
    """Une etape, telle qu'elle sera relue avant d'etre jouee."""

    index: int
    operation: str
    params: dict[str, Any] = field(default_factory=dict)
    #: Rempli par la simulation : ce que l'etape change, en clair.
    effet: str = ""
    #: Rempli par la simulation : les details que l'apercu unitaire aurait montres.
    details: list[tuple[str, str]] = field(default_factory=list)
    #: Rempli par la simulation : le texte que cette etape fait deborder,
    #: mesure avec son regime. Un constat, pas un refus.
    debordements: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        rendu: dict[str, Any] = {
            "etape": self.index,
            "operation": self.operation,
            "params": self.params,
        }
        if self.effet:
            rendu["effet"] = self.effet
        if self.details:
            rendu["details"] = [{"libelle": k, "valeur": v} for k, v in self.details]
        if self.debordements:
            rendu["debordements"] = self.debordements
        return rendu


@dataclass
class PlanDeDiapositives:
    """Une suite d'etapes verifiees, prete a etre relue puis jouee."""

    plan_id: str
    path: str
    etapes: list[EtapeDePlan] = field(default_factory=list)
    joue: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "path": self.path,
            "etapes": [e.to_dict() for e in self.etapes],
            "total": len(self.etapes),
            "joue": self.joue,
        }


class RegistreDePlans:
    """Les plans en cours, pour une session de serveur.

    **Ils ne sont pas persistes**, et c'est deliberé : un plan est une intention
    de la conversation en cours. Un plan retrouve apres un redemarrage viserait
    un document qui a pu changer entre-temps, et l'apercu qu'on en aurait tire
    decrirait un etat revolu.
    """

    def __init__(self) -> None:
        self._plans: dict[str, PlanDeDiapositives] = {}
        self._compteur = 0

    def nouveau(self, path: str) -> PlanDeDiapositives:
        self._compteur += 1
        if self._compteur > 99:
            self._compteur = 1
        plan = PlanDeDiapositives(plan_id=f"pp{self._compteur:02d}", path=path)
        self._plans[plan.plan_id] = plan
        return plan

    def obtenir(self, plan_id: str) -> PlanDeDiapositives:
        if not PLAN_ID_PATTERN.match(plan_id or ""):
            raise DocumentError(
                f"plan_id invalide : {plan_id!r}. Un identifiant de plan ressemble a « pp01 »."
            )
        plan = self._plans.get(plan_id)
        if plan is None:
            connus = ", ".join(sorted(self._plans)) or "aucun"
            raise DocumentError(
                f"Plan {plan_id!r} inconnu. Plans de cette session : {connus}. "
                "Un plan ne survit pas au redemarrage du serveur : reconstruis-le."
            )
        return plan

    def oublier(self, plan_id: str) -> None:
        self._plans.pop(plan_id, None)

    @property
    def identifiants(self) -> list[str]:
        return sorted(self._plans)
