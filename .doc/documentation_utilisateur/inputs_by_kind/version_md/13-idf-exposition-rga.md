# IDF Exposition RGA

> Méthode de calcul `kind_id = 13` — **8 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Zone de risque RGA](#4-zone-de-risque-rga) | Liste de choix (4) |
| 5 | [exposition\_rga\_surcout\_rcp\_45](#5-exposition_rga_surcout_rcp_45) | Liste de choix (5) |
| 6 | [exposition\_rga\_surcout\_rcp\_85](#6-exposition_rga_surcout_rcp_85) | Liste de choix (5) |
| 7 | [norswi\_plus\_2\_7](#7-norswi_plus_2_7) | Nombre décimal (`float`) |
| 8 | [norswi\_plus\_4](#8-norswi_plus_4) | Nombre décimal (`float`) |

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

### 4. Zone de risque RGA

**Type** : Liste de choix

Valeurs possibles :

- Hors du zonage
- Risque Faible
- Risque Moyen
- Risque Fort

**Aide** :

Classification réglementaire du risque de retrait-gonflement des argiles selon le zonage officiel :

- **Hors du zonage** : Parcelle non concernée par l'aléa RGA
- **Risque Faible** : Zone d'exposition faible (ancienne zone verte)
- **Risque Moyen** : Zone d'exposition moyenne (ancienne zone jaune)
- **Risque Fort** : Zone d'exposition forte (ancienne zone rouge), **obligation d'étude de sol G2 pour les constructions neuves**

Consultez le site georisques.gouv.fr pour vérifier le zonage de votre parcelle.

### 5. exposition_rga_surcout_rcp_45

**Type** : Liste de choix

Valeurs possibles :

- 0% - 25%
- 25% - 50%
- 50% - 100%
- 100% - 200%
- \> 200%

**Aide** : *non renseignée.*

### 6. exposition_rga_surcout_rcp_85

**Type** : Liste de choix

Valeurs possibles :

- 0% - 25%
- 25% - 50%
- 50% - 100%
- 100% - 200%
- \> 200%

**Aide** : *non renseignée.*

### 7. norswi_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 8. norswi_plus_4

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*
