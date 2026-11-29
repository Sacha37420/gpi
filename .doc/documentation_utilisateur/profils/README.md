# Profils et droits

Cette page explique ce qui décide de ce qu'un utilisateur peut voir et faire dans pyabcd,
puis présente les sept profils d'usage décrits dans ce dossier.

---

## 1. Ce qui décide des droits

Trois choses, qui se combinent.

### L'appartenance au groupe

Un **groupe** (ou parc) correspond au patrimoine bâti d'une collectivité, ou d'une partie de
collectivité. Il a sa liste d'adresses e-mail autorisées, ses méthodes de calcul actives, sa
fiche bâtiment, son tableau de bord et sa page carte.

**Pour voir les données d'un parc, il faut que votre adresse figure dans la liste de ce
groupe.** Le sélecteur « Parc de travail » ne propose que les parcs dont vous êtes membre,
administrateurs compris. Sinon : « Vous n'êtes membre d'aucun parc. Un administrateur peut
vous y ajouter depuis « Gestion des groupes ». »

### Les rôles

Cinq rôles, attribués par un administrateur depuis *Admin › Gestion des rôles*. Ils sont
**cumulables** : vos droits sont l'union de ce que vos rôles accordent.

| Rôle | Ce qu'il ouvre, en plus de la consultation |
|---|---|
| **GUEST** | Rien de plus : lecture seule, comme un compte sans rôle. |
| **ANALYSTE** | Le contrôle des listes de choix (« Résumé des colonnes select ») et l'explication des erreurs de calcul par l'IA. |
| **CONTRIBUTEUR** | La saisie et la collecte de données : tableau, formulaire, lecture de documents par l'IA, relevés de capteurs, contrôle qualité, DJU/DJF, recalcul. |
| **GESTIONNAIRE** | Tout ce qu'ouvrent CONTRIBUTEUR et ANALYSTE, plus les opérations de masse et les suppressions : import de bâtiments, enrichissement depuis les référentiels publics, application d'une carte aux bâtiments, suppression d'enregistrements, génération des clés d'accès, assistants IA de l'import. |
| **ADMIN** | Tout ce qui précède, plus l'administration : paramétrage des groupes (fiche, tableau de bord, page carte, masquage), édition des méthodes de calcul, gestion des groupes et des rôles, module Bilan thermique. |

La **consultation** (tableau, carte, fiche, statistiques, performances réelles en lecture,
exports) est ouverte à **tout membre du groupe**, même sans rôle.

**Ces droits sont vérifiés par le serveur**, pas seulement par l'interface : une action non
autorisée est refusée même si l'on appelle l'application autrement que par ses pages. L'interface,
elle, masque les entrées de menu et les boutons que vos rôles n'ouvrent pas. Deux exceptions
à connaître, où un bouton reste visible mais l'action est refusée par le serveur :

- les boutons de suppression du formulaire bâtiment, visibles par tous mais réservés au rôle
  GESTIONNAIRE ;
- la page *Paramétrer le groupe*, qu'un GESTIONNAIRE peut ouvrir par son adresse mais dont
  l'enregistrement est réservé au rôle ADMIN.

### La clé d'accès

Une **clé d'accès** permet à une personne **sans compte** (directeur d'école, responsable de
gymnase…) d'ouvrir **un seul bâtiment**, pour deux actions : remplir son formulaire et
consulter sa fiche d'analyse. Les clés sont générées par un GESTIONNAIRE et valent 365 jours
par défaut. Voir [Référent de site](06-referent-de-site.md).

---

## 2. Matrice des actions

✓ = autorisé. « Membre » = tout membre du groupe, quel que soit son rôle.

| Action | Membre | ANALYSTE | CONTRIBUTEUR | GESTIONNAIRE | ADMIN |
|---|:-:|:-:|:-:|:-:|:-:|
| Consulter le tableau, la carte, la fiche bâtiment, les statistiques du parc | ✓ | ✓ | ✓ | ✓ | ✓ |
| Exporter (CSV, XLSX, GeoJSON, Excel avancé, fiches HTML/PDF, tableau de bord HTML/PDF, image de la carte) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Performances réelles : consulter les relevés, lancer une analyse de performance, calculer des degrés-heures | ✓ | ✓ | ✓ | ✓ | ✓ |
| Consulter le « Résumé des colonnes select » | | ✓ | | ✓ | ✓ |
| « Expliquer les erreurs de calcul » (IA) | | ✓ | ✓ | ✓ | ✓ |
| Saisir dans le tableau et le formulaire | | | ✓ | ✓ | ✓ |
| Collecte via API : relancer les calculs, faire lire des documents par Albert | | | ✓ | ✓ | ✓ |
| Déplacer un bâtiment sur la carte (si le groupe l'autorise) | | | ✓ | ✓ | ✓ |
| Performances réelles : importer des relevés, contrôle qualité, Météo DJU/DJF, modifier un modèle ou des DJU/DJF | | | ✓ | ✓ | ✓ |
| Enrichir le parc depuis les référentiels publics ; comparer plusieurs modèles d'IA sur un document | | | | ✓ | ✓ |
| Importer des bâtiments, gérer les imports en attente, assistants « Création du parc » et « Correspondance des colonnes » | | | | ✓ | ✓ |
| Appliquer une carte (ou les LCZ) aux bâtiments | | | | ✓ | ✓ |
| Supprimer des enregistrements | | | | ✓ | ✓ |
| Générer les clés d'accès | | | | ✓ | ✓ |
| Appliquer le remapping du « Résumé des colonnes select » | | | | | ✓ |
| Paramétrer le groupe (enregistrer la fiche, le tableau de bord, la page carte, le masquage) et ses assistants d'affichage | | | | | ✓ |
| Édition des méthodes de calcul (champs, indicateurs, import, formules, dérivation, conseils) | | | | | ✓ |
| Gestion des groupes, gestion des rôles, tâches asynchrones (menu) | | | | | ✓ |
| Module Bilan thermique (toutes les pages et tous les lancements) et ses réglages | | | | | ✓ |

Rappel : GESTIONNAIRE et ADMIN comprennent les droits des rôles qui les précèdent dans le
tableau ; GUEST n'ajoute rien à la colonne « Membre ». La page *Tâches asynchrones* n'est au
menu que pour un ADMIN, mais un GESTIONNAIRE peut l'ouvrir par son adresse.

---

## 3. L'exception des éléments de module

Le module Bilan thermique est réservé aux administrateurs, lecture comprise. Mais un
administrateur peut poser dans la **fiche bâtiment** ou le **tableau de bord** du groupe des
**éléments de module** (Performances réelles ou Bilan thermique).

> [!IMPORTANT]
> **Poser un élément de module ouvre la lecture de ce module à tous les membres du groupe,
> sur tous les bâtiments du parc**, même à ceux qui n'ont pas accès au module lui-même. Seuls
> les blocs affichés s'ouvrent : les pages, les calculs et les réglages du module restent
> fermés. Retirer l'élément referme l'accès au prochain affichage.

L'éditeur le rappelle par un avertissement permanent et une confirmation à chaque ajout. Voir
[Paramétrage du groupe](../parametrage-du-groupe.md).

Indépendamment de ces éléments, les résultats recopiés dans le parc (colonnes « BT … » et
« PR … ») se lisent comme toutes les autres données du parc.

---

## 4. Quand un droit manque : la page « Accès refusé »

En ouvrant une page qui demande un rôle que vous n'avez pas, vous arrivez sur **« Accès
refusé »** : « Votre compte n'a pas le rôle nécessaire pour ouvrir cette page. Un
administrateur peut vous l'attribuer depuis « Gestion des rôles ». » La page demandée est
rappelée, avec un bouton « Retour à l'accueil ».

Si votre profil n'a pas pu être chargé, la page s'intitule **« Profil indisponible »** :
rechargez la page.

Une entrée de menu absente peut aussi venir d'une **section décochée** sur la page d'Accueil
(voir [Prendre en main](../prise-en-main.md)) : vérifiez « Mes sections » avant de demander
un rôle.

---

## 5. Attribuer les rôles et les accès

*Réservé au rôle ADMIN.*

**Rôles** — *Admin › Gestion des rôles* :

1. Filtrez par e-mail si besoin (« Filtrer par email… »).
2. Cochez ou décochez les rôles de l'utilisateur, une colonne par rôle. **Chaque changement
   est enregistré immédiatement** (✓ en bout de ligne, ou ✕ avec le motif en cas d'erreur).

> [!IMPORTANT]
> - Un utilisateur n'apparaît qu'**après sa première connexion**.
> - Le **dernier** compte ADMIN ne peut pas perdre ce rôle.
> - Retirer votre propre rôle ADMIN demande confirmation : s'il existe un autre
>   administrateur, vous perdez l'accès à la page dès le rechargement.

**Appartenance aux groupes** — *Admin › Gestion des groupes* (page « Groupes d'utilisateurs ») :
pour chaque groupe, la liste des e-mails autorisés (« Ajouter un email », bouton − pour en
retirer un) et les méthodes de calcul actives (colonne « Calculs »). Voir
[Administrateur plateforme](07-administrateur-plateforme.md).

---

## 6. Les profils d'usage

Les profils ci-dessous décrivent des **usages** observés ou probables dans une collectivité.
Ils ne sont pas imposés par l'application : ce sont les rôles qui le sont. La colonne « Rôle
recommandé » est une **recommandation d'attribution** : le rôle qui couvre l'usage décrit,
sans plus.

| # | Profil | Accès | Rôle recommandé | Fiche |
|---|---|---|---|---|
| 1 | Gestionnaire de patrimoine bâti | Membre du groupe | GESTIONNAIRE | [01-gestionnaire-patrimoine-bati.md](01-gestionnaire-patrimoine-bati.md) |
| 2 | Agent en charge de la collecte de données | Membre du groupe | CONTRIBUTEUR (+ ANALYSTE pour le contrôle des listes) | [02-agent-collecte-donnees.md](02-agent-collecte-donnees.md) |
| 3 | Économe de flux / responsable énergie | Membre du groupe | CONTRIBUTEUR | [03-econome-de-flux.md](03-econome-de-flux.md) |
| 4 | Expert calcul / auditeur énergétique | Membre du groupe | ADMIN s'il fait évoluer les méthodes ; ANALYSTE s'il ne fait que contrôler | [04-expert-calcul-auditeur.md](04-expert-calcul-auditeur.md) |
| 5 | Décideur (DGS, élu, direction) | Membre du groupe | aucun rôle (ou GUEST) | [05-decideur.md](05-decideur.md) |
| 6 | Référent de site / gestionnaire de bâtiment | Clé d'accès (1 bâtiment), sans compte | — | [06-referent-de-site.md](06-referent-de-site.md) |
| 7 | Administrateur plateforme (Cerema) | Membre des groupes qu'il administre | ADMIN | [07-administrateur-plateforme.md](07-administrateur-plateforme.md) |

| Profil | Contribue à la donnée ? | Besoin principal |
|---|---|---|
| Gestionnaire de patrimoine | Oui (structure, imports, arbitrage) | Vue d'ensemble et fiabilité |
| Agent de collecte | Oui (données brutes) | Rapidité de saisie |
| Économe de flux | Oui (performances réelles) | Suivi réel vs théorique |
| Expert calcul / auditeur | Non (méthodologie) | Cohérence des calculs |
| Décideur | Non | Synthèse pour décision |
| Référent de site | Oui (données de terrain) | Simplicité, périmètre réduit |
| Administrateur plateforme | Non (technique, paramétrage) | Exploitation multi-collectivités |

Dans une petite collectivité, une même personne cumule souvent plusieurs profils : il suffit
de cumuler les rôles correspondants.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
