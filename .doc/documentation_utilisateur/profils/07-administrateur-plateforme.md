# 7. L'administrateur plateforme (Cerema)

<!-- option: admin | Administrateur de la plateforme | Vous créez et paramétrez les groupes, attribuez les rôles et supervisez. -->

<!-- badge: Membre des groupes administrés · rôle ADMIN -->

*Accès : rôle **ADMIN**, attribué depuis *Admin › Gestion des rôles*, et appartenance aux
groupes qu'il administre (voir [Profils et droits](README.md)). Le suffixe `@cerema.fr` ne
suffit plus depuis septembre 2026.*

## Qui

Équipe support et exploitation du Cerema — pas un acteur métier de la collectivité, mais
partie de l'écosystème puisque le Cerema opère la plateforme pour plusieurs collectivités.

## Besoins

- Créer et gérer les groupes des différentes collectivités, et leurs membres
- Attribuer les rôles
- Paramétrer l'affichage de chaque groupe (fiche, tableau de bord, page carte, masquage)
- Conduire les bilans thermiques
- Support technique, supervision des traitements longs

## Rôle dans la vie de la donnée

Exploitant technique — n'intervient pas sur le contenu métier au quotidien, mais
**initialise** chaque nouveau groupe avant de passer la main à la collectivité : il pose la
première version du patrimoine (import initial, enrichissement automatique) sur laquelle le
[gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md) travaillera ensuite.

> [!IMPORTANT]
> **Être membre du groupe.** Le sélecteur « Parc de travail » ne propose que les parcs dont
> on est membre, administrateurs compris, et le Bilan thermique exige cette appartenance.
> Ajoutez votre adresse à la liste du groupe pour y travailler.

## Pipeline de travail

<!-- etapes -->

1. **Créer le groupe** — *Admin › Gestion des groupes* (page « Groupes d'utilisateurs »),
   « Ajouter un groupe », puis saisir son nom.
2. **Activer les méthodes de calcul** — même page, colonne « Calculs » : cocher les méthodes
   du groupe (enregistré aussitôt). Importer au besoin une méthode nouvelle : *Bâtiments ›
   Usage avancé › Édition › Méthodes de calcul* (voir
   [Expert calcul](04-expert-calcul-auditeur.md)).
3. **Créer les bâtiments** — *Usage avancé › Importer des bâtiments*, ou l'assistant
   « Création du parc » (voir [Remplir et importer](../remplissage-et-import.md) et
   [Assistants IA](../assistants-ia.md)).
4. **Lancer le remplissage automatique** — *Usage avancé › Collecte via API*, enrichissement
   depuis les référentiels publics (Adresse, RNB, BDNB, DPE tertiaire).
5. **Paramétrer l'affichage du groupe** — *Admin › Dev › Paramétrer le groupe* : fiche
   bâtiment, tableau de bord, page carte, masquage, avec l'aide des assistants d'affichage
   (voir [Paramétrage du groupe](../parametrage-du-groupe.md)). Rappel : poser un élément de
   module ouvre la lecture de ce module à tout le groupe.
6. **Ouvrir l'accès à la collectivité** — *Gestion des groupes* : « Ajouter un email » puis
   saisir l'adresse (enregistrée en quittant le champ) ; *Gestion des rôles* : attribuer à
   chacun le rôle qui convient à son usage (voir [Profils et droits](README.md), § 6).
7. **Superviser** — *Admin › Dev › Tâches asynchrones* (historique des traitements lancés en
   arrière-plan pour votre compte, « Rafraîchir ») ; réglages techniques « Max requêtes » et
   « Mode async » de *Gestion des groupes*, à ne modifier qu'en connaissance de cause (un trop
   grand nombre de requêtes simultanées peut surcharger le serveur et provoquer des
   déconnexions).
8. **Gérer les sources cartographiques communes** — fichiers GeoJSON importés par lots, flux
   WFS, règles et données affichées par défaut : ces réglages valent pour **tous les groupes**
   (voir [Paramétrage du groupe](../parametrage-du-groupe.md), § 3).
9. **Conduire les bilans thermiques** — le module *Bilan thermique* lui est réservé en entier :
   générer l'environnement, configurer l'enveloppe (vitrages, protections solaires, fenêtres
   posées à la main, sol et fondations, maillage), récupérer la météo et lancer le calcul
   bâtiment par bâtiment, ou configurer et lancer l'orchestration sur tout le parc ; régler le
   plafond de triangles, la grille d'ombrage et les seuils des appendices dans *Admin › Bilan
   thermique (réglages)*. Une seule tâche lourde tourne à la fois sur toute la plateforme.
   Voir [Bilan thermique](../bilan-thermique.md).

![Page Tâches asynchrones : titre, bouton Rafraîchir et mention qu'aucune tâche n'est enregistrée.](../captures/15-taches-asynchrones.png)
*Étape 7, la page « Tâches asynchrones » : l'historique des traitements lancés en
arrière-plan pour votre compte, ici vide (« Aucune tâche enregistrée. »), et le bouton
« Rafraîchir ».*

> [!CAUTION]
> **Pièges**
>
> - Le bouton « Supprimer » d'une ligne de *Gestion des groupes* supprime le groupe
>   **immédiatement, sans demande de confirmation**, avec ses études de bilan thermique.
> - Le dernier compte ADMIN ne peut pas perdre ce rôle ; un utilisateur n'apparaît dans
>   *Gestion des rôles* qu'après sa première connexion.
> - Corriger en masse des valeurs hors liste (*Résumé des colonnes select*, « Appliquer le
>   mapping aux bâtiments filtrés ») réécrit tout le parc filtré.

## Pages concernées

| Page | Menu | Route |
|---|---|---|
| Gestion des groupes | Admin › Gestion des groupes | `/app/admin/groups_manage` |
| Gestion des rôles | Admin › Gestion des rôles | `/app/admin/roles_manage` |
| Bilan thermique (réglages) | Admin › Bilan thermique (réglages) | `/app/admin/thermal_settings` |
| Paramétrer le groupe | Admin › Dev › Paramétrer le groupe | `/app/admin/group_settings` |
| Tâches asynchrones | Admin › Dev › Tâches asynchrones | `/app/admin/async_tasks` |
| Importer des bâtiments | Bâtiments › Usage avancé › Importer des bâtiments | `/app/admin/bats_import` |
| Collecte via API | Bâtiments › Usage avancé › Collecte via API | `/app/batdata/auto-fill/api` |
| Édition (méthodes de calcul) | Bâtiments › Usage avancé › Édition › … | `/app/admin/edition/…` |
| Bilan thermique — Environnement, Bâtiment, Météo | Bilan thermique › … | `/app/thermal-balance/environment`, `/building`, `/weather` |
| Bilan thermique — Calcul et résultats, Carte du site | Bilan thermique › … | `/app/thermal-balance/run`, `/site` |
| Bilan thermique — Parc (orchestration) | Bilan thermique › Parc (orchestration) | `/app/thermal-balance/parc` |
| Aide (bilan thermique) | Bilan thermique › Aide | `/app/thermal-balance/help` |

Toutes ces pages demandent le rôle ADMIN, sauf *Importer des bâtiments* (GESTIONNAIRE) et
*Collecte via API* (CONTRIBUTEUR). Le menu *Bilan thermique* apparaît une fois la section
cochée dans « Mes sections » sur la page d'Accueil.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
