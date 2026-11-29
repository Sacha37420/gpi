# Evaluation Carbone

> Méthode de calcul `kind_id = 2` — **40 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Nombre d'occupants](#4-nombre-doccupants) | Nombre décimal (`float`) |
| 5 | [Surface (SDP en m²)](#5-surface-sdp-en-m²) | Nombre décimal (`float`) |
| 6 | [Consommations d'électricité de l'année en cours](#6-consommations-délectricité-de-lannée-en-cours) | Nombre décimal (`float`) |
| 7 | [Consommations de gaz de l'année en cours](#7-consommations-de-gaz-de-lannée-en-cours) | Nombre décimal (`float`) |
| 8 | [Consommations de fioul de l'année en cours](#8-consommations-de-fioul-de-lannée-en-cours) | Nombre décimal (`float`) |
| 9 | [Consommations sur le réseau de chaleur urbain de l'année en cours](#9-consommations-sur-le-réseau-de-chaleur-urbain-de-lannée-en-cours) | Nombre décimal (`float`) |
| 10 | [Consommations sur le réseau de froid urbain de l'année en cours](#10-consommations-sur-le-réseau-de-froid-urbain-de-lannée-en-cours) | Nombre décimal (`float`) |
| 11 | [Facteur d'émission du réseau de chaleur urbain de l'année en cours](#11-facteur-démission-du-réseau-de-chaleur-urbain-de-lannée-en-cours) | Nombre décimal (`float`) |
| 12 | [Facteur d'émission du réseau de froid urbain de l'année en cours](#12-facteur-démission-du-réseau-de-froid-urbain-de-lannée-en-cours) | Nombre décimal (`float`) |
| 13 | [Consommations d'électricité de l'année N-1](#13-consommations-délectricité-de-lannée-n-1) | Nombre décimal (`float`) |
| 14 | [Consommations de gaz de l'année N-1](#14-consommations-de-gaz-de-lannée-n-1) | Nombre décimal (`float`) |
| 15 | [Consommations de fioul de l'année N-1](#15-consommations-de-fioul-de-lannée-n-1) | Nombre décimal (`float`) |
| 16 | [Consommations sur le réseau de chaleur urbain de l'année N-1](#16-consommations-sur-le-réseau-de-chaleur-urbain-de-lannée-n-1) | Nombre décimal (`float`) |
| 17 | [Consommations sur le réseau de froid urbain de l'année N-1](#17-consommations-sur-le-réseau-de-froid-urbain-de-lannée-n-1) | Nombre décimal (`float`) |
| 18 | [Facteur d'émission du réseau de chaleur urbain de l'année N-1](#18-facteur-démission-du-réseau-de-chaleur-urbain-de-lannée-n-1) | Nombre décimal (`float`) |
| 19 | [Facteur d'émission du réseau de froid urbain de l'année N-1](#19-facteur-démission-du-réseau-de-froid-urbain-de-lannée-n-1) | Nombre décimal (`float`) |
| 20 | [Consommations d'électricité de l'année N-2](#20-consommations-délectricité-de-lannée-n-2) | Nombre décimal (`float`) |
| 21 | [Consommations de gaz de l'année N-2](#21-consommations-de-gaz-de-lannée-n-2) | Nombre décimal (`float`) |
| 22 | [Consommations de fioul de l'année N-2](#22-consommations-de-fioul-de-lannée-n-2) | Nombre décimal (`float`) |
| 23 | [Consommations sur le réseau de chaleur urbain de l'année N-2](#23-consommations-sur-le-réseau-de-chaleur-urbain-de-lannée-n-2) | Nombre décimal (`float`) |
| 24 | [Consommations sur le réseau de froid urbain de l'année N-2](#24-consommations-sur-le-réseau-de-froid-urbain-de-lannée-n-2) | Nombre décimal (`float`) |
| 25 | [Facteur d'émission du réseau de chaleur urbain de l'année N-2](#25-facteur-démission-du-réseau-de-chaleur-urbain-de-lannée-n-2) | Nombre décimal (`float`) |
| 26 | [Facteur d'émission du réseau de froid urbain de l'année N-2](#26-facteur-démission-du-réseau-de-froid-urbain-de-lannée-n-2) | Nombre décimal (`float`) |
| 27 | [Consommations d'électricité de l'année N-3](#27-consommations-délectricité-de-lannée-n-3) | Nombre décimal (`float`) |
| 28 | [Consommations de gaz de l'année N-3](#28-consommations-de-gaz-de-lannée-n-3) | Nombre décimal (`float`) |
| 29 | [Consommations de fioul de l'année N-3](#29-consommations-de-fioul-de-lannée-n-3) | Nombre décimal (`float`) |
| 30 | [Consommations sur le réseau de chaleur urbain de l'année N-3](#30-consommations-sur-le-réseau-de-chaleur-urbain-de-lannée-n-3) | Nombre décimal (`float`) |
| 31 | [Consommations sur le réseau de froid urbain de l'année N-3](#31-consommations-sur-le-réseau-de-froid-urbain-de-lannée-n-3) | Nombre décimal (`float`) |
| 32 | [Facteur d'émission du réseau de chaleur urbain de l'année N-3](#32-facteur-démission-du-réseau-de-chaleur-urbain-de-lannée-n-3) | Nombre décimal (`float`) |
| 33 | [Facteur d'émission du réseau de froid urbain de l'année N-3](#33-facteur-démission-du-réseau-de-froid-urbain-de-lannée-n-3) | Nombre décimal (`float`) |
| 34 | [Consommations d'électricité de l'année N-4](#34-consommations-délectricité-de-lannée-n-4) | Nombre décimal (`float`) |
| 35 | [Consommations de gaz de l'année N-4](#35-consommations-de-gaz-de-lannée-n-4) | Nombre décimal (`float`) |
| 36 | [Consommations de fioul de l'année N-4](#36-consommations-de-fioul-de-lannée-n-4) | Nombre décimal (`float`) |
| 37 | [Consommations sur le réseau de chaleur urbain de l'année N-4](#37-consommations-sur-le-réseau-de-chaleur-urbain-de-lannée-n-4) | Nombre décimal (`float`) |
| 38 | [Consommations sur le réseau de froid urbain de l'année N-4](#38-consommations-sur-le-réseau-de-froid-urbain-de-lannée-n-4) | Nombre décimal (`float`) |
| 39 | [Facteur d'émission du réseau de chaleur urbain de l'année N-4](#39-facteur-démission-du-réseau-de-chaleur-urbain-de-lannée-n-4) | Nombre décimal (`float`) |
| 40 | [Facteur d'émission du réseau de froid urbain de l'année N-4](#40-facteur-démission-du-réseau-de-froid-urbain-de-lannée-n-4) | Nombre décimal (`float`) |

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

### 4. Nombre d'occupants

**Type** : Nombre décimal (`float`)

**Aide** :

> **Combien de personnes occupent le bâtiment en moyenne ?**
>
> Saisissez un nombre entier ou décimal (ex. : 25, 50 ou 75,5). Précisez si nécessaire pour les usages spécifiques (bureaux, logements, etc.).

### 5. Surface (SDP en m²)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la surface de plancher (SDP) du bâtiment ?**
>
> Indiquez la valeur en mètres carrés (m²), sous forme numérique (exemple : 150 ou 200,75).

### 6. Consommations d'électricité de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle d'électricité du bâtiment pour l'année en cours ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 12500.

### 7. Consommations de gaz de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de gaz du bâtiment pour l'année en cours ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 pour 15 000 kWh.

### 8. Consommations de fioul de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de fioul du bâtiment pour l'année en cours ?**
>
> Indiquez la quantité en litres, sous forme de nombre décimal (exemple : 1500,5).

### 9. Consommations sur le réseau de chaleur urbain de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle du bâtiment sur le réseau de chaleur urbain pour l'année en cours ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 ou 12500,5 si nécessaire.

### 10. Consommations sur le réseau de froid urbain de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de froid urbain du bâtiment pour l'année en cours ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers. Utilisez un point ou une virgule comme séparateur décimal (ex. : 12500.5 ou 12500,5).

### 11. Facteur d'émission du réseau de chaleur urbain de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de chaleur urbain pour l'année en cours ?**
>
> Saisissez la valeur en kgCO₂e/kWh (nombre décimal, ex. : 0,25). Cette donnée est généralement disponible dans le bilan annuel du réseau ou auprès de l'exploitant.

### 12. Facteur d'émission du réseau de froid urbain de l'année en cours

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de froid urbain pour l'année en cours ?**
>
> Saisissez la valeur en kgCO₂e/kWh, sous forme décimale avec un point (ex. : 0.25). Référez-vous aux données du gestionnaire du réseau ou aux valeurs par défaut si non disponibles.

### 13. Consommations d'électricité de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle a été la consommation annuelle d'électricité du bâtiment l'année précédente (N-1) ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans espace ni séparateur de milliers. Exemple : 15000 pour 15 000 kWh.

### 14. Consommations de gaz de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle a été la consommation annuelle de gaz du bâtiment pour l'année précédente (N-1) ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans espace ni séparateur. Exemple : 25000 pour 25 000 kWh.

### 15. Consommations de fioul de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle a été la consommation annuelle de fioul du bâtiment pour l'année précédente (N-1) ?**
>
> Saisissez la quantité en litres, sous forme numérique uniquement (sans unité ni séparateur de milliers). Exemple : 2500.

### 16. Consommations sur le réseau de chaleur urbain de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle du bâtiment sur le réseau de chaleur urbain pour l'année précédente (N-1) ?**
>
> Saisissez la valeur en mégawattheures (MWh), avec un point comme séparateur décimal (exemple : 150.5).

### 17. Consommations sur le réseau de froid urbain de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de froid urbain du bâtiment pour l'année précédente (N-1) ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000.

### 18. Facteur d'émission du réseau de chaleur urbain de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de chaleur urbain pour l'année précédente (N-1) ?**
>
> Indiquez la valeur en kgCO₂e/kWh (nombre décimal, ex. 0,25). Utilisez le facteur officiel publié par le gestionnaire du réseau ou la base Carbone® de l'ADEME.

### 19. Facteur d'émission du réseau de froid urbain de l'année N-1

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de froid urbain pour l'année N-1 ?**
>
> Indiquez la valeur en kgCO₂e/kWh, avec une précision décimale (exemple : 0,25). Ce facteur correspond à l'émission moyenne du réseau de froid alimentant le bâtiment.

### 20. Consommations d'électricité de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation d'électricité du bâtiment pour l'année N-2 ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 pour 15 000 kWh.

### 21. Consommations de gaz de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de gaz du bâtiment pour l'année N-2 ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers. Exemple : 15000.

### 22. Consommations de fioul de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation de fioul du bâtiment pour l'année N-2 ?**
>
> Indiquez la quantité en litres, sous forme de nombre décimal (ex. : 2500,5).

### 23. Consommations sur le réseau de chaleur urbain de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation du bâtiment sur le réseau de chaleur urbain pour l'année N-2 ?**
>
> Indiquez la valeur en kilowattheures (kWh) ou mégawattheures (MWh), sans unité. Exemple : 1500 pour 1 500 kWh ou 1,5 pour 1,5 MWh.

### 24. Consommations sur le réseau de froid urbain de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de froid urbain du bâtiment pour l'année N-2 ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers. Exemple : 15000.

### 25. Facteur d'émission du réseau de chaleur urbain de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de chaleur urbain pour l'année N-2 ?**
>
> Saisissez la valeur officielle du réseau de chaleur en kgCO₂e/kWh (nombre décimal, ex. : 0,25). Utilisez les données de l'année précédant de deux ans l'année en cours (ex. : pour 2024, utilisez les données 2022).

### 26. Facteur d'émission du réseau de froid urbain de l'année N-2

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de froid urbain pour l'année N-2 ?**
>
> Indiquez la valeur en kgCO₂e/kWh (nombre décimal, ex. 0,123). Utilisez le facteur officiel du réseau si disponible, ou une valeur par défaut sectorielle.

### 27. Consommations d'électricité de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle d'électricité du bâtiment pour l'année N-3 ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales. Exemple : 12500.

### 28. Consommations de gaz de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle était la consommation annuelle de gaz du bâtiment il y a trois ans (année N-3) ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales. Exemple : 15000 pour 15 000 kWh.

### 29. Consommations de fioul de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de fioul du bâtiment pour l'année N-3 ?**
>
> Saisissez la quantité en litres (valeur numérique entière ou décimale, ex. : 1500 ou 1250,5).

### 30. Consommations sur le réseau de chaleur urbain de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation du bâtiment sur le réseau de chaleur urbain pour l'année N-3 ?**
>
> Saisissez la valeur en mégawattheures (MWh), avec une décimale si nécessaire. Utilisez une virgule comme séparateur. Exemple : 150,5.

### 31. Consommations sur le réseau de froid urbain de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de froid urbain pour l'année N-3 ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 ou 12500.5 si nécessaire.

### 32. Facteur d'émission du réseau de chaleur urbain de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de chaleur urbain pour l'année N-3 ?**
>
> Saisissez la valeur en kgCO₂e/MWh (nombre décimal, exemple : 0,185). Ce facteur correspond à l'émission du réseau utilisé il y a trois ans.

### 33. Facteur d'émission du réseau de froid urbain de l'année N-3

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de froid urbain pour l'année N-3 ?**
>
> Indiquez la valeur en kgCO₂e/kWh, correspondant au facteur d'émission du réseau de froid utilisé il y a trois ans. Utilisez un point comme séparateur décimal (ex. 0.15).

### 34. Consommations d'électricité de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle d'électricité du bâtiment pour l'année N-4 ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales. Exemple : 12500.

### 35. Consommations de gaz de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle était la consommation annuelle de gaz du bâtiment il y a 4 ans (année N-4) ?**
>
> Saisissez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 pour 15 000 kWh.

### 36. Consommations de fioul de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation de fioul du bâtiment pour l'année N-4 ?**
>
> Indiquez la quantité en litres sous forme numérique (sans unité ni séparateur de milliers). Exemple : 2500.

### 37. Consommations sur le réseau de chaleur urbain de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle du bâtiment sur le réseau de chaleur urbain pour l'année N-4 ?**
>
> Indiquez la valeur en kilowattheures (kWh), sans séparateur de milliers ni décimales inutiles. Exemple : 15000 pour 15 000 kWh.

### 38. Consommations sur le réseau de froid urbain de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la consommation annuelle de froid urbain pour l'année N-4 ?**
>
> Saisissez la valeur en kilowattheures (kWh). Utilisez un point comme séparateur décimal (exemple : 15000.50).

### 39. Facteur d'émission du réseau de chaleur urbain de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de chaleur urbain pour l'année N-4 ?**
>
> Indiquez la valeur en kgCO₂e/MWh (nombre décimal avec une virgule, ex. : 0,185). Cette donnée correspond au facteur d'émission du réseau de chaleur utilisé il y a 4 ans.

### 40. Facteur d'émission du réseau de froid urbain de l'année N-4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quel est le facteur d'émission du réseau de froid urbain pour l'année N-4 ?**
>
> Indiquez la valeur en kgCO₂e/kWh, sous forme numérique (exemple : 0,12). Cette donnée correspond au facteur d'émission du réseau utilisé il y a 4 ans. Consultez les données du gestionnaire de réseau ou les bilans carbone disponibles.
