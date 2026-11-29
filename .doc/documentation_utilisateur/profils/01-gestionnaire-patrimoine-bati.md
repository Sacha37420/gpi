# 1. Le gestionnaire de patrimoine bâti

<!-- option: gestionnaire | Gestionnaire de patrimoine bâti | Vous pilotez les données du parc : structure, complétude, accès, gabarits. -->

<!-- badge: Membre du groupe · rôle GESTIONNAIRE -->

*Accès : membre du groupe. Rôle recommandé : **GESTIONNAIRE** (voir [Profils et
droits](README.md)).*

## Qui

Pilote référent des données du groupe côté collectivité — souvent le service
patrimoine/bâtiments, parfois combiné avec le profil « économe de flux » (voir
[03-econome-de-flux.md](03-econome-de-flux.md)) dans une petite collectivité.

## Besoins

- Vue d'ensemble fiable et à jour du parc bâti
- Suivi de la complétude et de la qualité des données saisies
- Décider qui a accès à quoi (référents de site, autres agents)
- Faire évoluer la fiche bâtiment, le tableau de bord et la page carte du groupe selon les
  besoins internes

## Rôle dans la vie de la donnée

Responsable de la qualité et de la structure des données ; arbitre des évolutions de
l'affichage ; distributeur des clés d'accès aux référents de site (voir
[06-referent-de-site.md](06-referent-de-site.md)).

L'**import de bâtiments en masse** lui revient : il structure la liste des bâtiments du
groupe et suppose de disposer des données en volume pour la partie **Bâtiment** (la
performance réelle a son propre import, voir [Performances réelles](../performances-reelles.md)).
C'est un acte structurant sur l'ensemble du patrimoine, distinct de la collecte au fil de
l'eau menée par l'[agent de collecte](02-agent-collecte-donnees.md). Il en va de même de
l'**enrichissement depuis les référentiels publics**, de l'**application d'une carte** aux
bâtiments et des **suppressions** : ces opérations portent sur tout un parc et demandent le
rôle GESTIONNAIRE.

## Pipeline de travail

<!-- etapes -->

1. **Analyser le patrimoine existant** — tableau de données, carte, statistiques du parc —
   pour repérer les bâtiments dont l'état doit changer (nouveaux, cédés, désaffectés,
   fusionnés…). Voir [Fiche et tableau de bord](../fiche-et-tableau-de-bord.md).
2. **Importer les nouveaux bâtiments** — *Usage avancé › Importer des bâtiments*, à partir du
   modèle Excel proposé en bas de la page. L'assistant IA « Création du parc » peut aussi
   proposer des bâtiments trouvés dans les sources publiques, et « Correspondance des
   colonnes » revoir l'association des colonnes. Voir [Remplir et
   importer](../remplissage-et-import.md), § 6, et [Assistants IA](../assistants-ia.md).
3. **Compléter automatiquement** — *Usage avancé › Collecte via API*, bloc « Enrichissement
   depuis les référentiels publics ». Lancez-le d'abord sans « Pré-compléter les champs par
   Albert » pour juger les rapprochements, puis avec. Voir [Remplir et
   importer](../remplissage-et-import.md), § 4.2.
4. **Écrire les données cartographiques** — *Bâtiments › Carte*, bouton « Appliquer » (ou
   « Appliquer toutes les cartes ») sur les bâtiments filtrés.
5. **Faire compléter les manques** — orienter l'[agent de collecte](02-agent-collecte-donnees.md)
   sur les bâtiments et champs restant à saisir, ou à extraire de documents.
6. **Contrôler la cohérence** — *Usage avancé › Résumé des colonnes select* : repérer les
   valeurs hors liste. Leur correction en masse demande un administrateur.
7. **Distribuer les clés d'accès** aux référents de site — bloc « Sélection », repli
   « Exporter », « Générer les clés d'accès (CSV) » ou « (Excel) » : une clé par bâtiment du
   parc, avec les liens à transmettre.
8. **Faire évoluer l'affichage** — la fiche bâtiment, le tableau de bord, la page carte et le
   masquage des champs se règlent dans *Paramétrer le groupe*, dont l'enregistrement est
   réservé au rôle ADMIN : **demandez ces évolutions à un administrateur** (voir
   [Paramétrage du groupe](../parametrage-du-groupe.md)).
9. **Suivre dans la durée** — statistiques et carte pour vérifier la complétude et la
   cohérence ; suppression des enregistrements obsolètes depuis le formulaire bâtiment
   (« Suppression d'enregistrements », définitive).

## Pages concernées

| Page | Menu | Rôle | Route |
|---|---|---|---|
| Tableau de données | Bâtiments › Tableau de données | membre (saisie : CONTRIBUTEUR) | `/app/batdata/manual-fill/table` |
| Carte | Bâtiments › Carte | membre (« Appliquer » : GESTIONNAIRE) | `/app/batdata/auto-fill/map` |
| Fiche bâtiment | Bâtiments › Fiche bâtiment pour le groupe | membre | `/app/batdata/analyse/singularv2` |
| Statistiques du parc (tableau de bord) | Bâtiments › Statistiques du parc | membre | `/app/batdata/analyse/frontend-stats-v2` |
| Formulaire bâtiment (suppressions) | Bâtiments › Formulaire bâtiment | CONTRIBUTEUR (suppressions : GESTIONNAIRE) | `/app/batdata/manual-fill/formulaires/siteform` |
| Collecte via API (enrichissement) | Bâtiments › Usage avancé › Collecte via API | CONTRIBUTEUR (enrichissement : GESTIONNAIRE) | `/app/batdata/auto-fill/api` |
| Résumé des colonnes select | Bâtiments › Usage avancé › Résumé des colonnes select | ANALYSTE, GESTIONNAIRE ou ADMIN | `/app/batdata/auto-fill/select-summary` |
| Importer des bâtiments | Bâtiments › Usage avancé › Importer des bâtiments | GESTIONNAIRE | `/app/admin/bats_import` |
| Génération des clés d'accès | bloc « Sélection » › Exporter | GESTIONNAIRE | — |

La gestion des groupes (e-mails autorisés, méthodes actives) et le paramétrage de
l'affichage sont réservés au rôle ADMIN : voir
[Administrateur plateforme](07-administrateur-plateforme.md).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
