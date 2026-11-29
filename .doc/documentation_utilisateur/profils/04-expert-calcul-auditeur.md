# 4. L'expert calcul / auditeur énergétique

<!-- option: expert | Expert calcul / auditeur énergétique | Vous définissez la méthodologie : champs, indicateurs, formules, méthodes actives. -->

<!-- badge: Membre du groupe · rôle ADMIN ou ANALYSTE -->

*Accès : membre du groupe. Rôle recommandé : **ADMIN** s'il fait évoluer les méthodes de
calcul (toutes les pages d'Édition l'exigent) ; **ANALYSTE** s'il ne fait que contrôler les
résultats (voir [Profils et droits](README.md)).*

## Qui

Personne (agent formé ou prestataire externe temporairement ajouté au groupe) responsable de
la méthodologie de calcul des indicateurs.

## Besoins

- Définir et ajuster les champs de données et les indicateurs calculés
- Vérifier que les formules appliquées correspondent à l'intention métier
- Comprendre, pour un bâtiment donné, d'où vient chaque nombre
- Choisir quelles méthodes de calcul s'appliquent au patrimoine du groupe

## Rôle dans la vie de la donnée

Configure *comment* la donnée est transformée en indicateurs, pas la donnée brute elle-même
(voir [02-agent-collecte-donnees.md](02-agent-collecte-donnees.md)).

> [!IMPORTANT]
> **Les pages d'Édition sont réservées au rôle ADMIN.** Elles se trouvent dans *Bâtiments ›
> Usage avancé › Édition*. Un expert sans ce rôle ne les voit pas ; il prépare le classeur
> Excel et le confie à un administrateur, puis contrôle les résultats dans le tableau, la
> fiche et les statistiques.

## Pipeline de travail

<!-- etapes -->

1. **Préparer la méthode dans Excel** — données d'entrée, indicateurs, valeurs par défaut.
   Une méthode peut **lire** les résultats des modules Performances réelles et Bilan
   thermique (noms commençant par « PR » ou « BT »), jamais les produire : voir
   [Noms réservés](../inputs_transversaux/README.md).
2. **Importer la méthode** — *Édition › Méthodes de calcul* (page « Importer des méthodes de
   calcul ») :
   1. choisir le fichier Excel, la « Feuille des données d'entrée », la « Feuille des
      indicateurs » et le « Nombre de lignes du header » ;
   2. cliquer sur **« Importer les calculs »** ;
   3. lire la **« Vérification du classeur »** : refus et avertissements groupés par cause,
      cellules concernées. Toutes les erreurs sont rendues en une fois, et aucune n'est
      corrigée automatiquement ; « Expliquer ces N erreur(s) » les fait regrouper par Albert ;
   4. après « Import réussi ! », **« Lancer les recalculs (N) »** pour les bâtiments concernés.

   La liste repliable des noms réservés, en tête de page, permet de copier chaque nom
   exactement, unité comprise.
3. **Ajuster les champs et les indicateurs** — *Édition › Champs de données* et *Indicateurs
   calculés* : recherche par nom, méthode ou aide, export Excel.
4. **Vérifier les formules** — *Édition › Formules de calcul* : la méthode d'un indicateur
   telle qu'elle a été importée, en lecture seule (le classeur reste la source), avec la
   légende des signes et les tables citées.
5. **Suivre un calcul pour un bâtiment** — *Édition › Dérivation des valeurs* (page
   « Dérivation d'une formule ») : choisir **une** méthode, un indicateur et un bâtiment ; la
   page montre, ligne par ligne, d'où vient chaque nombre : saisi, repli, réécrit, calculé ou
   absent. Le mode « Arbre » n'est pas encore disponible.
6. **Contrôler les fiches de conseil** — *Édition › Conseils — inventaire* (page « Fiches de
   conseil ») : pour une méthode, chaque fiche, sa condition d'affichage, le verdict de cette
   condition et ses rubriques. *Conseils — règles d'affichage* permet de lire et, quand c'est
   possible, de réécrire la règle d'affichage d'une fiche sous forme de tableau de lignes ;
   une règle hors du vocabulaire de l'écran reste en lecture seule et se corrige dans le
   classeur.
7. **Activer la méthode pour le groupe** — *Admin › Gestion des groupes*, colonne « Calculs »
   (rôle ADMIN), en lien avec l'[administrateur plateforme](07-administrateur-plateforme.md)
   et le [gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md).
8. **Relancer et contrôler les calculs** — *Usage avancé › Collecte via API*, « Relancer les
   calculs » ; puis contrôler les résultats dans le tableau (marqueurs « calcul en échec »,
   « cause possible »), la fiche et les statistiques. Les traitements longs se suivent dans
   *Admin › Dev › Tâches asynchrones*.
9. **Encadrer le bilan thermique** d'un bâtiment précis (voir [Bilan
   thermique](../bilan-thermique.md)). Le module est réservé au rôle ADMIN : l'expert fournit
   à l'administrateur les hypothèses — parois au catalogue, ventilation, capacité, apports
   internes, sol, protections solaires, surface de référence plutôt qu'estimée —, puis lit
   les résultats recopiés dans le parc en gardant en tête les limites du modèle, en
   particulier le défaut des murs mitoyens.

![Page Champs de données : recherche, export Excel, puis une ligne par nom simplifié avec ses méthodes et, pour chacune, le nom original, le type et l'aide.](../captures/12-champs-de-donnees.png)
*Étape 3, la page « Champs de données » : une ligne par nom simplifié, avec les méthodes
(« Kinds ») qui l'emploient et, pour chacune, le nom original, le type et l'aide. En tête,
la recherche et « Exporter Excel ».*

> [!CAUTION]
> **Supprimer une méthode** — *Édition › Méthodes de calcul*, « Gestion des méthodes de calcul
> existantes », « Supprimer… » : un aperçu compte les données d'entrée, données, indicateurs et
> métadonnées supprimés, et une double confirmation est demandée. La suppression est
> définitive ; elle n'affecte pas les données déjà calculées pour les groupes.

## Pages concernées

| Page | Menu | Rôle | Route |
|---|---|---|---|
| Champs de données | Bâtiments › Usage avancé › Édition › Champs de données | ADMIN | `/app/admin/edition/inputs` |
| Indicateurs calculés | … › Édition › Indicateurs calculés | ADMIN | `/app/admin/edition/indicators` |
| Méthodes de calcul (import) | … › Édition › Méthodes de calcul | ADMIN | `/app/admin/edition/calculations_import` |
| Formules de calcul | … › Édition › Formules de calcul | ADMIN | `/app/admin/edition/formula-viewer` |
| Dérivation des valeurs | … › Édition › Dérivation des valeurs | ADMIN | `/app/admin/edition/formula-derivation` |
| Conseils — inventaire | … › Édition › Conseils — inventaire | ADMIN | `/app/admin/edition/conseils-inventaire` |
| Conseils — règles d'affichage | … › Édition › Conseils — règles d'affichage | ADMIN | `/app/admin/edition/conseils-regles` |
| Gestion des groupes (méthodes actives) | Admin › Gestion des groupes | ADMIN | `/app/admin/groups_manage` |
| Tâches asynchrones | Admin › Dev › Tâches asynchrones | ADMIN (au menu) | `/app/admin/async_tasks` |
| Collecte via API (relancer les calculs) | Bâtiments › Usage avancé › Collecte via API | CONTRIBUTEUR | `/app/batdata/auto-fill/api` |
| Résumé des colonnes select | Bâtiments › Usage avancé › Résumé des colonnes select | ANALYSTE | `/app/batdata/auto-fill/select-summary` |
| Tableau de données, fiche, statistiques | Bâtiments › … | membre | voir [01](01-gestionnaire-patrimoine-bati.md) |

Les pages du module *Bilan thermique* (`/app/thermal-balance/…`, dont l'aide qui détaille les
limites du modèle) ne sont ouvertes qu'avec le rôle ADMIN.

## Anomalies connues dans les méthodes

Relevées en septembre 2026 en construisant l'annexe des données d'entrée, et **non
corrigées** à ce jour. Elles relèvent des méthodes elles-mêmes, donc de l'expert calcul :
c'est en réimportant une méthode corrigée (Édition › Méthodes de calcul) qu'on les lève.

| Méthode | Entrées | Anomalie | Conséquence |
|---|---|---|---|
| Évaluation Inondation par débordement | n° 24 et n° 28 | Même nom (« Rez-de-chaussée surélevé, ou absence de menuiserie au niveau du sol ») et même liste de valeurs | Un import indexé par nom de colonne écrase l'une par l'autre sans avertissement ; le formulaire pose deux fois la même question |
| Évaluation Inondation par débordement | n° 18 | La liste ne propose qu'une valeur, alors que l'aide demande de répondre OUI ou NON | Impossible de répondre NON |
| Évaluation Inondation par ruissellement | n° 27 et n° 28 | L'aide décrit la nature des surfaces environnantes, alors que ce sont des indices DRIAS de précipitations chargés automatiquement | Aide trompeuse pour qui lit la fiche de saisie |

Les deux premières sont visibles dans [la fiche de la méthode](../inputs_by_kind/version_md/05-evaluation-inondation-par-debordement.md) ;
la troisième n'a pas été revérifiée en novembre.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
