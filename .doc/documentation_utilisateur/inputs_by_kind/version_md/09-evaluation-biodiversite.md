# Evaluation Biodiversité

> Méthode de calcul `kind_id = 9` — **28 données d'entrée**.

## Sommaire

| # | Nom | Type |
|---|-----|------|
| 1 | [Id\_Site](#1-id_site) | Texte (`str`) |
| 2 | [Id\_Batiment](#2-id_batiment) | Texte (`str`) |
| 3 | [Id\_Section](#3-id_section) | Texte (`str`) |
| 4 | [Moyenne des strates de végétation](#4-moyenne-des-strates-de-végétation) | Nombre décimal (`float`) |
| 5 | [Essence unique majoritaire (\>50%)](#5-essence-unique-majoritaire-50) | Liste de choix (2) |
| 6 | [Deux essences majoritaires (\>50%)](#6-deux-essences-majoritaires-50) | Liste de choix (2) |
| 7 | [Plantation à la même période (60%)](#7-plantation-à-la-même-période-60) | Liste de choix (2) |
| 8 | [Plan de gestion existe](#8-plan-de-gestion-existe) | Liste de choix (2) |
| 9 | [Bonus : Ambition écologique du plan](#9-bonus-ambition-écologique-du-plan) | Liste de choix (2) |
| 10 | [Contrôle espèces envahissantes](#10-contrôle-espèces-envahissantes) | Liste de choix (2) |
| 11 | [Espaces non accessibles au public](#11-espaces-non-accessibles-au-public) | Liste de choix (2) |
| 12 | [Espaces en libre évolution](#12-espaces-en-libre-évolution) | Liste de choix (2) |
| 13 | [Bonus : Espaces non accessibles \>5%](#13-bonus-espaces-non-accessibles-5) | Liste de choix (2) |
| 14 | [Nb habitats remarquables](#14-nb-habitats-remarquables) | Nombre décimal (`float`) |
| 15 | [Nb installations biodiversité](#15-nb-installations-biodiversité) | Nombre décimal (`float`) |
| 16 | [Nb limites perméables](#16-nb-limites-perméables) | Nombre décimal (`float`) |
| 17 | [Façades végétalisées](#17-façades-végétalisées) | Liste de choix (2) |
| 18 | [Toitures végétalisées](#18-toitures-végétalisées) | Liste de choix (2) |
| 19 | [Éclairage adapté biodiversité](#19-éclairage-adapté-biodiversité) | Liste de choix (2) |
| 20 | [Site labellisé biodiversité](#20-site-labellisé-biodiversité) | Liste de choix (2) |
| 21 | [Gestion alternative eaux pluviales](#21-gestion-alternative-eaux-pluviales) | Liste de choix (2) |
| 22 | [Agents sensibilisés gestion écologique](#22-agents-sensibilisés-gestion-écologique) | Liste de choix (2) |
| 23 | [Bonus : Agents formés gestion écologique](#23-bonus-agents-formés-gestion-écologique) | Liste de choix (2) |
| 24 | [Actions communication biodiversité](#24-actions-communication-biodiversité) | Liste de choix (2) |
| 25 | [Actions participatives biodiversité](#25-actions-participatives-biodiversité) | Liste de choix (2) |
| 26 | [COTATION Part de Pleine terre](#26-cotation-part-de-pleine-terre) | Nombre décimal (`float`) |
| 27 | [COTATION Part de Végétalisation](#27-cotation-part-de-végétalisation) | Nombre décimal (`float`) |
| 28 | [COTATION Distance EN / site](#28-cotation-distance-en-site) | Nombre décimal (`float`) |

## Données d'entrée

### 1. Id_Site

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 2. Id_Batiment

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 3. Id_Section

**Type** : Texte (`str`)

**Aide** : *non renseignée.*

### 4. Moyenne des strates de végétation

**Type** : Nombre décimal (`float`)

**Aide** :

> **Quelle est la moyenne (entre 1 et 3) des strates de végétation (herbacés, arbustives et arborées) des espaces verts ?**
>
> Moyenne du nombre de strates sur la surface des espaces verts, on évalue ici la qualité et non la quantité des espaces verts.
> Pour chaque espace vert on considère :
> - 1 : Une seule strate
> - 2 : Deux strates
> - 3 : Trois strates ou plus

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 5. Essence unique majoritaire (>50%)

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Diversité des essences d'arbres implantées**
>
> Si une essence d'arbre est représentée à plus de 50% mettre "Oui" (faible diversité)

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 6. Deux essences majoritaires (>50%)

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Diversité des essences d'arbres implantées**
>
> Si deux essence d'arbre (cumulées) sont représentées à plus de 50% mettre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 7. Plantation à la même période (60%)

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Diversité des essences d'arbres implantées**
>
> Si plus de 60% des arbres ont été plantés à la même période (un intervalle de moins de 3 ans) mettre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 8. Plan de gestion existe

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Un plan de gestion des espaces verts existe-t-il ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 9. Bonus : Ambition écologique du plan

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Bonus : ce plan de gestion possède-t-il une ambition écologique particulière ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 10. Contrôle espèces envahissantes

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **La présence d’espèces envahissantes est-elle connue grâce à un contrôle (avec un plan d’action défini en cas de présence)**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 11. Espaces non accessibles au public

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des espaces verts sont-ils non accessibles au public et utilisateurs du site ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 12. Espaces en libre évolution

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des espaces sont-ils laissés en libre évolution sur la parcelle ? (non accessible au public et entretien réduits au minimum pour laisser place à la faune et flore spontanée)**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 13. Bonus : Espaces non accessibles >5%

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Bonus : Les espaces non accessibles (ou de libre évolution) représentent-ils plus de 5% des espaces végétalisés du site ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 14. Nb habitats remarquables

**Type** : Nombre décimal (`float`)

**Aide** :

> **Combien d'habitats remarquables compte le site parmi la liste suivante : zone humide, berges, mare, tourbière, arbres remarquables, habitats spontanés (ex nids, chiroptères…) ?**
> **(passages à faune tous les 15 mètres, absence de clôture, interstices conséquents au sol (entre 10 et 20cm²))**
>
> Mettre le nombre d'aménagements présents sur la parcelle

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 15. Nb installations biodiversité

**Type** : Nombre décimal (`float`)

**Aide** :

> **Combien d'installations spécifiques pour la biodiversité compte le site et ses bâtiments parmi la liste suivante : nichoirs, abri à chauve-souris, hivernaculum, abri à hérissons, tas de bois mort, pierraille, mur en matériaux naturels, arbre mort sur pied ou au sol, station de suivi biodiversité ou plateforme participative, vitrage anti-collision ?**
>
> Mettre le nombre d'aménagements présents sur la parcelle :

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 16. Nb limites perméables

**Type** : Nombre décimal (`float`)

**Aide** :

> **Combien de limites de propriété sont perméables au passage des batraciens, hérissons ? (passages à faune tous les 15 mètres, absence de clôture, interstices conséquents au sol (entre 10 et 20cm²))**
>
> Mettre le nombre de limites perméables :

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 17. Façades végétalisées

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Certaines façades des bâtiments sont-elles végétalisées (plantes grimpantes ou tombantes) ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 18. Toitures végétalisées

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Certaines toitures terrasses sont-elles végétalisées ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 19. Éclairage adapté biodiversité

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le plan d'éclairage a-t-il été adapté pour la biodiversité ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 20. Site labellisé biodiversité

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Le site est-il labellisé en faveur de la biodiversité ? (biodiversity, écojardin, EVE, MEDDAILLES du développement durable)**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 21. Gestion alternative eaux pluviales

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des techniques alternatives de gestion des eaux pluviales (noues, zones d'infiltration des eaux de ruissellement, zones de pleine terre végétalisée en aval d'une surface de ruissellement, présence de mares/bassins, pavement perméable ...) sont elles en place ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 22. Agents sensibilisés gestion écologique

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Les agents d'entretiens des espaces verts et des autres services ont-ils été sensibilisés à des pratiques de gestion écologique ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 23. Bonus : Agents formés gestion écologique

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Bonus : les agents d'entretiens des espaces verts et des autres services ont-ils été formés à des pratiques de gestion écologique ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 24. Actions communication biodiversité

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des actions de communication concernant la gestion et les aménagements favorables à la biodiversité sont-elles réalisées sur le site ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 25. Actions participatives biodiversité

**Type** : Liste de choix

Valeurs possibles :

- Oui
- Non

**Aide** :

> **Des actions en faveur de la biodiversité (potagers, club jardinage, sciences participatives, plantations participatives, etc.) sont-elles réalisées sur le site avec ses occupants ?**
>
> Si la réponse est oui répondre "OUI"

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 26. COTATION Part de Pleine terre

**Type** : Nombre décimal (`float`)

**Aide** :

> **Pourcentage Pleine terre**

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Vegetalisation
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 27. COTATION Part de Végétalisation

**Type** : Nombre décimal (`float`)

**Aide** :

> **Pourcentage Vegetalisation**

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Distance EN / site
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité

### 28. COTATION Distance EN / site

**Type** : Nombre décimal (`float`)

**Aide** :

> **Distance EN / site**

Indicateurs concernés :

- Indicateurs cartographiques
  - Pourcentage Pleine terre
  - Pourcentage Vegetalisation
- Indicateurs terrain
  - Qualité des espaces verts
  - Eléments favorables à la biodiversité
