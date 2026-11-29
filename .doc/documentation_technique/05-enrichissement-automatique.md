# Enrichissement automatique du parc — analyse de l'existant et refonte en deux parcours

Document de conception. Première partie : ce que la page d'enrichissement
([batdata/auto-fill/api](../../frontend/src/app/pages/batdata/auto-fill/api/))
fait réellement des quatre API externes. Seconde partie : la refonte en deux
parcours, « parc entièrement défini » et « sites seulement définis ».

**Public** : développeurs et intégrateurs de pyabcd.

---

# Partie 1 — L'existant

## 1.1 Ce que la page propose

`ApiColumnMapperComponent`, route `batdata/auto-fill/api`, rôle CONTRIBUTEUR.
Quatre API y sont déclarées :

| Label | Endpoint pyabcd | API externe appelée |
|---|---|---|
| Adresse | `/v1/buildings/get_batiment_adresse_unit` | `api-adresse.data.gouv.fr/search` |
| RNB | `/v1/batrnbfromsite` | `rnb-api.beta.gouv.fr/api/alpha/buildings/address` |
| BDNB | `/v1/buildings/get_batiment_bdnb_unit` | `api.bdnb.io` — géocodage **puis** `batiment_groupe_complet` |
| DPE Tertiaire | `/v1/buildings/get_batiment_dpe_tertiaire_unit` | `data.ademe.fr` — jeu `dpe-tertiaire` |

Le déroulé est le même pour BDNB et DPE : l'utilisateur choisit **une** colonne
de pyabcd, **un** attribut de l'API, éventuellement une table de correspondance
de valeurs, puis lance le traitement sur tout le parc. Pour remplir vingt
champs, il relance vingt fois.

## 1.2 Le volume d'appels — le problème central

Chaque lancement passait par `ApiRecursiveCaller` (ancien
`frontend/src/app/shared/recursive_call/api_recursive_call.ts`, retiré le
2026-11-26 : la refonte a déplacé l'enrichissement côté serveur et plus rien ne
l'appelait), qui faisait deux choses coûteuses :

1. `buildBuildingIdToSiteId` interroge le backend **une fois par bâtiment**
   pour lire son seul « Id Site ». Ce balayage est refait **à chaque
   lancement**, alors que la correspondance n'a pas changé.
2. puis un appel backend par bâtiment.

Et chaque appel backend déclenche plusieurs appels externes :

| API | Appels externes par appel backend |
|---|---|
| Adresse | 1 (0 si latitude et longitude sont déjà là) |
| RNB | 1 |
| BDNB | **2** — géocodage, puis données |
| DPE | **jusqu'à 9** — bbox de 100 m à 900 m, par pas de 100 m |

Pour un parc de 300 bâtiments et 20 champs à remplir depuis BDNB et DPE :

| Étape | Appels backend | Appels externes |
|---|---|---|
| Adresse (1 passe) | 300 + 300 | ~300 |
| BDNB (20 passes) | 20 × (300 + 300) = 12 000 | 20 × 300 × 2 = **12 000** |
| DPE (20 passes) | 20 × (300 + 300) = 12 000 | jusqu'à 20 × 300 × 9 = **54 000** |
| **Total** | **~24 600** | **~66 000** |

Le même géocodage est refait pour chaque champ et pour chaque bâtiment du même
site. Sur une API publique, c'est aussi un problème de civilité.

## 1.3 La fiabilité d'appariement : ce qui existe

Presque rien, et c'est le cœur de la demande de refonte.

**Adresse** — `features[0]` est pris sans regarder quoi que ce soit. Or l'API
Adresse renvoie pour chaque candidat un `score` dans [0, 1] et un
`result_type` (`housenumber`, `street`, `locality`, `municipality`). Un
`municipality` est le **centroïde de la commune** : accepté tel quel, il
géolocalise le bâtiment au milieu du village. Rien ne distingue ensuite ce
point d'un point exact.

**RNB** — tous les résultats sont repris sans score. Chaque bâtiment créé
reçoit le `rnb_id` **à la fois** en « Id Batiment » et en « Id Section ».

**BDNB** — `features[0]` du géocodage, sans score ; puis la valeur est
cherchée par `find(bdnb_json, api_param)`, une **descente récursive qui rend la
première clé de ce nom trouvée n'importe où dans l'arbre JSON**. Aucune
provenance, aucun contrôle de type : si deux objets imbriqués portent la même
clé, c'est l'ordre de parcours qui tranche.

**DPE Tertiaire** — le seul appariement explicite du lot :
`find_best_dpe_by_address` compare `simplify(geo_adresse)` à
`simplify(adresse) + simplify(commune)` par distance de Levenshtein, seuil 10.
Deux défauts :

- le seuil est **absolu**, pas normalisé : 10 caractères d'écart sont
  négligeables sur « 12 boulevard du Maréchal Leclerc Clermont-Ferrand » et
  rédhibitoires sur « 3 rue Paul Bert Lyon » ;
- `simplify()` **tronque à 50 caractères**. La cible est une concaténation de
  deux `simplify()`, donc jusqu'à 100 caractères, face à un candidat plafonné à
  50. La distance est structurellement gonflée par la troncature, d'autant plus
  que l'adresse est longue.

Le fichier DPE porte par ailleurs son propre `geo_score` (0,97 sur
l'échantillon que j'ai tiré de l'API) : il n'est pas lu.

**Et dans tous les cas, rien n'est conservé.** Aucune colonne, aucune trace :
une fois écrite, une valeur issue d'un appariement douteux est indiscernable
d'une saisie manuelle vérifiée.

## 1.4 Les pannes sont invisibles

Les quatre endpoints enveloppent leur appel externe dans un `try / except
Exception` qui avale tout et renvoie **HTTP 200** avec un corps vide. Côté
frontend, `ApiRecursiveCaller` complète le travail :

```ts
callObservable.subscribe({
  next: () => resolve(),
  error: () => resolve(),   // Continue même en cas d'erreur
});
```

Conséquence : un traitement sur 300 bâtiments où **tous** les appels ont échoué
est strictement indiscernable d'un traitement où rien n'a été trouvé. Pas de
compteur, pas de rapport, pas de distinction entre « introuvable », « API
indisponible » et « adresse manquante ».

Le cas du RNB est le plus net : son `except Exception: pass` laisse `result` à
`[]`, et l'endpoint répond 200 avec une liste vide. C'est exactement le cas
que le parcours 2 doit rattraper, et aujourd'hui il est muet.

## 1.5 Le défaut majeur : l'enrichissement DPE n'écrit jamais rien

[api_dpe_tertiaire.py](../../backend/pyabcd/api/v1/endpoints/buildings/api_dpe_tertiaire.py)
lit `total = dpe_json.get('total')`, puis, dans la branche normale — celle où
`column_name` et `api_param` sont fournis, c'est-à-dire **tous** les appels de
la page :

```python
# Cas normal : on ne s'intéresse qu'à la bbox 100m
if total in [0, "0"]:
    best_dpe = find_best_dpe_by_address(results, adresse, commune, simplify)
    ...
    break
```

Or l'API ADEME, **pour la forme d'URL exacte employée ici** (avec `after=1`,
donc en mode curseur), ne renvoie pas de champ `total`. Vérifié sur l'API le
2026-10-23 : la réponse contient `next` et `results`, rien d'autre. Donc :

- `total` vaut `None` ;
- `None in [0, "0"]` est **faux** : la branche d'écriture n'est jamais prise ;
- il n'y a pas de `break` : la boucle enchaîne les bbox de 100 à 900 m, soit
  9 appels externes ;
- l'endpoint renvoie `{}` en 200.

Et quand bien même `total` vaudrait 0, `results` serait vide et
`find_best_dpe_by_address([])` rendrait `None` : rien ne serait écrit non plus.
**Les deux branches de la condition mènent à ne rien écrire.**

La branche d'exploration (celle où `column_name` est absent ou `"undefined"`)
teste l'inverse, `if total not in [0, "0"]` — vrai pour `None` — et fonctionne,
elle. D'où une impression trompeuse : l'aperçu montre des données, et
l'enrichissement n'en écrit aucune.

**Coût actuel : 9 appels externes par bâtiment et par champ, pour rien.**

## 1.6 Autres défauts relevés

- **Détection des colonnes incohérente** : `api_adresse_unit.py` compare par
  `simplify(c) == simplify("adresse")`, les trois autres par
  `c.lower() == "adresse"`. Deux parcs nommés différemment se comporteront
  différemment selon l'API.
- **Une donnée de bâtiment écrite sur tout le site** : BDNB et DPE font
  `for row in rows_site: update_row(...)`. Or un DPE et une fiche BDNB
  décrivent **un** bâtiment. Sur un site de cinq bâtiments, la valeur du
  premier est recopiée sur les quatre autres. C'est faux, et c'est silencieux.
- **Repli d'identifiant dangereux** : côté frontend,
  `siteId = buildingIdToSiteId.get(id) || String(id)` retombe sur
  l'identifiant numérique interne comme « Id Site ». Le backend répond alors
  `SITE_INCONNU`… que le frontend avale.
- **Pas d'idempotence** hors Adresse : relancer BDNB réécrit, y compris
  par-dessus une valeur saisie à la main.
- **RNB exige exactement une ligne par site** (`DIVISION_DEJA_EFFECTUEE`), donc
  n'est rejouable qu'une fois.

## 1.7 La clé qui change tout : l'identifiant BAN

Les quatre sources parlent déjà le même langage, et le code l'ignore :

- l'**API Adresse** rend, pour chaque candidat, un identifiant BAN dans
  `properties.id` (forme `75102_8493_00010`) ;
- le **RNB** filtre par `cle_interop_ban` — vérifié : interrogé sans filtre, il
  répond lui-même « Choisissez au moins un paramêtre de filtrage parmi
  `bbox`, `insee_code` ou `cle_interop_ban` » ;
- la **BDNB** est déjà interrogée par `cle_interop_adr` dans le code existant ;
- le **DPE tertiaire** porte un `geo_id` de la même forme
  (`75102_8493_00010` sur l'enregistrement que j'ai tiré).

Autrement dit : **un seul géocodage par adresse suffit à obtenir une clé de
jointure exacte pour les trois autres sources.** L'appariement cesse d'être une
affaire de distance d'édition et devient une jointure — et la fiabilité cesse
d'être une estimation pour devenir un fait : clé BAN obtenue ou non, à tel
score de géocodage.

> **À confirmer avant de s'y fier** : que `properties.id` de l'API Adresse soit
> littéralement la valeur attendue par `cle_interop_ban` du RNB et par le
> `geo_id` du DPE. Les formats observés sont identiques, mais je n'ai pas pu
> faire la jointure de bout en bout. C'est le premier test à écrire.

---

# Partie 2 — Les deux parcours

## 2.1 Principe de la refonte

**Un traitement orchestré côté serveur, pas N×M appels pilotés par le
navigateur.** Un seul point d'entrée, asynchrone :

```
POST /v1/enrichmentrun   { group_id, scenario: "parc" | "sites", options }
  -> { task_id }         puis suivi par /v1/async/status/<task_id>
```

soumis par `/v1/async/dispatch`, comme les calculs par lot. Le frontend n'a
plus à boucler : il lance, suit une progression, et lit un **rapport**.

Les deux parcours partagent quatre phases. Le parcours « sites seulement » est
le parcours « parc défini » précédé d'une phase de découverte.

| Phase | Parcours 1 — parc défini | Parcours 2 — sites seulement |
|---|---|---|
| 0 | Inventaire | Inventaire |
| A | — | **Découverte RNB** des bâtiments de chaque site |
| B | **Géolocalisation** des bâtiments sans coordonnées | idem |
| C | **Références** BDNB + DPE, avec fiabilité d'appariement | idem |
| D | **Pré-complétion Albert** à partir de C | idem |

### Phase 0 — inventaire, en une lecture SQL

Remplace les N appels de `buildBuildingIdToSiteId`. Une requête rend, pour tout
le groupe : les bâtiments, leur triplet, leur adresse/commune, la présence de
coordonnées, et la liste des champs remplissables du ou des kinds du groupe
avec leur type et leur aide. Le reste du traitement travaille en mémoire.

### Phase A — découverte RNB (parcours 2 uniquement)

1. **Par adresse** : `buildings/address?q={adresse},{commune}` — le chemin
   actuel.
2. **Si l'appel échoue ou ne rend rien** — et il faut désormais les
   distinguer : géocoder par l'API Adresse, récupérer la **clé BAN**, puis
   interroger le RNB par `cle_interop_ban`. C'est le repli demandé, et il est
   exact plutôt qu'approché.
3. **Si la clé BAN manque aussi** : interroger le RNB par `bbox` autour du
   point géocodé (le RNB accepte `bbox` ; `get_bbox` existe déjà dans
   `api_dpe_tertiaire.py` et mérite de remonter dans un utilitaire commun).
4. **Si rien n'aboutit** : le site est marqué `non_decoupe` **avec le motif**,
   et le rapport le liste. Pas de 200 muet.

Corrections à apporter au passage : ne plus écrire le `rnb_id` dans « Id
Section », et rendre la phase rejouable (aujourd'hui `DIVISION_DEJA_EFFECTUEE`
l'interdit dès le second passage).

### Phase B — géolocalisation

Pour chaque bâtiment sans coordonnées : un appel Adresse, **mémorisé par
(adresse, commune)** — les bâtiments d'un même site partagent l'adresse, et
c'est une passe au lieu de N.

Ce qui change sur le fond : on lit le `score` et le `result_type`.

| `result_type` | Décision |
|---|---|
| `housenumber` avec score ≥ 0,8 | Retenu, fiabilité **haute** |
| `housenumber` ou `street`, score ≥ 0,5 | Retenu, fiabilité **moyenne**, signalé |
| `street` sous 0,5, `locality` | Proposé, **non écrit** |
| `municipality` | **Rejeté** — c'est un centroïde de commune, pas un bâtiment |

La clé BAN du candidat retenu est conservée : c'est elle qui sert aux phases
suivantes.

### Phase C — données de référence, une passe par bâtiment

**Cette phase n'écrit plus rien.** C'est la règle qui structure toute la
refonte : seules les phases A et B — RNB et Adresse — touchent encore
directement la base, et pour une raison précise. Elles n'écrivent pas des
*valeurs d'évaluation* mais de la **structure** : des lignes de bâtiment et
des coordonnées. Ce sont des faits géographiques issus de référentiels
publics, vérifiables par un score, et qui conditionnent tout le reste. BDNB
et DPE, eux, alimentent des champs de méthode : ils produisent désormais un
**constat**, pas une écriture.

Le changement est structurel : **on ne résout plus l'appariement par champ,
mais une fois par bâtiment**, puis on récupère l'enregistrement complet et on
le garde en mémoire pour la phase D.

- **BDNB** : jointure par `cle_interop_adr` = clé BAN ; à défaut, géocodage
  BDNB avec lecture du score. Un seul appel de données, puis projection de tous
  les champs. Le `find()` récursif est remplacé par un **chemin explicite** par
  champ (`properties.annee_construction`), déclaré dans une table de
  correspondance versionnée — une clé trouvée « quelque part » n'est pas une
  donnée sourcée.
- **DPE** : sélection par `geo_id` = clé BAN quand elle est disponible ; sinon
  bbox **une seule fois** (100 m), puis choix du meilleur candidat sur un score
  composite. Et il faut corriger la condition sur `total` (§ 1.5), sans quoi
  rien de tout cela ne s'écrira.

**Le score composite du DPE**, qui remplace le Levenshtein absolu :

| Composante | Source |
|---|---|
| Jointure BAN exacte | `geo_id` == clé BAN → fiabilité haute, les autres composantes ne servent plus |
| Distance géométrique | entre le point du DPE (`latitude`/`longitude`) et celui du bâtiment |
| Proximité d'adresse | Levenshtein **normalisé** (`grounding.normalized_distance` existe déjà) entre `geo_adresse` et l'adresse du bâtiment, sans concaténer la commune ni tronquer |
| Qualité propre du DPE | son `geo_score` |

### La trace d'appariement, à écrire en base

Pour chaque couple (bâtiment, source), un enregistrement :

```json
{
  "source": "dpe_tertiaire",
  "methode": "cle_ban",
  "score": 0.97,
  "fiabilite": "haute",
  "maille": "batiment",
  "batiments_partageant_la_cle": 1,
  "cible": "10 Rue Saint-Augustin 75002 Paris",
  "candidat_retenu": "75102_8493_00010",
  "candidats_ecartes": 3,
  "motif": null,
  "date": "2026-10-23"
}
```

`maille` (`groupe` / `batiment` / `partie_batiment`) et
`batiments_partageant_la_cle` ne sont pas décoratifs : ce sont les deux
informations dont l'arbitrage du § 2.2 a besoin pour départager deux sources
discordantes, et il n'y a aucun moyen de les reconstituer après coup.

Trois niveaux, et ils commandent l'écriture :

- **haute** — écrit ;
- **moyenne** — proposé, non écrit, visible dans le rapport ;
- **basse / écarté** — non proposé, mais **le motif est conservé**.

C'est le pendant exact du `provenance` introduit pour l'extraction
documentaire : une valeur sans provenance n'est pas une donnée, c'est une
rumeur.

### Phase D — pré-complétion par Albert

**La chaîne de lecture de documents s'applique telle quelle**, et c'est voulu :
la seule différence est la nature de la source. Au lieu d'un document OCRisé,
on sérialise l'enregistrement de référence en un bloc de texte stable — une
« fiche de référence » — qui joue exactement le rôle du document :

```text
--- source BDNB (clé BAN 75102_8493_00010, appariement : haute) ---
annee_construction : 1945
...
--- source DPE tertiaire (geo_id 75102_8493_00010, appariement : haute) ---
geo_adresse : 10 Rue Saint-Augustin 75002 Paris
tr002_type_batiment_libelle : Non résidentiel
tr013_type_erp_type : W : Administrations, banques, bureaux
secteur_activite : Commerce
annee_construction : 1945
consommation_energie : 261.57
classe_consommation_energie : D
```

Dès lors, tout ce qui a été écrit pour les documents fonctionne sans
modification :
[`prompts.SOCLE`](../../backend/pyabcd/api/v1/documents/prompts.py), le schéma
à `champ` / `valeur` / `libelle_source` / `citation` / `certitude`, et surtout
la chaîne de vérification de
[`extraction.py`](../../backend/pyabcd/api/v1/documents/extraction.py) — champ
dans la liste autorisée, `certitude` explicite, citation présente dans la
source, **valeur lue dans sa propre citation**, liste fermée respectée. Le
`libelle_source` devient le nom du champ BDNB ou DPE d'origine, ce qui est
précisément l'information dont l'utilisateur a besoin pour juger.

Voir le § 2 du [document Albert](04-integration-albert.md) pour le détail des
garde-fous ; rien n'est à réinventer ici.

#### Le contrôle de typologie

Quand le parc porte un champ de typologie — « Usage » existe dans Évaluation
Canicule avec 41 valeurs fermées —, la fiche de référence porte en face les
indications de la source : `tr002_type_batiment_libelle`,
`tr013_type_erp_type`, `secteur_activite`.

Ce contrôle a **deux fonctions**, et la seconde est la plus utile : une
typologie incohérente est un indice d'appariement raté bien plus fort qu'une
distance d'adresse. Un DPE « Commerce » apparié à une école signale presque
toujours la boutique d'à côté.

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["coherence", "motif"],
  "properties": {
    "coherence": {"type": "string", "enum": ["coherente", "incoherente", "indeterminee"]},
    "motif": {"type": "string", "maxLength": 300},
    "champs_en_conflit": {"type": "array", "items": {"type": "string"}}
  }
}
```

```text
Ta tâche : dire si les données de référence récupérées pour un bâtiment sont
cohérentes avec la typologie que le parc lui attribue.

On te donne la typologie enregistrée dans pyabcd pour ce bâtiment, et les
indications de typologie portées par les sources externes.

- « incoherente » demande une contradiction que tu peux NOMMER : un usage
  déclaré « Enseignement premier degré » en face d'un secteur d'activité
  « Commerce », par exemple. Si tu ne sais pas dire laquelle, réponds
  « indeterminee ».
- Des libellés différents ne sont pas une contradiction. « Bureau » dans
  pyabcd et « W : Administrations, banques, bureaux » côté DPE désignent la
  même chose : c'est cohérent.
- Une source muette sur la typologie donne « indeterminee », jamais
  « incoherente ».
- Tu ne corriges rien et tu ne proposes aucune typologie de remplacement : tu
  dis si ce qu'on te montre tient ensemble.
```

**Si le verdict est `incoherente`, la phase D s'arrête pour ce bâtiment** :
aucune valeur n'est pré-complétée depuis cette source, et l'appariement est
rétrogradé dans le rapport. C'est le contrôle le moins cher et le plus
rentable de la chaîne.

#### Multiplier les appels pour limiter les incohérences

Vous autorisez explicitement à payer en appels ce qu'on gagne en justesse.
Quatre étapes par bâtiment, dans cet ordre, chacune justifiée — et deux
seulement coûtent toujours un appel :

**0. Porte de cohérence** (prompt ci-dessus). Prompt court, réponse courte. Si
elle ferme, rien de ce qui suit n'a lieu — l'appel le moins cher écarte les cas
les plus coûteux.

**1. Sélection, un appel bon marché** : les *noms* des champs seuls, sans leur
aide — 372 noms tiennent sans peine, et « lesquels de ces champs cette fiche
permet-elle de renseigner ? » ne demande pas de connaître leur définition
exacte. La réponse est contrainte à la liste fournie.

**2. Un arbitrage par désaccord réel** (§ 2.2), et seulement quand
l'extraction a produit deux valeurs pour un même champ. L'appel est très
court : un champ, deux candidats, leurs fiabilités et leurs mailles. Un champ
dont une seule source parle ne coûte rien de plus ; deux sources d'accord non
plus — on retient alors la maille la plus fine, sans appeler le modèle, parce
que c'est le seul critère objectif disponible.

**3. Extraction par groupe de champs**, et non en un seul appel. C'est le point
qui gagne le plus. 372 champs existent au total ; soumis ensemble, leur
catalogue sature la fenêtre et `prompt_catalogue` **réduit puis retire leur
aide** (§ 3.1 du document Albert) — or c'est l'aide qui porte le *sens* du
champ, donc ce qui évite de ranger une valeur juste dans le mauvais champ. Par
groupes de 20 à 30 champs, l'encadré complet de chaque champ tient, et les
champs voisins ne se confondent plus : « Surface (SDP en m²) » et « Surface
utile » ne sont plus départagés par leur seul nom.

**4. Passe de cohérence croisée** sur les valeurs retenues : année de
construction 1850 face à une isolation déclarée RT2012, surface de plancher
inférieure à la surface vitrée. Mêmes règles de sortie que le reste — nommer
le conflit ou se taire.

Coût pour 300 bâtiments et 15 groupes de champs : de l'ordre de 300 portes de
cohérence, puis au plus 300 × 15 extractions pour ceux qui passent, plus 300
passes croisées. À comparer aux 66 000 appels externes actuels qui, pour le
DPE, n'écrivent rien.

## 2.2 Une seule porte d'écriture

Puisque BDNB et DPE n'écrivent plus, il faut dire **qui** écrit. Une seule
chose : une porte unique, `WriteGuard`, par laquelle passe toute écriture de
valeur issue de l'enrichissement. Rien d'autre n'appelle `value_set`.

### Une seule voie

**Il n'y a aucune projection sûre.** Un premier jet en gardait une — l'année
de construction, que la BDNB et le DPE nomment pareil — et c'était une erreur.
Deux raisons indépendantes l'interdisent.

**La maille.** La BDNB décrit un `batiment_groupe`, un identifiant RNB à la
maille publique peut couvrir un ensemble de bâtiments. Poser une de leurs
valeurs sur UNE ligne du parc est donc toujours une attribution à justifier,
**même quand les deux sources s'accordent sur le chiffre** : deux valeurs de
groupe concordantes ne font pas une valeur de bâtiment.

**La définition.** Les libellés de pyabcd portent leur propre définition
réglementaire, et elle diffère presque toujours de celle de la source.
« Année de construction (**ou dernière rénovation majeure**) » n'est pas
l'`annee_construction` d'un DPE : la parenthèse change ce que le champ attend.
`surface_utile`, « Surface (SDP en m²) » et « Surface habitable » sont trois
surfaces réglementaires distinctes.

Tout passe donc par **l'interprétation**, où le modèle reçoit le *sens* du
champ et la *maille* de chaque source, doit citer d'où il tire sa valeur, et
où cette citation est vérifiée. L'arbitrage n'est pas une voie à part : c'est
ce qui se passe quand l'interprétation produit, pour un même champ, deux
valeurs issues de deux sources.

### Arbitrer entre deux sources qui se contredisent

**La maille n'est pas la même d'une source à l'autre, et c'est le cœur du
problème.**

| Source | Unité décrite |
|---|---|
| RNB (maille publique) | Un identifiant peut couvrir **un ensemble de bâtiments** |
| BDNB | Le `batiment_groupe` — par construction, **un groupe**, pas un bâtiment |
| DPE tertiaire | Un bâtiment, voire une **partie** de bâtiment : l'enregistrement porte `partie_batiment`, `etage`, `numero_lot` |

Donc, quand la BDNB annonce 1945 et le DPE 1974 pour la même ligne de pyabcd,
ce n'est pas nécessairement une contradiction : ce peut être **une valeur de
groupe face à une valeur de bâtiment**. L'aile reconstruite en 1974 d'un
groupe scolaire dont le corps principal date de 1945 donne exactement ces deux
chiffres, et les deux sont justes à leur maille.

L'arbitrage doit donc recevoir, pour chaque candidat :

- la valeur, et la source ;
- la **fiabilité d'appariement** (méthode et score, cf. § « La trace
  d'appariement ») ;
- la **maille** de la source (groupe / bâtiment / partie de bâtiment) ;
- le **nombre de bâtiments pyabcd** qui partagent la même clé d'appariement —
  si cinq lignes pointent le même `batiment_groupe`, la valeur BDNB décrit les
  cinq à la fois, et c'est une information décisive.

#### Ce n'est pas le modèle qui décide qu'il y a conflit

L'orchestrateur le décide, par `matching.valeurs_concordent`. Le défaut est
**l'égalité**, et un premier jet qui employait une tolérance *relative* de 2 %
a été corrigé par le test qui l'a pris en faute : 1945 et 1974 ne diffèrent
que de 1,5 %, et auraient donc été déclarés concordants — la première valeur
écrite sans arbitrage, c'est-à-dire exactement le contraire du but. Une
tolérance relative est sans objet sur une année.

L'égalité numérique suffit d'ailleurs à absorber le seul cas qui compte, celui
de l'écriture : « 1234,50 » et « 1234.5 » sont le même nombre. Les tolérances
— absolue ou relative — restent disponibles pour un appelant qui connaît la
nature du champ. On ne paie un arbitrage que pour les désaccords réels, selon
la même division du travail que partout ailleurs : le calcul tranche ce qui est
objectif, le modèle choisit et explique ce qui ne l'est pas.

#### Schéma, avec les énumérations construites à l'appel

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["decision", "motif"],
  "properties": {
    "decision": {"type": "string", "enum": ["bdnb", "dpe", "indecidable"]},
    "valeur_retenue": {"type": "string", "enum": ["1945", "1974"]},
    "motif": {"type": "string", "maxLength": 300}
  }
}
```

Les deux `enum` sont **fabriquées pour chaque appel** à partir des sources et
des valeurs réellement en présence. C'est ce qui rend l'arbitrage
mécaniquement vérifiable : `json_guard` refuse toute valeur qui n'est pas l'un
des candidats, et la vérification ajoute une contrainte plus forte encore —
`valeur_retenue` doit être **exactement** la valeur de la source désignée par
`decision`. Le modèle ne peut ni inventer une troisième valeur, ni faire une
moyenne, ni « corriger » un candidat.

`indecidable` n'est pas un échec : le champ n'est alors **pas écrit**, et les
deux valeurs sont proposées côte à côte avec leur source et leur maille. C'est
le bon résultat quand les deux sont crédibles et décrivent des choses
différentes.

#### Prompt (après le socle du § 2 du document Albert)

```text
Ta tâche : choisir, entre plusieurs valeurs issues de sources publiques
différentes, laquelle décrit le mieux UN bâtiment donné du parc — ou dire que
tu ne peux pas choisir.

On te donne le champ de pyabcd et son sens, puis pour chaque candidat : sa
valeur, sa source, la façon dont le bâtiment a été apparié à cette source avec
son score, la MAILLE que la source décrit, et le nombre de bâtiments du parc
qui partagent le même appariement.

Règles :
- Tu choisis parmi les valeurs fournies. Tu n'en proposes aucune autre, tu ne
  fais aucune moyenne, aucun arrondi, aucune interpolation.
- La maille est le critère premier. Une source qui décrit un GROUPE de
  bâtiments est une preuve plus faible, pour un bâtiment précis, qu'une source
  qui décrit ce bâtiment — même si son appariement est meilleur. Le
  `batiment_groupe` de la BDNB et un identifiant RNB à la maille publique
  couvrent possiblement plusieurs bâtiments ; un DPE décrit un bâtiment, voire
  une partie de bâtiment.
- Quand plusieurs bâtiments du parc partagent le même appariement, la valeur
  issue de cette source leur est commune : elle ne distingue pas celui qu'on
  traite.
- À maille égale, préfère le meilleur score d'appariement.
- Deux valeurs différentes ne sont pas forcément contradictoires : une aile
  reconstruite et un corps principal n'ont pas la même date. Si les deux sont
  crédibles à leur maille et que rien ne permet de trancher pour CE bâtiment,
  réponds « indecidable » et dis pourquoi. C'est une réponse utile : elle
  évite d'inscrire une valeur de groupe comme si elle était celle du bâtiment.
- « motif » nomme le critère qui t'a fait trancher, en une phrase.
```

### Ce que la porte refuse

```python
WriteGuard.ecrire(group_id, bat_id, champ, valeur, provenance) -> (bool, motif)
```

1. **Le champ existe** pour ce groupe, et il est **écrivable** : ni un
   indicateur calculé, ni l'un des trois identifiants du triplet (dont la
   modification est déjà interdite par `value_set.py`).
2. **La valeur respecte le type du champ**, et c'est toute la définition d'une
   « valeur impossible » :

   | `type` de l'input | Valeur acceptée |
   |---|---|
   | contient `\` | l'un des `type.split("\")`, à l'identique |
   | contient `/` sans contenir `\` | l'un des `type.split("/")`, à l'identique |
   | `float` | un nombre analysable |
   | autre (`str`…) | texte libre |

   L'antislash **prime** sur la barre oblique. Cette convention est déjà celle
   de `type_instruction()` et de
   [`grounding.policy_from_type`](../../backend/pyabcd/api/v1/albert/grounding.py) /
   `options_from_type`, écrits et testés pour la lecture de documents : la
   porte les réemploie, elle ne les réinvente pas. **Aucune métadonnée
   supplémentaire n'est nécessaire** — `inputs.type` suffit, et le contrôle est
   complet dès le premier jour.
4. **La valeur est prouvée** : sa citation se lit dans la fiche de référence,
   et la valeur se lit dans sa citation — la chaîne de
   [`extraction.py`](../../backend/pyabcd/api/v1/documents/extraction.py),
   inchangée.
5. **Rien n'écrase une saisie humaine.** Une valeur dont la provenance est
   manuelle n'est jamais remplacée par un enrichissement ; elle est signalée
   en écart si elle diverge.
6. **La provenance est enregistrée** avec la valeur : source, voie, clé
   d'appariement, fiabilité, citation.

### Pourquoi pas un appel d'outil par le modèle

Albert gère les `tools`, et l'idée de laisser le modèle appeler lui-même une
fonction d'écriture est séduisante : la porte devient un refus immédiat, et le
modèle peut corriger. C'est précisément ce qui me fait la déconseiller.

**Une porte qui répond apprend au modèle à la franchir.** Refusez « Commerce
de détail » parce que ce n'est pas dans la liste, et un modèle obligeant
proposera « Commerce » — qui passera, sans que rien dans la source ne l'ait
jamais dit. La boucle de correction transforme un rejet franc en substitution
plausible, et c'est exactement l'invention qu'on cherche à empêcher. S'y
ajoutent une conversation multi-tours, un coût et une latence plus élevés, et
des modes de panne nouveaux (le modèle qui n'appelle pas l'outil, ou l'appelle
mal).

La sortie structurée en un coup, vérifiée après, donne **les mêmes garanties
d'écriture** — rien n'entre que par `WriteGuard` — sans ce défaut : une valeur
rejetée est rejetée, consignée avec son motif, et montrée à l'utilisateur.
Elle s'appuie en outre sur une chaîne déjà écrite et couverte par des tests.

La porte reste donc un composant nommé et testable, appelé par **notre** code
après validation du JSON. Si l'expérience montre que le taux de remplissage
est trop bas, le chemin par `tools` pourra être réévalué — mais en mesurant
d'abord ce qu'il fait entrer en base.

### Bâtiment par bâtiment, et paquet par paquet

Les deux, et pour des raisons distinctes.

**Par bâtiment**, parce que c'est l'unité de l'appariement : une fiche de
référence erronée ne contamine qu'un bâtiment, une reprise ne coûte qu'un
appel, et le traitement reste interruptible. C'est aussi ce qui permet à la
porte de cohérence de typologie d'écarter un bâtiment sans arrêter le parc.

**Par paquet de champs**, parce que le catalogue complet sature la fenêtre :
avec 372 champs, `prompt_catalogue` réduit puis **retire l'aide** — or c'est
elle qui porte le sens et empêche de confondre « Surface (SDP en m²) » et
« Surface utile ». Par paquets de 20 à 30, l'encadré entier de chaque champ
tient.

**Et surtout : les paquets sont commandés par la source, pas par la liste des
champs.** Si la fiche de référence d'un bâtiment porte douze informations, la
plupart des paquets n'ont rien à y puiser. On ne lance un paquet que si au
moins un de ses champs a un candidat plausible dans la fiche — ce qui ramène
le nombre d'appels de « nombre de bâtiments × nombre de paquets » à quelque
chose de beaucoup plus petit, sans rien perdre.

Ordre de grandeur, 300 bâtiments et 15 paquets : 300 portes de cohérence, puis
non pas 4 500 extractions mais typiquement deux à quatre paquets par bâtiment,
soit moins d'un millier d'appels — à mesurer, et à surveiller par `/v1/usage`.

## 2.2 bis Cadencer les appels — le défaut que le premier parcours réel a révélé

Le premier parcours sur un parc de 492 bâtiments a rapporté ceci :

```
adresse:SERVICE_504  —   1 fois
bdnb:SERVICE_429     — 237 fois
```

Et, dans le même rapport, `bdnb — ecarte: 307`. Les deux chiffres disent la
même chose vue de deux côtés : **nous nous sommes fait repousser, et le rapport
l'a présenté comme une absence de donnée.** Deux défauts distincts, tous deux
corrigés.

### Le premier défaut : aucun cadencement

`sources._get_json` faisait **une seule tentative**, sans espacer les appels,
sans lire `Retry-After`. La boucle appelait la BDNB aussi vite que le réseau le
permettait. Son docstring justifiait même l'absence de reprise :

> *Pas de reprise : une API publique qui renvoie 500 trois fois de suite
> donnerait un contenu partiel qu'on prendrait pour complet.*

Le raisonnement est juste pour un 500 et faux pour un 429, et il confondait
deux choses : une reprise épuisée rend une **erreur**, pas un contenu partiel.
C'est l'abandon silencieux qui fabrique du partiel, jamais la reprise.

[throttle.py](../../backend/pyabcd/api/v1/enrichment/throttle.py) porte
désormais la seule porte d'appel sortant :

| Mécanisme | Ce qu'il règle |
| --- | --- |
| Cadence nominale par hôte | Les départs sont espacés ; on ne va jamais plus vite que ce qu'on a déclaré sûr |
| Écartement sur refus | Un 429 double l'intervalle, plafonné à 30 s |
| Détente après succès | Retour progressif vers le nominal, **jamais au-delà** |
| `Retry-After` lu | En secondes **et** en date HTTP — ignorer la date ferait repartir trop tôt, donc reprendre un refus par un refus |
| Bruit sur les reprises | 492 bâtiments ne repartent pas tous à la même seconde sur un quota partagé |
| Reprises ciblées | 429, 500, 502, 503, 504 et erreurs réseau. **Pas** un 400 ni un 404 : déterministes, insister ne consomme que du quota |
| Disjoncteur | Passé un seuil de refus **consécutifs**, l'hôte est abandonné pour la suite du parcours, avec un sondage périodique |

**Pourquoi s'adapter plutôt que régler une bonne fois.** Un quota publié est
une documentation : il change, et il est souvent **partagé**. La BDNB répond
derrière une passerelle d'API ; notre marge dépend donc de ce que les autres
usagers consomment à cet instant. Une cadence fixe est soit trop lente pendant
des heures, soit trop rapide la minute où le voisin travaille. Le 429 est la
seule information de terrain.

**Le verrou est tenu pendant l'attente, et c'est voulu** : le quota porte sur
une **adresse IP**, pas sur un parcours. Deux enrichissements simultanés
partagent la même marge, donc le régulateur est un objet de processus et
sérialiser le *départ* des appels vers un même hôte est son rôle. La requête
part hors verrou : on espace les départs, on ne sérialise pas les transferts.

**Les cadences nominales ne sont pas mesurées, et il faut le savoir.** La BDNB
répond derrière une passerelle qui n'expose pas sa politique
(`api.bdnb.io/openapi.json` → *No context-path matches the request URI*), et la
page de documentation du géocodeur est rendue côté navigateur. Les valeurs de
départ sont donc prudentes — 2 req/s pour la BDNB, 10 pour le géocodage, 5 pour
le RNB et l'ADEME — et réglables par `ENRICHMENT_CADENCES`. C'est précisément
pour pouvoir les régler que le rapport porte maintenant le temps d'attente et
le décompte des refus.

### Le second défaut : un refus comptait comme un écarté

Dans `_phase_references`, le compteur de fiabilité était incrémenté **même
quand l'appel avait échoué** :

```python
par_fiabilite["bdnb"][appariement_bdnb.fiabilite] += 1   # y compris si erreur_bdnb
```

Un 429 ressort en `Appariement(fiabilite=ECARTE, motif="géocodage
impossible")`, donc les 237 refus se retrouvaient dans les 307 « écartés ». Un
quota dépassé se lisait comme 237 bâtiments sans données.

Les refus vont désormais dans un compartiment à part, `injoignable`, qui n'est
**pas** un niveau de fiabilité : il n'y a rien eu à apprécier. Le rapport
distingue donc trois choses qui ne se confondent plus — *évalué et retenu*,
*évalué et rejeté*, *jamais interrogé*.

### En passant : le géocodeur a changé d'hôte

La page « API » de adresse.data.gouv.fr s'intitule désormais « Service
géocodage de la Géoplateforme » et pointe sur `https://data.geopf.fr/geocodage`.
Nous appelions `api-adresse.data.gouv.fr/search/`, l'ancien point d'entrée —
probablement le plus serré en débit, ce qui explique mieux le 504.

Vérifié sur un appel réel : la réponse est identique à celle que `geocoder()`
sait lire — `features[].properties` porte `label`, `score`, `type` et `id` au
format `75102_6998_00001`, qui est la clé BAN dont dépend toute la jointure du
§ 1.7. La migration est donc une ligne, et `ENRICHMENT_URL_ADRESSE` permet de
revenir à l'ancien hôte le temps d'une panne de l'un ou de l'autre.

## 2.3 Ce qui reste à arbitrer

**Qui valide quoi.** La chaîne documentaire n'écrit rien sans un humain,
champ par champ. Sur 300 bâtiments, c'est impraticable — et puisqu'il n'y a
aucune projection sûre, *toute* valeur vient désormais d'une interprétation :
il n'existe pas de catégorie qu'on pourrait écrire sans regard humain au motif
qu'elle serait purement déterministe. Proposition : une validation **par champ
et par source**, pas par bâtiment — « Surface utile : 280 bâtiments
pré-complétés depuis le DPE, appariement haute fiabilité, maille bâtiment,
voici 10 exemples avec leur citation » et une acceptation en bloc. Le
relecteur juge une règle, pas 280 cas. C'est votre décision, et elle devrait
être explicite dans l'interface.

**Idempotence et écrasement.** Une valeur saisie à la main ne doit jamais être
écrasée par un enrichissement. Il faut donc que la provenance soit enregistrée
*avant* de pouvoir rejouer un parcours sans dégât.

**Budget Albert.** La phase D est la seule qui coûte de l'argent. `/v1/me`
donne le budget restant : le vérifier avant de lancer un parcours sur un parc
entier, et refuser plutôt que de s'arrêter au milieu.

## 2.4 Ordre de mise en œuvre

| # | Étape | Pourquoi d'abord |
|---|---|---|
| 1 | Corriger la condition `total` du DPE (§ 1.5) | Un défaut qui rend la fonction inopérante, indépendant de la refonte |
| 2 | Tester la jointure BAN de bout en bout (§ 1.7) | Toute l'architecture en dépend |
| 3 | Utilitaire commun : détection de colonnes, `get_bbox`, cache de géocodage | Supprime les incohérences du § 1.6 |
| 4 | Trace d'appariement en base + lecture des scores | Rend mesurable tout ce qui suit |
| 5 | `WriteGuard` : porte unique d'écriture (§ 2.2) | Doit exister **avant** que quoi que ce soit écrive à nouveau |
| 6 | Phase C en une passe par bâtiment, sans écriture | Divise le volume d'appels par ~70 |
| 7 | Orchestrateur asynchrone + rapport | Remplace la boucle frontend |
| 8 | Phase D : sélection, extraction par paquets, arbitrage des désaccords | Dépend de 5, 6 et du rapport |

L'étape 1 est à faire même si la refonte est repoussée.

## 2.5 Ce qui est vérifié, et ce qui ne l'est pas

**Vérifié** en appelant les API le 2026-10-23 :

- la réponse du jeu `dpe-tertiaire` de l'ADEME, pour la forme d'URL employée
  par le code, ne contient **pas** de champ `total` — elle porte `next` et
  `results`. C'est ce qui rend la branche d'écriture inatteignable (§ 1.5) ;
- les enregistrements DPE portent `geo_id`, `geo_score`, `geo_adresse`,
  `latitude`/`longitude`, `tr002_type_batiment_libelle`, `tr013_type_erp_type`,
  `secteur_activite`, `annee_construction` ;
- l'API RNB n'accepte **que** `bbox`, `insee_code` ou `cle_interop_ban` comme
  filtre — elle le dit elle-même en 400. Il n'y a donc pas de recherche par
  point, et le repli du parcours 2 passe par la clé BAN ou par une bbox.

**Non vérifié**, et à tester avant de bâtir dessus :

- l'égalité littérale entre `properties.id` de l'API Adresse, `cle_interop_ban`
  du RNB, `cle_interop_adr` de la BDNB et `geo_id` du DPE. Les formats observés
  coïncident, la jointure de bout en bout n'a pas été faite ;
- le comportement réel de l'API BDNB, dont je n'ai lu que l'usage qu'en fait le
  code ;
- les seuils proposés au § « Phase B » : ce sont des points de départ
  raisonnables, à régler sur un parc réel.

---

*Rédigé le 2026-10-23 à partir du code de la branche `main` et d'appels directs
aux API ADEME et RNB.*
