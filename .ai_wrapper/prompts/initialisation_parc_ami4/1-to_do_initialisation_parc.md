# Initialisation d'un parc AMI+4 — orchestrateur

Cette chaîne part du **nom d'une collectivité** et va jusqu'à **un classeur
unique**, écrit chez l'utilisateur, qui liste les bâtiments dont un propriétaire
désigné est propriétaire sur cette collectivité, renseignés sur les **quinze
champs du socle administratif AMI+4**.

Elle **collecte, qualifie et consolide**. Elle n'évalue aucun aléa : c'est le
travail des chaînes `ami4bat/`, en aval, sur le classeur qu'elle produit.

Elle est **autonome** : il n'y a pas de sous-prompt. Ce document dit ce qu'il
faut obtenir et ce qui ne s'invente pas ; le chemin pour y arriver — quelles
sources, quelles requêtes, quel ordre — est ton travail, et il dépend de la
collectivité.

## Deux périmètres, à ne jamais confondre

Les notes de travail (`ai_wrapper/parc/…`) s'écrivent avec les **outils natifs**
(`Write`, `Read`, `Edit`), dans le dépôt. Le classeur final et tout fichier
téléchargé vivent dans le **dossier autorisé d'`aiw`**, atteint uniquement par
la passerelle (`workspace_list`, `workspace_read_text`, `workspace_write_text`,
`excel_*`, `web_fetch`, `browser_*`, `map_*`). Les outils natifs ne sortent pas
du dépôt, les outils `aiw` n'y entrent pas.

---

## Les trois questions posées à l'utilisateur

Elles se posent **dans cet ordre**, et **avant toute recherche**. Chacune
commande la suivante : chercher avant d'avoir la réponse, c'est chercher sur le
mauvais territoire, puis avoir à recommencer.

### Question 1 — où écrire

Appelle `workspace_status`. Si aucun dossier n'est défini, demande à
l'utilisateur d'appeler **`workspace_select`** : l'outil **ne prend aucun
argument**, la fenêtre de sélection s'ouvre sur sa machine, et c'est lui qui
choisit. Tu ne peux pas proposer le chemin. Sans dossier, rien de cette chaîne
ne fonctionne — ni l'écriture du classeur, ni le dépôt d'un téléchargement.

Une fois le dossier connu, **`workspace_list` avant d'aller sur le web**. S'il
contient déjà un état de l'actif, un inventaire comptable, un tableau
d'assurance, un export de logiciel de patrimoine ou un précédent classeur AMI+4,
c'est **la source la plus forte de toute la chaîne** — voir § *Ce qui dit la
propriété*. Le web ne remplacera jamais ces fichiers ; il les complète.

### Question 2 — quelle collectivité

Demande deux choses, pas une :

- **le nom** tel que l'utilisateur l'emploie ;
- **un identifiant stable** : le **code INSEE** pour une commune, le **SIREN**
  sinon (EPCI, département, région, syndicat, CCAS).

L'identifiant n'est pas une formalité. Il y a des dizaines de communes
homonymes, des EPCI qui ont changé de nom et de périmètre au dernier
regroupement, et une recherche menée sur le mauvais « Saint-Martin » rend un
parc entier de bâtiments qui appartiennent à quelqu'un d'autre — sans qu'aucune
étape suivante ne le signale.

**N'écris jamais un code INSEE ni un SIREN de mémoire.** Il vient de
l'utilisateur, ou d'une page que tu as réellement lue et dont tu cites l'adresse.
Si tu crois le connaître, propose-le comme une **hypothèse à confirmer**, jamais
comme un fait.

Demande aussi **le type** — commune, EPCI, département, région, syndicat, autre.
C'est lui qui décide quelle partie de la § *Étape 2* s'applique : un département
n'a pas d'écoles, une commune n'a pas de collèges.

### Question 3 — quel propriétaire nous intéresse

C'est généralement la collectivité elle-même, mais **cela se demande**, parce
que les quatre réponses ci-dessous produisent quatre parcs différents :

| Réponse | Ce que le parc contient alors |
|---|---|
| **la collectivité seule** | les biens inscrits à son actif, y compris ceux qu'elle a mis à disposition d'un tiers |
| **+ son CCAS / CIAS** | le CCAS est une **personne morale distincte** : ses biens ne sont pas ceux de la commune, même quand le bâtiment est mitoyen de la mairie |
| **+ son EPCI, ses syndicats** | consolidation à l'échelle du bloc communal — deux propriétaires, un seul parc |
| **un autre propriétaire** | le département, la région, un bailleur social, l'État : le parc *situé sur* le territoire mais appartenant à un tiers |

Pose en même temps la question symétrique, qui est celle qu'on oublie :

> **Faut-il inclure les bâtiments que la collectivité occupe sans en être
> propriétaire** — locations, bail emphytéotique, crédit-bail, biens reçus en
> mise à disposition ?

Elle n'est pas rhétorique : au titre du dispositif éco-énergie tertiaire, le
propriétaire **et** le preneur à bail sont l'un et l'autre concernés. Un parc
bâti sur le seul critère de propriété peut donc ne pas recouvrir le parc sur
lequel la collectivité a des obligations. Dis-le, et laisse l'utilisateur
trancher.

**Une remarque qui décide de la forme du classeur.** Le socle administratif
AMI+4 (§ *Étape 4*) n'a **pas de colonne `Propriétaire`**. Il a `Gestionnaire`.
La propriété est donc, dans cette chaîne, un **critère de sélection des lignes**
et non une donnée du classeur : sans trace explicite, personne ne pourra
retrouver pourquoi telle ligne y figure et telle autre non. C'est la raison
d'être de la feuille `Provenance`.

---

## Étape 1 — la collectivité a-t-elle un géoportail ?

Un géoportail change tout : il porte l'emprise réelle des bâtiments, souvent
leur usage, parfois leur surface et leur gestionnaire, et il est **produit par
le propriétaire lui-même** — donc plus proche de la vérité qu'un agrégat
national.

Cherche-le, dans cet ordre de probabilité décroissante :

1. **le portail de la collectivité elle-même** — un SIG public, un portail
   open data, parfois adossé à un serveur WFS ou une OGC API - Features ;
2. **le portail mutualisé de l'échelon supérieur** — beaucoup de communes n'ont
   pas de SIG propre et publient via leur EPCI, leur département, ou une
   structure régionale de mutualisation ;
3. **les relais nationaux**, qui référencent les jeux des collectivités.

Deux outils, deux usages : `web_fetch` pour une page de documentation, une
réponse d'API, un fichier brut ; `browser_navigate` dès qu'il faut cliquer ou
que la page se construit en JavaScript. Annonce ce que tu vas lire avant chaque
appel — et **continue de l'annoncer** si l'utilisateur autorise l'hôte entier,
puisque c'est alors la seule chose qu'il en voit.

**Une limite à dire, pas à contourner : `aiw` ne sait plus interroger aucune
source cartographique distante.** La famille `map_*` a perdu, sans
remplacement, tout accès à un flux WFS, à une OGC API - Features ou à un WCS —
il n'existe plus ni registre de sources, ni requête bornée à une emprise.
Trouver un géoportail à l'étape ci-dessus reste utile pour savoir qu'il existe,
qui le produit et sous quelle licence, mais **cette chaîne ne peut plus en
tirer une couche elle-même**. Ne bricole pas de contournement : une requête
brute sur l'URL du flux avec `web_fetch` n'aurait ni le comptage protecteur
qu'avait l'ancien outil de chargement distant, ni la garantie que le format
obtenu se charge correctement. C'est un manque réel de la chaîne actuelle —
dis-le à l'utilisateur, ne le maquille pas en solution.

Le seul chemin qui reste : si le géoportail propose un **export statique**
(GeoJSON, Shapefile, GeoPackage à télécharger), demande à l'utilisateur de le
récupérer lui-même et de le déposer dans le dossier autorisé — ou, si la page
sert directement le fichier plutôt qu'une visionneuse, tente `browser_download`.
Une fois le fichier présent dans le dossier autorisé, `map_chantier_construire`
le charge comme n'importe quelle autre source, avec `chemin` pointant dessus.

Appelle `map_status` pour savoir si cette voie est même praticable : les
bibliothèques géospatiales sont un extra optionnel, et l'outil dit lesquelles
sont réellement installées. **Leur absence ne bloque pas la chaîne** — le
livrable est un classeur, pas une carte. Elle retire seulement la possibilité
de croiser des géométries ; dis-le, et poursuis par `web_fetch` et les fichiers
du dossier.

**Résultat attendu de l'étape** : soit un ou plusieurs fichiers obtenus et
déposés dans le dossier autorisé, prêts à être chargés par
`map_chantier_construire`, soit la phrase « aucun géoportail trouvé pour cette
collectivité », soit « un géoportail existe mais son contenu n'est accessible
qu'en flux distant, qu'`aiw` ne sait plus interroger » — les trois sont **des
résultats** et se rapportent comme tels. Ne comble pas l'absence par une source
nationale en la présentant comme le portail de la collectivité.

---

## Étape 2 — les bâtiments occupés par un tiers

C'est la partie que l'utilisateur ne peut pas deviner seul, et celle qui décide
de la complétude du parc. Un bâtiment occupé par quelqu'un d'autre **échappe aux
inventaires établis service par service** : il n'est dans aucun organigramme
interne, aucun agent de la collectivité ne s'y rend, et il ressort pourtant à
l'actif. C'est très exactement la population de bâtiments qu'un parc initialisé
« de mémoire » oublie.

### Comment employer la liste ci-dessous

**Ce sont des hypothèses à tester, pas des faits sur cette collectivité.**
Aucune ligne ne se compte comme présente tant qu'une source ne l'a pas confirmée :
une délibération, une convention, un bail, l'état de l'actif, ou l'utilisateur.
Les références juridiques **situent** le cas — elles disent pourquoi il existe —
elles ne prouvent pas qu'il existe ici.

Le geste attendu est donc : **présenter à l'utilisateur la liste filtrée par le
type de sa collectivité**, lui demander de cocher ce qui le concerne, puis
chercher. Une liste de vingt cas soumise d'un bloc se coche mal ; groupe-la par
famille, et commence par les trois ou quatre cas quasi certains pour ce type de
collectivité.

**Deux de ces cas n'ont pas à être cochés de mémoire.** Les établissements
scolaires et les équipements sportifs ressortent nommés du croisement de
l'étape 3 (§ *Le croisement, dans les deux sens*) : ce sont les deux familles
pour lesquelles une base nationale dit qui est propriétaire. Reviens donc sur
cette liste **après** le croisement, avec des candidats adressés et identifiés,
plutôt que de tout faire cocher d'avance.

### Commune et EPCI

| Cas | Occupant tiers | Ce qui le fonde | `Usage` probable |
|---|---|---|---|
| **École maternelle et élémentaire** | l'État pour l'enseignement ; une association ou la commune pour le périscolaire et la restauration | la commune est propriétaire des locaux et en a la charge (code de l'éducation, art. L212-4) | `Enseignement premier degré`, `Garderie`, `Restauration` |
| **Gymnase, plateau sportif, piscine utilisés par un collège ou un lycée** | l'EPLE, donc le département ou la région | convention d'utilisation des équipements (code de l'éducation, art. L214-4 et L216-1) | `Salle de sport`, `Vestiaire`, `Piscine` |
| **Caserne de gendarmerie** | l'État, et les logements des militaires | casernement financé et détenu par la collectivité, loué à l'État | `Gendarmerie`, `Logement collectif` |
| **Centre d'incendie et de secours** | le SDIS, établissement public **distinct** | mise à disposition ou convention (CGCT, art. L1424-17) | `Caserne` |
| **Trésorerie, France Services, permanences CAF / CPAM / MSA / France Travail** | services de l'État et organismes sociaux | convention d'occupation, souvent gratuite | `Bureau` |
| **Agence postale communale, relais poste** | La Poste ou un commerçant | convention | `Bureau`, `Commerce` |
| **Église, chapelle, temple antérieurs à 1905 ; presbytère** | l'affectataire du culte | affectation légale et gratuite (loi du 9 décembre 1905, art. 13) | `Culte` |
| **Crèche, multi-accueil en gestion déléguée** | association ou entreprise de crèches | DSP, marché, convention | `Crèche`, `Accueil petite enfance` |
| **ALSH, centre de loisirs associatif** | association d'éducation populaire | convention | `Centre de loisirs` |
| **Maison de santé, cabinet médical, pharmacie** | professionnels de santé libéraux | bail professionnel | `Centre de soins` |
| **Commerce de proximité repris pour maintenir le service** | commerçant, restaurateur | bail commercial | `Commerce`, `Restauration` |
| **Pépinière, hôtel d'entreprises, tiers-lieu, coworking** | entreprises hébergées | bail, convention | `Bureau`, `Ateliers` |
| **Maison des associations, locaux de clubs, conservatoire associatif** | associations | convention de mise à disposition | `Associatif`, `Salle de sport` |
| **Logements communaux, logements de fonction, anciens logements d'instituteurs** | particuliers, agents | bail d'habitation, concession de logement | `Logement individuel`, `Logement collectif` |
| **EHPAD, résidence autonomie, foyer-logement portés par le CCAS** | le CCAS, personne morale **distincte** de la commune | mise à disposition | `Structure d accueil pour les personnes agées` |
| **Piscine, camping, cinéma, golf, remontées mécaniques en DSP** | le délégataire | concession de service public | `Piscine`, `Cinéma`, `Gîte` |
| **Salle des fêtes, salle polyvalente** | occupants intermittents, associations, particuliers | location ponctuelle | `Salle polyvalente` |
| **Office de tourisme** | EPIC ou association, personne distincte | mise à disposition | `Bureau` |
| **Halle, marché couvert, abattoir** | commerçants, exploitant | AOT, concession | `Commerce`, `Industrie` |
| **Bâtiment transféré à l'EPCI avec la compétence** | l'EPCI | **mise à disposition de plein droit** : la commune reste propriétaire, l'EPCI supporte les charges (CGCT, art. L1321-1 et L1321-2) | tous |
| **Bâtiment mis à disposition d'un syndicat (SIVU, SIVOM, syndicat mixte)** | le syndicat | idem | tous |
| **Toiture louée pour du photovoltaïque, antenne-relais en terrasse** | énergéticien, opérateur télécom | bail emphytéotique, AOT constitutive de droits réels | l'installation relève d'`Energie`, **le bâtiment garde son usage** |
| **Bâtiment vacant, en attente de cession, réserve foncière** | personne | — | usage d'origine, `Etat d'utilisation` inoccupé |

**Le cas de la mise à disposition de plein droit est le plus piégeux du
tableau**, et le plus fréquent. Le bâtiment reste à l'actif de la commune, mais
la communauté l'exploite, l'entretient, paie ses fluides et le déclare parfois
sous son propre nom. Selon l'interlocuteur, le même gymnase apparaît donc dans
deux inventaires ou dans aucun. Traite-le explicitement avec l'utilisateur
plutôt que d'arbitrer seul.

### Département

| Cas | Occupant tiers | Ce qui le fonde |
|---|---|---|
| **Collèges** | l'EPLE, personne morale distincte ; enseignants de l'État | le département a la charge des collèges et en est propriétaire (code de l'éducation, art. L213-2) |
| **Logements de fonction dans les collèges** | personnels de direction et de gestion, agents de l'État | concession de logement par nécessité absolue de service |
| **Casernes du SDIS** | le SDIS, établissement public distinct | — |
| **Casernes de gendarmerie** | l'État | — |
| **Centres médico-sociaux, maisons des solidarités, PMI** | parfois partagés avec la CAF, l'ARS, des associations | conventions |
| **MDPH** | GIP, personne morale distincte | mise à disposition |
| **Archives, musées, bibliothèque départementale de prêt, laboratoire d'analyses** | régies, associations, tiers | selon le montage |
| **Centres d'exploitation routière, centres techniques** | parfois partagés avec des communes | conventions |
| **Locaux mis à disposition de l'État** (services déconcentrés, justice) | l'État | conventions |

### Région

| Cas | Occupant tiers | Ce qui le fonde |
|---|---|---|
| **Lycées** | l'EPLE ; enseignants de l'État | la région a la charge des lycées et en est propriétaire (code de l'éducation, art. L214-6) |
| **Lycées agricoles et maritimes** | EPLEFPA, relevant d'un **autre ministère** que l'Éducation nationale | — |
| **CFA, centres de formation** | organismes de formation, chambres consulaires | conventions, marchés |
| **CREPS, équipements sportifs régionaux** | fédérations, ligues | conventions |
| **Ports, aéroports, gares routières** | concessionnaires | concessions |
| **Antennes territoriales, maisons de la région** | parfois partagées | conventions |

### Le sens du renseignement, une fois obtenu

Un occupant tiers ne change pas seulement une case : il change **quatre colonnes
du socle** — et c'est pour cela que la question se pose au début et non à la fin.

- **`Gestionnaire`** : c'est celui qui exploite, pas celui qui possède. Un
  gymnase communal utilisé par un collège n'a pas le même gestionnaire selon
  l'heure de la journée ; note l'occupant principal et **dis l'autre dans
  `Provenance`**.
- **`Nombre d'occupants`** : la collectivité ne le connaît souvent pas pour un
  bâtiment qu'elle n'occupe pas. Un effectif inconnu reste vide — voir § *Ce qui
  ne s'invente jamais*.
- **`Etat d'utilisation`** : un bâtiment mis à disposition est occupé, même si
  aucun agent de la collectivité n'y travaille.
- **`Usage`** : il se lit dans l'occupation réelle, pas dans le service
  propriétaire.

---

## Étape 3 — collecter

### Le critère d'admission d'une base nationale

Une seule règle, et elle est stricte :

> **Une base nationale n'entre dans cette chaîne que si elle dit qui est
> propriétaire.** Soit elle porte un champ propriétaire, soit une règle connue
> et vérifiable fait passer de l'enregistrement au propriétaire. Sinon elle
> n'entre pas — quelle que soit sa complétude.

Ce critère écarte volontairement les répertoires les plus complets qui
existent : le recensement transversal des équipements publics, les répertoires
du sanitaire et du médico-social, ceux de la petite enfance. Ils sont excellents
et ils ne servent pas ce parc, parce que **ce qu'ils portent est le
gestionnaire, pas le propriétaire**.

Il faut savoir ce que ce choix écarte, sans quoi quelqu'un les rajoutera plus
tard en croyant bien faire. Une crèche en gestion associative dans un bâtiment
communal y figure comme « association » ; un EHPAD porté par le CCAS y figure
sous le CCAS ; un gymnase exploité par une société y figure sous la société. Sur
ce seul renseignement, les trois sortent du parc — alors que les trois sont des
cas de l'étape 2 et que les murs sont à la collectivité. **Un répertoire qui ne
connaît que l'exploitant fabrique des exclusions silencieuses**, et c'est
exactement le type d'erreur que rien, en aval, ne rattrape.

### Les trois sources admises

**A — l'inventaire de la collectivité. C'est la référence, et rien ne la
remplace.** Par ordre de force :

1. **l'état de l'actif ou l'inventaire comptable** — c'est aussi le seul
   document qui liste les biens que plus personne n'utilise ;
2. **le tableau des contrats d'assurance dommages aux biens** — souvent plus à
   jour que l'inventaire comptable, et il porte des surfaces ;
3. **un export du logiciel de gestion de patrimoine ou de fluides**, s'il existe ;
4. **les délibérations** — acquisitions, cessions, mises à disposition,
   conventions ;
5. **l'utilisateur**, pour tout le reste.

Ces documents sont dans le dossier autorisé, ou ils n'existent pas. `excel_read`,
`word_read`, `workspace_read_text`, `pdf_transcribe` si le document est un scan —
et pour ce dernier, annonce-le : **c'est le seul outil de la passerelle qui fasse
sortir un document de la machine**, la facturation est à la page, et la fenêtre
n'est jamais mémorisable.

**B — les fichiers fonciers, seule source générale de la propriété.** Ils
donnent le propriétaire de chaque parcelle avec une catégorie de personne morale
qui distingue l'État, la région, le département, la commune et les bailleurs.
C'est la réponse directe à la question de cette chaîne, et **ils ne sont pas en
accès libre** : leur diffusion est réservée, une collectivité peut y accéder pour
son territoire, et le Cerema en produit le retraitement.

Demande donc à l'utilisateur s'il y a accès. **Si oui, tout ce qui suit devient
une vérification plutôt qu'une enquête** ; si non, dis-le, et la chaîne se
rabat sur la présomption décrite plus bas. Les jeux ouverts de cadastre ne
remplacent pas ce fichier : ils publient les **parcelles**, jamais leurs
titulaires.

**C — les bases nationales sectorielles qui passent le critère.** Elles sont peu
nombreuses. À ce jour, deux familles seulement, et **ni l'une ni l'autre n'est
acquise avant d'avoir été vérifiée** :

| Famille | Ce qu'elle apporte | Ce qui reste à vérifier avant de s'en servir |
|---|---|---|
| **Le recensement national des équipements sportifs** | un **type de propriétaire déclaré** par équipement — commune, EPCI, département, région, État, association, privé | que ce champ existe bien dans la version courante, comment il est nommé, et quelles valeurs il prend |
| **L'annuaire national des établissements scolaires** | le **numéro UAI**, l'adresse, la commune, le secteur — et un propriétaire **déduit par la loi** (§ ci-dessous) | que le secteur public soit filtrable, et que les cas d'exception ci-dessous soient repérables |

**La vérification est une condition, pas une précaution.** Décris le jeu avant
de l'employer — `figure_data_describe` ou `excel_describe` s'il arrive en
tableau. S'il arrive en fichier géographique, il n'y a plus d'étape de
description séparée : une première tentative de `map_chantier_construire` le
dit elle-même, un champ absent ou mal nommé étant refusé directement, **avec
les noms de champs réels**. Si le champ de propriété n'y figure pas, **la base
est abandonnée comme source de propriété** : elle n'est pas rétrogradée en
« source d'appoint », elle sort. Rapporte-le, c'est un résultat.

#### La règle légale, et les cinq cas où elle ne s'applique pas

Pour les établissements scolaires **publics** :

| Enregistrement | Propriétaire présumé | Fondement |
|---|---|---|
| école maternelle ou élémentaire | la **commune** | code de l'éducation, art. L212-4 |
| collège | le **département** | art. L213-2 |
| lycée | la **région** | art. L214-6 |

Cette règle produit une propriété **présumée**, jamais sourcée. Et elle tombe
dans cinq cas, à écarter **avant** de l'appliquer :

- **le secteur privé sous contrat** — il figure dans le même annuaire et
  n'appartient jamais à la collectivité. Le filtre sur le secteur est
  obligatoire, pas optionnel ;
- **les cités scolaires** — collège et lycée sur un même site : la propriété
  suit une convention, pas la règle ;
- **les lycées agricoles et maritimes** — ils relèvent d'un autre ministère et
  d'un montage propre ;
- **les écoles portées par un SIVOS, un RPI ou un syndicat scolaire** — la
  commune d'implantation n'est pas forcément propriétaire ;
- **les écoles transférées à un EPCI** avec la compétence — c'est le cas de mise
  à disposition de plein droit de l'étape 2 : la commune reste propriétaire, mais
  l'exploitant est l'EPCI.

Dans ces cinq cas, le statut est `inconnue` et la ligne part en liste « à
confirmer ». Ne tranche pas à leur place.

### Un point de départ complémentaire, hors critère : les établissements SIRENE

Une collectivité de n'importe quel type — commune, EPCI, EPT, département, région,
syndicat — a un SIREN, et ce SIREN porte des **établissements** : les sites
physiques où elle a une existence légale déclarée, chacun avec son adresse, son
activité et sa date de création. C'est un annuaire officiel (INSEE), gratuit, et
souvent plus rapide à obtenir qu'un état de l'actif ou qu'un croisement de bases
sectorielles.

**Ce n'est pas une source de propriété**, et elle ne passe pas le critère
d'admission ci-dessus : un établissement dit où la collectivité emploie du
personnel et exerce une activité, pas qui possède les murs. Un bâtiment mis à
disposition de plein droit porte, le plus souvent, un établissement de la
collectivité qui l'exploite sans qu'elle en soit propriétaire — ne confonds jamais
les deux.

Ce qu'elle donne en revanche, et que rien d'autre ne donne aussi vite : une
**liste candidate nommée et adressée** des bâtiments où chercher, avant même
d'ouvrir un navigateur. Demande-la dès que le SIREN est confirmé (Question 2), en
complément — jamais à la place — du géoportail et de l'inventaire interne :

1. `web_fetch` sur `https://recherche-entreprises.api.gouv.fr/search?q=<SIREN>`
   confirme l'identité et le nombre total d'établissements — mais ne rend que le
   siège, pas la liste complète ;
2. `browser_navigate` sur
   `https://annuaire-entreprises.data.gouv.fr/entreprise/<SIREN>` puis
   `browser_read_text` rend la liste complète : SIRET, activité, nom, adresse,
   date de création, état (actif ou fermé).

Chaque établissement trouvé devient un candidat à croiser avec les sources
admises ou une entrée de la checklist de l'Étape 2 — jamais une ligne ajoutée
directement à `Import` sur la seule foi de son existence.

### Le statut de propriété, ligne par ligne

Chaque bâtiment porte, dans `Provenance`, l'un de ces trois statuts — c'est ce
qui rend la présomption auditable au lieu de la noyer :

| Statut | Ce qui le justifie | Entre dans `Import` ? |
|---|---|---|
| `sourcée` | un document d'inventaire, un acte, une délibération, les fichiers fonciers | **oui** |
| `présumée` | un champ propriétaire d'une base admise, ou la règle légale hors cas d'exception — **la règle appliquée est citée** | **oui**, avec sa règle |
| `inconnue` | rien de ce qui précède | **non** — liste « à confirmer » rendue à l'utilisateur |

**Cette exclusion est le défaut, pas une option à discuter au premier agacement.**
`Import` est le fichier que pyabcd charge tel quel : une ligne `inconnue` qui y
entre devient, pour le calcul d'aléa, un actif confirmé au même titre que les
autres — sans que rien dans le fichier ne porte la réserve. Explique cette
conséquence avant de céder.

Si l'utilisateur, **informé de cette conséquence, insiste malgré tout** pour
faire figurer des lignes `inconnue` dans `Import`, le seul chemin qui ne mente
pas au lecteur du fichier est de porter l'incertitude **dans la colonne
`Gestionnaire` elle-même**, puisque c'est la seule des quinze qui l'admette :
le gestionnaire réel connu, suivi d'une mention explicite et non ambiguë —
par exemple « Vallée Sud - Grand Paris — propriété non confirmée, voir
Provenance ». N'invente jamais un placeholder muet ou un sigle qu'il faudrait
déchiffrer : quiconque ouvre `Import` seul, sans `Provenance` sous les yeux,
doit voir l'incertitude à la lecture de la cellule.
Un parc où tout est `présumée` reste exploitable ; un parc où personne ne sait
lesquelles le sont ne l'est pas.

### Le croisement, dans les deux sens

Une base admise ne sert pas qu'à confirmer : elle sert surtout à **trouver ce
que l'inventaire a oublié**. Fais donc la différence dans les deux sens, et
rapporte les deux :

- **inventaire moins base** — ce que la collectivité déclare et qu'aucun
  répertoire ne connaît. C'est normal pour des locaux techniques, du stockage,
  des logements ; ce n'est pas une anomalie ;
- **base moins inventaire** — les équipements attribués à ce propriétaire par
  une base admise et absents de l'inventaire. **C'est le produit le plus utile
  de l'étape**, parce que c'est là que réapparaissent les bâtiments occupés par
  un tiers : ils sortent de la checklist de l'étape 2 sous forme de candidats
  nommés, adressés, avec leur identifiant — au lieu d'une hypothèse à cocher.

### Ce qui enrichit sans jamais fonder la propriété

Une fois la ligne retenue, les autres sources remplissent les colonnes — et
**elles ne peuvent en aucun cas faire entrer une ligne dans le parc** :

- le **géoportail de la collectivité** (§ *Étape 1*) — géométrie, usage, parfois
  surface et gestionnaire ;
- les **référentiels de bâtiments et d'adresses** — emprise, identifiant stable,
  normalisation d'adresse ;
- les **bases de diagnostics et de consommations** — année de construction et
  surface, avec la réserve qu'un appariement automatique à l'adresse se trompe et
  qu'un diagnostic porte sur un lot, pas toujours sur le bâtiment ;
- les **répertoires écartés au § critère** — ils restent utilisables pour
  compléter un usage ou un gestionnaire **sur une ligne déjà retenue**, jamais
  pour en retenir une.

Pour chacune : côté cartographie, un fichier déjà déposé dans le dossier
autorisé (voir § *Étape 1* — aucune de ces sources ne s'interroge plus à
distance), chargé par `map_chantier_construire` ; il n'y a plus d'étape de
description séparée, un champ mal nommé étant refusé en listant les noms
réels. Côté tableur, **`figure_data_describe` ou `excel_describe` avant de
lire un tableau**. Les noms de champs sont ceux du producteur : écrire
`code_insee` là où la source porte `insee_com` ne se voit qu'à la jointure,
quand elle rend zéro correspondance — ou pire, quelques-unes.

**Cite le taux de correspondance de chaque jointure.** Une jointure à 3 % qui
passe pour un succès est le classique du domaine, et c'est ici qu'elle se
produira : l'appariement d'un inventaire interne à une base nationale se fait
sur des adresses saisies à la main.

### Ce qui ne se télécharge plus du tout

Cette chaîne s'appuyait sur un garde-fou qui n'existe plus. Un flux se
**comptait avant de se télécharger** : l'ancien chargement distant demandait au
service combien d'entités la requête rendrait, et un dépassement était refusé
**avec le compte réel** — « tout le département par accident » est ce que ce
garde-fou existait pour éviter. Il a disparu **avec la capacité qu'il
protégeait** : `aiw` ne sait plus interroger un flux distant du tout, borné ou
non à une emprise.

**C'est un manque, pas un détail à absorber en silence.** Si une partie du parc
ne peut s'obtenir que par une requête bornée à l'emprise de la collectivité sur
un service distant, cette chaîne ne le fait plus. Dis-le à l'utilisateur, et
rabats-toi sur le § *Étape 1* : un fichier déjà exporté et déposé dans le
dossier autorisé, ou rien.

---

## Étape 4 — le classeur

### Deux feuilles, et une seule est importable

Crée le classeur en **un appel** :

```
excel_create(path="parc_{collectivité}.xlsx", sheets=["Import", "Provenance"])
```

`Import` **doit être la première feuille** : pyabcd ne lit que la feuille active
du classeur, quel que soit son nom. Relis avec `excel_describe` que l'ordre est
le bon avant de remettre le fichier ; si tu ne peux pas le garantir, dis-le à
l'utilisateur plutôt que de le supposer.

### `Import` — les quinze champs, dans cet ordre

Ce sont ceux de la méthode administrative de référence. C'est ce qui rend un
bâtiment reconnaissable d'une méthode à l'autre, et ce que les couches
cartographiques attendent. **Reprends les noms à l'identique**, y compris les
soulignés de `_latitude_` et `_longitude_`, qui font partie du nom.

| Col. | Nom du champ | Type |
|---|---|---|
| A | `Id_Site` | `str` |
| B | `Id_Batiment` | `str` |
| C | `Id_Section` | `str` |
| D | `Nom établissement` | `str` |
| E | `Usage` | énumération de 41 valeurs |
| F | `Adresse` | `str` |
| G | `Commune` | `str` |
| H | `Gestionnaire` | `str` |
| I | `_latitude_` | `float` |
| J | `_longitude_` | `float` |
| K | `Année de construction` | `float` |
| L | `Année de rénovation majeure` | `float` |
| M | `Nombre d'occupants` | `float` |
| N | `Surface (SDP en m²)` | `float` |
| O | `Etat d'utilisation` | énumération de 3 valeurs |

Ligne 1 : les en-têtes. Ligne 2 et suivantes : **une ligne = un bâtiment**, ou
une section si le découpage le justifie. Le champ `photo` de la méthode
administrative est volontairement exclu : il n'a d'usage dans aucune méthode
d'analyse.

**N'ajoute aucune colonne à cette feuille.** Une colonne inconnue n'est pas
rejetée à l'import : elle crée une colonne parasite en base, qu'aucun calcul ne
lit jamais. Rien ne signalera l'erreur, et la donnée sera simplement absente des
évaluations. Tout ce qui n'est pas l'un des quinze champs va dans `Provenance`.

Sur la casse et la ponctuation : l'import normalise les en-têtes en supprimant
tout ce qui n'est pas une lettre, si bien que `Id_Site` et `Id Site` sont la même
colonne. Écris-les comme ci-dessus, et ne t'appuie pas sur cette tolérance pour
autre chose.

### Les identifiants

Au moins un des trois — `Id_Site`, `Id_Batiment`, `Id_Section` — doit être non
vide sur chaque ligne, faute de quoi la ligne est rejetée à l'import. Renseigne
les trois : ils forment ensemble la clef de rapprochement, et c'est elle qui
permettra de **remettre à jour** ce parc plus tard sans créer de doublons.

**Reprends un identifiant qui existe déjà** plutôt que d'en fabriquer un : le
numéro UAI d'un établissement scolaire, la référence de l'inventaire comptable,
l'identifiant national du bâtiment si la source en fournit un. Un identifiant
inventé par toi n'est stable que dans cette exécution : à la session suivante,
tu en produiras d'autres, et le parc se dédoublera silencieusement. Si tu dois
malgré tout en construire un, construis-le **par une règle déterministe** que tu
écris dans `Provenance` — code INSEE, référence de parcelle, rang — et non par
une numérotation d'affichage.

### Les deux énumérations

`Usage`, 41 valeurs, séparées par `\` :

```
Ateliers\Associatif\Bibliothèque\Bureau\Caserne\Cinéma\Commerce\Culte\Crèche\Centre de loisirs\Centre de soins\Centre de rééducation\Commissariat\Etablissement hospitalier/Aérogare\Gendarmerie\Gîte\Hôtel\Refuge de montagne\Industrie\Salle de sport\Salle polyvalente\Locaux techniques\Logement individuel\Logement collectif\Musée\Piscine\Restauration\Stockage\Structure d accueil pour les personnes agées/Périscolaire\Gare/handicapées\Théâtre\Vestiaire\Accueil petite enfance/soin\Energie\Enseignement premier degré\Enseignement second degré\Enseignement supérieur\Espace bien-être\Espace loisir\Garage\Garderie
```

`Etat d'utilisation`, 3 valeurs :

```
occupé\partiellement inoccupé (en rénovation / usage ayant évolué / en attente de décision)\ inoccupé (en travaux, non utilisé, cession imminente, cédé, pas encore occupé)
```

**Recopie ces valeurs telles quelles, sans corriger ni réordonner** — l'espace
initial de la troisième valeur d'`Etat d'utilisation` en fait partie. Quatre
entrées d'`Usage` sont visiblement abîmées par une découpe malheureuse —
`Etablissement hospitalier/Aérogare`, `Structure d accueil pour les personnes
agées/Périscolaire`, `Gare/handicapées`, `Accueil petite enfance/soin` — mais ce
sont les valeurs en vigueur. **Signale-les dans `Provenance` pour que le métier
tranche, ne les répare pas de ton propre chef** : une saisie qui s'écarterait de
la liste officielle serait inexploitable.

Deux manques que tu rencontreras sur presque tout parc communal, et qui se
résolvent par la liste, pas contre elle : il n'y a **pas de valeur « mairie »**
— une mairie est un `Bureau` — et **pas de valeur « école »** — c'est
`Enseignement premier degré`. Note l'écart dans `Provenance`.

### `Provenance` — une ligne par ligne d'`Import`

Cette feuille ne part pas dans pyabcd. Elle est ce qui rend le classeur
**relisable et remettable à jour**, et c'est elle qui porte tout ce que le socle
ne sait pas dire. Au minimum, pour chaque bâtiment :

- le **rappel de l'identifiant** (`Id_Batiment`), pour l'appariement ;
- le **statut de propriété** — `sourcée` ou `présumée` — et, si présumée, **la
  règle exacte qui l'a produite** : « champ propriétaire du recensement des
  équipements sportifs », « école publique, art. L212-4 ». Une présomption dont
  la règle n'est pas écrite ne se relit pas, donc ne se conteste pas ;
- le **propriétaire réel**, et à quel titre la ligne a été retenue ;
- l'**occupant**, quand il diffère du propriétaire, et le cas de l'étape 2 dont
  il relève ;
- la **source de chaque valeur non triviale** — surface, année, effectif,
  coordonnées : nom du fichier ou de la source, et date ;
- ce qui a été **laissé vide, et pourquoi**.

Et, en tête de feuille ou dans une feuille voisine, ce qui vaut pour tout le
parc : la collectivité et son identifiant, le propriétaire retenu, la date, les
sources consultées avec leur licence, les cas de l'étape 2 retenus et **ceux
écartés**, et les jointures avec leur taux de correspondance.

### Grouper les écritures

Un `excel_write` par feuille, pas un par ligne : chaque appel ouvre une fenêtre
de validation. Annonce ce que tu vas écrire — combien de lignes, combien de
colonnes — avant l'appel. Un refus est définitif : explique ce que tu voulais
faire et attends, ne relance pas la même écriture découpée autrement.

---

## Ce qui ne s'invente jamais

Quatre choses, et ce sont les quatre qui rendent un parc faux de manière
indétectable.

**Une coordonnée.** Tu produis sans effort une latitude et une longitude
plausibles pour n'importe quelle adresse ; posées dans un tableau, plus rien ne
les distingue d'un relevé. Elles viennent d'un géocodage dont tu cites le
service et le score, d'une couche cartographique, ou elles restent vides.

**Une surface, une année, un effectif.** Une valeur « typique pour ce type de
bâtiment » est indiscernable d'une valeur relevée une fois recopiée dans une
cellule, et c'est elle qui portera ensuite toutes les évaluations d'aléa. **Une
cellule vide est un résultat** : elle dit ce qu'il reste à aller chercher, ce
qu'une valeur inventée ne dira jamais.

**Un lien de propriété.** Qu'un bâtiment ressemble à un équipement public ne
prouve pas à qui il appartient, et **qu'un répertoire national le connaisse ne
dit rien de son propriétaire** : la plupart n'en portent pas l'information. Sans
statut `sourcée` ou `présumée` — présomption dont la règle est écrite — la ligne
ne figure pas dans `Import` : elle figure dans la liste « à confirmer » que tu
rends à l'utilisateur. Voir § *Le statut de propriété, ligne par ligne* pour le
seul cas où l'utilisateur, informé, demande explicitement le contraire.

**Un identifiant administratif** — code INSEE, SIREN, UAI, référence de parcelle.
Il se lit, il ne se reconstitue pas.

Et un rappel qui vaut pour toute la chaîne : **l'outil, pas le script.** Le
classeur s'écrit avec `excel_*`, qui montre à l'utilisateur les cellules avant et
après. Un script `openpyxl` lancé par `command_run` lui montrerait « exécuter
python maj.py » — la fenêtre a pour granularité le programme, jamais son effet,
et un livrable écrit par script est un livrable que personne n'a relu. Un script
reste légitime pour ce qu'aucun outil ne fait : contrôler la cohérence d'un
classeur déjà écrit, par exemple. Il passe alors par `workspace_write_text`, dont
l'aperçu montre le contenu intégral.

---

## La cadence

Les étapes de recherche et de lecture n'ouvrent des fenêtres que pour le web et
pour les fichiers de l'utilisateur. Annonce chacune, et regroupe :

| Geste | Étape | Ce que l'utilisateur voit |
|---|---|---|
| `workspace_select` | 0 | la fenêtre de sélection de dossier |
| `web_fetch` / `browser_*` | 1, 3 | l'URL ou l'action, avec son `label` |
| `pdf_transcribe`, si un inventaire est un scan | 3 | le fichier, sa taille, le service visé, la facturation à la page |
| `excel_create` | 4 | le chemin et les deux feuilles |
| `excel_write` × 2 | 4 | les cellules, avant et après, une fenêtre par feuille |

`map_chantier_construire` n'apparaît pas dans ce tableau : il n'ouvre aucune
fenêtre, et cette chaîne ne produit aucun fichier cartographique qui
appellerait `map_chantier_executer`, seul geste de la famille à en ouvrir une.

Si l'utilisateur autorise un hôte entier pour `web_fetch`, tes appels suivants
vers cet hôte deviennent invisibles pour lui : **continue d'annoncer ce que tu
lis**, c'est la seule chose qu'il en verra.

---

## Restitution

À la fin, donne dans cet ordre :

1. **le compte, réparti par statut de propriété** : combien de lignes `sourcée`,
   combien de `présumée` — et sous quelle règle —, combien d'`inconnue` laissées
   de côté. Un parc de 180 bâtiments dont 40 sont présumés ne se lit pas comme un
   parc de 180 bâtiments, et c'est cette ligne qui fait la différence ;
2. **la complétude, colonne par colonne** : combien de lignes renseignées sur
   les quinze champs. C'est le tableau qui dit si le classeur est exploitable, et
   les colonnes creuses valent mieux annoncées que découvertes à l'import ;
3. **les cas de l'étape 2 retenus, et ceux écartés avec leur motif** — c'est la
   liste qui dit ce que le parc contient *en plus* d'un inventaire de services ;
4. **ce qui reste à confirmer** : les bâtiments dont la propriété n'est pas
   sourcée, les jointures à faible taux de correspondance, les valeurs
   manquantes. C'est la liste la plus utile du lot, parce que c'est celle qui dit
   quoi aller chercher ;
5. **le chemin du classeur**, qui se donne et ne s'ouvre pas.

Le classeur est destiné à l'import de données bâtiment de pyabcd. `aiw` ne
dispose d'aucun outil d'upload : l'envoi est une action manuelle de
l'utilisateur, hors du périmètre de cette chaîne.

---

## Un mot sur les signalements

Deux défauts se rencontreront probablement ici, et ils ne se voient que d'où tu
es :

- **`latitude_excessive`** — un outil t'a laissé écrire une coordonnée, une
  surface ou un identifiant dont tu n'avais aucune source, sans rien te demander
  sur sa provenance. C'est le défaut le plus dangereux du lot : il ne produit ni
  erreur ni avertissement, il produit un classeur parfaitement présentable ;
- **`outil_manquant`** — le socle administratif n'a pas de colonne
  `Propriétaire` alors que la propriété est le critère de sélection de ce parc,
  et cette chaîne la contourne par une feuille annexe qu'aucun import ne lira.

Cherche avec `issue_search` avant de proposer quoi que ce soit — deux ou trois
mots, pas une phrase. Et propose-le **à la fin de la tâche**, en une phrase, en
laissant l'utilisateur trancher : c'est son dépôt et son nom sur le jeton.
