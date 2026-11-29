# Remplir le parc et importer des bâtiments

<!-- pour: gestionnaire, collecte -->

Cette page décrit toutes les façons d'alimenter les données des bâtiments : saisie dans le
tableau ou le formulaire, enrichissement depuis les référentiels publics, lecture de documents
par l'IA, écriture depuis la carte et import de classeurs. Les relevés de compteurs ont leur
propre chemin : voir [Performances réelles](performances-reelles.md).

Les marqueurs qui disent d'où vient chaque valeur sont expliqués dans
[Prendre en main](prise-en-main.md), § 5.

---

## 1. Quel outil pour quel besoin ?

| Besoin | Outil | Menu | Rôle |
|---|---|---|---|
| Corriger quelques valeurs sur plusieurs bâtiments | Tableau de données | *Bâtiments › Tableau de données* | CONTRIBUTEUR |
| Compléter un bâtiment champ par champ | Formulaire bâtiment | *Bâtiments › Formulaire bâtiment* | CONTRIBUTEUR |
| Faire saisir un bâtiment par une personne sans compte | Clé d'accès (voir [Référent de site](profils/06-referent-de-site.md)) | *Exporter › Générer les clés d'accès* | GESTIONNAIRE |
| Récupérer ce qui existe dans les référentiels publics (Adresse, RNB, BDNB, DPE tertiaire) | Enrichissement | *Usage avancé › Collecte via API* | GESTIONNAIRE |
| Extraire des valeurs de rapports, DPE, fiches, classeurs | Traitement de documents par Albert | *Usage avancé › Collecte via API* | CONTRIBUTEUR |
| Écrire une donnée lue sur une carte (zone de risque, etc.) | Bouton « Appliquer » de la carte | *Bâtiments › Carte* | GESTIONNAIRE |
| Créer ou mettre à jour la liste des bâtiments en masse | Import de bâtiments | *Usage avancé › Importer des bâtiments* | GESTIONNAIRE |
| Repérer les valeurs hors liste dans les champs à choix | Résumé des colonnes select | *Usage avancé › Résumé des colonnes select* | ANALYSTE (correction : ADMIN) |

Les rôles GESTIONNAIRE et ADMIN comprennent les droits du CONTRIBUTEUR. Voir
[Profils et droits](profils/README.md).

---

## 2. Le tableau de données

Page *Bâtiments › Tableau de données* : une ligne par enregistrement (site, bâtiment,
section), une colonne par champ de la méthode.

<!-- etapes -->

1. Choisissez le parc et la méthode, et posez les filtres utiles.
2. Réglez le nombre de lignes (« 10 Lignes », « 50 Lignes », « 100 Lignes ») et la page.
3. Cliquez dans une case, saisissez la valeur ; **elle est enregistrée quand vous quittez la
   case**. Les champs à liste se choisissent dans une liste déroulante.

Les colonnes calculées par la méthode ne se saisissent pas. Une case grise porte toujours un
mot qui dit pourquoi (calculé, réservée, lecture seule, rôle manquant, enregistrement).

Sans le rôle CONTRIBUTEUR, le tableau reste consultable, mais ses cases sont désactivées et
marquées « rôle manquant ».

Le bouton **« Télécharger CSV de tous les bâtiments »** exporte le tableau.

Des avertissements du serveur peuvent s'afficher en tête du tableau, par exemple quand un
parc n'a pas encore d'indicateurs calculés.

---

## 3. Le formulaire bâtiment

Page *Bâtiments › Formulaire bâtiment*, intitulée « Formulaire de Site ».

![Formulaire de Site : sélection du site, boutons d'import, d'export et de suppression, puis champs du site en valeur actuelle et potentielle.](captures/05-formulaire-batiment.png)
*Le formulaire, site choisi mais pas encore le bâtiment : le message rappelle que les
modifications seront appliquées à tous les bâtiments du site. Dessous, les « Actions
Import/Export », la « Suppression d'enregistrements », puis les champs de « Données du Site »
avec leur valeur « Actuelle » et « Potentielle ».*

### Saisir

1. Choisissez le parc et la méthode.
2. Dans **« Sélection du Site »**, tapez ou choisissez l'**ID Site** : la liste propose les
   sites avec leur établissement et leur ville.
3. Choisissez ensuite l'**ID Bâtiment**, puis l'**ID Section**.
4. Les champs apparaissent par groupes dans **« Données du Site »**. Chaque valeur est
   enregistrée dès que vous quittez le champ (ou changez la liste).

> [!WARNING]
> **Piège : la portée de la modification.** Tant que vous n'avez choisi que le site, le
> formulaire prévient : « Ce site contient N bâtiment(s). Les modifications seront appliquées à
> tous les bâtiments du site. » Choisissez le bâtiment et la section pour ne modifier qu'un
> enregistrement.

À côté de chaque champ, la colonne **« Potentielle »** montre la valeur du jumeau potentiel
quand il existe (« Aucun enregistrement potentiel trouvé pour cette sélection » sinon). Les
champs photo acceptent une image.

Sans le rôle CONTRIBUTEUR, un bandeau l'indique (« Consultation seule : la saisie demande le
rôle CONTRIBUTEUR ») et les champs sont désactivés.

### Champs masqués

Si le groupe masque les champs déjà renseignés (voir [Paramétrage du
groupe](parametrage-du-groupe.md), § 4), un bandeau compte
les champs retirés. Le bouton **« Tout afficher »** les fait réapparaître, « Masquer à
nouveau » les retire. Masquer n'est pas supprimer.

### Erreurs de calcul

Quand le dernier calcul a échoué pour la sélection, un bandeau **« Calcul en échec »** liste
les erreurs : les champs marqués « calcul en échec » n'ont pas pu être calculés, ceux marqués
« cause possible » sont les saisies à vérifier en premier.

Le bouton **« Expliquer les erreurs de calcul »** demande à Albert d'ordonner les champs à
renseigner. Il ne recalcule rien et ne propose aucune valeur. L'appel est facturé ; si
plusieurs enregistrements sont sélectionnés, l'explication ne porte que sur le premier.

### Actions Import/Export

Une fois le site choisi :

- **« Exporter JSON »** : sauvegarde les données du site dans un fichier ;
- **« Accès DPE Tertiaire »**, **« Accès Google Maps 3D »**, **« Accès au RNB »**, **« Accès
  UrbanSimul »** : ouvrent ces outils pour le site.

Le repli « Exporter » du bloc « Sélection » propose en plus **« Formulaire offline (bâtiment
existant) »** et **« Formulaire offline (nouveau bâtiment) »** : un formulaire HTML à remplir
hors connexion, dont le fichier JSON se réimporte ensuite dans *Importer des bâtiments*
(§ 6).

### Supprimer des enregistrements

Le bloc **« Suppression d'enregistrements »** propose deux boutons, avec le nombre
d'enregistrements concernés :

- « Supprimer les potentiels des enregistrements sélectionnés » ;
- « Supprimer les potentiels et les valeurs réelles des enregistrements sélectionnés ».

Une confirmation est demandée : **la suppression est définitive**.

> [!WARNING]
> **Piège.** Ces boutons sont visibles par tous, mais **la suppression exige le rôle
> GESTIONNAIRE** : sans lui, le serveur la refuse après la confirmation. Si les
> enregistrements supprimés portaient une étude de bilan thermique, un message le signale.

---

## 4. Collecte via API

Page *Bâtiments › Usage avancé › Collecte via API*, intitulée « Enrichissement par API ». Elle
réunit trois traitements. Il faut le rôle CONTRIBUTEUR pour ouvrir la page.

### 4.1 Relancer les calculs

Le bloc **« Recalcul des valeurs calculées »** relance tous les calculs de la méthode
sélectionnée sur les bâtiments retenus. Le nombre de bâtiments est annoncé ; l'opération peut
être longue. **« Relancer les calculs »** affiche ensuite le total traité, les succès et les
échecs, avec le détail des premières erreurs.

### 4.2 Enrichir depuis les référentiels publics

Bloc **« Enrichissement depuis les référentiels publics »**, réservé au rôle **GESTIONNAIRE**
(un CONTRIBUTEUR voit : « L'enrichissement du parc depuis les référentiels publics est réservé
aux gestionnaires »).

Un seul lancement enchaîne l'API Adresse (géolocalisation), le RNB, la BDNB et le DPE
tertiaire de l'ADEME : il n'y a plus de colonne ni d'attribut à configurer source par source.
Deux points d'entrée :

- **« Parc entièrement défini »** — les bâtiments existent déjà : géolocalisation de ceux qui
  n'ont pas de coordonnées, puis récupération des données BDNB et DPE, puis pré-complétion.
  Bouton **« Lancer sur le parc »**.
- **« Sites seulement définis »** — une ligne par site, pas encore de bâtiments : le RNB
  découvre les bâtiments de chaque site (par adresse, puis par clé BAN, puis par emprise si
  besoin) avant le même traitement. Bouton **« Découper les sites puis enrichir »**.

La case **« Pré-compléter les champs par Albert »** décide si les fiches BDNB et DPE sont
envoyées à Albert pour pré-remplir des champs.

> [!TIP]
> **Conseil : commencez case décochée.** Le traitement s'arrête alors après la géolocalisation
> et le constat des données de référence, sans consommer de budget d'IA. Jugez la qualité des
> rapprochements dans le rapport, puis relancez avec la case cochée.

Le traitement tourne sur le serveur ; la page reste utilisable et le **« Rapport du
parcours »** s'affiche à la fin. La section **« Fiabilité des rapprochements »** explique ce
qui a été écrit :

- pour les champs pré-complétés, seuls les rapprochements de fiabilité **haute** sont écrits ;
  les **moyens** sont proposés, les autres écartés avec leur motif ;
- la géolocalisation accepte aussi la fiabilité moyenne ;
- la découverte RNB crée les bâtiments qu'elle trouve ;
- « injoignable » n'est pas un niveau de fiabilité : c'est un service qui n'a pas répondu.

### 4.3 Extraire des valeurs de documents avec Albert

Bloc **« Traitement automatisé de documents (Albert) »**, rôle CONTRIBUTEUR. Vous déposez des
documents (rapport d'audit, DPE, fiche bâtiment…) ; Albert identifie le ou les bâtiments
concernés et les champs qu'il peut compléter ; **vous relisez avant d'écrire**.

**Ce qui part vers Albert, et ce que cela coûte**

- Le texte de vos documents est envoyé au service d'IA de l'État (DINUM).
- Les **PDF et images** passent d'abord par l'OCR d'Albert, facturé à la page (20 Mo au plus
  par fichier).
- Le texte des **classeurs (.xlsx, .xlsm) et documents Word (.docx)** est extrait sur le
  serveur de l'application, sans OCR.
- Les formats d'avant 2007 (.doc, .xls) ne sont pas lus : réenregistrez-les en .docx ou .xlsx.
- Chaque document est analysé par **plusieurs modèles** pour comparer leurs réponses, ce qui
  multiplie le coût ; le total s'affiche dans le rapport.
- Un classeur qui n'est qu'une liste de bâtiments en lignes n'a pas besoin de l'IA :
  l'import de bâtiments (§ 6) le fait exactement et gratuitement.

**Étapes**

<!-- etapes -->

1. Cochez au besoin **« Découper les documents qui parlent de plusieurs bâtiments »** : un
   rapport de parc est alors scindé en un enregistrement par bâtiment.
2. Glissez-déposez vos fichiers dans la zone prévue, ou cliquez pour parcourir. Un fichier
   d'un format non pris en charge est refusé et nommé.
3. Cliquez sur **« Lancer le traitement Albert »**.
4. Pour chaque fichier, vérifiez le **bâtiment ciblé** (Id Site, Id Batiment, Id Section) :
   - « Suggestion Albert » : un bâtiment correspond, à vérifier ;
   - « Aucune correspondance exacte » : bâtiment le plus proche par ressemblance, à vérifier
     attentivement ;
   - plusieurs bâtiments correspondent, ou aucune suggestion : complétez le triplet à la main.
   Les trois identifiants sont obligatoires pour appliquer les valeurs d'un fichier.
5. Relisez les **« Champs identifiés »** : pour chaque valeur, le niveau d'accord entre
   modèles, la valeur, les modèles, le libellé dans le document et la page. **Seules les lignes
   cochées dans la colonne « Appliquer » seront écrites.** Comparez aussi le libellé du
   document au champ.
6. Cliquez sur **« Écrire les valeurs retenues dans le parc »**. Si une valeur différente est
   déjà renseignée, vous pourrez choisir de la conserver.

**Le rapport de remplissage et de fiabilité**

Après le traitement, un rapport donne le taux de remplissage, la part applicable par défaut,
la part à vérifier, le nombre de bâtiments analysés et rattachés au parc, les valeurs écartées
et le coût de l'analyse. Les valeurs sont classées en quatre niveaux : **Fiable**,
**Concordant**, **À relire**, **En conflit**. Le rapport détaille les résultats par fichier,
les champs le plus souvent à vérifier et les modèles comparés. Le bouton **« Télécharger en
Excel »** l'exporte.

> [!WARNING]
> **À lire avec prudence.** Le niveau mesure l'accord entre modèles sur des valeurs citées :
> il ne prouve pas que la valeur est juste. Des modèles proches peuvent se tromper ensemble ;
> un désaccord, en revanche, signale sûrement quelque chose à relire.

**Comparer plusieurs modèles (GESTIONNAIRE)**

Le repli **« Comparer plusieurs modèles sur ce document »** fait extraire le premier fichier
déposé par plusieurs modèles et dit où ils se contredisent et combien de champs chacun
remplit. Il n'écrit rien et ne désigne pas de gagnant. Coût : enregistrements × modèles
extractions.

---

## 5. La carte : consulter et écrire

Page *Bâtiments › Carte*, intitulée « Cartographie ». Tout membre du parc la consulte ;
écrire depuis la carte demande le rôle GESTIONNAIRE.

### Consulter

- **Territoire** : choisissez « Région », « Département » ou « Commune » (recherche par nom
  pour les communes), puis l'entité, et cliquez sur **« Mettre en évidence »** pour en tracer
  le contour ; « Effacer » le retire.
- **La liste des cartes** (en haut à droite de la carte) : chaque carte est une règle définie
  dans le paramétrage du groupe, sous son nom. Elle colore un fond (zones de risque, etc.)
  selon un attribut ; la légende « Carte GeoJSON » en donne les valeurs.
- **La donnée affichée sur les bâtiments** (seconde liste) : chaque bâtiment est un point
  coloré selon cette donnée ; pour une note de 1 à 4, du vert (1) au rouge (4), en gris sans
  donnée.
- Un clic sur un bâtiment ouvre une bulle d'information, un survol éventuellement un résumé,
  selon le paramétrage du groupe.
- **« Exporter »** produit une image de la carte avec sa légende.

### Écrire une donnée lue sur la carte (GESTIONNAIRE)

1. Choisissez dans la liste la carte voulue. Sa règle dit quel attribut est lu et dans quelle
   donnée d'entrée il est écrit.
2. Posez les filtres : **seuls les bâtiments filtrés sont concernés**.
3. Cliquez sur **« Appliquer »**. La confirmation rappelle l'attribut lu et la donnée écrite.
4. Une barre de progression suit le traitement, puis un bilan s'affiche et les points se
   recolorent.

> [!CAUTION]
> **À savoir**
>
> - Les valeurs actuelles de la donnée sont **écrasées**, sur les enregistrements actuels
>   comme sur les potentiels. Les bâtiments hors du fond, et les valeurs que la règle ignore,
>   restent intacts.

> [!NOTE]
> - Une carte qui n'écrit dans aucune donnée ne fait rien : le message le dit et renvoie au
>   paramétrage de la page carte.
> - **« Appliquer toutes les cartes »** enchaîne toutes les règles qui écrivent, une par une,
>   après une seule confirmation ; les règles inapplicables sont annoncées et passées.
> - Quand les **LCZ du Cerema** (zones climatiques locales) sont affichées, « Appliquer »
>   calcule et écrit la LCZ de chaque bâtiment filtré, dans la colonne fixée par le
>   paramétrage.
> - Les boutons « Appliquer » sont masqués sans le rôle GESTIONNAIRE.

### Déplacer un bâtiment

Si le groupe l'autorise (paramétrage de la page carte), un CONTRIBUTEUR peut **déplacer un
point à la souris**. La nouvelle position est enregistrée comme une saisie manuelle :
l'enrichissement automatique ne l'écrasera plus. Le bâtiment potentiel est déplacé avec lui.
Selon le réglage, une confirmation est demandée ; en cas d'échec, le point revient à sa place.

---

## 6. Importer des bâtiments

Page *Bâtiments › Usage avancé › Importer des bâtiments*, intitulée « Import de bâtiments ».
Réservée au rôle **GESTIONNAIRE**. L'import crée les bâtiments absents et met à jour ceux qui
existent déjà.

### Préparer le fichier

En bas de page, **« Télécharger un modèle Excel »** produit un classeur pré-formaté avec les
colonnes exactes du parc et de la méthode choisis dans le bloc « Sélection » (une méthode doit
être choisie). C'est le moyen le plus sûr d'éviter les erreurs de correspondance.

### Importer un classeur Excel

L'import se déroule en trois étapes, rappelées en haut de page : **Configuration**,
**Confirmation**, **Traitement**.

1. **Configuration**
   - Vérifiez le **parc de destination** dans le bloc « Sélection ».
   - Choisissez le **fichier Excel** (.xlsx, .xls, .xlsm) puis la **feuille**. Le fichier est
     validé : nombre de lignes, colonnes détectées, erreurs Excel éventuelles (à corriger
     avant d'importer).
   - Indiquez la **ligne d'en-tête** (numéro de la ligne qui contient les noms de colonnes).
   - Dans **« Correspondance des colonnes »**, associez chaque colonne du fichier à un champ du
     parc, ou laissez « (non mappé) ». Pour les colonnes de type liste, un second tableau
     **« Correspondance des valeurs »** associe chaque valeur du fichier à une valeur admise,
     ou « (ignorer) ».
   - Cliquez sur **« Déposer »**.
2. **Confirmation** : la carte **« Prêt à importer »** résume le fichier, le groupe cible et
   les sessions préparées. Cliquez sur **« Lancer l'import »** (ou « Annuler »).
3. **Traitement** : une barre de progression globale, la session en cours, la vitesse et le
   temps restant. « Annuler » interrompt l'import.

À la fin, **« Import terminé »** (ou « Import terminé avec des erreurs ») indique les lignes
importées, en échec, le taux de réussite, les bâtiments **créés** et **mis à jour**, et le
résultat du recalcul. Les erreurs d'import sont listées ; le bouton **« Expliquer ces N
erreur(s) »** les fait regrouper par cause par Albert, avec ce qu'il faut traiter d'abord. Il
ne corrige rien : votre fichier n'est jamais réécrit. « Nouvel import » repart de zéro.

L'assistant IA de la page peut revoir la correspondance des colonnes à votre place : voir
[Assistants IA](assistants-ia.md).

### Importer des formulaires hors ligne (JSON)

Le bloc **« Import formulaire offline (JSON) »** importe un ou plusieurs fichiers JSON
exportés depuis le formulaire hors ligne. Le groupe de destination est celui du bloc
« Sélection ». Comme pour un classeur, **vérifiez la correspondance des colonnes avant de
lancer l'import** : les noms de champs ont pu évoluer depuis l'export. Le format du fichier
(actuel ou ancien) est détecté automatiquement ; un fichier au format actuel peut porter un
bâtiment potentiel.

### Les imports en attente

Si des sessions d'import n'ont pas été terminées, la page s'ouvre sur **« Imports en attente
détectés »** : session, date de création, lignes restantes et état (« À traiter », « Vide »,
« Illisible »).

- **« Reprendre ces imports »** termine leur traitement ;
- **« Supprimer »** (par session) ou **« Tout supprimer »** les efface définitivement, après
  confirmation ;
- **« Plus tard — nouveau fichier »** passe à un nouvel import.

> [!WARNING]
> **Piège.** Une session vide ou illisible ne se terminera jamais : elle réapparaîtra à chaque
> ouverture de la page tant qu'elle n'est pas supprimée. De même, après un import terminé avec
> des erreurs, les lignes en échec sont conservées : « Gérer les sessions en attente » permet
> de les reprendre ou de les supprimer.

---

## 7. Contrôler les listes de choix

Page *Bâtiments › Usage avancé › Résumé des colonnes select* (rôle ANALYSTE, GESTIONNAIRE ou
ADMIN).

Pour chaque champ à liste de choix, la page montre les **« Valeurs autorisées »** et, en
regard, chaque **« Valeur en base »** réellement présente dans le parc filtré :

- en vert avec ✓, une valeur conforme ;
- avec une liste déroulante, une valeur hors liste, à rattacher à une valeur autorisée.

C'est le moyen le plus rapide de repérer une valeur mal orthographiée, qui passerait inaperçue
dans le tableau.

![Résumé des colonnes select : pour le champ Usage, la liste des valeurs autorisées, puis une valeur en base rattachée à sa valeur cible, conforme.](captures/08-resume-colonnes-select.png)
*Pour le champ « Usage », les « Valeurs autorisées », puis chaque « Valeur en base » face à sa
« Valeur cible » : ici conforme, en vert avec ✓. Un champ sans valeur dans le parc filtré le
signale (« Aucune valeur trouvée en base pour ce parc / filtre actif »).*

Le bouton **« Appliquer le mapping aux bâtiments filtrés »** réécrit ces valeurs sur tout le
parc filtré : il est réservé au rôle **ADMIN**. Sans ce rôle, la page indique « Des valeurs
sont à remapper, mais l'application demande le rôle ADMIN ».

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
