# Evaluation Fortes pluies

> Méthode de calcul `kind_id = 4` — **19 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Type de toiture](#4-type-de-toiture) | Liste de choix (3) |
| 5 | [Travaux d'étanchéité de la toiture](#5-travaux-détanchéité-de-la-toiture) | Liste de choix (2) |
| 6 | [Présence de noues sur toiture](#6-présence-de-noues-sur-toiture) | Liste de choix (2) |
| 7 | [Présence de chéneaux entre deux éléments de toit](#7-présence-de-chéneaux-entre-deux-éléments-de-toit) | Liste de choix (2) |
| 8 | [COTATION Toiture](#8-cotation-toiture) | Nombre décimal (`float`) |
| 9 | [Commentaire COTATION Toiture](#9-commentaire-cotation-toiture) | Texte (`str`) |
| 10 | [Alerte COTATION Toiture](#10-alerte-cotation-toiture) | Texte (`str`) |
| 11 | [Points singuliers en toiture hors vitrages horizontaux (Chien assis/lucarnes/cheminées/conduits)](#11-points-singuliers-en-toiture-hors-vitrages-horizontaux-chien-assislucarnescheminéesconduits) | Liste de choix (2) |
| 12 | [Présence de vitrages horizontaux](#12-présence-de-vitrages-horizontaux) | Liste de choix (4) |
| 13 | [COTATION Points singuliers en toiture](#13-cotation-points-singuliers-en-toiture) | Nombre décimal (`float`) |
| 14 | [Commentaire COTATION Points singuliers en toiture](#14-commentaire-cotation-points-singuliers-en-toiture) | Texte (`str`) |
| 15 | [Alerte COTATION Points singuliers en toiture](#15-alerte-cotation-points-singuliers-en-toiture) | Texte (`str`) |
| 16 | [norrx1d\_plus\_2\_7](#16-norrx1d_plus_2_7) | Nombre décimal (`float`) |
| 17 | [norrx1d\_plus\_4](#17-norrx1d_plus_4) | Nombre décimal (`float`) |
| 18 | [norrrq99\_plus\_2\_7](#18-norrrq99_plus_2_7) | Nombre décimal (`float`) |
| 19 | [norrrq99\_plus\_4](#19-norrrq99_plus_4) | Nombre décimal (`float`) |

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

### 4. Type de toiture

**Type** : Liste de choix

Valeurs possibles :

- Toiture terrasse
- Combles perdus
- Combles aménagés

**Aide** :

> **Quel est le type de toiture du bâtiment ?**
>
> Indiquer si la toiture est une toiture terrasse, des combles perdus ou des combles aménagés. Choisir parmi les options proposées.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 5. Travaux d'étanchéité de la toiture

**Type** : Liste de choix

Valeurs possibles :

- \<15 ans
- \> 15 ans

**Aide** :

> **Quand les derniers travaux d'étanchéité de la toiture ont-ils été réalisés ?**
>
> Indiquez si les travaux datent de moins de 15 ans ("<15 ans") ou de 15 ans et plus ("> 15 ans")

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 6. Présence de noues sur toiture

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **La toiture est-elle équipée de noues (dispositifs de rétention ou d'évacuation des eaux pluviales) ?**
>
> Répondre "OUI" si des noues sont présentes sur la toiture, "NON" dans le cas contraire.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 7. Présence de chéneaux entre deux éléments de toit

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des chéneaux sont-ils présents entre deux éléments de toit (ex. entre deux versants) ?**
>
> Répondre "Oui" si des chéneaux sont installés pour recueillir et évacuer les eaux pluviales, sinon "Non".

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 8. COTATION Toiture

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 9. Commentaire COTATION Toiture

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 10. Alerte COTATION Toiture

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 11. Points singuliers en toiture hors vitrages horizontaux (Chien assis/lucarnes/cheminées/conduits)

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment comporte-t-il des points singuliers en toiture hors vitrages horizontaux (chien assis, lucarnes, cheminées, conduits, etc.) ?**
>
> Répondre "Oui" ou "Non" selon la présence de ces éléments.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 12. Présence de vitrages horizontaux

**Type** : Liste de choix

Valeurs possibles :

- Grande verrière
- Chassis de toit sur locaux d'usage
- Chassis de toit sur locaux de circulation
- Aucun

**Aide** :

> **Quels types de vitrages horizontaux sont présents sur la toiture du bâtiment ?**
>
> Sélectionnez la réponse parmi : Grande verrière, Châssis de toit sur locaux d'usage, Châssis de toit sur locaux de circulation, ou Aucun si aucun vitrage horizontal n'est présent.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 13. COTATION Points singuliers en toiture

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 14. Commentaire COTATION Points singuliers en toiture

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 15. Alerte COTATION Points singuliers en toiture

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 16. norrx1d_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

> **Valeur maximale quotidienne de précipitations (RX1day) - Scénario +2,7 °C**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 17. norrx1d_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Valeur maximale quotidienne de précipitations (RX1day) - Scénario +4 °C**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 18. norrrq99_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition

### 19. norrrq99_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Valeur du quantile 99 des précipitations quotidiennes (RR99) pour un scénario de réchauffement de +4 °C ?**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Toiture
- Points singuliers en toiture
- Exposition
