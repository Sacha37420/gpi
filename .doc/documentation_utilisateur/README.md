# Documentation utilisateur de pyabcd

Cette documentation s'adresse aux agents des collectivités et aux équipes qui exploitent
pyabcd : gestionnaires de patrimoine, agents de collecte, économes de flux, experts calcul,
décideurs, référents de site et administrateurs de la plateforme. Elle décrit l'application
telle qu'elle est aujourd'hui, avec les libellés exacts de l'interface.

<!-- html:debut-exclusion -->

Les versions HTML, Word et PowerPoint de la documentation sont produites à partir de ces
fichiers : c'est ici que le texte se corrige. La version HTML reprend tout, avec un sommaire ;
les versions Word et PowerPoint en sont des synthèses. Voir « Régénérer les livrables » en fin
de page.

<!-- html:fin-exclusion -->

---

## Par où commencer

Tout le monde commence par :

1. [À quoi sert pyabcd ?](presentation.md) — le principe et les outils ;
2. [Prendre en main](prise-en-main.md) — l'accueil et « Mes sections », le menu, le sélecteur,
   la notion de potentiel, les marqueurs des valeurs, « Mes paramètres » ;
3. [Profils et droits](profils/README.md) — ce que chaque rôle permet, et la page « Accès
   refusé ».

Puis, selon votre usage :

| Vous êtes… | Lisez ensuite |
|---|---|
| Gestionnaire de patrimoine bâti | [Profil 1](profils/01-gestionnaire-patrimoine-bati.md), [Remplir et importer](remplissage-et-import.md), [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), [Assistants IA](assistants-ia.md) |
| Agent de collecte de données | [Profil 2](profils/02-agent-collecte-donnees.md), [Remplir et importer](remplissage-et-import.md), [Données d'entrée par méthode](inputs_by_kind/version_md/README.md) |
| Économe de flux / responsable énergie | [Profil 3](profils/03-econome-de-flux.md), [Performances réelles](performances-reelles.md), [Bilan thermique](bilan-thermique.md) |
| Expert calcul / auditeur | [Profil 4](profils/04-expert-calcul-auditeur.md), [Noms réservés](inputs_transversaux/README.md), [Bilan thermique](bilan-thermique.md) |
| Décideur (DGS, élu, direction) | [Profil 5](profils/05-decideur.md), [Fiche et tableau de bord](fiche-et-tableau-de-bord.md) |
| Référent de site (accès par clé) | [Profil 6](profils/06-referent-de-site.md) |
| Administrateur de la plateforme | [Profil 7](profils/07-administrateur-plateforme.md), [Paramétrage du groupe](parametrage-du-groupe.md), [Assistants IA](assistants-ia.md), [Bilan thermique](bilan-thermique.md) |

---

<!-- html:debut-exclusion -->

## Sommaire

**Comprendre et prendre en main**

- [À quoi sert pyabcd ?](presentation.md)
- [Prendre en main](prise-en-main.md)
- [Profils et droits](profils/README.md), et les sept profils :
  [gestionnaire de patrimoine](profils/01-gestionnaire-patrimoine-bati.md),
  [agent de collecte](profils/02-agent-collecte-donnees.md),
  [économe de flux](profils/03-econome-de-flux.md),
  [expert calcul](profils/04-expert-calcul-auditeur.md),
  [décideur](profils/05-decideur.md),
  [référent de site](profils/06-referent-de-site.md),
  [administrateur plateforme](profils/07-administrateur-plateforme.md)

**Alimenter et exploiter le parc**

- [Remplir le parc et importer des bâtiments](remplissage-et-import.md) — tableau, formulaire,
  collecte via API, documents lus par Albert, carte, import de bâtiments, contrôle des listes
- [Fiche bâtiment et tableau de bord](fiche-et-tableau-de-bord.md) — fiches, blocs de module,
  exports, statistiques du parc
- [Assistants IA](assistants-ia.md) — création du parc, correspondance des colonnes,
  assistants d'affichage

**Modules métier**

- [Performances réelles](performances-reelles.md) — relevés, contrôle qualité, DJU/DJF,
  analyse de performance, degrés-heures
- [Bilan thermique](bilan-thermique.md) — simulation d'un bâtiment dans son environnement
  (réservé aux administrateurs)

**Administration**

- [Paramétrer un groupe](parametrage-du-groupe.md) — fiche, tableau de bord, page carte,
  masquage (réservé aux administrateurs)

**Annexes générées automatiquement** (ne pas modifier à la main)

- [Données d'entrée par méthode de calcul](inputs_by_kind/version_md/README.md) — 13 méthodes,
  avec le classeur `inputs_by_kind/version_excel/inputs_par_kind.xlsx`
- [Noms réservés du Bilan thermique et des Performances réelles](inputs_transversaux/README.md)

---

<!-- html:fin-exclusion -->

## Du menu à la documentation

| Menu de l'application | Page de documentation |
|---|---|
| Accueil | [Prendre en main](prise-en-main.md), § 1 |
| Bâtiments › Tableau de données | [Remplir et importer](remplissage-et-import.md), § 2 |
| Bâtiments › Carte | [Remplir et importer](remplissage-et-import.md), § 5 |
| Bâtiments › Fiche bâtiment pour le groupe | [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), § 1 |
| Bâtiments › Statistiques du parc | [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), § 2 |
| Bâtiments › Formulaire bâtiment | [Remplir et importer](remplissage-et-import.md), § 3 |
| Usage avancé › Collecte via API | [Remplir et importer](remplissage-et-import.md), § 4 |
| Usage avancé › Résumé des colonnes select | [Remplir et importer](remplissage-et-import.md), § 7 |
| Usage avancé › Importer des bâtiments | [Remplir et importer](remplissage-et-import.md), § 6 ; [Assistants IA](assistants-ia.md) |
| Usage avancé › Édition › … | [Profil 4 — Expert calcul](profils/04-expert-calcul-auditeur.md) |
| Performances réelles › … | [Performances réelles](performances-reelles.md) |
| Bilan thermique › … | [Bilan thermique](bilan-thermique.md) |
| Admin › Gestion des groupes, Gestion des rôles | [Profils et droits](profils/README.md), § 5 ; [Profil 7](profils/07-administrateur-plateforme.md) |
| Admin › Bilan thermique (réglages) | [Bilan thermique](bilan-thermique.md) |
| Admin › Dev › Paramétrer le groupe | [Paramétrer un groupe](parametrage-du-groupe.md) |
| Admin › Dev › Tâches asynchrones | [Profil 7](profils/07-administrateur-plateforme.md) |
| Menu du profil › Mes paramètres | [Prendre en main](prise-en-main.md), § 7 |

<!-- html:debut-exclusion -->

---

## Captures à refaire / à créer

Les quinze captures du dossier `captures/` datent du 2026-09-09. **Toutes montrent l'ancien
menu latéral** (« Usage avancé » contenant les éditeurs de gabarit et les tâches asynchrones,
section Performances réelles toujours affichée). Le numéro **07** est libre.

### Captures périmées (contenu faux)

| Capture | Ce qui a changé |
|---|---|
| `00-accueil.png` | L'application s'ouvre sur l'Accueil et le choix « Mes sections », non plus sur la fiche bâtiment. |
| `04-tableau-donnees.png` | Montre le bouton « Supprimer tous les bâtiments filtrés », retiré depuis ; les marqueurs de nature et d'origine des valeurs n'y figurent pas. |
| `06-collecte-via-api.png` | La page a été refondue : recalcul, enrichissement en un seul lancement (deux portes), traitement de documents par Albert. |
| `10-gestion-groupes.png` | Son ancienne légende attribuait à cette page la génération des clés d'accès, qui se fait dans le bloc « Sélection » › Exporter. À refaire avec une légende juste. |
| `11-import-batiments.png` | Le modèle Excel suit désormais le bloc « Sélection », et la page porte le panneau de l'assistant IA. |
| `09-filtre.png` | La page « Filtre » n'est plus au menu : capture à retirer. |
| `03-carte.png` | Montre un bouton « Uploader » retiré depuis (l'import de fichiers se fait dans le paramétrage du groupe) ; « Appliquer toutes les cartes » n'y figure pas. |
| `13-visualiseur-formules.png` | Montre l'ancienne légende des signes, que le code qualifie de fausse, et ni la bascule « Structure / Chemin pris » ni le sélecteur « Bâtiment ». |

Aucune de ces captures n'est insérée dans les pages.

### Captures insérées dans les pages (contenu vérifié le 2026-11-26)

Leur contenu correspond au code actuel ; seul le menu latéral, hors cadre ou à peine
visible, est l'ancien. Une note de [Prendre en main](prise-en-main.md) le signale.

| Capture | Page | Remarque |
|---|---|---|
| `01-fiche-batiment.png` | [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), § 1 | — |
| `02-statistiques-parc.png` | [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), § 2 | La légende du radar affiche « Parc entier » (gabarit par défaut) |
| `05-formulaire-batiment.png` | [Remplir et importer](remplissage-et-import.md), § 3 | — |
| `08-resume-colonnes-select.png` | [Remplir et importer](remplissage-et-import.md), § 7 | — |
| `12-champs-de-donnees.png` | [Profil 4](profils/04-expert-calcul-auditeur.md) | À rafraîchir : montre un bouton « Créer migration » retiré depuis |
| `14-performances-reelles.png` | [Performances réelles](performances-reelles.md), § 2 | — |
| `15-taches-asynchrones.png` | [Profil 7](profils/07-administrateur-plateforme.md) | Page désormais sous Admin › Dev |

### Captures à créer

| Nom proposé | Sujet | Page qui l'accueillera |
|---|---|---|
| `07-selecteur-exporter.png` | Le bloc « Sélection » avec le repli « Exporter » ouvert | [Prendre en main](prise-en-main.md), § 3 |
| `16-mes-sections.png` | Le bloc « Mes sections » de l'Accueil (si la nouvelle `00` ne le montre pas assez) | [Prendre en main](prise-en-main.md), § 1 |
| `17-parametrage-du-groupe.png` | Paramétrer le groupe : sommaire des quatre blocs et éditeur de carte d'identité avec son aperçu | [Paramétrer un groupe](parametrage-du-groupe.md) |
| `18-assistant-ia.png` | Le panneau « Assistant IA » avec une proposition | [Assistants IA](assistants-ia.md) |
| `19-mes-parametres.png` | La page « Mes paramètres » (clé d'API Albert) | [Prendre en main](prise-en-main.md), § 7 |
| `20-fiche-blocs-de-module.png` | Une fiche bâtiment portant des blocs de module (besoins, flux par paroi en 3D, gains) | [Fiche et tableau de bord](fiche-et-tableau-de-bord.md), § 1 |
| `21-meteo-dju-djf.png` | La page « Météo — DJU / DJF » | [Performances réelles](performances-reelles.md), § 4 |

Utile aussi : une capture rapprochée des **marqueurs du tableau** (nature, origine, verrou),
pour [Prendre en main](prise-en-main.md), § 5, qui peut servir de nouvelle `04`.

---

## Régénérer les livrables

Ne corrigez jamais le HTML à la main : il est réécrit à chaque génération. Après une
modification des fichiers Markdown, depuis la racine du dépôt :

```
python .doc/outils/assembler_documentation_html.py --titre "pyabcd — Documentation utilisateur" --sous-titre "Gestion de patrimoine bâti · mise à jour le AAAA-MM-JJ à partir de la branche main" --theme vert --lien-application https://abcd.app.cerema.dev/app/ --question "Quel est votre profil ?" --intro "Cochez le ou les profils qui correspondent à votre usage : seules les pages qui les concernent restent affichées, avec les pages communes. Dans une petite collectivité, une même personne cumule souvent plusieurs rôles." --sortie .doc/documentation_utilisateur/documentation-utilisateur.html .doc/documentation_utilisateur/README.md .doc/documentation_utilisateur/presentation.md .doc/documentation_utilisateur/prise-en-main.md .doc/documentation_utilisateur/profils/README.md .doc/documentation_utilisateur/profils/01-gestionnaire-patrimoine-bati.md .doc/documentation_utilisateur/profils/02-agent-collecte-donnees.md .doc/documentation_utilisateur/profils/03-econome-de-flux.md .doc/documentation_utilisateur/profils/04-expert-calcul-auditeur.md .doc/documentation_utilisateur/profils/05-decideur.md .doc/documentation_utilisateur/profils/06-referent-de-site.md .doc/documentation_utilisateur/profils/07-administrateur-plateforme.md .doc/documentation_utilisateur/remplissage-et-import.md .doc/documentation_utilisateur/fiche-et-tableau-de-bord.md .doc/documentation_utilisateur/assistants-ia.md .doc/documentation_utilisateur/performances-reelles.md .doc/documentation_utilisateur/bilan-thermique.md .doc/documentation_utilisateur/parametrage-du-groupe.md --annexe .doc/documentation_utilisateur/inputs_by_kind/version_md/README.md --annexe .doc/documentation_utilisateur/inputs_transversaux/README.md
python .doc/outils/integrer_ressources_html.py .doc/documentation_utilisateur/documentation-utilisateur.html
```

Le générateur signale les liens, images et ancres cassés, et rend alors 1. La seconde
commande produit `documentation-utilisateur_completed.html`, qui embarque les images et
s'envoie seul ; il n'est pas versionné.

Ce qui pilote la mise en page, dans les fichiers Markdown :

- **les encadrés** : une citation qui commence par `> [!NOTE]`, `[!TIP]`, `[!IMPORTANT]`,
  `[!WARNING]` ou `[!CAUTION]` (même syntaxe que les alertes GitLab) ;
- **les captures légendées** : l'image seule sur sa ligne, la légende en italique juste
  en dessous ;
- **le sélecteur de profil** : `<!-- option: … -->` en tête de chaque profil,
  `<!-- pour: … -->` en tête des pages communes ; une page sans l'un ni l'autre est
  toujours affichée ;
- **les pastilles et les étapes** : `<!-- badge: … -->`, `<!-- etapes -->` devant une
  liste numérotée ;
- **ce qui reste hors de la page** : entre `<!-- html:debut-exclusion -->` et
  `<!-- html:fin-exclusion -->`.

Le détail est en tête de `.doc/outils/assembler_documentation_html.py`. Les versions
`.docx` et `.pptx` se reprennent à la main, section par section, à partir de ces pages.

<!-- html:fin-exclusion -->

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
