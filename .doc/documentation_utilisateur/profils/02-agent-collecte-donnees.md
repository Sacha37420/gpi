# 2. L'agent en charge de la collecte de données

<!-- option: collecte | Agent de collecte de données | Vous alimentez les données brutes bâtiment par bâtiment, avec le moins de ressaisie possible. -->

<!-- badge: Membre du groupe · CONTRIBUTEUR (+ ANALYSTE) -->

*Accès : membre du groupe. Rôle recommandé : **CONTRIBUTEUR**, complété d'**ANALYSTE** pour
le contrôle des listes de choix (voir [Profils et droits](README.md)).*

## Qui

Agent technique ou administratif chargé d'alimenter les données brutes — peut être la même
personne que le [gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md) dans une
petite collectivité, un profil dédié dans une grande.

## Besoins

- Des outils rapides pour limiter la ressaisie manuelle
- Exploiter les documents existants (rapports, DPE, fiches, classeurs) sans les retaper
- Savoir d'où vient chaque valeur et ce qui reste à remplir

## Rôle dans la vie de la donnée

Producteur de la donnée brute (données d'entrée), bâtiment par bâtiment. **Ne couvre pas les
opérations de masse** : l'import de bâtiments, l'enrichissement depuis les référentiels
publics, l'application d'une carte et les suppressions relèvent du
[gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md) (rôle GESTIONNAIRE).

## Pipeline de travail

<!-- etapes -->

1. **Recevoir un périmètre à traiter** — liste de bâtiments à compléter ou vérifier, transmise
   par le gestionnaire de patrimoine (souvent après un import ou un enrichissement). Les
   filtres du bloc « Sélection » permettent de le retrouver (voir
   [Prendre en main](../prise-en-main.md), § 3).
2. **Repérer ce qui manque** — dans le tableau de données, les marqueurs « rien saisi »,
   « repli », « jamais calculé » et l'origine de chaque valeur disent ce qui reste à faire
   (voir [Prendre en main](../prise-en-main.md), § 5).
3. **Exploiter les documents existants** — *Usage avancé › Collecte via API*, bloc
   « Traitement automatisé de documents (Albert) » : déposer les documents, vérifier le
   bâtiment ciblé, relire et cocher les valeurs, puis « Écrire les valeurs retenues dans le
   parc ». Voir [Remplir et importer](../remplissage-et-import.md), § 4.3.
4. **Compléter manuellement** — formulaire bâtiment pour un bâtiment, tableau de données pour
   des corrections sur plusieurs bâtiments. Pour une visite de terrain, le formulaire hors
   ligne (bloc « Sélection » › Exporter) se remplit sans connexion ; son fichier JSON est
   ensuite importé par le gestionnaire.
5. **Comprendre un calcul en échec** — dans le formulaire, « Expliquer les erreurs de calcul »
   ordonne les champs à renseigner.
6. **Vérifier la cohérence** — *Usage avancé › Résumé des colonnes select* (rôle ANALYSTE) :
   repérer les valeurs mal orthographiées ou hors liste.
7. **Signaler les manques persistants** au gestionnaire de patrimoine (données introuvables,
   incohérences à arbitrer, valeurs hors liste à corriger en masse).

Ce que vous avez à saisir, méthode par méthode : voir les fiches
[Données d'entrée par méthode de calcul](../inputs_by_kind/version_md/README.md).

## Pages concernées

| Page | Menu | Rôle | Route |
|---|---|---|---|
| Formulaire bâtiment | Bâtiments › Formulaire bâtiment | CONTRIBUTEUR | `/app/batdata/manual-fill/formulaires/siteform` |
| Tableau de données | Bâtiments › Tableau de données | CONTRIBUTEUR pour saisir | `/app/batdata/manual-fill/table` |
| Collecte via API (documents Albert, recalcul) | Bâtiments › Usage avancé › Collecte via API | CONTRIBUTEUR | `/app/batdata/auto-fill/api` |
| Résumé des colonnes select | Bâtiments › Usage avancé › Résumé des colonnes select | ANALYSTE | `/app/batdata/auto-fill/select-summary` |
| Carte (déplacer un point, si le groupe l'autorise) | Bâtiments › Carte | CONTRIBUTEUR | `/app/batdata/auto-fill/map` |

> [!IMPORTANT]
> **Avec le seul rôle CONTRIBUTEUR**, vous ne voyez pas le bloc d'enrichissement depuis les
> référentiels publics (« réservé aux gestionnaires »), ni l'entrée « Importer des
> bâtiments », ni le « Résumé des colonnes select » ; les boutons de suppression du formulaire
> sont visibles mais refusés.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
