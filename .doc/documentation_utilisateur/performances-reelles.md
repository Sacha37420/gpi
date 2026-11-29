# Performances réelles

<!-- pour: econome -->

## À quoi sert le module

Le module **Performances réelles** exploite ce que les compteurs et les capteurs ont
réellement mesuré : consommations d'énergie, températures intérieures et extérieures,
degrés-jours. Il complète les indicateurs calculés à partir des méthodes Excel, qui décrivent
le bâtiment sur le papier.

Il permet de :

- **importer** les relevés des compteurs et capteurs, par un chemin distinct de l'import des
  bâtiments ;
- **contrôler** leur qualité avant toute analyse : un relevé manquant, aberrant ou en double se
  voit là, et non dans un résultat ;
- **calculer les DJU et DJF** d'un bâtiment à partir de sa position ;
- **analyser la performance** : ajuster un modèle de consommation sur des années de référence,
  puis mesurer l'écart (le gain) sur les années de travail ;
- **calculer des degrés-heures** sur les sondes de température intérieure.

Les résultats sont recopiés automatiquement dans le parc (colonnes « PR … ») et peuvent
s'afficher dans la fiche bâtiment et le tableau de bord.

> [!IMPORTANT]
> **Le menu n'apparaît pas ?** La section Performances réelles n'est pas affichée par défaut.
> Cochez-la dans « Mes sections », sur la page d'Accueil (voir
> [Prendre en main](prise-en-main.md), § 1).

---

## Degrés-heures et degrés-jours : ne pas confondre

| | Degrés-jours (DJU, DJF) | Degrés-heures (DH) |
|---|---|---|
| Ce qu'ils mesurent | La rigueur du climat extérieur : chauffage (DJU) ou refroidissement (DJF) | L'écart cumulé de la température **intérieure** à une température de référence |
| D'où ils viennent | Importés d'un fichier, ou calculés par la page « Météo — DJU / DJF » | Calculés par la page « Degrés-heures » sur les sondes de température |
| À quoi ils servent | **Corriger les consommations du climat** dans l'analyse de performance | Mesurer l'inconfort ou la sollicitation du chauffage et du refroidissement |
| Unité | degrés-jours | °C·h |

---

## Les pages et les droits

| Page (menu *Performances réelles › …*) | Ce qu'on y fait | Rôle |
|---|---|---|
| Import capteurs | Importer des relevés | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| Consulter les relevés | Voir les séries, compteur par compteur | tout membre du parc |
| Contrôle qualité | Lancer et lire le contrôle des relevés | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| Météo — DJU / DJF | Positionner les bâtiments et calculer leurs DJU / DJF | CONTRIBUTEUR, GESTIONNAIRE ou ADMIN |
| Analyse performance | Lancer l'analyse et lire les gains | tout membre du parc ; modifier un modèle ou des DJU/DJF : CONTRIBUTEUR |
| Degrés-heures | Calculer des degrés-heures | tout membre du parc |
| Aide | Le guide détaillé du module, dans l'application | tout membre du parc |

Le parcours habituel suit l'ordre : import → contrôle qualité → DJU/DJF → analyse →
degrés-heures.

---

## 1. Importer des relevés

Page **« Import capteurs »**, intitulée « Import de données capteurs ». Fichiers CSV, Excel ou
JSON.

<!-- etapes -->

1. **« Format d'import »** :
   - **« Classique — un seul fichier »** : le fichier contient une colonne ID Site ; plusieurs
     sites peuvent coexister ;
   - **« Un fichier par site »** : plusieurs fichiers (.xlsx ou .csv) à la fois, chacun associé
     à un site existant ou à un **« + Nouveau site »** (l'identifiant proposé est le nom du
     fichier). La structure est lue sur le premier fichier : **tous les fichiers doivent avoir
     les mêmes colonnes**. Un fichier laissé sur « -- Ne pas importer -- » est ignoré.
2. **« Colonnes d'identification »** : la colonne ID Site (mode classique), la colonne Date /
   Datetime (obligatoire), et facultativement les colonnes ID Bâtiment et ID Section.
3. **« Mapping des colonnes de données »** : pour chaque colonne, choisissez le **type de
   mesure**, ou « -- Ignorer -- » :
   - *Fluides énergétiques* : Gaz naturel, Électricité, Fioul, Bois / Biomasse, Granulés,
     Réseau de chaleur urbain, Réseau de froid urbain, Propane / GPL, Charbon, Autre énergie ;
   - *Capteurs environnementaux* : Température (°C), Luminosité (lux), Humidité (%) ;
   - *Énergie — paramètres explicatifs* : DJU (chauffage), DJF (refroidissement) ;
   - *Personnalisé* : un type libre.

   La **« Réf. compteur »** (valeur fixe ou lue dans une colonne) permet de retrouver le même
   compteur lors des imports suivants. Pour un capteur environnemental, la case
   **« Extérieure »** le rattache au site plutôt qu'au bâtiment : il pourra servir de référence
   climatique dans l'analyse.
4. Cliquez sur **« Lancer l'import »**. « Réinitialiser » vide la saisie.

Les erreurs d'import sont listées ; « Expliquer ces N erreur(s) » les fait regrouper par
cause par Albert, sans rien corriger.

> [!WARNING]
> **Imports non terminés.** Une session interrompue ou portant des entités en échec apparaît
> en tête de page sous « Import(s) non terminé(s) ». « Reprendre » continue le traitement,
> « Annuler » ou « Tout annuler » la supprime. Une session en échec permanent ne disparaît pas
> d'elle-même.

---

## 2. Consulter les relevés

Page **« Consulter les relevés »** : la liste des **compteurs** du parc (bouton de
rechargement), puis, pour le compteur choisi, sa série de relevés avec son type, sa référence
et sa localisation.

![Page Consulter les relevés : bloc Sélection, liste des compteurs vide et invitation à choisir un compteur.](captures/14-performances-reelles.png)
*La page « Consulter les relevés » sur un parc sans relevés importés : la liste « Compteurs »
est vide (« Aucun compteur. Importez d'abord des données. ») et la zone de droite attend le
choix d'un compteur.*

---

## 3. Contrôler la qualité

Page **« Contrôle qualité »**, intitulée « Contrôle qualité des données ».

<!-- etapes -->

1. Indiquez la **période d'analyse** (« Du », « Au »).
2. Cliquez sur **« Lancer le contrôle qualité »**. Le résumé indique le nombre de compteurs, les
   années analysées et le nombre de vérifications enregistrées.
3. Lisez les résultats : pour chaque compteur, un tableau vérification × année. « Filtrer par
   année » restreint l'affichage.

Les résultats sont enregistrés **par année, compteur et type de vérification** : complétude
et trous dans les données (sur l'année, la période froide et la période chaude), couverture
mensuelle de l'électricité, présence de chauffage ou de DJU, consommation par m², valeurs
mensuelles non négatives.

> [!IMPORTANT]
> **Le contrôle qualité conditionne la suite.** L'analyse de performance ne propose que des
> années pour lesquelles un contrôle a été fait (« Aucune donnée de qualité disponible. Lancez
> d'abord un contrôle qualité. »). Les degrés-heures écartent les capteurs qui y échouent.

---

## 4. Calculer les DJU et DJF (page Météo)

Page **« Météo — DJU / DJF »**, intitulée « Météo — DJU / DJF calculés ». Les degrés-jours de
chaque bâtiment sont calculés depuis sa position, à partir des températures journalières
d'Open-Meteo Archive (réanalyse ERA5), sur la période couverte par ses relevés d'énergie.

**1. Position et bases des bâtiments.** Le tableau liste les bâtiments qui ont un compteur
d'énergie :

- **Latitude** et **Longitude** : en degrés décimaux (virgule ou point), enregistrées à la
  sortie du champ ;
- **Base DJU** et **Base DJF** : les températures de référence (« valeurs par défaut » tant
  qu'elles n'ont pas été modifiées). La page rappelle la formule : DJU = max(0, base DJU −
  T moy), DJF = max(0, T moy − base DJF), T moy étant la demi-somme du minimum et du maximum
  du jour (méthode Météo-France) ;
- la période des **relevés d'énergie** et l'état des **DJU / DJF calculés** (« pas encore
  calculés » ou nombre de jours et date du calcul) ;
- un bouton **« Appliquer »** par bâtiment.

**2. Calculer les DJU / DJF.** Le bouton **« Appliquer les DJU / DJF à N bâtiment(s) »** traite
tous les bâtiments positionnés. Le rapport distingue les bâtiments mis à jour, non traités et
en échec.

> [!IMPORTANT]
> **À savoir**
>
> - Les relevés DJU / DJF « météo » du bâtiment sont **remplacés** sur la période. Les DJU
>   importés d'un fichier ne sont pas touchés.
> - L'archive météo paraît avec quelques jours de retard ; la page indique la date la plus
>   récente disponible.
> - Comptez quelques secondes par bâtiment (un appel réseau chacun).
> - Le parc doit porter les colonnes `_latitude_` et `_longitude_`, sans quoi la page le
>   signale : ajoutez-les aux données d'entrée du groupe, ou géocodez le parc (voir
>   l'enrichissement dans [Remplir et importer](remplissage-et-import.md)).
> - Après un nouveau calcul, **relancez l'analyse de performance** pour que les modèles et les
>   gains reprennent les nouveaux DJU / DJF.

---

## 5. Analyser la performance

Page **« Analyse performance »**, intitulée « Analyse des performances énergétiques » :
régression sur les DJU/DJF des années de référence, puis calcul des gains sur les années de
travail.

### Lancer l'analyse

<!-- etapes -->

1. **Sélection des années** : cliquez **une fois** sur une année pour en faire une **année de
   référence** (📘), **deux fois** pour une **année de travail** (🔧), **trois fois** pour la
   désélectionner.
2. Au besoin, dépliez une année de référence pour **n'en retenir que certains mois** (« Tous les
   mois », « Aucun ») : un chauffage se cale mieux sur sa saison que sur l'année entière.
3. Cliquez sur **« Lancer l'analyse »**. Le résumé indique les bâtiments analysés, les modèles
   créés ou réutilisés et les points calculés.

Lisez les avertissements éventuels : ils disent où le calcul s'est écarté de ce qui était
demandé (compteur sauté, consigne manuelle non appliquée…), et quelles années de travail
restent en base hors de ce calcul.

### Lire les résultats

- **« Vue d'ensemble »** : un graphique référence / réel et théorique / jauge du gain, par
  fluide si plusieurs sont présents. « Afficher » filtre par année de travail.
- Par bâtiment : le modèle de chaque compteur, sa qualité, et pour chaque année de travail un
  tableau mois par mois de la consommation réelle et théorique, avec les DJU/DJF.
- **« Gain global toutes années de travail »** et la liste des **« Modèles d'analyse »**.

### Corriger un modèle ou des DJU/DJF (CONTRIBUTEUR)

- **« Modifier le modèle »** : choisissez la portée (« Ce compteur uniquement » ou « Tous les
  compteurs … (global) ») et les variables explicatives (DJU, DJF, les deux, ou aucune). Les
  coefficients ne se saisissent pas : ils sont mesurés au prochain lancement. **« Enregistrer
  le modèle manuel »** ; « Supprimer le modèle manuel → auto » rend le choix au calcul.
- **« Modifier les DJU/DJF »** d'une année : ces valeurs sont communes à tous les compteurs du
  bâtiment. Si la série est une station de site partagée, la modification vaut pour **tous les
  bâtiments du site**.

> [!IMPORTANT]
> Un modèle manuel, sa suppression ou des DJU/DJF modifiés ne sont pris en compte **qu'au
> prochain lancement de l'analyse**. En attendant, la page le signale et les chiffres restent
> ceux du dernier calcul.

---

## 6. Calculer des degrés-heures

Page **« Degrés-heures »**, intitulée « Degrés-heures (DH) » : degrés-heures de chauffage ou de
refroidissement calculés sur les relevés des capteurs de température, par intégration
trapézoïdale.

<!-- etapes -->

1. **« Capteurs à utiliser »** : cochez les capteurs (« Tout sélectionner », « Tout
   désélectionner »).
2. **« Paramètres »** : « Début », « Fin », « T réf. (°C) » et « Mode » (« Chauffage (T < T
   réf.) » ou « Refroidissement (T > T réf.) »).
3. Cliquez sur **« Calculer les DH »**.

Le résultat donne le total, le mode, la température de référence et la période. Les capteurs
qui ont échoué au contrôle qualité pour ce mode sont **exclus** et nommés, avec leurs motifs.

---

## 7. Les résultats dans le parc et dans les fiches

Après une analyse de performance ou un calcul de degrés-heures, les résultats sont **recopiés
automatiquement dans le parc**, dans des colonnes réservées dont le nom commence par « PR » :
consommation mesurée et théorique, gain, degrés-heures, sondes retenues ou écartées, année de
travail, etc. Dans le tableau de données, ces cases sont marquées « réservée » : elles se
lisent, elles ne se saisissent pas.

- Ces colonnes peuvent être **lues par une méthode de calcul Excel**, avec trois pièges à
  connaître : voir [Noms réservés](inputs_transversaux/README.md).
- Un administrateur peut ajouter à la fiche bâtiment des **blocs de module** (relevés, contrôle
  qualité, gains, degrés-heures) et au tableau de bord des **distributions** (contrôle qualité,
  gains, degrés-heures) : voir [Fiche et tableau de bord](fiche-et-tableau-de-bord.md).

La page **Aide** du module détaille chaque étape, dont la réutilisation de ces résultats dans
une méthode de calcul.

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
