# Evaluation RGA

> Méthode de calcul `kind_id = 7` — **38 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id Site](#1-id-site) | Texte (`str`) |
| 2 | [Id Batiment](#2-id-batiment) | Texte (`str`) |
| 3 | [Id Section](#3-id-section) | Texte (`str`) |
| 4 | [\_latitude\_](#4-_latitude_) | Nombre décimal (`float`) |
| 5 | [\_longitude\_](#5-_longitude_) | Nombre décimal (`float`) |
| 6 | [Année de construction (ou dernière rénovation majeure)](#6-année-de-construction-ou-dernière-rénovation-majeure) | Nombre décimal (`float`) |
| 7 | [nombre d'étages](#7-nombre-détages) | Nombre décimal (`float`) |
| 8 | [ERP](#8-erp) | Liste de choix (2) |
| 9 | [catégorie d'erp](#9-catégorie-derp) | Liste de choix (5) |
| 10 | [Présence de fissures](#10-présence-de-fissures) | Liste de choix (2) |
| 11 | [Végétation (RGA)](#11-végétation-rga) | Liste de choix (4) |
| 12 | [Cotation Végétation (RGA)](#12-cotation-végétation-rga) | Nombre décimal (`float`) |
| 13 | [Commentaires Cotation Végétation (RGA)](#13-commentaires-cotation-végétation-rga) | Texte (`str`) |
| 14 | [Alerte Cotation Végétation (RGA)](#14-alerte-cotation-végétation-rga) | Texte (`str`) |
| 15 | [Fondations](#15-fondations) | Liste de choix (4) |
| 16 | [Respect des normes parasismiques](#16-respect-des-normes-parasismiques) | Liste de choix (2) |
| 17 | [Etude de sol](#17-etude-de-sol) | Liste de choix (2) |
| 18 | [Cotation Fondations](#18-cotation-fondations) | Nombre décimal (`float`) |
| 19 | [Commentaires Cotation Fondations](#19-commentaires-cotation-fondations) | Texte (`str`) |
| 20 | [Alerte Cotation Fondations](#20-alerte-cotation-fondations) | Texte (`str`) |
| 21 | [Sous-sol (RGA)](#21-sous-sol-rga) | Liste de choix (3) |
| 22 | [Cotation Forme architecturale (RGA)](#22-cotation-forme-architecturale-rga) | Nombre décimal (`float`) |
| 23 | [Commentaires Cotation Forme architecturale (RGA)](#23-commentaires-cotation-forme-architecturale-rga) | Texte (`str`) |
| 24 | [Alerte Cotation Forme architecturale (RGA)](#24-alerte-cotation-forme-architecturale-rga) | Texte (`str`) |
| 25 | [Pente de la parcelle](#25-pente-de-la-parcelle) | Liste de choix (2) |
| 26 | [Perméabilité des pourtours](#26-perméabilité-des-pourtours) | Liste de choix (2) |
| 27 | [Cotation Eaux pluviales à la parcelle (RGA)](#27-cotation-eaux-pluviales-à-la-parcelle-rga) | Nombre décimal (`float`) |
| 28 | [Commentaires Cotation Eaux pluviales à la parcelle (RGA)](#28-commentaires-cotation-eaux-pluviales-à-la-parcelle-rga) | Texte (`str`) |
| 29 | [Alerte Cotation Eaux pluviales à la parcelle (RGA)](#29-alerte-cotation-eaux-pluviales-à-la-parcelle-rga) | Texte (`str`) |
| 30 | [Evacuation des eaux pluviales (RGA)](#30-evacuation-des-eaux-pluviales-rga) | Liste de choix (3) |
| 31 | [Cotation Evacuation des eaux pluviales (RGA)](#31-cotation-evacuation-des-eaux-pluviales-rga) | Nombre décimal (`float`) |
| 32 | [Commentaires Cotation Evacuation des eaux pluviales (RGA)](#32-commentaires-cotation-evacuation-des-eaux-pluviales-rga) | Texte (`str`) |
| 33 | [Alerte Cotation Evacuation des eaux pluviales (RGA)](#33-alerte-cotation-evacuation-des-eaux-pluviales-rga) | Texte (`str`) |
| 34 | [Zone de risque RGA](#34-zone-de-risque-rga) | Liste de choix (4) |
| 35 | [exposition\_rga\_surcout\_rcp\_45](#35-exposition_rga_surcout_rcp_45) | Liste de choix (5) |
| 36 | [exposition\_rga\_surcout\_rcp\_85](#36-exposition_rga_surcout_rcp_85) | Liste de choix (5) |
| 37 | [norswi\_plus\_2\_7](#37-norswi_plus_2_7) | Nombre décimal (`float`) |
| 38 | [norswi\_plus\_4](#38-norswi_plus_4) | Nombre décimal (`float`) |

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

### 4. _latitude_

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la latitude du bâtiment ?**
>
> Saisissez la latitude en degrés décimaux (ex. 48.8566). Cette donnée peut être obtenue via la BDNB, un DPE, ou des outils comme l'API Adresse.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 5. _longitude_

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la longitude du bâtiment ?**
>
> Saisissez la coordonnée géographique en degrés décimaux (ex. 4,8356). Utilisez une source fiable comme la BDNB, le DPE, ou l'API Adresse si nécessaire.

### 6. Année de construction (ou dernière rénovation majeure)

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est l'année de construction du bâtiment ou de sa dernière rénovation majeure ?**
>
> Indiquez l'année sous forme numérique (ex. 1985). Si inconnue, utilisez les données disponibles (BDNB, DPE, etc.).

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 7. nombre d'étages

**Type** : Nombre décimal (`float`)

**Aide** :

> **Combien d'étages le bâtiment comporte-t-il ?**
>
> Indiquez le nombre total d'étages (hors sous-sol et combles non aménagés). Valeur numérique entière ou décimale (ex. 2 ou 3.5).

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 8. ERP

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment est-il un Établissement Recevant du Public (ERP) ?**
>
> Répondre "OUI" si le bâtiment est classé ERP, "NON" sinon.

### 9. catégorie d'erp

**Type** : Liste de choix

Valeurs possibles :

- 1
- 2
- 3
- 4
- 5

**Aide** :

> **Quelle est la catégorie de l'Établissement Recevant du Public (ERP) ?**
>
> Indiquez la catégorie de l'ERP en saisissant un chiffre parmi : 1, 2, 3, 4 ou 5, selon la classification officielle des ERP.

### 10. Présence de fissures

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment présente-t-il des fissures visibles ?**
>
> Répondre "OUI" si des fissures sont observées sur les murs ou les structures, "NON" dans le cas contraire.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 11. Végétation (RGA)

**Type** : Liste de choix

Valeurs possibles :

- Arbres plantés très proches du bâtiment d \< h
- Arbres plantés proches du bâtiment h \< d \< 1,5h
- Arbres plantés à une distance suffisante d \> 1.5h
- Pas d'arbre

**Aide** :

> **Quelle est la distance des arbres par rapport au bâtiment, comparée à leur hauteur (h) ?**
>
> Sélectionnez l'option correspondant à la situation du bâtiment :
> - Arbres plantés très proches du bâtiment (d < h)
> - Arbres plantés proches du bâtiment (h < d < 1,5h)
> - Arbres plantés à une distance suffisante (d > 1,5h)
> - Pas d'arbre

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 12. Cotation Végétation (RGA)

**Type** : Nombre décimal (`float`)

**Aide** :

Saisissez une valeur numérique décimale représentant l'évaluation du risque lié à la végétation.

Plus la valeur est élevée, plus le risque est important.

### 13. Commentaires Cotation Végétation (RGA)

**Type** : Texte (`str`)

**Aide** :

Champ de texte libre pour ajouter des précisions sur l'évaluation :

- Essences d'arbres présentes
- État sanitaire de la végétation
- Observations particulières
- Recommandations

### 14. Alerte Cotation Végétation (RGA)

**Type** : Texte (`str`)

**Aide** :

Message d'alerte pour signaler un risque important nécessitant :

- Une attention particulière
- Des mesures correctives
- Un suivi spécifique

### 15. Fondations

**Type** : Liste de choix

Valeurs possibles :

- Pas de fondation
- Fondations superficielles (semelles, plots, longrines)
- Fondations profondes
- Fondations spéciales

**Aide** :

> **Quel est le type de fondations du bâtiment ?**
>
> Sélectionnez parmi les options proposées : "Pas de fondation", "Fondations superficielles (semelles, plots, longrines)", "Fondations profondes" ou "Fondations spéciales".

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 16. Respect des normes parasismiques

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le bâtiment respecte-t-il les normes parasismiques en vigueur ?**
>
> Répondez "Oui" si le bâtiment respecte les normes parasismiques applicables, sinon "Non".

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 17. Etude de sol

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Une étude géotechnique du sol a-t-elle été réalisée ?**
>
> Répondez "Oui" si une étude de sol (G1/G2 ou équivalent) a été effectuée pour adapter les fondations aux caractéristiques du terrain argileux. Sinon, répondez "Non".

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 18. Cotation Fondations

**Type** : Nombre décimal (`float`)

**Aide** :

Valeur numérique décimale évaluant le risque lié au type de fondations et à leur adaptation au terrain.

Une fondation inadaptée augmente la vulnérabilité au RGA.

### 19. Commentaires Cotation Fondations

**Type** : Texte (`str`)

**Aide** :

Champ texte pour préciser :

- État des fondations
- Présence de fissures
- Adaptations techniques
- Résultats d'études géotechniques

### 20. Alerte Cotation Fondations

**Type** : Texte (`str`)

**Aide** :

Message d'alerte pour signaler :

- Une inadéquation des fondations
- Des désordres détectés
- La nécessité d'une expertise complémentaire

### 21. Sous-sol (RGA)

**Type** : Liste de choix

Valeurs possibles :

- Présence de sous-sol partiel (y compris vide sanitaire)
- Aucun sous-sol
- Sous-sol complet

**Aide** :

> **Le bâtiment possède-t-il un sous-sol ?**
>
> Indiquez si le bâtiment a un sous-sol partiel (y compris vide sanitaire), aucun sous-sol, ou un sous-sol complet. Valeurs possibles : Présence de sous-sol partiel (y compris vide sanitaire), Aucun sous-sol ou Sous-sol complet.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 22. Cotation Forme architecturale (RGA)

**Type** : Nombre décimal (`float`)

**Aide** :

Valeur numérique évaluant l'impact de la forme du bâtiment sur sa vulnérabilité au RGA.

Les formes simples et compactes sont moins sensibles aux mouvements différentiels.

### 23. Commentaires Cotation Forme architecturale (RGA)

**Type** : Texte (`str`)

**Aide** :

Champ texte pour décrire la forme du bâtiment :

- Plan en L, T, U
- Extensions
- Décrochements de niveaux
- Joints de dilatation

### 24. Alerte Cotation Forme architecturale (RGA)

**Type** : Texte (`str`)

**Aide** :

Message d'alerte si la forme architecturale présente des facteurs aggravants :

- Forme complexe
- Absence de joints de fractionnement
- Décrochements importants

### 25. Pente de la parcelle

**Type** : Liste de choix

Valeurs possibles :

- Faible pente
- Forte pente

**Aide** :

> **Quelle est la pente du terrain de la parcelle ?**
>
> Indiquez si la parcelle présente une faible pente (terrain relativement plat, écoulement naturel limité) ou une forte pente (terrain en pente significative, favorisant un écoulement rapide et un risque d'érosion).

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 26. Perméabilité des pourtours

**Type** : Liste de choix

Valeurs possibles :

- Perméables
- Imperméables

**Aide** :

> **Les surfaces autour du bâtiment sont-elles majoritairement perméables ou imperméables ?**
>
> Indiquez si les pourtours du bâtiment sont principalement constitués de surfaces perméables (terre végétale, graviers, dalles alvéolées, etc.) ou imperméables (béton, bitume, etc.). Répondez "Perméables" ou "Imperméables".

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 27. Cotation Eaux pluviales à la parcelle (RGA)

**Type** : Nombre décimal (`float`)

**Aide** :

Valeur numérique évaluant la gestion globale des eaux pluviales sur la parcelle.

Considère la pente, la perméabilité et les aménagements existants.

### 28. Commentaires Cotation Eaux pluviales à la parcelle (RGA)

**Type** : Texte (`str`)

**Aide** :

Champ texte pour décrire les aménagements :

- Noues
- Zones de rétention
- Drainages périphériques
- Zones d'accumulation observées

### 29. Alerte Cotation Eaux pluviales à la parcelle (RGA)

**Type** : Texte (`str`)

**Aide** :

Message d'alerte signalant :

- Problèmes d'évacuation
- Stagnations d'eau
- Zones imperméabilisées problématiques
- Interventions nécessaires

### 30. Evacuation des eaux pluviales (RGA)

**Type** : Liste de choix

Valeurs possibles :

- Absence de récupération et d'éloignement des eaux de gouttière
- Réseaux de récupération des eaux de gouttière présents et proches des fondations
- Récupération des eaux de gouttière adaptée et réseau enterré éloigné

**Aide** :

> **Quel est le système d'évacuation des eaux pluviales du bâtiment ?**
>
> Sélectionnez l'option correspondant à la situation :
> - Absence de récupération et d'éloignement des eaux de gouttière (eau rejetée directement au pied des murs)
> - Réseaux de récupération présents mais proches des fondations (gouttières existantes mais rejet à moins de 1,5 m des fondations)
> - Récupération adaptée avec réseau enterré éloigné (système complet et rejet à plus de 1,5 m des fondations)

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 31. Cotation Evacuation des eaux pluviales (RGA)

**Type** : Nombre décimal (`float`)

**Aide** :

Valeur numérique évaluant l'efficacité du système d'évacuation des eaux de toiture.

Un mauvais système aggrave significativement le risque RGA.

### 32. Commentaires Cotation Evacuation des eaux pluviales (RGA)

**Type** : Texte (`str`)

**Aide** :

Champ texte pour décrire :

- État des gouttières et descentes
- Regards
- Raccordement au réseau
- Distance des rejets par rapport aux fondations
- Dysfonctionnements observés

### 33. Alerte Cotation Evacuation des eaux pluviales (RGA)

**Type** : Texte (`str`)

**Aide** :

Message d'alerte si :

- Le système est absent ou défaillant
- Le système est obstrué
- Les rejets sont trop proches du bâtiment (distance < 1,5m)

### 34. Zone de risque RGA

**Type** : Liste de choix

Valeurs possibles :

- Hors du zonage
- Risque Faible
- Risque Moyen
- Risque Fort

**Aide** :

> **Quelle est la classification réglementaire du risque RGA pour la parcelle concernée ?**
>
> Sélectionnez la catégorie correspondant au zonage officiel : Hors du zonage, Risque Faible, Risque Moyen ou Risque Fort. Consultez georisques.gouv.fr pour vérifier le zonage de votre parcelle.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 35. exposition_rga_surcout_rcp_45

**Type** : Liste de choix

Valeurs possibles :

- 0% - 25%
- 25% - 50%
- 50% - 100%
- 100% - 200%
- \> 200%

**Aide** :

> **Quel est le surcoût estimé des dommages liés au RGA pour ce bâtiment selon le scénario RCP 4.5 ?**
>
> Sélectionnez la plage de surcoût correspondant aux projections climatiques : 0% - 25%, 25% - 50%, 50% - 100%, 100% - 200%, ou > 200%.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 36. exposition_rga_surcout_rcp_85

**Type** : Liste de choix

Valeurs possibles :

- 0% - 25%
- 25% - 50%
- 50% - 100%
- 100% - 200%
- \> 200%

**Aide** :

> **Quel est le surcoût estimé lié à l'exposition au RGA pour le scénario RCP 8.5 ?**
>
> Sélectionnez la plage de surcoût correspondante parmi les valeurs proposées : 0% - 25%, 25% - 50%, 50% - 100%, 100% - 200% ou > 200%.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 37. norswi_plus_2_7

**Type** : Nombre décimal (`float`)

**Aide** :

> **Valeur de l'indice climatique NORSWI pour le scénario +2,7 °C**
>
> Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition

### 38. norswi_plus_4

**Type** : Nombre décimal (`float`)

**Aide** :

Donnée issue de DRIAS, chargée automatiquement : vous n'avez pas à la saisir.

Indicateurs concernés :

- Cotation Végétation (RGA)
- Cotation Fondations
- Cotation Forme architecturale (RGA)
- Cotation Eaux pluviales à la parcelle (RGA)
- Cotation Evacuation des eaux pluviales (RGA)
- Exposition
