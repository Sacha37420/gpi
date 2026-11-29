"""ai_wrapper (`aiw`) : passerelle MCP sous controle humain.

Expose a un agent IA six familles de capacites -- navigateur, Excel, Word,
PowerPoint, execution de commandes et analyse de donnees -- en interposant
systematiquement :

* une **validation humaine** (boite de dialogue native) pour toute action sur le
  navigateur et toute ecriture dans un classeur ou un document ;
* un **confinement** de tous les chemins et de toutes les commandes au dossier
  choisi explicitement par l'utilisateur ;
* un **journal d'audit** de chaque appel et de chaque decision.

Le module ne fait jamais confiance aux arguments fournis par le modele : ils
sont revalides par `aiw.security` avant chaque acces au systeme de fichiers ou
au systeme d'exploitation.
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
