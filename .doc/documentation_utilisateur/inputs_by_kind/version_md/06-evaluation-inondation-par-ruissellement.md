# Evaluation Inondation par ruissellement

> Méthode de calcul `kind_id = 6` — **34 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [Matériaux second œuvre des sols des  pièces exposées](#4-matériaux-second-œuvre-des-sols-des-pièces-exposées) | Liste de choix (2) |
| 5 | [COTATION Matériaux second oeuvre des sols des  pièces exposées](#5-cotation-matériaux-second-oeuvre-des-sols-des-pièces-exposées) | Nombre décimal (`float`) |
| 6 | [Commentaires COTATION Matériaux second oeuvre des sols des  pièces exposées](#6-commentaires-cotation-matériaux-second-oeuvre-des-sols-des-pièces-exposées) | Texte (`str`) |
| 7 | [Alerte COTATION Matériaux second oeuvre des sols des  pièces exposées](#7-alerte-cotation-matériaux-second-oeuvre-des-sols-des-pièces-exposées) | Texte (`str`) |
| 8 | [Matériaux second œuvre des murs des  pièces exposées](#8-matériaux-second-œuvre-des-murs-des-pièces-exposées) | Liste de choix (2) |
| 9 | [COTATION Matériaux second œuvre des murs des  pièces exposées](#9-cotation-matériaux-second-œuvre-des-murs-des-pièces-exposées) | Nombre décimal (`float`) |
| 10 | [Commentaires COTATION Matériaux second œuvre des murs des  pièces exposées](#10-commentaires-cotation-matériaux-second-œuvre-des-murs-des-pièces-exposées) | Texte (`str`) |
| 11 | [Alerte COTATION Matériaux second œuvre des murs des  pièces exposées](#11-alerte-cotation-matériaux-second-œuvre-des-murs-des-pièces-exposées) | Texte (`str`) |
| 12 | [Isolation thermique des murs](#12-isolation-thermique-des-murs) | Liste de choix (3) |
| 13 | [Prise en compte des crues pour l’isolation](#13-prise-en-compte-des-crues-pour-lisolation) | Liste de choix (2) |
| 14 | [COTATION Isolation](#14-cotation-isolation) | Nombre décimal (`float`) |
| 15 | [Commentaires COTATION Isolation](#15-commentaires-cotation-isolation) | Texte (`str`) |
| 16 | [Alerte COTATION Isolation](#16-alerte-cotation-isolation) | Texte (`str`) |
| 17 | [Réseau électrique en hauteur](#17-réseau-électrique-en-hauteur) | Liste de choix (2) |
| 18 | [Equipements en hauteur](#18-equipements-en-hauteur) | Liste de choix (2) |
| 19 | [COTATION Installation électrique et équipement](#19-cotation-installation-électrique-et-équipement) | Nombre décimal (`float`) |
| 20 | [Commentaires COTATION Installation électrique et équipement](#20-commentaires-cotation-installation-électrique-et-équipement) | Texte (`str`) |
| 21 | [Alerte COTATION Installation électrique et équipement](#21-alerte-cotation-installation-électrique-et-équipement) | Texte (`str`) |
| 22 | [Clapet anti-retour réseau EU](#22-clapet-anti-retour-réseau-eu) | Liste de choix (2) |
| 23 | [COTATION Clapet anti-retour réseau EU](#23-cotation-clapet-anti-retour-réseau-eu) | Nombre décimal (`float`) |
| 24 | [Commentaires COTATION Clapet anti-retour réseau EU](#24-commentaires-cotation-clapet-anti-retour-réseau-eu) | Texte (`str`) |
| 25 | [Alerte COTATION Clapet anti-retour réseau EU](#25-alerte-cotation-clapet-anti-retour-réseau-eu) | Texte (`str`) |
| 26 | [norrx1d\_plus\_2\_7](#26-norrx1d_plus_2_7) | Nombre décimal (`float`) |
| 27 | [norrx1d\_plus\_4](#27-norrx1d_plus_4) | Nombre décimal (`float`) |
| 28 | [norrrq99\_plus\_2\_7](#28-norrrq99_plus_2_7) | Nombre décimal (`float`) |
| 29 | [norrrq99\_plus\_4](#29-norrrq99_plus_4) | Nombre décimal (`float`) |
| 30 | [Bâtiment dans une cuvette](#30-bâtiment-dans-une-cuvette) | Liste de choix (2) |
| 31 | [Aménagement de la parcelle](#31-aménagement-de-la-parcelle) | Liste de choix (4) |
| 32 | [COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#32-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Nombre décimal (`float`) |
| 33 | [Commentaires COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#33-commentaires-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |
| 34 | [Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)](#34-alerte-cotation-nature-des-surfaces-environnantes-facteur-aggravant-le-ruissellement) | Texte (`str`) |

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

### 4. Matériaux second œuvre des sols des  pièces exposées

**Type** : Liste de choix

Valeurs possibles :

- Matériaux sensibles à l'eau : moquette, parquet, etc.
- Matériaux peu sensibles : Carrelage, PVC , etc

**Aide** :

> **Quels matériaux composent les sols des pièces exposées au ruissellement ?**
>
> Indiquez si les sols sont en matériaux sensibles à l'eau (ex. moquette, parquet) ou peu sensibles (ex. carrelage, PVC). Sélectionnez la réponse correspondante.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 5. COTATION Matériaux second oeuvre des sols des  pièces exposées

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 6. Commentaires COTATION Matériaux second oeuvre des sols des  pièces exposées

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 7. Alerte COTATION Matériaux second oeuvre des sols des  pièces exposées

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 8. Matériaux second œuvre des murs des  pièces exposées

**Type** : Liste de choix

Valeurs possibles :

- Matériaux sensibles à l'eau : bois, tapisserie, cloison en placo, etc.
- Matériaux peu sensibles : Carrelage, PVC , etc

**Aide** :

> **Quels matériaux composent le second œuvre des murs des pièces exposées au ruissellement ?**
>
> Précisez si les matériaux sont sensibles à l'eau (ex. bois, placo, tapisserie) ou peu sensibles (ex. carrelage, PVC, peinture hydrofuge). Choisissez la catégorie adaptée.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 9. COTATION Matériaux second œuvre des murs des  pièces exposées

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 10. Commentaires COTATION Matériaux second œuvre des murs des  pièces exposées

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 11. Alerte COTATION Matériaux second œuvre des murs des  pièces exposées

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 12. Isolation thermique des murs

**Type** : Liste de choix

Valeurs possibles :

- ITE
- ITI
- Aucune

**Aide** :

> **Quel type d'isolation thermique est présent sur les murs du bâtiment ?**
>
> Indiquez si l'isolation est de type ITE (Isolation Thermique par l'Extérieur), ITI (Isolation Thermique par l'Intérieur) ou si aucune isolation n'est présente.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 13. Prise en compte des crues pour l’isolation

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **L'isolation des murs a-t-elle été conçue ou adaptée pour résister aux inondations par ruissellement ?**
>
> Répondre "Oui" si l'isolation utilise des matériaux résistants à l'eau ou une mise en œuvre spécifique pour limiter les dégâts en cas de crue. Répondre "Non" dans le cas contraire.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 14. COTATION Isolation

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 15. Commentaires COTATION Isolation

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 16. Alerte COTATION Isolation

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 17. Réseau électrique en hauteur

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le réseau électrique du bâtiment est-il installé en hauteur (au-dessus du niveau potentiel d'eau en cas d'inondation) ?**
>
> Répondre "OUI" si le réseau est positionné hors d'atteinte des eaux de ruissellement, "NON" sinon.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 18. Equipements en hauteur

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Les équipements sensibles (serveurs, tableaux électriques, machines, etc.) sont-ils installés en hauteur, hors d'atteinte des eaux de ruissellement ?**
>
> Répondre "OUI" si les équipements sont surélevés ou situés à un niveau non exposé aux inondations par ruissellement.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 19. COTATION Installation électrique et équipement

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 20. Commentaires COTATION Installation électrique et équipement

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 21. Alerte COTATION Installation électrique et équipement

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 22. Clapet anti-retour réseau EU

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le réseau d'eaux usées (EU) du bâtiment est-il équipé d'un clapet anti-retour ?**
>
> Répondre "OUI" si un clapet anti-retour est installé pour empêcher les remontées d'eau par le réseau d'eaux usées. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 23. COTATION Clapet anti-retour réseau EU

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 24. Commentaires COTATION Clapet anti-retour réseau EU

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 25. Alerte COTATION Clapet anti-retour réseau EU

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 26. norrx1d_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

> **Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.**

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 27. norrx1d_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la nature des surfaces environnantes du site ?**
>
> Indiquez si les surfaces autour du bâtiment sont majoritairement imperméables (bitume, béton) ou perméables (végétation, terre). Valeurs possibles : "Imperméables", "Perméables" ou "Mixte".

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 28. norrrq99_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la nature des surfaces environnantes du bâtiment (dans un rayon de 50 mètres) ?**
>
> Précisez si les surfaces sont majoritairement imperméables (bitume, béton), semi-perméables (gravier, pavés) ou perméables (végétation, terre). Indiquez le type dominant.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 29. norrrq99_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

> **Valeur de l'indice norrrq99 pour un scénario de réchauffement de +4 °C ?**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)
- Exposition

### 30. Bâtiment dans une cuvette

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment est-il situé dans une cuvette ou une zone topographiquement basse ?**
>
> Répondre "OUI" si le bâtiment se trouve dans une dépression naturelle ou artificielle favorisant l'accumulation d'eau par ruissellement. Répondre "NON" dans le cas contraire.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 31. Aménagement de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Artificialisée foncée
- Artificialisée claire
- Végétalisée
- Mixte

**Aide** :

> **Quel est le type d'aménagement dominant de la parcelle où se situe le bâtiment ?**
>
> Choisir parmi les options proposées : "Artificialisée foncée" (ex. bitume, béton), "Artificialisée claire" (ex. gravier, dalles perméables), "Végétalisée" (ex. pelouse, jardin) ou "Mixte" si plusieurs types coexistent.

Indicateurs concernés :

- Matériaux second oeuvre des sols des pièces exposées
- Matériaux second œuvre des murs des pièces exposées
- Isolation
- Installation électrique et équipement
- Clapet anti-retour réseau EU
- Nature des surfaces environnantes (facteur aggravant le ruissellement)

### 32. COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Nombre décimal (`float`)

**Aide** : *non renseignée.*

### 33. Commentaires COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 34. Alerte COTATION Nature des surfaces environnantes (facteur aggravant le ruissellement)

**Type** : Texte (`str`)

**Aide** : *non renseignée.*
