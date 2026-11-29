"""Outils d'execution de commandes.

Regle n3 du cahier des charges : les commandes ne s'executent que dans le
dossier choisi par l'utilisateur, et les commandes systeme sont interdites.

L'agent fournit un **nom de programme et une liste d'arguments**, jamais une
ligne de commande : il n'y a aucun shell dans la chaine, donc ni pipe, ni
redirection, ni enchainement par `&&`.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_COMMAND, ApprovalRequest
from ..runtime import Runtime
from ._common import guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "command_policy")
    async def command_policy() -> dict[str, Any]:
        """Regles d'execution en vigueur : programmes autorises, interdits, limites.

        A consulter avant de proposer une commande a l'utilisateur, et apres tout
        refus, pour comprendre ce qui est possible sans tatonner.
        """
        return runtime.commands().policy()

    @mcp.tool()
    @guarded(runtime, "command_run")
    async def command_run(
        program: Annotated[
            str,
            Field(description="Nom du programme seul, ex. 'git', 'npm'. Ni chemin, ni options ici."),
        ],
        args: Annotated[
            list[str] | None,
            Field(description="Arguments, un par element. Ex. ['status', '--short']."),
        ] = None,
        cwd: Annotated[
            str,
            Field(description="Dossier d'execution, relatif au dossier autorise. Vide = racine."),
        ] = "",
    ) -> dict[str, Any]:
        """Execute une commande confinee au dossier autorise. **Demande une validation.**

        **Ce n'est pas la voie de contournement des autres familles.** Quand un
        outil de la passerelle fait le geste, c'est lui qui le fait : un
        `excel_write` montre a l'utilisateur les cellules avant et apres, un
        script qui ecrit les memes cellules ne lui montre que « executer python
        maj.py ». La fenetre a pour granularite le programme, jamais son effet.
        Cet outil sert a ce qu'aucun outil ne fait -- calculer, verifier, tester,
        produire un fichier qui n'est pas un livrable Office.

        Contraintes, verifiees avant tout affichage a l'utilisateur :

        * `program` doit figurer dans la liste blanche (voir command_policy) et
          ne jamais etre une commande systeme ;
        * les arguments qui designent un chemin hors du dossier autorise sont
          refuses ;
        * aucun shell n'est utilise : pour enchainer deux commandes, fais deux
          appels ; pour rediriger une sortie, ecris le fichier avec l'outil
          approprie.

        La sortie standard et la sortie d'erreur sont renvoyees tronquees a la
        limite fixee dans la configuration.
        """
        guard = runtime.commands()
        args = list(args or [])
        plan = await asyncio.to_thread(guard.plan, program, args, cwd or None)

        if runtime.config.commands.require_approval:
            body = f"{plan.display}\n\ndossier d'execution : {plan.cwd}"
            if plan.notes:
                body += "\n\n" + "\n".join(f"- {note}" for note in plan.notes)
            decision = await runtime.approve(
                ApprovalRequest(
                    kind=KIND_COMMAND,
                    action=f"Executer : {plan.program} {' '.join(args)}".strip(),
                    details=[
                        ("Programme", plan.executable),
                        ("Arguments", " ".join(args) or "(aucun)"),
                        ("Dossier", str(plan.cwd)),
                        ("Delai maximum", f"{runtime.config.commands.timeout_seconds} s"),
                    ],
                    body=body,
                    risk=plan.risk,
                    # Une commande identique relancee au meme endroit peut etre
                    # memorisee ; un interpreteur ne le peut jamais (risk=eleve).
                    session_key=plan.session_key,
                )
            )
        else:
            decision = dict(_NO_APPROVAL)

        result = await asyncio.to_thread(guard.execute, plan)
        return with_decision(
            {
                "program": plan.program,
                "argv": plan.argv[1:],
                "cwd": runtime.guard().display(plan.cwd),
                **result,
            },
            decision,
        )
