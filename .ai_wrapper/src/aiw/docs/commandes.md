# Commandes — confinées, sans shell

`command_policy` pour connaître les règles, `command_run` pour exécuter.

**Avant tout : cette famille n'est pas la voie de contournement des autres.**
Écrire un script pour faire ce qu'un outil de la passerelle fait déjà, c'est
retirer à l'utilisateur l'aperçu sur lequel il décidait — voir « L'outil, pas le
script » dans la documentation `methode`. `command_run` est là pour ce qu'aucun outil ne fait :
calculer, vérifier, tester, produire un fichier qui n'est pas un livrable Office.

`command_run` prend un **nom de programme** et une **liste d'arguments** :

```
command_run(program="git", args=["status", "--short"])
```

Il n'y a pas de shell. Donc :

- pas de `&&`, `;`, `|`, `>` ni de substitution — fais plusieurs appels ;
- pas de `cmd`, `powershell`, `bash` : ils sont interdits en dur ;
- pas de commandes système (administration, réseau, installation, effacement) ;
- pas de `python -c "..."` : écris un fichier `.py` dans le dossier autorisé
  avec `workspace_write_text`, puis exécute ce fichier. Le code doit être
  relisible par l'utilisateur — c'est pourquoi l'aperçu de `workspace_write_text`
  montre le contenu intégral et refuse ce qui est trop long pour être relu.

**Cinq noms de fichiers sont refusés en argument**, quel que soit le programme
qui les lance : `configure.py`, `integrate.py`, `install.sh`, `install.bat`,
`install.ps1`. Ils réécrivent les hooks, `settings.json` et la déclaration du
serveur MCP — c'est-à-dire les règles auxquelles tu es soumis. Mettre à jour la
passerelle est un geste de l'utilisateur, hors session : dis-lui ce qu'il
faudrait relancer, et attends.

Ce refus vise l'**accident**, et il ne prétend pas davantage : `command_run`
valide une invocation, il n'isole pas le processus lancé. Ne le cite jamais
comme une garantie d'étanchéité.

Après un refus, appelle `command_policy` plutôt que de tâtonner.
