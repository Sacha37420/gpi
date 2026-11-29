# 5. Le décideur (DGS, élu, direction)

<!-- option: decideur | Décideur (DGS, élu, direction) | Vous arbitrez les priorités de travaux et le budget à partir d'une vue de synthèse. -->

<!-- badge: Membre du groupe · aucun rôle (ou GUEST) -->

*Accès : membre du groupe. Rôle recommandé : **aucun** (ou GUEST) : la consultation est
ouverte à tout membre (voir [Profils et droits](README.md)).*

## Qui

Direction générale, élu en charge du patrimoine ou de la transition énergétique, ou tout
profil de pilotage stratégique.

## Besoins

- Une vue synthétique pour arbitrer les priorités de travaux et le budget
- Aucune saisie ni configuration
- Une lecture rapide et visuelle (carte, indicateurs de synthèse, fiches)
- Des documents à diffuser (fiches et tableau de bord en PDF)

## Rôle dans la vie de la donnée

Consommateur de la donnée agrégée, sans contribution directe.

## Pipeline de travail

<!-- etapes -->

1. **Consulter le tableau de bord du parc** — *Bâtiments › Statistiques du parc*, « Lancer
   l'analyse » : indicateurs agrégés, répartitions, comparaison entre le parc entier et une
   sélection filtrée. C'est **le** tableau de bord du groupe ; son contenu est réglé par un
   administrateur. Voir [Fiche et tableau de bord](../fiche-et-tableau-de-bord.md), § 2.
2. **Explorer la carte** — *Bâtiments › Carte* : lecture géographique des priorités, mise en
   évidence d'une commune, d'un département ou d'une région, et export de la carte en image.
3. **Ouvrir les fiches bâtiment** des cas particuliers ou déjà signalés par le
   [gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md) ou
   l'[économe de flux](03-econome-de-flux.md) — *Bâtiments › Fiche bâtiment pour le groupe* ;
   comparer l'état actuel et l'état potentiel après améliorations.
4. **Exporter pour diffuser** — tableau de bord en HTML ou PDF (« Exporter en HTML »,
   « Exporter en PDF ») ; fiches en HTML ou PDF (bloc « Sélection » › Exporter › « Exporter
   toutes les fiches »).
5. **Arbitrer** budget et priorités de travaux sur cette base (hors de l'application).

Pour se repérer dans l'application (accueil, menu, filtres) : [Prendre en
main](../prise-en-main.md).

## Pages concernées

| Page | Menu | Rôle | Route |
|---|---|---|---|
| Statistiques du parc (tableau de bord) | Bâtiments › Statistiques du parc | membre | `/app/batdata/analyse/frontend-stats-v2` |
| Carte | Bâtiments › Carte | membre | `/app/batdata/auto-fill/map` |
| Fiche bâtiment | Bâtiments › Fiche bâtiment pour le groupe | membre | `/app/batdata/analyse/singularv2` |

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
