# IA sur les erreurs, les imports et les templates

Document de passation. Il a d'abord décrit **trois chantiers** à mener ; ils
sont désormais **écrits et testés côté serveur**, et le § 7 dit précisément ce
qui a été livré, ce qui a changé en cours de route, et ce qui reste. Les § 0 à
4 gardent les décisions prises avant l'écriture — elles n'ont pas à être
re-litigées.

**Public** : l'agent ou la personne qui reprend ce travail sans l'historique.

> **État au 2026-10-23, en une phrase.** Les trois chantiers sont écrits de
> bout en bout — code, endpoints, pages, 336 tests sans base ni réseau, verts ;
> il ne reste au § 7 que la cinquième surface d'import (cartes GeoJSON) côté
> page, et des décisions à prendre ; le frontend **n'a jamais été compilé**
> (pas de `node_modules` dans ce dépôt), et aucun endpoint n'a été exercé
> contre une vraie base.

---

## 0. À lire avant d'écrire une ligne

Dans cet ordre, et vraiment :

1. [04-integration-albert.md](04-integration-albert.md) — ce qu'est l'API
   Albert, la couche d'appel, **le § 2 (socle de contexte et les six règles qui
   rendent une réponse vérifiable)** et le § 4 (où ne pas l'intégrer).
2. [05-enrichissement-automatique.md](05-enrichissement-automatique.md) — le
   § 2.2, qui pose la porte unique d'écriture et pourquoi l'appel d'outil par
   le modèle a été écarté.
3. Le code : [api/v1/albert/](../../backend/pyabcd/api/v1/albert/),
   [api/v1/documents/](../../backend/pyabcd/api/v1/documents/),
   [api/v1/enrichment/](../../backend/pyabcd/api/v1/enrichment/).

### Invariants acquis — ne pas les rediscuter

- **Aucun identifiant de modèle en dur.** `albert.catalog.resolve_model(client,
  role)` découvre le catalogue ; il dépend de la clé et change sans préavis.
- **Toute sortie qui repart vers la base passe par `chat_json`** (schéma
  imposé) **puis** par une vérification locale (`json_guard`), parce que le
  drapeau `strict` d'Albert vaut `false` par défaut et que son application
  dépend du moteur servi.
- **`finish_reason == "length"` fait échouer l'appel.** Un JSON coupé passe
  sinon pour un résultat vide, et c'est l'erreur la plus coûteuse : elle est
  indiscernable d'un succès.
- **Un schéma respecté ne dit rien de la véracité.** Toute valeur destinée à la
  base porte une **citation**, et l'on vérifie que la citation se lit dans la
  source *et* que la valeur se lit dans **sa** citation
  (`documents.extraction.verify_values`).
- **Les énumérations se fabriquent à l'appel** à partir des candidats réels.
  C'est le garde-fou le plus puissant du dépôt : il rend l'invention
  structurellement impossible. Voir `enrichment.judging.arbitrage_schema`.
- **`WriteGuard` est la seule chose qui écrit une valeur d'input**
  ([writeguard.py](../../backend/pyabcd/api/v1/enrichment/writeguard.py)). Il
  refuse un champ inconnu, un identifiant du triplet, une colonne technique,
  un **indicateur calculé**, une valeur non conforme à `inputs.type`, et n'écrase jamais une
  valeur de provenance manuelle **ou inconnue**.
- **Jamais un indicateur, une cotation ni un `conseil`** : ce sont des sorties
  de méthodes Excel validées. Un modèle qui les produirait briserait la chaîne
  d'audit qui fait la valeur de pyabcd.
- **Une panne n'est pas une absence.** Chaque appel sortant rend
  `(donnees, erreur)` où `erreur is None` signifie « l'appel a abouti », y
  compris s'il n'a rien trouvé. Les deux se comptent séparément.
- **Pas d'appel d'outil (`tools`) par le modèle pour ce qui écrit sans relecture.**
  Une porte qui répond apprend au modèle à la franchir : refusez « Commerce de
  détail » et il proposera « Commerce », qui passera sans que la source l'ait dit.
  Détail et raisons complètes au § 2.2 du document 05. Les agents latéraux
  ([08-agents-lateraux.md](08-agents-lateraux.md)) appellent des outils parce que
  chacune de leurs écritures est validée par une personne.

### Tests

`SimpleTestCase`, sans base ni réseau. Trois suites existantes à imiter :
`albert/test_albert.py`, `documents/test_documents.py`,
`enrichment/test_enrichment.py` (176 tests). Le transport Albert se double par
une fausse `requests.Session` — le patron est en tête de chacun de ces
fichiers.

Deux façons de lancer :

```
python manage.py test pyabcd.api.v1.albert pyabcd.api.v1.documents pyabcd.api.v1.enrichment
python run_pure_tests.py     # depuis backend/, dépendances minimales
```

[run_pure_tests.py](../../backend/run_pure_tests.py) explique pourquoi il
existe (GEOS chargé par `rest_framework_gis`, et `pyabcd/api/__init__.py` qui
importe les ~70 endpoints). **Ajouter tout nouveau module de test à sa liste
`MODULES`.**

---

## 1. Périmètre du chantier C, confirmé

Le mot « carte » est ambigu dans ce dépôt — il y a la *carte d'identité* d'un
bâtiment et la *carte géographique*. L'ambiguïté a été levée : **il s'agit de
la carte géographique**
([map.component.ts](../../frontend/src/app/pages/batdata/auto-fill/map/map.component.ts)),
« la liste des cartes » est **la liste déroulante des fonds GeoJSON** de cette
page (`/v1/maplist`), et le template à rendre paramétrable est celui qui
s'affiche **au clic *et* au survol** d'un point.

La demande est donc : ajouter, sous la page de paramétrage de la carte
d'identité, une section qui configure la page carte.

Le survol n'est pas un détail de confort : clic et survol peuvent porter deux
contenus différents — un résumé court qui suit la souris, une fiche complète
qui reste à l'écran. Le template de page carte prévoit donc **deux contenus
distincts**, pas un seul réemployé.

---

## 2. Chantier A — expliquer les erreurs de calcul

### Pourquoi celui-là d'abord

C'est le cas le moins risqué qui reste, et il ne demande aucune donnée nouvelle.
[calculation_errors_get.py](../../backend/pyabcd/api/v1/endpoints/calculations/calculation_errors_get.py)
rend déjà, pour un lot de bâtiments, les indicateurs en échec **et les champs
probablement en cause** — remontée recalculée à partir des formules du kind par
[error_dependencies.py](../../backend/pyabcd/api/v1/Excel/error_dependencies.py),
donc jamais périmée. L'entrée est structurée, produite par nous ; la sortie est
de la prose pour un humain ; les deux espaces sont fermés.

### Ce que le modèle reçoit, et ce qu'il rend

Schéma et prompt complets au **§ 3.4 du document 04** — ils y sont écrits, il
n'y a qu'à les reprendre. Rappel de l'essentiel :

- `champ` ne peut être que l'un des champs fournis, `bloque` que des
  indicateurs fournis : **espaces fermés, donc vérifiables mécaniquement**.
- Le modèle n'ordonne qu'une chose : les actions, du champ qui débloque le plus
  d'indicateurs à celui qui en débloque le moins.
- Il **ne propose jamais de valeur** à mettre dans un champ, même en exemple :
  le champ décrit un bâtiment réel qu'il ne connaît pas.
- Tous les chiffres du résumé sont recopiés des décomptes fournis. Vérification
  mécanique : `grounding.numbers_in(resume) ⊆ grounding.numbers_in(source)`.

### Où brancher

Un endpoint de lecture à côté de `calculationerrors`, pas dedans : l'existant
doit continuer de répondre sans Albert. Rôle **ANALYSTE** (c'est une lecture,
elle n'écrit rien). Et comme rien n'est écrit, `WriteGuard` n'intervient pas —
c'est le seul chantier des trois dans ce cas.

---

## 3. Chantier B — analyser les erreurs à l'import

Même principe que A, appliqué partout où pyabcd ingère un fichier. **Cinq
surfaces**, et elles n'ont pas le même degré de préparation :

| Surface | Endpoint | Erreurs déjà structurées ? |
|---|---|---|
| Méthode de calcul (Excel) | `/v1/calculationadd` | **Oui** — [ExcelImportError](../../backend/pyabcd/api/v1/Excel/excel_import_errors.py) porte `message`, `sheet`, `cell`, `formula`, `hint` |
| Bâtiments (Excel) | `/v1/bataddxlsx`, `/v1/batprepareimport`, `/v1/batprocessall`, `/v1/batprocessentity` | Partiellement — voir `/v1/batlistimportrows` |
| Formulaires hors ligne (JSON) | côté front, `bats_import_simplified.component.ts` | Non — `JsonImportFileInfo.error` est une chaîne libre |
| Relevés capteurs | `/v1/realperformancesimportprepare`, `…process` | À instruire |
| Cartes GeoJSON | `/v1/mapadd` | À instruire |

**`ExcelImportError` est le modèle à suivre, et le point de départ.** Elle fait
déjà le plus difficile : elle localise (feuille, cellule), montre la formule
**telle qu'écrite dans le fichier**, et porte un `hint`. L'apport de l'IA n'est
donc pas de deviner la cause — elle est déjà connue — mais de **rendre
exploitable un lot de cent erreurs** : regrouper celles qui ont la même cause,
dire laquelle corriger d'abord, et traduire un message technique en geste
concret dans le classeur de l'utilisateur.

### Les trois règles propres à ce chantier

1. **Le `hint` humain prime sur la sortie du modèle, et ne se mélange pas avec
   elle.** `ExcelImportError.hint` est écrit par un développeur qui connaissait
   le cas ; l'explication produite par le modèle est un champ distinct, affiché
   comme tel. Les confondre ferait perdre la seule information dont la source
   est sûre.
2. **Aucune correction automatique du fichier.** Le modèle explique, il ne
   réécrit ni le classeur ni les données. Un import corrigé en silence est
   pire qu'un import refusé : personne ne sait ce qui a été changé.
3. **Chaque erreur citée doit exister.** Comme partout : l'énumération des
   erreurs est fabriquée à l'appel, et une erreur citée hors liste fait
   rejeter la réponse. C'est le même patron que
   `enrichment.judging.arbitrage_schema`.

### Schéma de départ

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["resume", "groupes"],
  "properties": {
    "resume": {"type": "string", "maxLength": 600},
    "groupes": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["cause", "erreurs", "geste"],
        "properties": {
          "cause":   {"type": "string", "maxLength": 200},
          "erreurs": {"type": "array", "items": {"type": "integer", "minimum": 0}},
          "geste":   {"type": "string", "maxLength": 300},
          "priorite":{"type": "integer", "minimum": 1}
        }
      }
    }
  }
}
```

`erreurs` porte les **indices** des erreurs fournies, pas leur texte : un
indice se vérifie, un texte recopié se falsifie. Vérifier que chaque indice
existe, qu'aucune erreur n'est citée deux fois, et compter celles qu'aucun
groupe ne couvre — ce décompte est une information utile, pas un échec.

---

## 4. Chantier C — un agent qui modifie les templates

### Ce qui existe

| | Carte d'identité | Tableau de bord du parc | Page carte |
|---|---|---|---|
| Stockage | `usergroup.template` (TEXT, JSON stringifié) | `usergroup.globaltemplate` | `usergroup.maptemplate` |
| Lecture / écriture | `/v1/groupgetidtemplate`, `/v1/groupsetidtemplate` | `…getglobaltemplate`, `…setglobaltemplate` | `…getmaptemplate`, `…setmaptemplate` |
| Rôle | **ADMIN** | ADMIN | ADMIN |
| Éditeur | [group-template-editor](../../frontend/src/app/pages/admin/group-template-editor/) | [dashboard-template-editor](../../frontend/src/app/pages/admin/dashboard-template-editor/) | [map-page-settings](../../frontend/src/app/pages/admin/map-page-settings/) |
| Modèle typé | [identity-card-template.model.ts](../../frontend/src/app/shared/identity-card/identity-card-template.model.ts) | [dashboard-template.model.ts](../../frontend/src/app/shared/dashboard/dashboard-template.model.ts) | [map-page-template.model.ts](../../frontend/src/app/shared/map-page/map-page-template.model.ts) |
| Défaut | `shared/identity-card/default-template.const.ts` | `shared/dashboard/default-dashboard-template.const.ts` | `shared/map-page/default-map-page-template.const.ts` |
| Gardien | `verifier_carte()` | `verifier_tableau()` | `verifier_page_carte()` |
| Agent branché | ✓ | ✓ | ✓ |

Le modèle du tableau de bord (`DashboardTemplate`) est une union discriminée
sur `type` comme celui de la carte, avec six formes — `radar_global`,
`box_chart`, `pie_chart`, `stat_summary`, `dist_chart`, `html` — une enveloppe
`dashboard` (grille, largeur, fond) au lieu de `card`, et une clé
`kind_parameters` qui restreint les paramètres employés, indexée par `kind_id`
**en chaîne**. Ses trois `datasets` (`no_filter`, `principal_filter`,
`secondary_filter`) sont requis partout où le renderer les lit sans garde.

### Le gardien des templates : **fait**

Le point dur de ce chantier est traité. `set_group_id_template` ne validait que
le fait que la chaîne **parse en JSON** — et même pas cela quand un objet était
envoyé directement, ce cas étant re-sérialisé sans contrôle. `"42"` était donc
un template acceptable.

Le paquet [api/v1/display/](../../backend/pyabcd/api/v1/display/) porte
désormais :

- `schemas.py` — la forme des deux templates, transcrite des modèles
  TypeScript, avec `additionalProperties: false` partout (une clé optionnelle
  mal orthographiée est invisible : `auto_patern` fait appliquer le motif par
  défaut et affiche les mauvais axes) ;
- `guard.py` — `verifier_carte()` / `verifier_tableau()`, qui rendent
  `(erreurs, avertissements)` ;
- `html_safe.py` — la liste blanche de balises et d'attributs du contenu HTML ;
- `test_display.py` — 55 tests, dont le plus important : **les deux templates
  par défaut passent sans erreur ni avertissement**.

Les deux endpoints d'écriture appellent le gardien, refusent en 400 avec le
chemin de chaque fautif, et rendent les avertissements dans la réponse 200.

**Où passe la frontière entre erreur et avertissement** — elle n'est pas de
goût, elle est tirée de ce que les renderers font réellement d'une valeur
fausse. Est une *erreur* ce qui plante le rendu (`card` ou `position` absent,
`parameters` ou `datasets` incomplets, `category_colors` absent sur un
camembert, `auto_pattern` incompilable) ou ce qui est une faute certaine
(`type` inconnu, `admin.xxx` hors des neuf clés, `{{truc}}` sans entrée dans
`fields`, identifiants dupliqués, HTML exécutable). Est un *avertissement* ce
que le renderer absorbe : débordement de grille, zone de fond hors échelle,
colonne inconnue, placeholder inemployé.

**Une colonne inconnue n'est qu'un avertissement**, et c'est délibéré : un
groupe mêle plusieurs kinds, une colonne du kind 3 est absente du kind 7, et
refuser casserait tout template multi-kind légitime.

**Ce qui restait à faire sur le gardien est fait** : `group_catalogue.py`
donne désormais aux trois endpoints d'écriture la liste des colonnes du groupe
(`colonnes=`, qui était prévu et jamais renseigné — un `field` mal
orthographié passait donc sans un mot), et `verifier_page_carte()` étend le
gardien au troisième template. Les deux listes restent des **avertissements** :
un groupe mêle plusieurs kinds, et un fond de carte peut disparaître après
l'écriture d'un sommaire.

### Un défaut du renderer que le gardien ne peut pas corriger — **corrigé**

Trouvé en écrivant le gardien, **antérieur à tout ce travail et indépendant de
l'IA**. La correction est appliquée (`escapeHtml` inconditionnel sur la valeur,
le `fallback` restant du HTML) ; le paragraphe ci-dessous garde le diagnostic,
parce qu'il explique pourquoi la bulle de la page carte échappe, elle, depuis
sa première ligne. Dans `resolveHtml`
([identity-card.component.ts](../../frontend/src/app/shared/identity-card/identity-card.component.ts)),
le code était :

```ts
const isHtmlFallback = fieldRef.fallback?.includes('<');
value = isHtmlFallback ? value : escapeHtml(value);
```

La valeur d'un champ n'est échappée que si le `fallback` **de ce champ** ne
contient pas de `<`. Or le template par défaut emploie
`<em>Non renseigné</em>` comme repli des **huit** données administratives :
leurs valeurs sont donc injectées sans échappement, dans un contenu qui part
dans `bypassSecurityTrustHtml`. Ces valeurs-là viennent d'un import ou d'un
formulaire — un CONTRIBUTEUR les écrit, un ADMIN les regarde.

La correction tient en deux lignes : échapper **toujours** la valeur, et
traiter le fallback comme du HTML séparément, puisque c'est lui qui est
rédigé par un administrateur :

```ts
value = value !== null ? escapeHtml(value)
                       : (fieldRef.fallback ?? '<em style="color:#999">Non renseigné</em>');
```

Le gardien n'avertit pas sur ce cas : le template est correct, c'est le
renderer qui l'était moins, et avertir reviendrait à signaler huit fausses
fautes sur le template par défaut.

*Non vérifié par compilation* : comme tout le frontend de ce chantier, cette
correction de deux lignes n'a pas été passée par `ng build`.

### L'agent lui-même

Le gardien étant en place, l'agent est presque facile :

- entrée : le template courant, la demande de l'utilisateur en français, la
  liste des champs disponibles (`AvailableCardParams` + les colonnes du parc) ;
- génération contrainte par `schemas.schema_generation_carte()` — la même
  description de forme que celle qui valide, sous sa forme `anyOf`, à passer
  en `schema=` de `chat_json` ;
- sortie : **le template complet**, pas un diff — un patch produit par un
  modèle est plus difficile à valider que l'objet entier, et l'objet entier
  passe `verifier_carte()` tel quel ;
- l'utilisateur voit **un diff et l'aperçu** avant d'enregistrer. L'éditeur a
  déjà un aperçu (`previewTemplate`, recréé à chaque modification) : c'est lui
  qui rend la proposition jugeable, et c'est le seul contrôle qui compte.

Deux interdits propres à ce chantier :

- **l'agent n'enregistre rien.** Il propose ; l'utilisateur enregistre. Même
  logique que partout : rien n'entre sans un humain.
- **il ne peut pas inventer un champ.** La liste des champs disponibles est
  fournie et l'énumération du schéma s'y limite.

### Les trois ajouts demandés à la page de paramétrage

> **Faits.** Ils vivent dans `usergroup.maptemplate`, décrit par
> `display.schemas.PAGE_CARTE_SCHEMA`, gardé par `verifier_page_carte()`, édité
> par `pages/admin/map-page-settings/` sous le paramétrage de la carte
> d'identité, et rendu par `shared/map-page/resolve-bulle.ts`. Ce qui suit est
> le raisonnement qui a dicté leur forme ; il reste utile pour comprendre
> pourquoi ils sont faits ainsi.

À placer **sous** le paramétrage de la carte d'identité, et à ranger dans un
nouveau template de page carte (`usergroup.maptemplate` — c'est le nom retenu)
plutôt que dans `CardTemplate` : ce sont deux objets différents, et les mêler
rendrait les deux plus fragiles.

**1. La liste des cartes comme un sommaire à catégories.** Aujourd'hui
`/v1/maplist` rend une liste plate. Il faut : une déclaration de catégories
(nom, ordre, cartes qui y entrent), modifiable par l'utilisateur, et un repli
explicite pour les cartes qui n'en ont pas — une carte sans catégorie doit
rester visible, pas disparaître. C'est aussi la demande la plus simple des
trois, et un bon premier pas.

**2. Le template d'affichage au clic et au survol d'un bâtiment.** Le contenu
de la bulle est aujourd'hui **une chaîne HTML en dur** dans
`createBuildingMarker` (`popupContent`, vers la ligne 517 de
`map.component.ts`). Le rendre paramétrable, c'est réemployer le mécanisme de
`HtmlCardElement` : contenu HTML + table `fields` + placeholders `{{…}}`. Ne
pas inventer un second langage de template — il y en a déjà un, documenté,
typé, et désormais gardé côté serveur.

Deux contenus, pas un : le survol (`mouseover` → `bindTooltip`) appelle un
résumé court qui suit la souris, le clic (`bindPopup`) une fiche complète qui
reste. Les réemployer l'un pour l'autre donnerait soit une infobulle
illisible, soit une bulle inutile. Le gardien les vérifiera tous les deux par
`html_safe.verifier_html`, qui ne dépend d'aucun des deux modèles.

**3. Le déplacement du point à la souris.** Trois points à connaître avant de
commencer :

- **Les marqueurs sont des `L.CircleMarker`** (ligne 76 et 508 de
  `map.component.ts`), et un `CircleMarker` **n'est pas déplaçable** dans
  Leaflet : seul `L.Marker` accepte `draggable: true`. Il faudra changer de
  type de marqueur, ou gérer le glissement à la main. C'est le vrai coût
  technique de cette demande, et il n'est pas dans le backend.
- **Le potentiel associé doit suivre, et l'écriture doit être atomique.**
  `CardBuildingData` porte `hasPotential` et `potentialValues` : si un bâtiment
  a un potentiel, ses coordonnées doivent être écrites à l'identique. En un
  seul endpoint et **une seule transaction** : deux appels depuis le
  navigateur, ou deux `UPDATE` sans transaction, laissent le réel et le
  potentiel à deux endroits différents dès que le second échoue — et plus rien
  ensuite ne dit lequel des deux est juste.
- **L'écriture ne peut pas passer par `value_set`** : `_latitude_` et
  `_longitude_` n'y sont pas interdits, mais l'écriture doit être atomique
  avec celle du potentiel. Un endpoint dédié, rôle CONTRIBUTEUR, qui écrit les
  deux lignes et enregistre la provenance
  (`provenance.ORIGINE_MANUELLE` — c'est une saisie humaine, et c'est elle qui
  protégera ensuite cette coordonnée contre un réécrasement par
  l'enrichissement, cf. `WriteGuard.peut_ecraser`).

Et le réglage lui-même — « activer ou non » — est une bascule du template de
page carte, pas un réglage global : deux groupes n'ont pas la même maturité de
donnée.

---

## 5. Ordre proposé

| # | Étape | État | Pourquoi là |
|---|---|---|---|
| 0 | Gardien des templates + validation à l'écriture | **fait** | Utile seul, et prérequis de l'agent |
| 1 | Chantier A — expliquer les erreurs de calcul | **fait** | Aucune donnée nouvelle, schéma et prompt déjà écrits |
| 2 | Chantier B, **les cinq surfaces normalisées** | **fait** | `ExcelImportError` est déjà structurée ; les quatre autres arrivent en chaînes libres, dont le préfixe est lu (§ 7) |
| 3 | Sommaire à catégories de la liste des fonds | **fait** | La plus simple des trois demandes de la page carte |
| 4 | Templates de bulle au clic et au survol | **fait** | Réemploie `HtmlCardElement` et `html_safe` |
| 5 | Déplacement du point + potentiel, en une transaction | **fait** | Le plus coûteux, et le seul qui écrit |
| 6 | L'agent de modification de template | **fait** | Dépend de 0, qui était en place |

La correction du renderer décrite au § 4 est **faite** : `resolveHtml` échappe
désormais toujours la valeur, le `fallback` restant traité comme du HTML.

---

## 6. Ce qui a été livré, et ce qui a changé en route

### 6.1 Le code

| Où | Quoi |
|---|---|
| [api/v1/diagnostic/](../../backend/pyabcd/api/v1/diagnostic/) | `calcul.py` (chantier A), `imports.py` (chantier B), 29 tests. Modules **purs** : aucune base, aucun réglage Django |
| [api/v1/display/agent.py](../../backend/pyabcd/api/v1/display/agent.py) | L'agent de template, pour les trois templates |
| [api/v1/display/schemas.py](../../backend/pyabcd/api/v1/display/schemas.py) | `PAGE_CARTE_SCHEMA`, `schema_generation_page_carte()`, `fermer_les_champs()`, `champs_autorises_*()` |
| [api/v1/display/guard.py](../../backend/pyabcd/api/v1/display/guard.py) | `verifier_page_carte()`, et `_verifier_contenu_html` partagé avec la carte d'identité |
| `endpoints/albert/` | `/v1/albertcalculationerrorsexplain` (ANALYSTE ou CONTRIBUTEUR), `/v1/albertimporterrorsexplain` (CONTRIBUTEUR), `/v1/alberttemplatepropose` (ADMIN) |
| `endpoints/groups/` | `/v1/groupgetmaptemplate`, `/v1/groupsetmaptemplate` (ADMIN), et `group_catalogue.py` qui donne enfin au gardien les `colonnes=` qu'il attendait |
| `endpoints/buildings/bat_set_position.py` | `/v1/batsetposition` (CONTRIBUTEUR) : réel + potentiel dans une transaction, provenance manuelle |
| `shared/map-page/` (frontend) | Modèle typé, template par défaut, `resolveBulle` |
| `pages/admin/map-page-settings/` | La section de paramétrage, sous celle de la carte d'identité |
| `shared/agent-panel/` | Le panneau d'agents, qui a remplacé le champ de demande de chaque éditeur (voir [08-agents-lateraux.md](08-agents-lateraux.md)) |

### 6.2 Cinq constats qui ont changé la conception

**1. Il n'existe aucun message d'erreur par indicateur.** Le § 3.4 du document
04 en annonçait un ; la table `{tablename}errors` ne mémorise que les *noms*
des éléments en échec (cf. `calculation_errors_store`), et seul un échec de
granularité « bâtiment » — quand le repli Python a pris la main — porte un
`message`. Ces messages sont donc passés à part, et le prompt dit de ne pas
les interpréter.

**2. `bloque` et l'ordre des actions sont vérifiables, donc vérifiés.** Nous
connaissons exactement quels éléments dépendent de quel champ : c'est
l'inverse de la relation fournie. Ce qui est affiché est la relation vraie, pas
celle que le modèle a citée, et un lien inventé ressort en avertissement.
L'ordre des actions est contrôlé sur les décomptes réels et **refait** s'il est
faux, l'écart étant dit. Le modèle garde la seule chose qu'on ne sait pas
faire : trancher à décompte égal.

**3. Une seule des cinq surfaces d'import est structurée, et aucune des deux
qui produisent un vrai lot.** Relevé dans le code : `/v1/calculationadd`
s'arrête au premier échec (une `ExcelImportError`, désormais rendue aussi en
`error_details` et non plus seulement aplatie dans une phrase) ;
`/v1/bataddxlsx` et `/v1/batprocessall` rendent des **chaînes libres**
« Ligne 12: … » ; l'import de relevés met ses échecs de compteur dans
`warnings` ; `/v1/mapadd` rend une chaîne préfixée d'un code **et écarte en
silence** les features dont la conversion de CRS échoue. La normalisation lit
donc le préfixe pour en faire une localisation, et **n'enlève jamais rien** du
message d'origine. Ce qui reste à faire, et qui n'est pas de l'IA : collecter
les erreurs là où elles sont encore perdues.

**4. L'énumération fermée agit avant le gardien, et c'est à savoir.** Quand les
colonnes du groupe sont connues, l'agent ne *peut pas* nommer une colonne qui
n'existe pas : `json_guard` refuse, et après reprise l'appel échoue
(`AlbertSchemaViolation`, dont les violations nomment le champ fautif). La
contrepartie est qu'une colonne inventée coûte un appel perdu au lieu d'un
avertissement — et que l'avertissement « colonne inconnue » du gardien ne
concerne plus que les templates écrits à la main. Sans liste de colonnes, rien
n'est fermé : fermer sur le seul triplet refuserait tout template utile.

**5. Le déplacement est refusé par le serveur, pas seulement grisé.**
`deplacement.actif` est une bascule du template de page carte, et
`/v1/batsetposition` répond 403 `DEPLACEMENT_DESACTIVE` quand elle est fausse.
Un réglage que seule l'interface respecterait ne serait pas un réglage. Faux
par défaut : une activation s'active.

### 6.4 La collecte des erreurs perdues

Le constat 3 du § 6.2 relevait que l'analyse d'un lot d'erreurs n'avait jamais
de lot. Les deux endroits nommés sont traités.

**`/v1/calculationadd` ne s'arrête plus au premier défaut par élément.** Les
huit `raise` du lecteur se partagent en deux familles, et seule l'une des deux
devait changer :

| Famille | Exemples | Conduite |
|---|---|---|
| **Structurelle** | feuille d'indicateurs absente, feuille de référence absente, références irrésolues après cent passes | lève seule — il n'y a rien à collecter quand la lecture ne peut pas commencer |
| **Par élément** | indicateur sans formule valide, référence locale non qualifiée dans un indicateur ou une donnée | collectée, le lot est rendu d'un coup |

Un classeur où dix indicateurs manquent de formule demandait dix imports pour
être nettoyé ; il les montre désormais ensemble.
[`ExcelImportErrors`](../../backend/pyabcd/api/v1/Excel/excel_import_errors.py)
**hérite** de `ExcelImportError` — les deux `except` existants continuent
d'attraper, et `str()` reste affichable, suivi de « et N autre(s) problème(s) ».
La vue rend `errors` (le lot) à côté de `error_details` (la première), qui ne
change pas pour les appelants qui le lisaient. Les deux boucles de
`get_unknown` partageaient un corps identique à la chaîne de contexte près :
il est extrait dans `__examiner_references`, et l'appelant décide de collecter
ou de propager.

**`/v1/mapadd` rend la liste des features écartées.** Elles n'étaient pas tout
à fait perdues — `debug_messages` les mentionnait — mais noyées parmi une ligne
de succès par feature, donc indénombrables. La réponse porte maintenant
`features_ecartees`, un enregistrement par rejet avec son rang, son type de
géométrie et son motif (pas de géométrie, conversion de CRS impossible, bbox
invalide). Un succès partiel cesse de se lire comme un succès.

**Ce qui n'a pas été touché, et pourquoi.** `map_add.get_bbox` rend
`(0, 0, 0, 0)` dans ses trois cas d'échec, si bien qu'une feature dont les
coordonnées sont illisibles est enregistrée au large du golfe de Guinée plutôt
qu'écartée. C'est plus grave que les rejets silencieux ci-dessus — mais
`test_maps_pure.py` **teste explicitement ce retour** (« geometry=None ->
(0,0,0,0) »), donc c'est un contrat voulu par quelqu'un, pas un oubli. Le
changer demande une décision, pas une correction en passant.

### 6.3 Un défaut corrigé au passage, hors chantier

`enrichment.provenance.ecrire` appelait `upsert_multiple_rows` **sur la façade
`database`**, qui ne l'expose pas et n'a pas de `__getattr__` : la première
écriture de provenance d'un parcours d'enrichissement aurait levé une
`AttributeError`. C'est `DB.set().upsert_multiple_rows(...)` qu'il faut, comme
dans `calculation_errors_store`. Le code n'avait jamais été exécuté — le § 6
le disait déjà de l'orchestrateur.

---

## 7. Ce qui n'a pas été vérifié, et ce qui reste

### Jamais exécuté

- **Aucun build frontend.** Il n'y a pas de `node_modules` dans ce dépôt :
  ni `ng build` ni `tsc` n'ont pu être lancés sur le composant de carte, la
  section de paramétrage, le panneau de l'agent ou les trois nouveaux modèles
  typés. `npm ci && ng build` est la première chose à faire. C'était déjà vrai
  des deux chantiers frontend précédents (extraction documentaire,
  enrichissement).
- **Aucun endpoint n'a touché une base.** Les 322 tests sont des
  `SimpleTestCase` : ils couvrent les modules purs (diagnostic, display,
  albert, documents, enrichment) et **pas** les vues, qui lisent le parc,
  vérifient des rôles et écrivent. `python manage.py test` dans un backend
  complet reste la référence.
- **Aucun appel réel à Albert.** Le transport est doublé par une fausse
  `requests.Session`. Les prompts n'ont donc jamais été soumis à un modèle : ce
  que les tests prouvent, c'est qu'une réponse fausse est refusée, pas qu'une
  réponse juste est utile.
- **La faisabilité exacte du glissement** dans la version de Leaflet employée
  ici. Le passage de `L.CircleMarker` à `L.Marker` + `divIcon` vient de la
  documentation et de la lecture du composant, pas d'un essai à l'écran. Le
  codage couleur par valeur est reproduit dans l'icône, mais son rendu n'a pas
  été vu.
- ~~**`Excel/ExcelData.py` ne compile pas**~~ et
  ~~`endpoints/maps/map_add.py.bak`~~ : **supprimés** le 2026-11-26 lors du
  nettoyage du dépôt.
- **Le gardien face aux templates réellement enregistrés en base.** Il accepte
  les trois templates par défaut sans rien dire, mais aucun template
  personnalisé d'un groupe existant n'a été passé dessus. Si l'un d'eux porte
  un défaut, son administrateur ne pourra plus enregistrer sans le corriger
  d'abord — c'est l'effet voulu, mais il vaut d'être su avant la mise en ligne,
  et le message nomme le chemin du fautif.

### Ce qui reste à faire

- ~~**Brancher les deux explications dans les pages.**~~ **Fait** : deux
  panneaux réemployables dans
  [shared/diagnostic/](../../frontend/src/app/shared/diagnostic/), posés sur
  quatre pages.

  | Panneau | Page | Surface |
  |---|---|---|
  | `app-calculation-errors-panel` | formulaire bâtiment (`site_form`), dans le bandeau « Calcul en échec » | — |
  | `app-import-errors-panel` | import de méthode de calcul | `METHODE_CALCUL` |
  | `app-import-errors-panel` | import de bâtiments | `BATIMENTS_XLSX` |
  | `app-import-errors-panel` | import de relevés | `RELEVES_CAPTEURS` |

  Les deux conventions sont respectées : `appel_effectue` à faux s'affiche en
  gris et non en rouge, et les `hints_humains` ont leur propre encadré, sous
  le titre « Indications de l'équipe technique », séparé du `geste` du modèle.

  Trois points relevés en branchant :

  - **L'import de méthode de calcul n'affichait ses erreurs que par `alert()`**,
    ce qui ne permet pas de lire un lot. Quand la réponse en porte un, la page
    l'affiche désormais en clair et garde l'alerte pour le cas d'une erreur
    seule.
  - **Le formulaire bâtiment peut porter plusieurs enregistrements
    sélectionnés** ; l'explication ne porte que sur le premier — un lot de cent
    coûterait cent appels d'inférence — et la page le dit au lieu de le taire.
  - **L'import de relevés éparpille ses problèmes dans quatre listes** de
    formes différentes (`failedFiles`, `failedEntities`, `cleanupFailures`,
    `summary.warnings`). `problemesAAnalyser` les aplatit en préfixant par le
    fichier et le triplet, préfixe que le serveur lit comme une localisation
    sans rien retirer au message.

  Reste la cinquième surface, `CARTES_GEOJSON` : `features_ecartees` existe
  désormais côté serveur (§ 6.4) mais la page carte ne l'affiche pas encore.
- ~~**Collecter les erreurs là où elles sont encore perdues.**~~ **Fait pour
  les deux endroits nommés** (§ 6.4).
- ~~**L'agent sur le tableau de bord.**~~ **Fait** : le panneau est branché sur
  `dashboard-template-editor` avec `type="tableau"`, et cet éditeur affiche
  désormais aussi les avertissements du gardien et le chemin JSON des fautifs
  en cas de refus — il ne montrait que `saveError`, donc « TEMPLATE_INVALIDE »
  sans rien qui permette de corriger.
- ~~**Le modèle typé du template de tableau de bord.**~~ **Fait** : relevé dans
  le tableau du § 4, qui porte maintenant les trois templates.

---

*Rédigé le 2026-10-23, à la suite des travaux consignés dans
[04-integration-albert.md](04-integration-albert.md) et
[05-enrichissement-automatique.md](05-enrichissement-automatique.md).*
