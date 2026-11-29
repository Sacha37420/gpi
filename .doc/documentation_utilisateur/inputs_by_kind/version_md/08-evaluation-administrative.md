# Evaluation Administrative

> Méthode de calcul `kind_id = 8` — **13 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id\_Site](#1-id_site) | Texte (`str`) |
| 2 | [Id\_Batiment](#2-id_batiment) | Texte (`str`) |
| 3 | [Id\_Section](#3-id_section) | Texte (`str`) |
| 4 | [Nom établissement](#4-nom-établissement) | Texte (`str`) |
| 5 | [Usage](#5-usage) | Liste de choix (41) |
| 6 | [Adresse](#6-adresse) | Texte (`str`) |
| 7 | [Commune](#7-commune) | Texte (`str`) |
| 8 | [Gestionnaire](#8-gestionnaire) | Texte (`str`) |
| 9 | [Année de construction (ou dernière rénovation majeure)](#9-année-de-construction-ou-dernière-rénovation-majeure) | Nombre décimal (`float`) |
| 10 | [Nombre d'occupants](#10-nombre-doccupants) | Nombre décimal (`float`) |
| 11 | [Surface (SDP en m²)](#11-surface-sdp-en-m²) | Nombre décimal (`float`) |
| 12 | [photo](#12-photo) | Texte (`str`) |
| 13 | [Etat d'utilisation](#13-etat-dutilisation) | Liste de choix (2) |

## Données d'entrée

### 1. Id_Site

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant complet du bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 2. Id_Batiment

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant du bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 3. Id_Section

**Type** : Texte (`str`)

**Aide** :

- Donnée de la collectivité
- Identifiant d’une portion de bâtiment
- Cet identifiant doit être unique pour chacun des bâtiments

### 4. Nom établissement

**Type** : Texte (`str`)

**Aide** :

> **Quel est le nom de l'établissement ?**
>
> Saisissez le nom officiel ou usuel de l'établissement (exemple : *École primaire Les Tilleuls*, *Centre hospitalier de Bordeaux*).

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
> Sélectionnez une seule valeur dans la liste proposée (ex. : Bureau, Logement collectif, École, Commerce, etc.). Cet usage détermine les règles et normes applicables au bâtiment.

### 6. Adresse

**Type** : Texte (`str`)

**Aide** :

> **Quelle est l'adresse du bâtiment ?**
>
> Saisissez l'adresse postale complète (numéro, voie, code postal, ville) pour une localisation précise. Exemple : 12 Rue de la République, 69002 Lyon.

### 7. Commune

**Type** : Texte (`str`)

**Aide** :

> **Quelle est la commune d'implantation du bâtiment ?**
>
> Indiquez le nom officiel complet de la commune (ex. : Paris 15e Arrondissement, Saint-Étienne-au-Mont). Respectez l'orthographe et les éventuels traits d'union pour une localisation exacte.

### 8. Gestionnaire

**Type** : Texte (`str`)

**Aide** :

> **Quel est le gestionnaire du bâtiment ?**
>
> Indiquez le nom officiel et complet de l'organisme, du service ou de la collectivité responsable de la gestion du bâtiment (ex. : "Ville de Paris", "Département des Alpes-Maritimes").

### 9. Année de construction (ou dernière rénovation majeure)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est l'année de construction ou de dernière rénovation majeure du bâtiment ?**
>
> Indiquez l'année sous forme numérique (exemple : 1985, 2010). Si l'année exacte est inconnue, utilisez une estimation raisonnable.

### 10. Nombre d'occupants

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le nombre d'occupants du bâtiment ?**
>
> Indiquez le nombre total de personnes occupant le bâtiment. Utilisez un point comme séparateur décimal si nécessaire (ex. : 4,5 pour quatre personnes et demie).

### 11. Surface (SDP en m²)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la surface de plancher (SDP) du bâtiment ?**
>
> Indiquez la surface en mètres carrés (m²), avec une valeur décimale si nécessaire (exemple : 250,5). Utilisez une virgule comme séparateur décimal. Référez-vous aux données de la collectivité, à la BDNB ou à un DPE pour une valeur précise.

### 12. photo

**Type** : Texte (`str`)

**Aide** :

> **Quelle photo du bâtiment ajouter ?**
>
> Joignez un fichier image (JPG, PNG) montrant le bâtiment. Si aucune photo n'est disponible, prenez-en une ou utilisez une image existante (collectivité, base de données, DPE…).

### 13. Etat d'utilisation

**Type** : Liste de choix

Valeurs possibles :

- occupé
- partiellement inoccupé (en rénovation / usage ayant évolué / en attente de décision)

**Aide** :

> **Quel est l'état d'occupation du bâtiment ?**
>
> Indiquez si le bâtiment est entièrement occupé, partiellement inoccupé (en rénovation, changement d'usage ou en attente de décision). Sélectionnez une valeur parmi les options proposées.
