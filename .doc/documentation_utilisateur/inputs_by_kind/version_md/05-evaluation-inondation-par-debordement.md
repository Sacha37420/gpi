# Evaluation Inondation par débordement

> Méthode de calcul `kind_id = 5` — **41 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Exposition\_inondation\_ppri](#4-exposition_inondation_ppri) | Liste de choix (4) |
| 5 | [Exposition\_inondation\_remonte\_de\_nappes](#5-exposition_inondation_remonte_de_nappes) | Liste de choix (3) |
| 6 | [Présence d’une zone refuge pour les inondations](#6-présence-dune-zone-refuge-pour-les-inondations) | Liste de choix (2) |
| 7 | [Aménagement de la zone refuge](#7-aménagement-de-la-zone-refuge) | Liste de choix (2) |
| 8 | [Positionnement de la zone refuge](#8-positionnement-de-la-zone-refuge) | Liste de choix (2) |
| 9 | [Plain-pied](#9-plain-pied) | Liste de choix (2) |
| 10 | [COTATION Zone refuge](#10-cotation-zone-refuge) | Nombre décimal (`float`) |
| 11 | [Commentaires COTATION Zone refuge](#11-commentaires-cotation-zone-refuge) | Texte (`str`) |
| 12 | [Alerte COTATION Zone refuge](#12-alerte-cotation-zone-refuge) | Texte (`str`) |
| 13 | [Niveau le plus bas abritant des équipements](#13-niveau-le-plus-bas-abritant-des-équipements) | Liste de choix (3) |
| 14 | [Niveau le plus bas abritant des activités](#14-niveau-le-plus-bas-abritant-des-activités) | Liste de choix (3) |
| 15 | [COTATION Niveau abritant des activités et équipements](#15-cotation-niveau-abritant-des-activités-et-équipements) | Nombre décimal (`float`) |
| 16 | [Commentaires COTATION Niveau abritant des activités et équipements](#16-commentaires-cotation-niveau-abritant-des-activités-et-équipements) | Texte (`str`) |
| 17 | [Alerte COTATION Niveau abritant des activités et équipements](#17-alerte-cotation-niveau-abritant-des-activités-et-équipements) | Texte (`str`) |
| 18 | [Réseaux électriques séparés par hauteur d'eau](#18-réseaux-électriques-séparés-par-hauteur-deau) | Liste de choix (1) |
| 19 | [COTATION Installation électrique](#19-cotation-installation-électrique) | Nombre décimal (`float`) |
| 20 | [Commentaires COTATION Installation électrique](#20-commentaires-cotation-installation-électrique) | Texte (`str`) |
| 21 | [Alerte COTATION Installation électrique](#21-alerte-cotation-installation-électrique) | Texte (`str`) |
| 22 | [Les façades sont des façades rideaux](#22-les-façades-sont-des-façades-rideaux) | Liste de choix (2) |
| 23 | [Présence de portes-fenêtres en Rez-de-chaussée](#23-présence-de-portes-fenêtres-en-rez-de-chaussée) | Liste de choix (2) |
| 24 | [Rez-de-chaussée surélevé, ou absence de menuiserie au niveau du sol](#24-rez-de-chaussée-surélevé-ou-absence-de-menuiserie-au-niveau-du-sol) | Liste de choix (2) |
| 25 | [COTATION Menuiseries (portes et fenêtres) du RDC ](#25-cotation-menuiseries-portes-et-fenêtres-du-rdc) | Nombre décimal (`float`) |
| 26 | [Commentaires COTATION Menuiseries (portes et fenêtres) du RDC ](#26-commentaires-cotation-menuiseries-portes-et-fenêtres-du-rdc) | Texte (`str`) |
| 27 | [Alerte COTATION Menuiseries (portes et fenêtres) du RDC ](#27-alerte-cotation-menuiseries-portes-et-fenêtres-du-rdc) | Texte (`str`) |
| 28 | [Rez-de-chaussée surélevé, ou absence de menuiserie au niveau du sol](#28-rez-de-chaussée-surélevé-ou-absence-de-menuiserie-au-niveau-du-sol) | Liste de choix (2) |
| 29 | [Entrave à l'entrée de l'eau prévue](#29-entrave-à-lentrée-de-leau-prévue) | Liste de choix (3) |
| 30 | [COTATION Entrave à l'entrée de l'eau](#30-cotation-entrave-à-lentrée-de-leau) | Nombre décimal (`float`) |
| 31 | [Commentaires COTATION Entrave à l'entrée de l'eau](#31-commentaires-cotation-entrave-à-lentrée-de-leau) | Texte (`str`) |
| 32 | [Alerte COTATION Entrave à l'entrée de l'eau](#32-alerte-cotation-entrave-à-lentrée-de-leau) | Texte (`str`) |
| 33 | [Clapet anti-retour réseau EU](#33-clapet-anti-retour-réseau-eu) | Liste de choix (2) |
| 34 | [COTATION Clapet anti-retour réseau EU](#34-cotation-clapet-anti-retour-réseau-eu) | Nombre décimal (`float`) |
| 35 | [Commentaires COTATION Clapet anti-retour réseau EU](#35-commentaires-cotation-clapet-anti-retour-réseau-eu) | Texte (`str`) |
| 36 | [Alerte COTATION Clapet anti-retour réseau EU](#36-alerte-cotation-clapet-anti-retour-réseau-eu) | Texte (`str`) |
| 37 | [Bâtiment dans une cuvette](#37-bâtiment-dans-une-cuvette) | Liste de choix (2) |
| 38 | [Aménagement de la parcelle](#38-aménagement-de-la-parcelle) | Liste de choix (4) |
| 39 | [COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#39-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Nombre décimal (`float`) |
| 40 | [Commentaires COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#40-commentaires-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |
| 41 | [Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#41-alerte-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |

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

### 4. Exposition_inondation_ppri

**Type** : Liste de choix

Valeurs possibles :

- Hors du zonage
- Risque Faible
- Risque Moyen
- Risque Fort

**Aide** :

> **Le site est-il situé dans une zone couverte par un PPRI (Plan de Prévention du Risque Inondation) ?**
>
> Indiquez le niveau d'exposition du site selon le PPRI : Hors du zonage, Risque Faible, Risque Moyen ou Risque Fort.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 5. Exposition_inondation_remonte_de_nappes

**Type** : Liste de choix

Valeurs possibles :

- Pas de débordement de nappe ni d'inondation de cave
- Zones potentiellement sujettes aux débordements de nappe
- Zones potentiellement sujettes aux inondations de cave

**Aide** :

> **Le site est-il exposé à des remontées de nappe ou à des inondations de cave ?**
>
> Préciser si le site est sans risque, potentiellement sujet aux débordements de nappe ou aux inondations de cave. Choisir parmi les valeurs proposées : "Pas de débordement de nappe ni d'inondation de cave", "Zones potentiellement sujettes aux débordements de nappe" ou "Zones potentiellement sujettes aux inondations de cave".

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 6. Présence d’une zone refuge pour les inondations

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment dispose-t-il d'une zone refuge en cas d'inondation par débordement ?**
>
> Répondre "Oui" si une zone refuge est identifiée et accessible, "Non" dans le cas contraire.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 7. Aménagement de la zone refuge

**Type** : Liste de choix

Valeurs possibles :

- Présence d’ouverture ou Menuiseries permettant l'accès des secours
- Autre

**Aide** :

> **La zone refuge dispose-t-elle d’ouvertures ou de menuiseries permettant l’accès des secours ?**
>
> Indiquez si la zone refuge est équipée d’ouvertures ou de menuiseries adaptées pour l’intervention des secours. Valeurs possibles : "Présence d’ouverture ou Menuiseries permettant l'accès des secours" ou "Autre".

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 8. Positionnement de la zone refuge

**Type** : Liste de choix

Valeurs possibles :

- Au-dessus des plus hautes eaux connues
- Autre

**Aide** :

> **La zone refuge est-elle située au-dessus des plus hautes eaux connues ?**
>
> Indiquer si la zone refuge est positionnée au-dessus des niveaux de crue historique ou de référence. Valeurs possibles : "Au-dessus des plus hautes eaux connues" ou "Autre".

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 9. Plain-pied

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment est-il de plain-pied (sans étage) ?**
>
> Répondre "OUI" si le bâtiment est entièrement de plain-pied, "NON" s'il comporte un ou plusieurs étages.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 10. COTATION Zone refuge

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 11. Commentaires COTATION Zone refuge

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 12. Alerte COTATION Zone refuge

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 13. Niveau le plus bas abritant des équipements

**Type** : Liste de choix

Valeurs possibles :

- Sous-sol
- Rez-de-chaussée
- Au-dessus du premier étage

**Aide** :

> **Quel est le niveau le plus bas du bâtiment abritant des équipements sensibles ou critiques ?**
>
> Indiquez si ce niveau est en sous-sol, au rez-de-chaussée ou au-dessus du premier étage.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 14. Niveau le plus bas abritant des activités

**Type** : Liste de choix

Valeurs possibles :

- Sous-sol
- Rez-de-chaussée
- Au-dessus du premier étage

**Aide** :

> **Quel est le niveau le plus bas du bâtiment abritant des activités (bureaux, commerces, ateliers, etc.) ?**
>
> Indiquez si ce niveau est en sous-sol, au rez-de-chaussée ou au-dessus du premier étage.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 15. COTATION Niveau abritant des activités et équipements

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 16. Commentaires COTATION Niveau abritant des activités et équipements

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 17. Alerte COTATION Niveau abritant des activités et équipements

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 18. Réseaux électriques séparés par hauteur d'eau

**Type** : Liste de choix

Valeurs possibles :

- Installations et réseaux électriques uniques

**Aide** :

> **Les réseaux électriques du bâtiment sont-ils séparés par des hauteurs d'eau pour éviter une submersion simultanée ?**
>
> Précisez si les installations électriques sont réparties à des niveaux différents (ex. : tableau principal et secondaire à des hauteurs distinctes). Répondez par "OUI" ou "NON".

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 19. COTATION Installation électrique

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 20. Commentaires COTATION Installation électrique

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 21. Alerte COTATION Installation électrique

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 22. Les façades sont des façades rideaux

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment comporte-t-il des façades rideaux (parois vitrées continues sans structure porteuse apparente) en Rez-de-chaussée ?**
>
> Répondre "OUI" si au moins une façade du Rez-de-chaussée est une façade rideau, "NON" sinon.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 23. Présence de portes-fenêtres en Rez-de-chaussée

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment comporte-t-il des portes-fenêtres au niveau du Rez-de-chaussée ?**
>
> Répondre "OUI" si des portes-fenêtres sont présentes, "NON" dans le cas contraire.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 24. Rez-de-chaussée surélevé, ou absence de menuiserie au niveau du sol

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le rez-de-chaussée du bâtiment est-il surélevé ou ne comporte-t-il aucune menuiserie (porte ou fenêtre) au niveau du sol ?**
>
> Répondre "OUI" si le rez-de-chaussée est surélevé (ex. : sur pilotis, remblai) ou s'il n'y a aucune ouverture au niveau du sol. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 25. COTATION Menuiseries (portes et fenêtres) du RDC 

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 26. Commentaires COTATION Menuiseries (portes et fenêtres) du RDC 

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 27. Alerte COTATION Menuiseries (portes et fenêtres) du RDC 

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 28. Rez-de-chaussée surélevé, ou absence de menuiserie au niveau du sol

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment dispose-t-il d'un rez-de-chaussée surélevé ou d'une absence de menuiserie (portes, fenêtres) au niveau du sol ?**
>
> Répondre "OUI" si le rez-de-chaussée est surélevé par rapport au niveau du sol ou s'il n'y a aucune ouverture au niveau du sol. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 29. Entrave à l'entrée de l'eau prévue

**Type** : Liste de choix

Valeurs possibles :

- Aucune
- Batardeaux
- Possibilité de se fournir de sacs de sable

**Aide** :

> **Quelle mesure est prévue pour entraver l'entrée de l'eau dans le bâtiment ?**
>
> Sélectionner l'option correspondant à la mesure en place ou prévue : "Aucune" si aucune mesure n'est mise en œuvre, "Batardeaux" si des batardeaux sont installés, ou "Possibilité de se fournir de sacs de sable" si cette solution est accessible.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 30. COTATION Entrave à l'entrée de l'eau

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 31. Commentaires COTATION Entrave à l'entrée de l'eau

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 32. Alerte COTATION Entrave à l'entrée de l'eau

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 33. Clapet anti-retour réseau EU

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le réseau d'eaux usées (EU) du bâtiment est-il équipé d'un clapet anti-retour ?**
>
> Répondre "OUI" si un clapet anti-retour est installé pour empêcher les remontées d'eau en cas d'inondation. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 34. COTATION Clapet anti-retour réseau EU

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 35. Commentaires COTATION Clapet anti-retour réseau EU

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 36. Alerte COTATION Clapet anti-retour réseau EU

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 37. Bâtiment dans une cuvette

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment est-il situé dans une cuvette ou une zone topographiquement basse ?**
>
> Répondre "OUI" si le bâtiment se trouve dans une dépression naturelle ou artificielle favorisant l'accumulation des eaux, "NON" sinon.

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 38. Aménagement de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Artificialisée foncée
- Artificialisée claire
- Végétalisée
- Mixte

**Aide** :

> **Quel est le type d'aménagement dominant de la parcelle où se situe le bâtiment ?**
>
> Préciser si la parcelle est majoritairement : Artificialisée foncée (ex. bitume, béton), Artificialisée claire (ex. gravier, dalles perméables), Végétalisée (ex. pelouse, jardin) ou Mixte (combinaison des types précédents).

Indicateurs concernés :

- Zone refuge
- Niveau abritant des activités et équipements
- Installation électrique
- Menuiseries (portes et fenêtres) du RDC
- Entrave à l'entrée de l'eau
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 39. COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 40. Commentaires COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 41. Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*
