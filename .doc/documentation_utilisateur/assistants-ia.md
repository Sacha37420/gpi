# Les assistants IA

<!-- pour: gestionnaire, admin -->

Deux pages portent, sur leur droite, un panneau **« Assistant IA »** : *Importer des bâtiments*
et *Paramétrer le groupe*. On y dialogue avec un assistant qui lit la page, cherche
l'information et **propose** des changements. Rien n'est appliqué sans votre validation.

Les assistants utilisent **Albert**, le service d'IA de l'État (DINUM). Le panneau le rappelle
en permanence : « Vos messages et le contenu de cette page sont envoyés à Albert, le service
d'IA de l'État (DINUM). »

---

## 1. Les assistants disponibles

| Page | Assistant | Ce qu'il fait | Rôle |
|---|---|---|---|
| Importer des bâtiments | **Création du parc** | Recherche les bâtiments d'une collectivité dans les sources publiques et propose de les ajouter au parc, sources à l'appui. | GESTIONNAIRE, membre du parc |
| Importer des bâtiments | **Correspondance des colonnes** | Revoit l'association entre votre fichier et les champs du parc, et explique chaque changement. | GESTIONNAIRE, membre du parc |
| Paramétrer le groupe | **Carte d'identité** | Répond à vos questions sur la carte d'identité d'un bâtiment et prépare les modifications demandées. | ADMIN, membre du parc |
| Paramétrer le groupe | **Tableau de bord** | Idem pour le tableau de bord statistique du parc. | ADMIN, membre du parc |
| Paramétrer le groupe | **Page carte** | Idem pour la page carte : règles des fonds, données affichées sur les bâtiments, flux WFS. | ADMIN, membre du parc |

Sans le rôle requis, le panneau indique : « Votre rôle ne donne accès à aucun assistant sur ce
parc. » Sans parc choisi : « Choisissez un parc pour utiliser l'assistant. »

Quelques exemples de demandes, tels que l'application les propose :

- *Création du parc* : « Crée le parc de la commune de Nîmes à partir des sources
  publiques. » ; « Retrouve les écoles de la ville et propose-les comme sites. » ; « Quels
  bâtiments la BDNB rattache-t-elle à notre SIREN ? »
- *Correspondance des colonnes* : « Vérifie la correspondance automatique et corrige ce qui te
  semble faux. » ; « Pourquoi certaines colonnes ne sont-elles pas associées ? »
- *Carte d'identité* : « Ajoute l'année de construction sous l'adresse. » ; « Ajoute les besoins
  de chauffage et de froid calculés, en tuiles, avec la mention du résultat périmé. »
- *Tableau de bord* : « Ajoute une répartition des bâtiments par usage. » ; « Ajoute un
  récapitulatif du contrôle qualité des capteurs, avec ce qu'il reste de fiable. »
- *Page carte* : « Que voit-on au survol d'un bâtiment ? » ; « Ajoute une règle : la zone de
  risque RGA vient de l'attribut de niveau du fond des argiles. »

Pour la création du parc, l'assistant interroge des sources publiques : recherche d'une
collectivité par son nom (SIREN, siège, établissements), bâtiments possédés d'après la BDNB,
RNB, data.gouv.fr, services cartographiques publics (ArcGIS, Opendatasoft, WFS, GeoJSON),
pages web publiques et recherche web. Chaque étape apparaît dans le détail de sa réponse.

Les assistants d'affichage connaissent les champs du parc, y compris les **colonnes projetées
par les modules** (« BT … », « PR … ») : ils peuvent les afficher, mais ne proposent jamais de
les remplir.

---

## 2. Utiliser le panneau

<!-- etapes -->

1. Ouvrez le panneau par la languette **« Assistant IA »** (il se replie de la même façon).
2. Choisissez l'assistant parmi les boutons proposés. Une description et des exemples
   s'affichent ; cliquer sur un exemple le recopie dans la zone de saisie, **à compléter avant
   l'envoi**.
3. Choisissez au besoin le **« Modèle »** ; le choix automatique convient en général. Le
   panneau indique la clé Albert employée, avec un lien vers « Mes paramètres ».
4. Rédigez votre message, puis **« Envoyer »** (Entrée envoie, Maj+Entrée va à la ligne).
5. Patientez : « L'assistant travaille. Cela peut prendre quelques minutes. »
6. Lisez la réponse. Le repli des actions détaille chaque étape (« Réussi » ou « Échec »).
   Sous la réponse, une ligne indique la consommation de la demande.
7. Traitez les **propositions** (§ 3).

« Nouvelle conversation » repart de zéro. S'il reste des propositions non traitées, le panneau
prévient qu'elles seront perdues et demande de confirmer par « Repartir de zéro ».

**En cas de problème**

- « L'assistant s'est arrêté avant la fin de son travail » : cliquez sur **« Continuer »**.
- En cas d'erreur, votre message reste dans le fil : **« Réessayer »**, **« Modifier mon
  message »** ou, si le modèle est en cause, **« Essayer un autre modèle »**. Si la clé Albert
  est en cause, un lien ouvre « Mes paramètres ».
- Si Albert est indisponible, les assistants restent visibles mais l'envoi est suspendu ; le
  message dit pourquoi.

---

## 3. Les propositions

### Sur le paramétrage du groupe : un gabarit modifié

La proposition décrit le changement : éléments **ajoutés**, **retirés** (signalés par un
avertissement, car c'est la perte la plus discrète), **modifiés**, grille modifiée, puis les
avertissements et erreurs.

- **« Appliquer à l'éditeur »** pose la proposition dans l'éditeur de la page. **Elle n'est pas
  enregistrée** : vérifiez l'aperçu, puis enregistrez dans la page.
- « Ignorer » l'écarte (« Annuler » la fait revenir).
- Si le serveur refuse la proposition, le panneau le dit ; reformulez la demande. « Voir la
  proposition refusée » en montre le contenu.

### Sur la page carte : des flux WFS

L'assistant Page carte peut proposer d'ajouter ou de retirer des fonds venant d'un service
WFS (Géorisques par défaut). **Ces changements valent pour toute l'instance, donc pour tous les
groupes.** « Appliquer à l'instance » transmet la proposition à la section « Flux WFS » de la
page, qui demande confirmation puis affiche ce que le service a accepté.

### Sur l'import : une correspondance de colonnes

La proposition liste, colonne par colonne et valeur par valeur, l'association actuelle, la
nouvelle (« ne pas importer », « ignorer ») et la raison. **« Appliquer ces changements »** les
reporte dans le tableau de correspondance de la page, où ils portent le badge « Modifié par
l'assistant » avec leur raison. **Vérifiez le tableau avant de lancer l'import** : rien n'est
importé sans « Déposer ».

### Sur l'import : des bâtiments ou des sites à ajouter

L'assistant Création du parc propose :

- des **bâtiments** (site, bâtiment, section et valeurs), avec leurs sources ;
- des **sites** à créer à partir d'une adresse : leurs bâtiments seront retrouvés au RNB lors
  de la création.

Un badge signale ce qui existe déjà (« Déjà au parc : mise à jour », « Site déjà au parc »).

1. Cochez **« Retenir cette proposition »** sur celles que vous gardez, ou ignorez les autres.
2. Cliquez sur **« Ajouter au parc (N) »** pour les propositions cochées, ou sur **« Tout
   ajouter »** puis **« Confirmer l'ajout »**.
3. Chaque proposition est **revérifiée par le serveur**, puis écrite. Le résultat s'affiche
   sous chacune : bâtiments écrits, valeurs refusées et motif. Pour un site : « Site créé :
   N bâtiment(s) d'après le RNB », ou « Aucun bâtiment trouvé au RNB : le site a été créé avec
   une seule ligne », ou, si le RNB ne répond pas, rien n'est créé.
4. La page d'import lance alors le calcul des bâtiments ajoutés et en donne le bilan (réussis,
   en échec, bâtiments à recalculer).

---

## 4. Les autres usages de l'IA

Albert intervient aussi hors du panneau, toujours à votre demande :

- **pré-complétion** des champs lors de l'enrichissement depuis les référentiels publics, et
  **lecture de documents** (voir [Remplir et importer](remplissage-et-import.md), § 4) ;
- **« Expliquer les erreurs de calcul »** dans le formulaire bâtiment, et **« Expliquer ces N
  erreur(s) »** après un import (bâtiments, méthodes de calcul, relevés de capteurs) : ils
  regroupent les erreurs par cause et disent quoi traiter d'abord, sans rien corriger ;
- la **proposition de mappage** des données du parc vers les paramètres du bilan thermique, à
  la page *Bilan thermique › Parc (orchestration)* (ADMIN).

Ces appels sont décomptés de la clé Albert employée : celle de l'application, ou la vôtre si
vous l'avez renseignée dans « Mes paramètres » (voir [Prendre en main](prise-en-main.md),
§ 7).

---

*Mis à jour le 2026-11-26 à partir du code de la branche main.*
