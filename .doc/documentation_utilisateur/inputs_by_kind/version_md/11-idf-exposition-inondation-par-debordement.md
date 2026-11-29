# IDF Exposition Inondation par débordement

> Méthode de calcul `kind_id = 11` — **10 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Bâtiment dans une cuvette](#4-bâtiment-dans-une-cuvette) | Liste de choix (2) |
| 5 | [Aménagement de la parcelle](#5-aménagement-de-la-parcelle) | Liste de choix (4) |
| 6 | [COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#6-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Nombre décimal (`float`) |
| 7 | [Commentaire COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#7-commentaire-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |
| 8 | [Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#8-alerte-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |
| 9 | [Exposition\_inondation\_ppri](#9-exposition_inondation_ppri) | Liste de choix (4) |
| 10 | [Exposition\_inondation\_remonte\_de\_nappes](#10-exposition_inondation_remonte_de_nappes) | Liste de choix (3) |

## Données d'entrée

### 1. Id Site

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 2. Id Batiment

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 3. Id Section

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 4. Bâtiment dans une cuvette

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** : *non renseignée.*

### 5. Aménagement de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Artificialisée foncée
- Artificialisée claire
- Végétalisée
- Mixte

**Aide** : *non renseignée.*

### 6. COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 7. Commentaire COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 8. Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 9. Exposition_inondation_ppri

**Type** : Liste de choix

Valeurs possibles :

- Hors du zonage
- Risque Faible
- Risque Moyen
- Risque Fort

**Aide** : *non renseignée.*

### 10. Exposition_inondation_remonte_de_nappes

**Type** : Liste de choix

Valeurs possibles :

- Pas de débordement de nappe ni d'inondation de cave
- Zones potentiellement sujettes aux débordements de nappe
- Zones potentiellement sujettes aux inondations de cave

**Aide** : *non renseignée.*
