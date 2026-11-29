# À quoi sert pyabcd ?

## Le problème

Une collectivité territoriale gère un patrimoine bâti nombreux et hétérogène (écoles,
gymnases, mairies, équipements techniques...). Elle doit produire des **indicateurs**
sur ce patrimoine — réglementaires ou de pilotage interne — mais les méthodes de calcul
de ces indicateurs sont complexes, évoluent régulièrement, et sont historiquement
formalisées par des experts métier **dans des tableurs Excel**, pas dans du code.

Traduire chaque évolution de méthodologie en développement logiciel coûte cher et prend
du temps : un changement de formule nécessite normalement un développeur, un cycle de
livraison, des tests. À l'échelle d'un patrimoine de plusieurs dizaines ou centaines de
bâtiments, ce délai devient un frein direct au pilotage.

## Deux usages selon les moyens de la collectivité

pyabcd répond à deux besoins différents selon les moyens dont dispose la collectivité :

**Pour les collectivités aux moyens importants** — un banc d'essai. Elles peuvent tester
différents indicateurs et voir comment les relier à de vraies données brutes de
patrimoine, afin d'évaluer une extension de leur propre système de gestion de données
jusqu'à la donnée brute. Si cette extension n'est finalement pas engagée, pyabcd reste
malgré tout utile en tant qu'outil de calcul de ces indicateurs.

**Pour les petites collectivités aux faibles moyens** — une solution de gestion externe.
N'ayant pas les moyens de développer ou de maintenir leur propre système de gestion de
patrimoine, elles utilisent directement pyabcd comme leur outil de gestion de la donnée,
hébergé et opéré à l'extérieur.

## Le principe central

**pyabcd permet d'importer directement une méthode de calcul définie en Excel — formules,
indicateurs, valeurs par défaut — et de l'appliquer automatiquement à l'ensemble d'un
patrimoine bâti, sans réécriture technique.**

Concrètement : un expert métier (voir le profil [Expert calcul / auditeur
énergétique](profils/04-expert-calcul-auditeur.md)) construit ou fait évoluer sa
méthodologie dans l'outil qu'il maîtrise déjà — Excel — puis l'importe dans la
plateforme. Celle-ci la compile et l'exécute à l'échelle de tout le parc, bâtiment par
bâtiment, sans qu'un développeur n'ait à intervenir sur le calcul lui-même. Un
visualiseur de formules permet de vérifier que ce qui a été importé correspond bien à
l'intention métier, et une page de dérivation montre, pour un bâtiment donné, d'où vient
chaque nombre (saisi, repli, réécrit, calculé ou absent). L'import et l'édition des
méthodes sont réservés aux administrateurs (rôle ADMIN).

C'est le cœur technique de la plateforme (le « compilateur SQL » qui transforme les
formules Excel en requêtes exécutables sur l'ensemble du patrimoine), mais c'est surtout
la promesse faite à la collectivité : faire évoluer sa méthodologie de calcul sans
dépendre d'un cycle de développement à chaque changement.

## Les outils associés

Ce moteur de calcul ne vaut que par la qualité des données qu'on lui donne à traiter, et
par la capacité à exploiter ce qu'il produit. pyabcd associe donc deux familles d'outils
autour de ce principe central :

**Remplissage** — alimenter le calcul en données fiables, avec le moins de ressaisie
possible (voir [Remplir et importer](remplissage-et-import.md)) :
- saisie manuelle (formulaire ou tableau), pour les cas unitaires, et formulaire hors ligne
  ou accès par clé pour les personnes sans compte ;
- import Excel en masse, pour structurer ou faire évoluer la liste des bâtiments d'un
  coup ;
- enrichissement depuis les référentiels publics (Adresse, RNB, BDNB, DPE tertiaire), en un
  seul lancement, pour récupérer ce qui existe déjà ailleurs sans ressaisie ;
- lecture de documents existants (rapports d'audit, DPE, fiches, classeurs) par **Albert**,
  le service d'IA de l'État : les PDF et les images passent par l'OCR d'Albert, le texte des
  classeurs (.xlsx, .xlsm) et des documents Word (.docx) est extrait sans OCR ; chaque valeur
  proposée est relue avant d'être écrite ;
- écriture depuis la carte : une donnée lue sur un fond cartographique (zone de risque,
  zone climatique locale…) à la position de chaque bâtiment ;
- assistants IA, qui proposent les bâtiments d'une collectivité trouvés dans les sources
  publiques ou revoient la correspondance des colonnes d'un import (voir
  [Assistants IA](assistants-ia.md)).

Chaque valeur garde la trace de son origine (saisie, document, import, enrichissement,
cartographie, module), affichée dans le tableau et le formulaire.

**Analyse** — exploiter les indicateurs une fois calculés (voir
[Fiche et tableau de bord](fiche-et-tableau-de-bord.md)) :
- fiches bâtiment individuelles, avec la comparaison entre l'état actuel et l'état
  *potentiel* après améliorations, et leur export en HTML ou PDF ;
- cartographie du parc ;
- tableau de bord statistique du parc, configurable par groupe ;
- suivi des **performances réelles** (consommations mesurées, degrés-jours, degrés-heures),
  pour confronter le calcul théorique au réel (voir
  [Performances réelles](performances-reelles.md)) ;
- **bilan thermique** d'un bâtiment choisi, simulé heure par heure dans son environnement
  réel : besoins de chaud et de froid, surchauffe d'été, déperditions paroi par paroi.
  Les simulations sont conduites par les administrateurs ; leurs résultats sont recopiés
  dans le parc et lisibles par les membres du groupe, et un administrateur peut les
  afficher dans la fiche bâtiment (voir [Bilan thermique](bilan-thermique.md)).

Les résultats des modules Performances réelles et Bilan thermique sont recopiés dans le parc
sous des noms réservés : une méthode de calcul Excel peut les lire (voir
[Noms réservés](inputs_transversaux/README.md)).

Voir [Profils et droits](profils/README.md) pour le détail de qui utilise quel outil, à
quelle étape du cycle de vie du patrimoine, et avec quel rôle.

## Statut du projet

pyabcd est aujourd'hui un **POC (démonstrateur)** des indicateurs **GPI — Gestion de
Patrimoine Immobilier**. L'objectif de ce POC est de démontrer la faisabilité du
principe « méthodologie Excel → calcul à l'échelle du parc → remplissage et analyse
associés », pas encore de couvrir en production l'ensemble des méthodologies et des
besoins d'une collectivité.

Ce statut de POC concerne avant tout le premier usage (banc d'essai pour les
collectivités aux moyens importants) : c'est là que la démonstration de faisabilité a
sa raison d'être. Pour le second usage (solution de gestion externe pour les petites
collectivités), pyabcd fonctionne déjà comme un outil opérationnel réel, pas seulement
comme une démonstration.

Le moteur de calcul lui-même est en transition (un compilateur SQL remplace
progressivement l'ancien moteur Python), ce qui reste transparent pour l'utilisateur
final : la logique « on importe une méthode Excel, on obtient des indicateurs pour tout
le parc » ne change pas.

Pour découvrir l'application, commencez par [Prendre en main](prise-en-main.md).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
