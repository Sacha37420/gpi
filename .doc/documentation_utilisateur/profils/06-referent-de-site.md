# 6. Le référent de site / gestionnaire de bâtiment

<!-- option: referent | Référent de site | Vous renseignez un seul bâtiment, avec une clé d'accès, sans compte sur la plateforme. -->

<!-- badge: Clé d'accès · un seul bâtiment · sans compte -->

*Accès : clé d'accès, restreinte à un seul bâtiment, sans compte (voir [Profils et
droits](README.md)).*

## Qui

Personne responsable d'un bâtiment précis au quotidien (directeur d'école, responsable
technique d'un gymnase…) — c'est le champ **« Gestionnaire »** présent dans la fiche bâtiment
par défaut. Elle n'a pas de compte sur la plateforme : elle accède à son bâtiment par une
**clé d'accès** générée et transmise par le
[gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md).

## Besoins

- Simplicité extrême, aucune formation à la plateforme
- Accéder uniquement à *son* bâtiment, pas au reste du patrimoine
- Renseigner ou vérifier les informations de son bâtiment sans intermédiaire

## Rôle dans la vie de la donnée

Contributeur ponctuel de terrain sur son propre bâtiment — la source la plus proche du réel
pour les données d'usage (occupants, année de construction, etc.).

## Côté gestionnaire : générer et transmettre les clés

1. Dans le bloc « Sélection » d'une page *Bâtiments* (tableau, carte, fiche…), choisissez le
   parc de travail.
2. Ouvrez le repli **« Exporter »** et cliquez sur **« Générer les clés d'accès (CSV) »** ou
   **« Générer les clés d'accès (Excel) »** (rôle GESTIONNAIRE).
3. Le fichier téléchargé contient **une clé par bâtiment du parc**, avec les liens à
   transmettre à chaque référent.

Une clé vaut **365 jours** par défaut.

## Pipeline de travail du référent

<!-- etapes -->

1. **Recevoir son lien d'accès**, transmis par le gestionnaire de patrimoine.
2. **Ouvrir le formulaire** de son bâtiment (« Formulaire de Site - Accès Public ») : la page
   rappelle le site, le bâtiment, la section et la **date d'expiration** de la clé (« Expire
   bientôt », « Expirée »). Choisir au besoin la « Méthode de calcul », ou « Toutes les
   méthodes de calcul ».
3. **Renseigner ou vérifier les valeurs** : elles sont enregistrées automatiquement quand on
   quitte le champ. Les valeurs calculées s'affichent en lecture seule. « Exporter les données
   (JSON) » permet d'en garder une copie.
4. **Consulter la fiche d'analyse** de son bâtiment (« Analyse du Bâtiment - Accès Public »)
   pour vérifier la cohérence des informations affichées.
5. **Signaler les écarts** au gestionnaire de patrimoine par un canal externe à l'application
   (courriel, téléphone) si des données semblent incorrectes.

## Pièges

- Une clé **expirée** est refusée et supprimée : il faut en demander une nouvelle au
  gestionnaire.
- Après **dix tentatives infructueuses en cinq minutes** avec une même clé, l'accès est
  **bloqué pendant quinze minutes**.
- En cas de refus, la page affiche « Accès refusé » et invite à vérifier la clé ou à contacter
  l'administrateur.

## Pages concernées

*Hors authentification.*

| Page | Route |
|---|---|
| Formulaire de saisie (son bâtiment) | `/public-access/site-form/:accessKey` |
| Fiche d'analyse (son bâtiment) | `/public-access/analyse/:accessKey` |

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
