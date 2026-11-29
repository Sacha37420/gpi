# 3. L'économe de flux / responsable énergie

<!-- option: econome | Économe de flux / responsable énergie | Vous suivez les consommations réelles et les confrontez au calcul. -->

<!-- badge: Membre du groupe · rôle CONTRIBUTEUR -->

*Accès : membre du groupe. Rôle recommandé : **CONTRIBUTEUR** (voir [Profils et
droits](README.md)).*

## Qui

Agent en charge du suivi des consommations énergétiques réelles de la collectivité.

## Besoins

- Suivre les consommations réelles (électricité, gaz, chaleur…) par site
- Comparer le réel au théorique
- Détecter les anomalies de relevés
- Corriger les consommations du climat (DJU, DJF)
- Mesurer l'inconfort d'été ou la sollicitation du chauffage (degrés-heures)

## Rôle dans la vie de la donnée

Producteur (import de relevés) et analyste de la donnée de performance réelle — module
distinct du calcul théorique des méthodes (voir
[04-expert-calcul-auditeur.md](04-expert-calcul-auditeur.md)).

Le module est décrit en détail dans [Performances réelles](../performances-reelles.md).

## Avant de commencer

Le menu *Performances réelles* n'est pas affiché par défaut : cochez la section
« Performances réelles » dans « Mes sections », sur la page d'Accueil (voir
[Prendre en main](../prise-en-main.md), § 1).

## Pipeline de travail

<!-- etapes -->

1. **Importer les relevés** — *Performances réelles › Import capteurs* : un fichier pour
   plusieurs sites, ou un fichier par site ; chaque colonne associée à un type de mesure.
   Cet import est indépendant de l'import des bâtiments.
2. **Consulter les séries** — *Consulter les relevés*, compteur par compteur.
3. **Lancer le contrôle qualité** — *Contrôle qualité*, sur une période : il conditionne
   l'analyse et les degrés-heures.
4. **Obtenir les DJU / DJF** — importés avec les relevés, ou calculés depuis la position de
   chaque bâtiment sur *Météo — DJU / DJF*.
5. **Analyser la performance** — *Analyse performance* : choisir les années de référence et
   de travail, lancer l'analyse, lire le gain ; au besoin, corriger un modèle ou des DJU/DJF
   puis relancer.
6. **Calculer les degrés-heures** — *Degrés-heures*, sur les sondes de température
   intérieure. À ne pas confondre avec les DJU (voir [Performances
   réelles](../performances-reelles.md)).
7. **Partager les résultats** avec le [gestionnaire de patrimoine](01-gestionnaire-patrimoine-bati.md)
   et le [décideur](05-decideur.md). Les résultats sont recopiés dans le parc (colonnes
   « PR … ») ; un administrateur peut aussi les afficher dans la fiche bâtiment et le tableau
   de bord.
8. **Exploiter le bilan thermique** d'un bâtiment qui ressort de l'analyse — besoins de chaud
   et de froid, parois qui déperdent, surchauffe d'été (voir [Bilan
   thermique](../bilan-thermique.md)). Le module de simulation est **réservé aux
   administrateurs** : l'économe de flux demande l'étude à un administrateur, puis en lit les
   résultats recopiés dans le parc (colonnes « BT … »). Ce sont des besoins à thermostat
   idéal, pas des consommations : la comparaison avec les relevés reste indicative.

## Pages concernées

| Page | Menu | Rôle | Route |
|---|---|---|---|
| Import capteurs | Performances réelles › Import capteurs | CONTRIBUTEUR | `/app/real-performances/import` |
| Consulter les relevés | Performances réelles › Consulter les relevés | membre | `/app/real-performances/view` |
| Contrôle qualité | Performances réelles › Contrôle qualité | CONTRIBUTEUR | `/app/real-performances/quality-check` |
| Météo — DJU / DJF | Performances réelles › Météo — DJU / DJF | CONTRIBUTEUR | `/app/real-performances/weather` |
| Analyse performance | Performances réelles › Analyse performance | membre (modifier un modèle ou des DJU/DJF : CONTRIBUTEUR) | `/app/real-performances/analysis` |
| Degrés-heures | Performances réelles › Degrés-heures | membre | `/app/real-performances/degree-hours` |
| Aide | Performances réelles › Aide | membre | `/app/real-performances/help` |
| Tableau de données (colonnes « PR … » et « BT … ») | Bâtiments › Tableau de données | membre | `/app/batdata/manual-fill/table` |
| Fiche bâtiment (selon le paramétrage du groupe) | Bâtiments › Fiche bâtiment pour le groupe | membre | `/app/batdata/analyse/singularv2` |

Les pages du module *Bilan thermique* (`/app/thermal-balance/…`) ne sont ouvertes qu'avec le
rôle ADMIN.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
