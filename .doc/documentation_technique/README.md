# Documentation technique — pyabcd

Documentation d'exploitation et de déploiement de l'application. Pour la documentation
métier, voir [../documentation_utilisateur/](../documentation_utilisateur/README.md).

## Comment déployer le serveur — par où commencer

<!-- etapes -->

1. Lire la [référence de configuration](09-reference-configuration.md) : prérequis de la
   base, variables, flux sortants, premier administrateur. Elle vaut pour toutes les
   cibles.
2. Suivre le document de votre cible : [Cadriciel](01-deploiement-cadriciel-cerema.md),
   [serveur Debian](02-infrastructure-serveur-debian.md) ou
   [offre cloud](03-deploiement-cloud.md).
3. À chaque mise à jour ensuite : la
   [procédure de release](10-release-et-donnees-temporaires.md) — instantané, lecture des
   migrations, contrôles, purge des données temporaires.

<!-- html:debut-exclusion -->

## Sommaire

| # | Document | Pour qui | Répond à |
|---|---|---|---|
| 1 | [Déployer sur le Cadriciel du CEREMA](01-deploiement-cadriciel-cerema.md) | Développeur / intégrateur CEREMA | Comment mettre en ligne l'application sur `studio.cerema.dev` ? Quelles variables, quels pièges connus ? |
| 2 | [Infrastructure et installation sur un serveur Debian](02-infrastructure-serveur-debian.md) | Administrateur système | De quoi l'application a-t-elle besoin ? Comment l'installer sur un serveur neuf et vérifier que tout est bien relié ? |
| 3 | [Déploiement sur les solutions cloud usuelles](03-deploiement-cloud.md) | Architecte / DevOps | Kubernetes managé, conteneurs managés ou PaaS ? Quelles contraintes applicatives orientent le choix ? |
| 4 | [Intégrer l'API Albert (DINUM)](04-integration-albert.md) | Développeur / intégrateur | Qu'expose l'API d'inférence de la DINUM, où son emploi est-il pertinent dans pyabcd, où ne l'est-il pas, et quels prompts rendent une réponse vérifiable ? |
| 5 | [Enrichissement automatique du parc](05-enrichissement-automatique.md) | Développeur / intégrateur | Que font réellement les API Adresse, RNB, BDNB et DPE depuis la page d'enrichissement, et comment ramener leur usage à deux parcours — parc défini, sites seuls — avec une fiabilité d'appariement tracée ? |
| 6 | [IA sur les erreurs, les imports et les templates](06-ia-erreurs-et-templates.md) | Développeur reprenant le chantier | Par quoi commencer pour expliquer les erreurs de calcul, analyser les erreurs d'import et faire modifier les templates d'affichage par un agent ? Quels invariants sont déjà acquis et ne se rediscutent pas ? |
| 7 | [Remplissage fiabilisé et sources bureautiques](07-remplissage-fiabilise-et-sources-bureautiques.md) | Développeur reprenant le chantier | Quelles lacunes du remplissage par Albert restent à combler, comment lire un `.xlsx` ou un `.docx` sans l'OCRiser, et comment comparer trois modèles de la DINUM sur les incohérences et le taux de remplissage ? Où en est chaque lot ? |
| 8 | [Agents latéraux et clé Albert personnelle](08-agents-lateraux.md) | Développeur reprenant le chantier | Comment fonctionnent le panneau d'agents, leurs outils et leurs propositions, quelles règles protègent les écritures et l'accès au réseau, et comment la clé personnelle d'un utilisateur, gardée dans son navigateur, est-elle transmise et employée ? |
| 9 | [Référence de configuration du serveur](09-reference-configuration.md) | Administrateur système / intégrateur | Quelles versions, quels prérequis en base (`pg_trgm`, bibliothèque SQL), quelles variables d'environnement avec quels défauts, quels flux sortants ouvrir, comment désigner le premier administrateur ? |
| 10 | [Release et données temporaires](10-release-et-donnees-temporaires.md) | Administrateur système / intégrateur | Que faire avant, pendant et après une mise en production ; comment purger ce que le serveur accumule ; ce qui ne doit jamais entrer dans le dépôt ni dans une image |
| 11 | [Rapport d'analyse de parc automatique](11-rapport-de-parc.md) | Développeur reprenant le chantier | Que fait réellement l'analyse à l'échelle d'un parc, pourquoi aucun croisement ni classement n'en était tirable, et comment un instantané, un plan de rapport citant les éléments du tableau de bord, et un agent qui n'écrit aucun chiffre produisent un rapport par méthode, fiches des bâtiments critiques comprises ? Où en est chaque lot ? |
| — | [Historique de conception](historique/README.md) | Développeur | Rapports de chantier du moteur SQL et de l'export Excel, cités par le code |

<!-- html:fin-exclusion -->

## Architecture en une page

L'application est composée de deux livrables et s'appuie sur trois services :

- **API** — Django 6 / DRF, servie par gunicorn, image `python:3.12-slim` + GDAL
  ([backend/](../../backend/)). Les traitements longs tournent **dans le process API**
  (thread), sans worker ni broker.
- **Frontend** — SPA Angular 21 à routing file-based, servie en statique par nginx
  ([frontend/](../../frontend/)). Sa configuration (URL d'API, OIDC) est injectée **au
  démarrage**, pas au build.
- **PostgreSQL 15+** avec l'extension `pg_trgm` et la bibliothèque PL/pgSQL du moteur de
  calcul (chargée à la main) — toutes les données métier. PostGIS n'est pas requis.
- **Keycloak / Orion** — authentification OIDC ; le backend lit `email`, `sub` et
  `realm_access.roles` dans le JWT. Les droits, eux, sont dans la table `profil` de
  l'application.
- **Aucun stockage de fichiers durable** — rien n'est écrit dans `MEDIA_ROOT` ; seuls des
  temporaires vont dans le `/tmp` du conteneur.
- **Services publics en sortie** — IGN, BDNB, RNB, ADEME, Open-Meteo, Albert… selon les
  modules ([09 § 7](09-reference-configuration.md#7-flux-réseau-sortants)).

> [!IMPORTANT]
> Trois particularités structurent tous les scénarios de déploiement :
>
> 1. **Une seule instance d'API** tant que le dispatch asynchrone reste in-process — une
>    tâche s'exécute dans le process qui l'a acceptée et ne survit pas à un redémarrage, et
>    les envois de documents découpés passent par le `/tmp` local.
> 2. **Timeouts à 600 s** sur toute la chaîne HTTP : les calculs par lot durent des minutes.
> 3. **La config runtime du frontend est le point de panne le plus fréquent** : si
>    `assets/config/environment.json` est vide, l'application s'affiche mais la navigation
>    est morte.

## Contrôle d'accès du module Bilan thermique

Le module est **entièrement réservé au rôle `ADMIN`**, lecture comprise, et exige en plus
l'appartenance au groupe de l'étude. Raison : un calcul occupe le pod de l'API pendant des
minutes, et le verrou « un seul travail lourd à la fois » (`thermal_balance/jobs.py`)
bloque toute la plateforme pendant ce temps.

- **Une seule règle, un seul endroit** :
  `backend/pyabcd/api/v1/endpoints/thermal_balance/_access.py`. `module_refusal(request,
  group_id=None)` rend la réponse 403 (connexion, puis groupe, puis rôle) ou `None` ;
  `study_for_request(request, study_id)` l'applique à l'étude désignée. Tous les endpoints
  `v1/thermalbalance…` l'appellent, ainsi que `v1/albertparcmappingpropose` (page Parc).
  Un nouvel endpoint du module doit faire de même.
- **Les deux voies de lancement** passent par cette règle : la voie directe
  (`tb_environment_generate`, `tb_weather_fetch`, `tb_run`, via `jobs.launch`) et
  l'orchestrateur (`tb_parc_run`, `tb_parc_stop`, `tb_parc_config_set`, via
  `parc.start_run`). Aucun autre code n'appelle `jobs.launch` ni `parc.start_run`.
- **Ce qui reste ouvert** : les résultats projetés dans le parc (colonnes réservées
  « BT … ») passent par la transversalité (`v1/transversaliteprojeter`, rôle
  CONTRIBUTEUR, partagé avec les Performances réelles) et par les endpoints ordinaires des
  valeurs ; la fiche bâtiment, le tableau et les statistiques les montrent à tout membre.
- **Frontend** : section de menu et routes en `[ROLE.ADMIN]` (`app.menu.ts`,
  `pages/thermal-balance/routes.ts`) ; `MenuSectionsService` (`app.sections.ts`) retire la
  section des choix, des sections actives et du nom de l'application pour qui n'a pas le
  rôle. Le `can_write` des réponses reste présent pour le frontend et vaut toujours vrai.
- **Tests** : `thermal_balance/test_access.py` (sans base : règle, refus des deux voies de
  lancement) et les scénarios `test_*_integration.py` (un membre CONTRIBUTEUR est refusé
  partout, un ADMIN hors du groupe aussi).

<!-- html:debut-exclusion -->

---

## Livrables bureautiques

`documentation-technique.html`, `.docx` et `.pptx` sont produits à partir des fichiers
Markdown de ce dossier, qui font foi : ne corrigez jamais le HTML à la main. La page
HTML reprend ce README, puis les documents 09, 01, 02, 03 et 10, avec un sélecteur de
scénario ; les documents 04 à 08 et 11 n'y figurent pas — ce sont des documents de
chantier, destinés au développeur qui le reprend, et non au déploiement. Après une
modification des `.md`, depuis la racine du dépôt :

```
python .doc/outils/assembler_documentation_html.py --titre "pyabcd — Documentation technique" --sous-titre "Déployer et exploiter le serveur · mise à jour le AAAA-MM-JJ à partir de la branche main" --theme bleu --lien-application https://abcd.app.cerema.dev/app/ --question "Quel déploiement voulez-vous faire ?" --intro "Choisissez votre cible d'hébergement : seule sa partie reste affichée. Le socle commun, la référence de configuration et la procédure de release valent partout et restent visibles." --choix-unique --bouton-tout "Afficher les trois scénarios" --sortie .doc/documentation_technique/documentation-technique.html .doc/documentation_technique/README.md .doc/documentation_technique/09-reference-configuration.md .doc/documentation_technique/01-deploiement-cadriciel-cerema.md .doc/documentation_technique/02-infrastructure-serveur-debian.md .doc/documentation_technique/03-deploiement-cloud.md .doc/documentation_technique/10-release-et-donnees-temporaires.md
python .doc/outils/integrer_ressources_html.py .doc/documentation_technique/documentation-technique.html
```

Le générateur signale les liens, images et ancres cassés, et rend alors 1. La syntaxe
des encadrés (`> [!WARNING]`…), des figures et des directives (`<!-- option: … -->`,
`<!-- etapes -->`, `<!-- html:debut-exclusion -->`…) est décrite en tête de
`.doc/outils/assembler_documentation_html.py`. La version autoportante
(`documentation-technique_completed.html`, images intégrées) n'est pas versionnée.
Les versions `.docx` et `.pptx` se reprennent à la main à partir de ces pages.

---

*Documents 01 à 08 rédigés à partir du 2026-09-09 (branche `recette`) ; documents 01 à 03
révisés et 09, 10 ajoutés le 2026-11-26, document 11 ajouté le 2026-11-24, à partir de la
branche `main`.*

<!-- html:fin-exclusion -->
