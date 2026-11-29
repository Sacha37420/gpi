# Evaluation Canicule

> Méthode de calcul `kind_id = 1` — **82 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Nom établissement](#4-nom-établissement) | Texte (`str`) |
| 5 | [Usage](#5-usage) | Liste de choix (41) |
| 6 | [Adresse](#6-adresse) | Texte (`str`) |
| 7 | [Commune](#7-commune) | Texte (`str`) |
| 8 | [Gestionnaire](#8-gestionnaire) | Texte (`str`) |
| 9 | [\_latitude\_](#9-_latitude_) | Nombre décimal (`float`) |
| 10 | [\_longitude\_](#10-_longitude_) | Nombre décimal (`float`) |
| 11 | [Année de construction (ou dernière rénovation majeure)](#11-année-de-construction-ou-dernière-rénovation-majeure) | Nombre décimal (`float`) |
| 12 | [Nombre d'occupants](#12-nombre-doccupants) | Nombre décimal (`float`) |
| 13 | [Surface (SDP en m²)](#13-surface-sdp-en-m²) | Nombre décimal (`float`) |
| 14 | [Densité d'occupation](#14-densité-doccupation) | Liste de choix (3) |
| 15 | [Présence d'équipements à fort dégagement calorifique](#15-présence-déquipements-à-fort-dégagement-calorifique) | Liste de choix (2) |
| 16 | [COTATION Apports internes](#16-cotation-apports-internes) | Nombre décimal (`float`) |
| 17 | [Commentaires COTATION Apports internes](#17-commentaires-cotation-apports-internes) | Texte (`str`) |
| 18 | [Alerte COTATION Apports internes](#18-alerte-cotation-apports-internes) | Texte (`str`) |
| 19 | [Aménagement de la parcelle](#19-aménagement-de-la-parcelle) | Liste de choix (4) |
| 20 | [Type de végétalisation de la parcelle](#20-type-de-végétalisation-de-la-parcelle) | Liste de choix (3) |
| 21 | [COTATION Aménagement de la parcelle](#21-cotation-aménagement-de-la-parcelle) | Nombre décimal (`float`) |
| 22 | [COTATION Aménagement des abords du bâtiment (3m)](#22-cotation-aménagement-des-abords-du-bâtiment-3m) | Nombre décimal (`float`) |
| 23 | [Commentaires COTATION Aménagement de la parcelle](#23-commentaires-cotation-aménagement-de-la-parcelle) | Texte (`str`) |
| 24 | [Alerte COTATION Aménagement de la parcelle](#24-alerte-cotation-aménagement-de-la-parcelle) | Texte (`str`) |
| 25 | [Commentaires COTATION Aménagement des abords du bâtiment (3m)](#25-commentaires-cotation-aménagement-des-abords-du-bâtiment-3m) | Texte (`str`) |
| 26 | [Alerte COTATION Aménagement des abords du bâtiment (3m)](#26-alerte-cotation-aménagement-des-abords-du-bâtiment-3m) | Texte (`str`) |
| 27 | [Les façades sont des façades rideaux](#27-les-façades-sont-des-façades-rideaux) | Liste de choix (2) |
| 28 | [Taux de vitrage du bâtiment (hors façades nord)](#28-taux-de-vitrage-du-bâtiment-hors-façades-nord) | Liste de choix (4) |
| 29 | [COTATION Taux de vitrage des façades (hors façades nord)](#29-cotation-taux-de-vitrage-des-façades-hors-façades-nord) | Nombre décimal (`float`) |
| 30 | [Commentaires COTATION Taux de vitrage des façades (hors façades nord)](#30-commentaires-cotation-taux-de-vitrage-des-façades-hors-façades-nord) | Texte (`str`) |
| 31 | [Alerte COTATION Taux de vitrage des façades (hors façades nord)](#31-alerte-cotation-taux-de-vitrage-des-façades-hors-façades-nord) | Texte (`str`) |
| 32 | [Ratio de vitrages masqués (hors façades nord)](#32-ratio-de-vitrages-masqués-hors-façades-nord) | Liste de choix (4) |
| 33 | [Ratio de vitrages protégés (hors façades nord)](#33-ratio-de-vitrages-protégés-hors-façades-nord) | Liste de choix (4) |
| 34 | [COTATION Taux de vitrage protégé par extérieur (hors façades nord)](#34-cotation-taux-de-vitrage-protégé-par-extérieur-hors-façades-nord) | Nombre décimal (`float`) |
| 35 | [Commentaires COTATION Taux de vitrage protégé par extérieur (hors façades nord)](#35-commentaires-cotation-taux-de-vitrage-protégé-par-extérieur-hors-façades-nord) | Texte (`str`) |
| 36 | [Alerte COTATION Taux de vitrage protégé par extérieur (hors façades nord)](#36-alerte-cotation-taux-de-vitrage-protégé-par-extérieur-hors-façades-nord) | Texte (`str`) |
| 37 | [Présence de vitrages horizontaux](#37-présence-de-vitrages-horizontaux) | Liste de choix (4) |
| 38 | [Présence de protections solaires sur la majorité des vitrages horizontaux](#38-présence-de-protections-solaires-sur-la-majorité-des-vitrages-horizontaux) | Liste de choix (2) |
| 39 | [COTATION Vitrages Horizontaux](#39-cotation-vitrages-horizontaux) | Nombre décimal (`float`) |
| 40 | [Commentaires COTATION Vitrages Horizontaux](#40-commentaires-cotation-vitrages-horizontaux) | Texte (`str`) |
| 41 | [Alerte COTATION Vitrages Horizontaux](#41-alerte-cotation-vitrages-horizontaux) | Texte (`str`) |
| 42 | [Type de toiture](#42-type-de-toiture) | Liste de choix (3) |
| 43 | [Couleur des toitures](#43-couleur-des-toitures) | Liste de choix (3) |
| 44 | [Epaisseur d'isolation en toiture](#44-epaisseur-disolation-en-toiture) | Liste de choix (3) |
| 45 | [COTATION Toiture](#45-cotation-toiture) | Nombre décimal (`float`) |
| 46 | [Commentaires COTATION Toiture](#46-commentaires-cotation-toiture) | Texte (`str`) |
| 47 | [Alerte COTATION Toiture](#47-alerte-cotation-toiture) | Texte (`str`) |
| 48 | [Isolation thermique des murs](#48-isolation-thermique-des-murs) | Liste de choix (3) |
| 49 | [Nature des murs](#49-nature-des-murs) | Liste de choix (3) |
| 50 | [Nature des planchers](#50-nature-des-planchers) | Liste de choix (2) |
| 51 | [COTATION Inertie](#51-cotation-inertie) | Nombre décimal (`float`) |
| 52 | [Commentaires COTATION Inertie](#52-commentaires-cotation-inertie) | Texte (`str`) |
| 53 | [Alerte COTATION Inertie](#53-alerte-cotation-inertie) | Texte (`str`) |
| 54 | [Ventilation mécanique](#54-ventilation-mécanique) | Liste de choix (3) |
| 55 | [Présence d'un échangeur de chaleur](#55-présence-dun-échangeur-de-chaleur) | Liste de choix (2) |
| 56 | [Ventilation dimensionnée à fort débit](#56-ventilation-dimensionnée-à-fort-débit) | Liste de choix (2) |
| 57 | [COTATION Ventilation mécanique](#57-cotation-ventilation-mécanique) | Nombre décimal (`float`) |
| 58 | [Commentaires COTATION Ventilation mécanique](#58-commentaires-cotation-ventilation-mécanique) | Texte (`str`) |
| 59 | [Alerte COTATION Ventilation mécanique](#59-alerte-cotation-ventilation-mécanique) | Texte (`str`) |
| 60 | [Bâtiment traversant](#60-bâtiment-traversant) | Liste de choix (2) |
| 61 | [Ouverture nocturne des ouvrants](#61-ouverture-nocturne-des-ouvrants) | Liste de choix (3) |
| 62 | [COTATION Ventilation nocturne naturelle](#62-cotation-ventilation-nocturne-naturelle) | Nombre décimal (`float`) |
| 63 | [Commentaires COTATION Ventilation nocturne naturelle](#63-commentaires-cotation-ventilation-nocturne-naturelle) | Texte (`str`) |
| 64 | [Alerte COTATION Ventilation nocturne naturelle](#64-alerte-cotation-ventilation-nocturne-naturelle) | Texte (`str`) |
| 65 | [Présence de systèmes de rafraichissement](#65-présence-de-systèmes-de-rafraichissement) | Liste de choix (4) |
| 66 | [COTATION Rafraichissement](#66-cotation-rafraichissement) | Nombre décimal (`float`) |
| 67 | [Commentaires COTATION Rafraichissement](#67-commentaires-cotation-rafraichissement) | Texte (`str`) |
| 68 | [Alerte COTATION Rafraichissement](#68-alerte-cotation-rafraichissement) | Texte (`str`) |
| 69 | [Présence de brasseurs d'air](#69-présence-de-brasseurs-dair) | Liste de choix (4) |
| 70 | [COTATION Brasseurs d'air](#70-cotation-brasseurs-dair) | Nombre décimal (`float`) |
| 71 | [Commentaires COTATION Brasseurs d'air](#71-commentaires-cotation-brasseurs-dair) | Texte (`str`) |
| 72 | [Alerte COTATION Brasseurs d'air](#72-alerte-cotation-brasseurs-dair) | Texte (`str`) |
| 73 | [Présence de systèmes de refroidissement actif](#73-présence-de-systèmes-de-refroidissement-actif) | Liste de choix (4) |
| 74 | [tx35\_plus\_2\_7](#74-tx35_plus_2_7) | Nombre décimal (`float`) |
| 75 | [tr\_plus\_2\_7](#75-tr_plus_2_7) | Nombre décimal (`float`) |
| 76 | [tx35\_plus\_4](#76-tx35_plus_4) | Nombre décimal (`float`) |
| 77 | [tr\_plus\_4](#77-tr_plus_4) | Nombre décimal (`float`) |
| 78 | [niveau\_icu\_meteofrance](#78-niveau_icu_meteofrance) | Nombre décimal (`float`) |
| 79 | [niveau\_icu\_cerema](#79-niveau_icu_cerema) | Nombre décimal (`float`) |
| 80 | [vitesse des vents](#80-vitesse-des-vents) | Nombre décimal (`float`) |
| 81 | [population de la ville](#81-population-de-la-ville) | Nombre décimal (`float`) |
| 82 | [niveau\_icu\_formule\_de\_oke](#82-niveau_icu_formule_de_oke) | Nombre décimal (`float`) |

## Données d'entrée

### 1. Id Site

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant complet du bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 2. Id Batiment

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant du bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 3. Id Section

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant du bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 4. Nom établissement

**Type** : Texte (`str`)

**Aide** :

> **Quel est le nom de l'établissement ?**
>
> Indiquez le nom officiel ou usuel du bâtiment, tel qu'il apparaît dans les documents administratifs ou sur les plans. Exemple : "École élémentaire Jean Jaurès", "Mairie de Lyon 3e".

### 5. Usage

**Type** : Liste de choix

Valeurs possibles :

- Ateliers
- Associatif
- Bibliothèque
- Bureau
- Caserne
- Cinéma
- Commerce
- Culte
- Crèche
- Centre de loisirs
- Centre de soins
- Centre de rééducation
- Commissariat
- Etablissement hospitalier/soin
- Energie
- Enseignement premier degré
- Enseignement second degré
- Enseignement supérieur
- Espace bien-être
- Espace loisir
- Garage
- Garderie/Périscolaire
- Gare/Aérogare
- Gendarmerie
- Gîte
- Hôtel
- Refuge de montagne
- Industrie
- Salle de sport
- Salle polyvalente
- Locaux techniques
- Logement individuel
- Logement collectif
- Musée
- Piscine
- Restauration
- Stockage
- Structure d accueil pour les personnes agées/handicapées
- Théâtre
- Vestiaire
- Accueil petite enfance

**Aide** :

> **Quel est l'usage principal du bâtiment ?**
>
> Sélectionnez une valeur parmi la liste proposée (ex. : Bureau, École, Hôpital…). Un seul usage principal peut être renseigné.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 6. Adresse

**Type** : Texte (`str`)

**Aide** :

> **Quelle est l'adresse postale complète du bâtiment ?**
>
> Saisir l'adresse au format standard (numéro, voie, code postal, commune), conforme à la Base Adresse Nationale.

### 7. Commune

**Type** : Texte (`str`)

**Aide** :

> **Quelle est la commune où se situe le bâtiment ?**
>
> Indiquez le nom officiel de la commune (ex. : Paris, Lyon 3e, Saint-Denis).

### 8. Gestionnaire

**Type** : Texte (`str`)

**Aide** :

> **Quel est le gestionnaire du bâtiment ?**
>
> Indiquez le nom ou l'identifiant unique du gestionnaire (ex. : nom de la collectivité, de l'organisme ou de l'entreprise responsable du bâtiment).

### 9. _latitude_

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la latitude du bâtiment ?**
>
> Saisissez la latitude en degrés décimaux (ex. 48.8566). Utilisez le bouton à droite pour la récupérer automatiquement via l'API Adresse si elle n'est pas connue.

### 10. _longitude_

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la longitude du bâtiment ?**
>
> Saisissez la longitude en degrés décimaux (exemple : 2.3522). Utilisez le bouton à droite pour la récupérer automatiquement via l'API Adresse si elle n'est pas connue.

### 11. Année de construction (ou dernière rénovation majeure)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est l'année de construction du bâtiment ou celle de sa dernière rénovation majeure ?**
>
> Indiquez l'année sous forme numérique (ex. 1985). Si inconnue, utilisez les données de la BDNB ou du DPE.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 12. Nombre d'occupants

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le nombre total d'occupants réguliers du bâtiment (usagers, personnel, résidents…) ?**
>
> Indiquez un nombre entier ou décimal (ex. : 150, 200.5). Si la donnée exacte n'est pas disponible, utilisez une estimation basée sur les sources disponibles (ex. : données de la collectivité, Education nationale).

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 13. Surface (SDP en m²)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la surface de plancher (SDP) du bâtiment en mètres carrés ?**
>
> Indiquez la valeur exacte en m². Cette donnée est utilisée pour calculer les apports internes par unité de surface.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 14. Densité d'occupation

**Type** : Liste de choix

Valeurs possibles :

- Forte
- Moyenne
- Faible

**Aide** :

> **Quelle est la densité d'occupation du bâtiment ?**
>
> Indiquez si la densité d'occupation est "Forte" (ex. salles de classe bondées, open-spaces denses), "Moyenne" (ex. bureaux standards, commerces) ou "Faible" (ex. logements individuels, espaces peu fréquentés).

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 15. Présence d'équipements à fort dégagement calorifique

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment dispose-t-il d'équipements à fort dégagement calorifique (fours industriels, serveurs informatiques, cuisines professionnelles, etc.) ?**
>
> Répondre "Oui" si de tels équipements sont présents, "Non" sinon.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 16. COTATION Apports internes

**Type** : Nombre décimal (`float`)

**Aide** :

- Calculée (ne pas saisir cette colonne si vous avez déja complété les données bâtimentaires) ou à saisir lors de visites en se basant sur les caractérisations suivantes
- Cotation des apports internes
- 1 : Faible densité et apports systèmes modérés
- 2 : Densité normale et apports systèmes modérés
- 3 : Densité élevée ou apports systèmes importants
- 4 : Cumul densité élevée et apports systèmes importants

### 17. Commentaires COTATION Apports internes

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 18. Alerte COTATION Apports internes

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 19. Aménagement de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Artificialisée foncée
- Artificialisée claire
- Végétalisée
- Mixte

**Aide** :

> **Quel est le type d'aménagement dominant de la parcelle ?**
>
> Sélectionnez l'option correspondant à l'aménagement majoritaire : Artificialisée foncée (ex. bitume, enrobé sombre), Artificialisée claire (ex. béton clair, gravier), Végétalisée (majoritairement couverte de végétation) ou Mixte (combinaison des types précédents).

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 20. Type de végétalisation de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Grands arbres générant un couvert végétal ou 3 strates végétales
- Arbres n'ombrageant pas le bâtiment
- Pas d'arbre

**Aide** :

> **Quel type de végétalisation caractérise la parcelle du bâtiment ?**
>
> Préciser si la parcelle dispose de grands arbres générant un couvert végétal ou de trois strates végétales, d'arbres n'ombrageant pas le bâtiment, ou d'aucune végétation arborée.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 21. COTATION Aménagement de la parcelle

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 22. COTATION Aménagement des abords du bâtiment (3m)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 23. Commentaires COTATION Aménagement de la parcelle

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 24. Alerte COTATION Aménagement de la parcelle

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 25. Commentaires COTATION Aménagement des abords du bâtiment (3m)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 26. Alerte COTATION Aménagement des abords du bâtiment (3m)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 27. Les façades sont des façades rideaux

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment possède-t-il des façades rideaux (parois vitrées continues sans structure porteuse apparente) ?**
>
> Répondre "OUI" si au moins une façade du bâtiment (hors façades nord) est une façade rideau. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 28. Taux de vitrage du bâtiment (hors façades nord)

**Type** : Liste de choix

Valeurs possibles :

- 0 à 15%
- 15 à 33%
- 33 à 66%
- 66 à 100%

**Aide** :

> **Quel est le taux de vitrage des façades du bâtiment (hors façades orientées au nord) ?**
>
> Sélectionnez la plage correspondant au taux de vitrage : 0 à 15%, 15 à 33%, 33 à 66% ou 66 à 100%.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 29. COTATION Taux de vitrage des façades (hors façades nord)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 30. Commentaires COTATION Taux de vitrage des façades (hors façades nord)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 31. Alerte COTATION Taux de vitrage des façades (hors façades nord)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 32. Ratio de vitrages masqués (hors façades nord)

**Type** : Liste de choix

Valeurs possibles :

- 0 à 33%
- 33 à 66%
- 66 à 85%
- 85 à 100%

**Aide** :

> **Quel est le ratio de vitrages masqués par des protections extérieures (hors façades nord) ?**
>
> Indiquez la plage de pourcentage correspondant au ratio de vitrages protégés par des éléments extérieurs (stores, brise-soleil, végétation, etc.) : 0 à 33%, 33 à 66%, 66 à 85% ou 85 à 100%.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 33. Ratio de vitrages protégés (hors façades nord)

**Type** : Liste de choix

Valeurs possibles :

- 0 à 33%
- 33 à 66%
- 66 à 85%
- 85 à 100%

**Aide** :

> **Quel est le pourcentage de vitrages protégés par des dispositifs extérieurs (stores, brise-soleil, auvents, etc.) sur les façades autres que nord ?**
>
> Indiquez la plage correspondant au ratio calculé : 0 à 33%, 33 à 66%, 66 à 85% ou 85 à 100%.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 34. COTATION Taux de vitrage protégé par extérieur (hors façades nord)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 35. Commentaires COTATION Taux de vitrage protégé par extérieur (hors façades nord)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 36. Alerte COTATION Taux de vitrage protégé par extérieur (hors façades nord)

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 37. Présence de vitrages horizontaux

**Type** : Liste de choix

Valeurs possibles :

- Aucun
- Grande verrière
- Chassis de toit sur locaux d'usage
- Chassis de toit sur locaux de circulation

**Aide** :

> **Le bâtiment comporte-t-il des vitrages horizontaux ?**
>
> Précisez le type de vitrage parmi les options proposées : Aucun, Grande verrière, Châssis de toit sur locaux d'usage, Châssis de toit sur locaux de circulation.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 38. Présence de protections solaires sur la majorité des vitrages horizontaux

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Les vitrages horizontaux du bâtiment sont-ils majoritairement équipés de protections solaires ?**
>
> Répondre "Oui" si des protections solaires (stores, brise-soleil, films réfléchissants, etc.) couvrent au moins 50 % de la surface des vitrages horizontaux. Répondre "Non" sinon.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 39. COTATION Vitrages Horizontaux

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 40. Commentaires COTATION Vitrages Horizontaux

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 41. Alerte COTATION Vitrages Horizontaux

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 42. Type de toiture

**Type** : Liste de choix

Valeurs possibles :

- Toiture terrasse
- Combles perdus
- Combles aménagés

**Aide** :

> **Quel est le type de toiture du bâtiment ?**
>
> Indiquer si la toiture est une terrasse, des combles perdus ou des combles aménagés.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 43. Couleur des toitures

**Type** : Liste de choix

Valeurs possibles :

- Couleur de fort albedo
- Couleur claire
- Couleur foncée

**Aide** :

> **Quelle est la couleur dominante des toitures du bâtiment ?**
>
> Préciser si la toiture est de couleur de fort albédo (ex. blanc, revêtement réfléchissant), claire (ex. gris clair, beige) ou foncée (ex. noir, rouge foncé, gris anthracite).

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 44. Epaisseur d'isolation en toiture

**Type** : Liste de choix

Valeurs possibles :

- \< 5cm
- \< 12cm
- \> 12cm

**Aide** :

> **Quelle est l'épaisseur de l'isolation en toiture ?**
>
> Sélectionnez l'option correspondant à l'épaisseur d'isolation : moins de 5 cm, moins de 12 cm ou plus de 12 cm.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 45. COTATION Toiture

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 46. Commentaires COTATION Toiture

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 47. Alerte COTATION Toiture

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 48. Isolation thermique des murs

**Type** : Liste de choix

Valeurs possibles :

- Aucune
- ITI
- ITE

**Aide** :

> **Quel type d'isolation thermique est présent sur les murs du bâtiment ?**
>
> Préciser si l'isolation est absente ("Aucune"), réalisée par l'intérieur ("ITI") ou par l'extérieur ("ITE"). Cette information influence l'inertie thermique du bâtiment.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 49. Nature des murs

**Type** : Liste de choix

Valeurs possibles :

- Murs principalement en pierre
- Murs béton, Maçonnerie
- Ossature légère

**Aide** :

> **De quoi sont principalement constitués les murs du bâtiment ?**
>
> Choisir parmi les options proposées : "Murs principalement en pierre", "Murs béton, Maçonnerie" ou "Ossature légère".

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 50. Nature des planchers

**Type** : Liste de choix

Valeurs possibles :

- Planchers lourds
- Planchers légers

**Aide** :

> **Quelle est la nature des planchers du bâtiment ?**
>
> Indiquer si les planchers sont principalement lourds (ex. béton, dalle pleine) ou légers (ex. bois, hourdis, planchers sur vide sanitaire). Cette information contribue à évaluer l'inertie thermique du bâtiment.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 51. COTATION Inertie

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 52. Commentaires COTATION Inertie

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 53. Alerte COTATION Inertie

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 54. Ventilation mécanique

**Type** : Liste de choix

Valeurs possibles :

- Ventilation double flux
- Ventilation hygiénique simple flux
- Pas de ventilation hygiénique

**Aide** :

> **Quel type de ventilation mécanique équipe le bâtiment ?**
>
> Préciser si le bâtiment dispose d'une "Ventilation double flux", d'une "Ventilation hygiénique simple flux" ou d'"Aucune ventilation hygiénique".

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 55. Présence d'un échangeur de chaleur

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le système de ventilation mécanique est-il équipé d'un échangeur de chaleur ?**
>
> Répondre "Oui" si un échangeur de chaleur est présent dans le système, "Non" sinon.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 56. Ventilation dimensionnée à fort débit

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le système de ventilation mécanique est-il dimensionné pour fonctionner à un débit supérieur aux normes hygiéniques standard ?**
>
> Répondre "OUI" si le système permet un renouvellement d'air accru, notamment pour améliorer le rafraîchissement du bâtiment en période de canicule. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 57. COTATION Ventilation mécanique

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 58. Commentaires COTATION Ventilation mécanique

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 59. Alerte COTATION Ventilation mécanique

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 60. Bâtiment traversant

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment est-il traversant (ouvertures sur au moins deux façades opposées permettant une circulation d'air naturelle) ?**
>
> Répondre "OUI" si le bâtiment dispose d'ouvertures sur des façades opposées, "NON" sinon.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 61. Ouverture nocturne des ouvrants

**Type** : Liste de choix

Valeurs possibles :

- Possible (oscillo battant, grille, BSO antirelevage, ...)
- Impossible : pas ouvrant, pas traversant ou aucune solution de sécurisation de l'ouverture
- Possible mais seulement en étage

**Aide** :

> **Quelle est la possibilité d'ouverture nocturne des ouvrants pour favoriser la ventilation naturelle ?**
>
> Précisez si l'ouverture est possible (avec des dispositifs comme oscillo-battant, grille, BSO antirelevage, etc.), impossible (absence d'ouvrant, bâtiment non traversant ou absence de solution de sécurisation), ou possible uniquement en étage.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 62. COTATION Ventilation nocturne naturelle

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 63. Commentaires COTATION Ventilation nocturne naturelle

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 64. Alerte COTATION Ventilation nocturne naturelle

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 65. Présence de systèmes de rafraichissement

**Type** : Liste de choix

Valeurs possibles :

- Présence généralisée
- Présence partielle
- Présence dans les locaux sensibles
- Absence

**Aide** :

> **Quelle est la couverture des systèmes de rafraîchissement dans le bâtiment ?**
>
> Préciser si les systèmes de rafraîchissement sont présents de manière généralisée, partielle, uniquement dans les locaux sensibles, ou absents. Choisir parmi les options : "Présence généralisée", "Présence partielle", "Présence dans les locaux sensibles" ou "Absence".

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 66. COTATION Rafraichissement

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 67. Commentaires COTATION Rafraichissement

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 68. Alerte COTATION Rafraichissement

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 69. Présence de brasseurs d'air

**Type** : Liste de choix

Valeurs possibles :

- Présence généralisée
- Présence partielle
- Présence dans les locaux sensibles
- Absence

**Aide** :

> **Le bâtiment dispose-t-il de brasseurs d'air ?**
>
> Indiquez le niveau de présence : "Présence généralisée" (majorité des locaux), "Présence partielle" (certains locaux), "Présence dans les locaux sensibles" (espaces critiques uniquement), ou "Absence" si aucun équipement n'est installé.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 70. COTATION Brasseurs d'air

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 71. Commentaires COTATION Brasseurs d'air

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Commentaire lié à la cotation précédente
- Informations pour justifier les choix faits lors de la saisie des données

### 72. Alerte COTATION Brasseurs d'air

**Type** : Texte (`str`)

**Aide** :

- Personne saisissant la cotation ou les données bâtimentairees liées
- Alerte liée à la cotation précédente
- Information complémentaire qu'il est nécessaire d'avoir pour toute personne exploitant la cotation précédente

### 73. Présence de systèmes de refroidissement actif

**Type** : Liste de choix

Valeurs possibles :

- Présence généralisée
- Présence partielle
- Présence dans les locaux sensibles
- Absence

**Aide** :

> **Le bâtiment dispose-t-il de systèmes de refroidissement actif (climatisation, rafraîchissement mécanique, etc.) ?**
>
> Préciser le niveau de présence parmi les options suivantes : Présence généralisée / Présence partielle / Présence dans les locaux sensibles / Absence.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 74. tx35_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la valeur projetée du nombre de jours annuels dépassant 35 °C pour le site, selon le scénario de réchauffement +2,7 °C ?**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 75. tr_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 76. tx35_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Nombre de jours avec température maximale ≥ 35 °C en scénario +4 °C ?**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 77. tr_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le nombre de jours avec température maximale ≥ 35 °C projeté pour le scénario +4 °C ?**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 78. niveau_icu_meteofrance

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le niveau d'îlot de chaleur urbain (ICU) selon MétéoFrance pour ce site ?**
>
> Donnée issue de cartographies MétéoFrance, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 79. niveau_icu_cerema

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le niveau d'îlot de chaleur urbain (ICU) selon la méthode Cerema ?**
>
> Indiquez la valeur en degrés Celsius (°C) issue des cartographies du Cerema. Si la donnée est extraite automatiquement, vous n'avez rien à saisir.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 80. vitesse des vents

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la vitesse moyenne des vents sur le site ?**
>
> Indiquez la valeur en mètres par seconde (m/s). Cette donnée caractérise l'exposition du site à l'aléa canicule en influençant le niveau d'îlot de chaleur urbain (ICU).

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 81. population de la ville

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la population de la ville où se situe le bâtiment ?**
>
> Saisissez le nombre d'habitants de la ville (valeur entière ou décimale). Cette donnée permet d'estimer l'intensité de l'îlot de chaleur urbain.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition

### 82. niveau_icu_formule_de_oke

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le niveau d'îlot de chaleur urbain calculé selon la formule de Oke ?**
>
> Saisissez la valeur en degrés Celsius (°C), issue de la formule de Oke basée sur la vitesse des vents et la population de l'aire urbaine.

Indicateurs concernés :

- Apports internes
- Aménagement de la parcelle
- Aménagement des abords du bâtiment (3m)
- Taux de vitrage des façades (hors façades nord)
- Taux de vitrage protégé par extérieur (hors façades nord)
- Vitrages Horizontaux
- Toiture
- Inertie
- Ventilation mécanique
- Ventilation nocturne naturelle
- Rafraichissement
- Brasseurs d'air
- Exposition
