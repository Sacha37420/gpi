# Rapport d'analyse de parc automatique

Document de conception et de passation. Il décrit **ce que fait réellement
l'analyse à l'échelle d'un parc aujourd'hui**, les verrous qui empêchent d'en
tirer un rapport, et la structure proposée pour les lever : un **instantané**
calculé en une fois, un **plan de rapport** qui cite les éléments du tableau de
bord au lieu de les redéfinir, et un **agent** qui réorganise ce plan et le
rédige sans jamais produire un chiffre.

**Public** : le développeur qui reprend ce chantier.

**Lire d'abord** : le § 0 de
[06-ia-erreurs-et-templates.md](06-ia-erreurs-et-templates.md) (invariants des
templates et de leur gardien) et les § 1 et 3 de
[08-agents-lateraux.md](08-agents-lateraux.md) (les cinq règles des agents, la
forme d'une proposition).

---

## 1. Ce qui existe : le chemin réel de l'analyse de parc

La page est `frontend/src/app/pages/batdata/analyse/frontend-stats-v2/`, route
`/app/batdata/analyse/frontend-stats-v2`, intitulée « Statistiques du parc ».
Son déroulé complet, dans l'ordre :

1. **Sélection** — `GroupKindSelectorComponent` pose `group_id` et `kind_id`
   dans `FilterService`, avec les deux filtres (mots-clés, plages d'indicateurs).
   `kind_id = -1` signifie « toutes les méthodes de calcul ».

2. **Vocabulaire** — `GET /v1/valuedatas?kind_id&group_id`
   (`endpoints/values/value_datas_get.py`). Deux comportements, et c'est le
   point le plus important de ce document :

   | `kind_id` | `calculated_values` rendus |
   |---|---|
   | ≥ 0 | **tous** les indicateurs de cette méthode |
   | −1 | **un seul indicateur par méthode du groupe** : son indicateur final, c'est-à-dire le dernier dans l'ordre de son adresse de cellule (`endpoints/values/indicateur_final.py`) |

   Chaque entrée porte `name`, `col_name`, `type`, et — ce que la page de parc
   n'exploite pas — `seuils` (trois seuils), `sens` (`direct` | `indirect`) et
   `titres` (les quatre libellés de classe).

   Les « indicateurs renvoyés lorsque `kind = -1` » sont donc exactement **la
   note de synthèse de chaque méthode**. C'est le bon jeu pour un croisement :
   une ligne par bâtiment, une colonne par méthode, des grandeurs comparables.

3. **Restriction** — `activeParameters` croise ces noms avec
   `template.kind_parameters[String(kind_id)]`, liste blanche **par méthode**
   portée par le template de tableau de bord (`usergroup.globaltemplate`) et
   réglée dans Admin → Paramétrer le groupe → Tableau de bord
   (`dashboard-template-editor.component.ts`, § `kind_parameters`). Liste
   absente ou vide : tous les indicateurs numériques.

4. **Chiffres** — deux appels, tout en SQL, aucune valeur par bâtiment :
   - `POST /v1/statsgetdata` → par paramètre et par population
     (parc, filtre principal, filtre principal + secondaire) : min, max,
     moyenne, médiane, q1, q3, `count`, `valid_count`, `null_count` et cinq
     catégories ;
   - `POST /v1/statsgetdistrib` → les classes d'histogramme.

   Les deux acceptent les indicateurs **et** les colonnes réservées du parc
   (« BT … », « PR … ») grâce à `endpoints/statistics/_colonnes.py`.

5. **Dessin** — `DashboardPanelComponent` exécute le template : six éléments de
   parc (`radar_global`, `box_chart`, `pie_chart`, `stat_summary`, `dist_chart`,
   `html`) et quatre éléments de module (`pr_dqc_recap`, `pr_gains_dist`,
   `pr_dh_dist`, `bt_meteo_dist`), ces derniers servis par `/v1/parcmodules` sur
   la population du filtre final.

6. **Export** — `ExportService`, dans le navigateur : soit un HTML autonome
   (clone du DOM, graphiques gelés en PNG, CSS de l'application réinjecté), soit
   un PDF (`html2canvas` de tout le bloc, puis découpe sur la hauteur d'une A4).

7. **Agent** — il en existe un pour ce tableau de bord (`tableau`,
   `agents/affichage.py`), mais il vit sur la page de **paramétrage**, et ne
   connaît que le template. Il ne voit aucun chiffre.

---

## 2. Les sept verrous

Aucun n'est un défaut d'écriture : ce sont des conséquences de la structure
actuelle, et ce sont eux qu'il faut lever.

1. **Aucune valeur par bâtiment n'atteint la page de parc.** Tout est agrégé en
   SQL. Un croisement, un classement, « les quelques pires » : rien de cela
   n'est calculable depuis ce qui arrive au navigateur. La matrice
   bâtiments × indicateurs n'existe aujourd'hui que sur la page des fiches
   (`singularv2`), construite bâtiment par bâtiment par
   `MultiServiceManager.applyToSubValues` — un chemin qui ne passe pas à
   l'échelle d'un parc de six cents lignes.

2. **Un tableau de bord, une méthode.** La page montre la méthode sélectionnée.
   Rien ne boucle sur les méthodes du groupe. La restriction par méthode existe
   (`kind_parameters`), le parcours non.

3. **Deux vérités sur les seuils.** `statsgetdata` écrit 1,5 / 2,5 / 3,5 **en
   dur** dans son SQL, alors que chaque indicateur porte ses propres `seuils` et
   son `sens` dans la table `indicators` — que la page carte, elle, respecte
   (`shared/map-page/donnees-batiments.ts`). Sur une note de 1 à 4 les deux
   coïncident par chance ; sur une colonne « BT … » en kWh, les catégories
   rangent tout le parc dans la même classe, et le gardien le dit déjà
   (`display/guard.py`, `_verifier_categories_sur_grandeur`).

4. **`sens` est ignoré par l'analyse de parc.** Sans lui, « le pire » n'a pas de
   définition : pour un indicateur `direct`, 4 est mauvais ; pour un `indirect`,
   c'est 1.

5. **`-1` n'est pas une absence pour tout le monde.** Le SQL l'exclut comme
   « incomplet », la fiche le rend en trou de polygone, et la v1 de la fiche le
   convertissait en 1 — soit la **meilleure** note. Un classement qui ignorerait
   la complétude mettrait les bâtiments les moins renseignés en tête des bons.

6. **L'export est une photographie, pas un document.** Pas de modèle de
   rapport : aucun ordre décidé par l'analyse, aucun texte, aucun chapitre,
   aucune fiche annexée, aucun saut de page aligné sur les blocs. Le PDF est une
   seule image tramée tranchée à l'aveugle, dont le texte n'est pas
   sélectionnable.

7. **L'agent propose des templates, pas des analyses.** `display.agent.proposer`
   n'a aucun accès aux données ; sa sortie est un template, vérifié par le
   gardien. Rien ne lui permet de lire une statistique — et c'est heureux :
   l'invariant du § 0 du document 06 veut qu'un modèle ne produise **aucune
   valeur métier**. Il faut donc lui donner à lire, pas à calculer.

---

## 3. La décision de structure

Deux objets nouveaux, et le reste n'est que câblage.

**L'instantané.** Un appel, une réponse, une date : populations, statistiques de
chaque chapitre, distributions, matrice réduite, croisement, classement. Tout le
rapport se construit sur **un** instantané, donc tous ses chiffres décrivent le
même parc au même moment. Aujourd'hui, l'export relance l'analyse et un bloc de
module peut se rafraîchir entre-temps : deux graphiques côte à côte peuvent
décrire deux états. C'est aussi le geste le plus complet au sens du § 4 du
document 08 : une fenêtre d'attente au lieu de vingt-six appels.

**Le plan de rapport.** Une liste ordonnée de sections, dont les chapitres
**citent par identifiant les éléments du tableau de bord** au lieu de redéfinir
des graphiques. C'est la réponse littérale à « que les graphiques sous les formes
choisies dans l'analyse de parc soient reproduits » : il n'y a qu'une définition
de chaque graphique, celle du `globaltemplate`, et le rapport n'en est qu'un
ordre de passage. Aucun code de dessin nouveau.

```
instantané ──► plan ──► rendu (DashboardPanelComponent, IdentityCardComponent)
     ▲           ▲
     │           └── l'agent réorganise et rédige : propositions, jamais écritures
     └── le serveur calcule : seuils du groupe, sens, complétude, croisement
```

---

## 4. Lot 1 — l'instantané de parc

### Endpoint

`POST /v1/parcinstantane`, dans
`backend/pyabcd/api/v1/endpoints/statistics/parc_instantane.py`.

```json
{
  "group_id": 12,
  "filtre_principal": [],
  "filtre_secondaire": [],
  "with_pot": false,
  "pot_only": false,
  "sections": [
    {"kind_id": -1, "parameters": ["NOTE globale Enveloppe", "…"], "bins": 20},
    {"kind_id": 3,  "parameters": ["…"], "bins": 20}
  ],
  "croisement": {
    "kind_id": -1,
    "methode": "auto",
    "classes": null,
    "completude_min": 0.6,
    "pires": 8
  }
}
```

Réponse :

```json
{
  "instantane": {
    "date": "2026-11-24T14:03:11+00:00",
    "populations": {"parc": 612, "filtre_principal": 148, "filtre_secondaire": 61},
    "filtres_lisibles": {"principal": "Usage = Bureaux", "secondaire": "NOTE … ≥ 3"}
  },
  "indicateurs": {
    "NOTE globale Enveloppe": {
      "kind_id": 3, "kind": "Enveloppe", "finale": true,
      "seuils": [1.5, 2.5, 3.5], "sens": "direct",
      "titres": ["Très bon", "Bon", "Mauvais", "Très mauvais"],
      "renseignes": 574, "incomplets": 38, "absents": 0
    }
  },
  "sections": [
    {"kind_id": -1, "statistiques": {"…": {"no_filter": {}, "principal_filter": {}, "secondary_filter": {}}},
     "distributions": {"…": {"bins": [], "range": {}}}}
  ],
  "croisement": { "…": "voir § 5" }
}
```

### Ce qui change dans le calcul

- **Les populations sont résolues une fois.** `Groups.get_bats_id` est appelé
  trois fois pour l'instantané entier, et non trois fois par appel comme
  aujourd'hui (`statsgetdata` et `statsgetdistrib` les recalculent chacun).
- **Les seuils viennent de l'indicateur.** Les cinq catégories sont comptées
  avec ses `seuils` et son `sens`, avec repli sur 1,5 / 2,5 / 3,5 et `direct`
  quand la méthode n'en déclare pas — c'est le comportement actuel, donc aucune
  régression. Un indicateur sans seuils **et** porteur d'une unité physique
  (colonne réservée « BT … », « PR … ») ne reçoit **aucune catégorie** : le
  champ est `null` et la réponse dit pourquoi, au lieu de rendre quatre
  comptes dont un vaut tout le parc.
- **La complétude est une donnée de premier rang**, par indicateur et par
  bâtiment, et non une note de bas de page.

### Réutilisation

`_colonnes.repartir`, `_query_param_stats` et `_query_distribution` sont
réemployés tels quels. `statsgetdata` et `statsgetdistrib` **restent** : ils
servent la page interactive, qui n'a pas besoin de la matrice. L'instantané est
le chemin du rapport.

### Un piège à ne pas reproduire

`frontend_statsv2.component.ts` compose son libellé de population ainsi :

```ts
const nfStats = statsRes.statistics?.[params[0]]?.no_filter;
// …
no_filter: `Parc entier (${counts.no_filter} bâtiments, ${nfStats?.null_count ?? 0} exclus)`
```

Le nombre d'« exclus » affiché est celui du **premier paramètre de la liste**,
présenté comme un chiffre de parc. Chaque indicateur a sa propre complétude.
L'instantané la rend par indicateur, et le rapport doit l'écrire ainsi ; le
libellé de la page gagnerait à être corrigé au passage.

### État : fait (2026-11-24)

`POST /v1/parcinstantane` existe
([parc_instantane.py](../../backend/pyabcd/api/v1/endpoints/statistics/parc_instantane.py)),
enregistré dans `api/__init__.py`. Ce qui s'écarte du dessin ci-dessus, et
pourquoi :

- **Les seuils ne sont plus en dur nulle part.** `stats_get_data` appelle
  `statistiques.seuils.bornes(None, "direct")`, nommé `BORNES_DE_NOTE`, et
  `_query_param_stats(db, col, ids, bornes)` construit ses quatre `COUNT` depuis
  ces bornes. L'endpoint interactif passe donc le découpage historique
  explicitement : à paramètres égaux, ses chiffres sont **inchangés**, et c'est
  ce que vérifie la comparaison des deux réponses sur un parc réel.
  `bornes=None` → `categories: null`, le cas de la grandeur physique.
- **Tout est clé de colonne**, jamais nom d'affichage — la convention de
  `/v1/statsgetdata`. Le nom lisible voyage dans `indicateurs[colonne].nom` ;
  l'exemple JSON ci-dessus, lui, est écrit avec des noms d'affichage pour se
  lire. Deux conventions de clés dans une seule réponse finiraient par se
  croiser.
- **La complétude ne coûte aucune requête de plus** quand un chapitre cite déjà
  la colonne : `_completudes` reprend ses chiffres. Seules les colonnes que
  **seul** le croisement nomme donnent une requête, sans catégorie.
- **`filtres_lisibles` est reconstruit en français** depuis les filtres
  (`filter_name` / `filter_type` / `filter_value`, et `min` / `max`) : une
  sélection de deux cents bâtiments sans un mot sur ce qui les a choisis n'est
  pas une population, c'est un nombre.
- **Une divergence nommée, non corrigée** : les statistiques rangent avec
  `bas < v <= haut`, la page carte avec des bornes strictes
  (`donnees-batiments.couleurDonnee`). Une valeur exactement égale à un seuil
  est donc « très bonne » pour l'une et « bonne » pour l'autre. Conserver la
  convention du SQL était la condition de non-régression ; unifier les deux
  change des couleurs déjà vues, et cela se décide.
- **Le libellé fautif de la page n'est pas touché** : il n'y a pas de bon chiffre
  unique à y mettre, et choisir entre « retirer la mention » et « dire que la
  complétude varie » n'est pas une correction, c'est un arbitrage.

---

## 5. Lot 2 — le croisement automatique et le classement

Module **pur**, sans base ni réseau :
`backend/pyabcd/api/v1/statistiques/croisement.py`, testé par
`pyabcd.api.v1.statistiques.test_croisement` ajouté à `MODULES` de
`backend/run_pure_tests.py` — même parti que `display/`, qui est pur pour
pouvoir être exercé sans PostgreSQL.

### Dépendances

`numpy` et `scipy` sont déjà dans `backend/requirements.txt` (scipy pour le
Bilan thermique). **Pas de `scikit-learn`** : `scipy.cluster.hierarchy` suffit,
et une roue de plus dans l'image `python:3.12-slim` se paierait à chaque build.

### La matrice

Une ligne par bâtiment de la population retenue, une colonne par indicateur du
croisement (par défaut ceux de `kind_id = -1`, soit la note finale de chaque
méthode, restreints par `kind_parameters["-1"]`).

Lecture en **une** requête :

```sql
SELECT id, "<col1>", "<col2>", …
FROM {g}indicators
WHERE id = ANY(%s)
```

Les colonnes réservées se lisent de même sur `{g}inputs`, par le même partage
que `repartir()`. Six cents bâtiments × quinze colonnes : une requête, trois
cents kilo-octets.

### Orientation, échelle, complétude

Trois gestes, dans cet ordre, et chacun a sa raison :

1. **Orienter.** `sens = "indirect"` → la valeur est retournée sur l'échelle de
   ses seuils, de sorte que **plus grand signifie toujours plus mauvais**. Sans
   cela, une classe « tout rouge » et une classe « tout vert » peuvent se
   retrouver voisines.
2. **Mettre à l'échelle** (centrer-réduire sur les valeurs valides du parc) pour
   le **regroupement** seulement. Sans cela, un indicateur à faible dispersion
   ne pèse jamais dans les classes, et un indicateur à forte dispersion décide
   seul.
3. **Compléter ce qui manque**, pour le regroupement seulement : `-1` et `NULL`
   sont remplacés par la **médiane du parc** de cet indicateur, et chaque
   substitution est tracée. Un bâtiment dont la complétude est sous
   `completude_min` (0,6 par défaut) **ne participe pas** : il va dans une liste
   `non_analysables`, comptée et nommée dans le rapport. **Une valeur substituée
   n'apparaît jamais dans les `contributions` d'un bâtiment** : le rapport ne
   doit jamais écrire « mauvais à cause de X » quand X a été imputé.

### Deux grandeurs, et non une

C'est la décision de fond de ce lot :

| Grandeur | Sur quoi | À quoi elle sert |
|---|---|---|
| `ecart_au_parc` | valeurs orientées, centrées-réduites | **regrouper** — la *forme* du profil : « enveloppe mauvaise, systèmes bons » se distingue de « mauvais partout » |
| `severite` | valeurs orientées ramenées à la classe 1→4 par les **seuils de la méthode** | **classer** — ce qui est mauvais au sens de la méthode, pas au sens du voisinage |

Un classement par z-scores désignerait « les pires **de ce parc** », ce qui, sur
un parc homogène et sain, mettrait en tête des bâtiments corrects. Un classement
par seuils désigne « les pires **tout court** ». C'est celui que veut un rapport,
et c'est le défaut. Le croisement, lui, a besoin de l'échelle commune.

`severite` est la moyenne des classes sur les indicateurs **renseignés**, pondérée
par la complétude : `severite = moyenne(classes renseignées)`, accompagnée de
`completude`, et les deux sont rendues côte à côte. Jamais un score unique
mélangeant les deux : un bâtiment à 4,0 sur 3 indicateurs sur 15 n'est pas
comparable à un 3,6 sur 15 sur 15, et c'est au lecteur de le voir.

### La méthode de regroupement

| Effectif | Méthode | Pourquoi |
|---|---|---|
| ≤ 2 000 | `scipy.cluster.hierarchy.linkage(method="ward")` + `fcluster(criterion="maxclust")` | **déterministe** : deux exécutions rendent le même rapport, sans graine à gérer |
| > 2 000 | `scipy.cluster.vq.kmeans2`, graine fixe | `pdist` coûte n²/2 flottants : 10 000 bâtiments feraient 400 Mo |

La réponse **dit toujours** quelle méthode a servi, et avec quel seuil de bascule.

Nombre de classes : `classes: null` → essai de 2 à `min(8, n/10)`, silhouette
calculée avec numpy, meilleure retenue, et la valeur essayée comme les scores
sont rendus. `classes: <n>` force. Le plafond de 8 n'est pas un hasard : au-delà,
un rapport cesse d'être lisible.

**À dire franchement dans le rapport** : sur des notes de 1 à 4 fortement
corrélées, un regroupement retrouve surtout un axe de sévérité globale. Son
apport n'est pas de trouver « les pires » — le classement le fait mieux — mais de
dire **en quelles familles** ils se répartissent. Le rapport doit présenter les
deux dans cet ordre : le classement répond à « lesquels », les classes à
« pourquoi pas les mêmes raisons ».

### Réponse

```json
"croisement": {
  "methode": "ward", "classes": 4, "silhouettes": {"2": 0.41, "3": 0.44, "4": 0.52},
  "indicateurs": ["NOTE globale Enveloppe", "…"],
  "ecartes": {"completude": 37, "aucune_valeur": 12, "seuil": 0.6},
  "profils": [
    {"classe": 3, "effectif": 23, "severite_moyenne": 3.42,
     "moyennes": {"NOTE globale Enveloppe": 3.8, "…": 2.1},
     "ecarts_au_parc": {"NOTE globale Enveloppe": 1.74, "…": -0.2},
     "distinctifs": ["NOTE globale Enveloppe", "NOTE Menuiseries"]}
  ],
  "batiments": [
    {"id": 101, "id_site": "S1", "id_batiment": "B3", "id_section": "",
     "classe": 3, "severite": 3.8, "completude": 0.93,
     "contributions": [{"indicateur": "NOTE globale Enveloppe", "classe": 4, "ecart_au_parc": 1.9}],
     "substitues": ["NOTE Chauffage"]}
  ],
  "pires": [101, 207, 318],
  "non_analysables": [{"id": 412, "completude": 0.2}]
}
```

`distinctifs` : les indicateurs dont la moyenne de la classe s'écarte le plus de
celle du parc. C'est ce qui permet au rapport — et à l'agent — de **nommer** une
classe sans l'inventer.

### État : fait (2026-11-24)

Deux modules purs et leurs tests, enregistrés dans `run_pure_tests.py` :
[seuils.py](../../backend/pyabcd/api/v1/statistiques/seuils.py),
[croisement.py](../../backend/pyabcd/api/v1/statistiques/croisement.py),
`test_seuils.py`, `test_croisement.py`. **Les tests de regroupement se sautent
seuls** (`skipUnless`) si numpy et scipy manquent : tout ce qui décide de ce
qu'un rapport affirme — orientation, complétude, classes, sévérité, classement,
imputation — est du Python sans dépendance, et la liste par défaut du lanceur
garde ses dépendances minimales.

Quatre décisions prises à l'écriture, qui ne figuraient pas dans le dessin :

1. **Un indicateur que le parc ne porte pas est retiré du croisement**, et non
   compté manquant pour tout le monde. Sans cette règle, un groupe à treize
   méthodes dont trois n'ont jamais tourné verrait **chaque** bâtiment tomber
   sous le seuil de complétude, et l'analyse répondrait « aucun bâtiment
   analysable » sur un parc par ailleurs entièrement renseigné.
   `indicateurs_ecartes` nomme chaque retrait avec sa raison. Même traitement,
   pour une autre raison, des indicateurs sans dispersion : comptés dans la
   sévérité et la complétude, exclus du regroupement.
2. **Les classes sont renumérotées par sévérité moyenne croissante** : la classe
   1 est la famille la moins sévère, la dernière la plus sévère. Un numéro rendu
   par `fcluster` est arbitraire — « la classe 3 » ne voudrait rien dire dans un
   rapport, et deux parcs voisins donneraient des numéros sans rapport.
3. **`batiments` est plafonné** (`classement`, 50 par défaut, 500 au plus) et la
   réponse dit `classement_tronque`. `pires` est le haut de ce même classement.
   Une réponse qui détaillerait six cents bâtiments ne serait plus un rapport,
   ce serait un export.
4. **`methode` force sans dupliquer la décision** : `"ward"` et `"kmeans2"`
   déplacent le seuil de bascule, et c'est toujours `croisement.py` qui choisit.
   Une valeur inconnue est refusée (400) plutôt qu'ignorée.

À égalité de sévérité, le classement départage par **complétude décroissante**
puis par identifiant : un 3,6 sur quinze indicateurs sur quinze est plus
sûrement mauvais qu'un 3,6 sur neuf, et deux exécutions doivent s'ordonner
pareil.

---

## 6. Lot 3 — le plan de rapport et son gardien

### Stockage

Une colonne `usergroup.rapporttemplate`, en `TEXT`, JSON stringifié. Même parti
que les quatre réglages existants (`template`, `globaltemplate`, `maptemplate`,
`masquage`) : endpoints `GET /v1/grouprapporttemplate` et
`POST /v1/groupsetrapporttemplate`, ADMIN requis à l'écriture, colonne créée à la
volée par `DB.set().add_column(...)` comme le fait `group_set_globaltemplate.py`
— aucune migration n'est nécessaire.

**Pourquoi une colonne et non une clé de `globaltemplate`** : le gardien du
tableau de bord valide une forme fermée, et y glisser un objet d'une autre nature
obligerait à desserrer cette validation pour tout le monde. Un objet, un gardien.

### Modèle

`frontend/src/app/shared/rapport/rapport-template.model.ts` :

```ts
export interface RapportParc {
  version: string;
  couverture?: { titre: string; sous_titre?: string; image?: string };
  sommaire?: boolean;
  pied?: string;                       // placeholders admis
  sections: SectionRapport[];
  croisement?: {
    kind_id: number;                   // -1 par défaut
    methode: 'auto' | 'ward' | 'kmeans';
    classes: number | null;
    completude_min: number;
    pires: number;
  };
  fiches?: {
    nombre: number;                    // plafonné, voir § 8
    gabarit: 'groupe' | 'defaut';
    elements_exclus?: string[];        // ids d'éléments de la carte d'identité
  };
  chapitres_par_methode?: number[];    // kind_ids ; absent = les méthodes du groupe
}

export type SectionRapport =
  | { id: string; type: 'texte';     titre?: string; contenu: string }
  | { id: string; type: 'synthese';  titre?: string; montrer: ('classes'|'classement'|'non_analysables')[] }
  | { id: string; type: 'chapitre';  titre?: string; kind_id: number | 'chaque'; elements: string[] }
  | { id: string; type: 'modules';   titre?: string; elements: string[] }
  | { id: string; type: 'fiches';    titre?: string; source: 'pires' | 'liste'; batiments?: number[] };
```

Trois choix à ne pas défaire :

- **`elements` est une liste d'identifiants du `globaltemplate`**, pas des
  éléments complets. Une forme de graphique se règle à un seul endroit.
- **`kind_id: 'chaque'`** répète la section pour chaque méthode de
  `chapitres_par_methode`. C'est ce qui produit « par kind » sans écrire treize
  chapitres à la main.
- **`contenu` n'admet que des placeholders d'un vocabulaire fermé** (§ 9). Un
  texte libre portant ses propres chiffres serait invérifiable.

### Gardien

`backend/pyabcd/api/v1/display/guard.py` reçoit `verifier_rapport(objet,
elements_tableau=…, kinds=…, colonnes=…)`, sur le même moule que
`verifier_tableau` : erreurs qui refusent l'enregistrement, avertissements qui
l'accompagnent, chemin JSON du fautif dans chaque message
(`$.sections[2].elements[0]`) — ce sont ces messages que la reprise de l'agent
réinjecte telles quelles.

Erreurs : identifiant de section dupliqué ou mal formé ; `elements` nommant un
identifiant absent du `globaltemplate` ; `kind_id` hors des méthodes du groupe ;
placeholder hors vocabulaire ; `fiches.nombre` au-delà du plafond.

Avertissements : section sans élément ; `fiches` sans aucune source ; un élément
reproduit par méthode dont les `parameters` sont une **liste explicite** (voir
§ 7) ; un `contenu` portant un nombre hors placeholder (voir § 9).

### État : fait (2026-11-27)

Le stockage, les deux endpoints, le schéma, le gardien, le modèle TypeScript et
le plan par défaut sont en place. 56 tests purs
(`display/test_rapport.py`), dont celui qui compte le plus : **le plan par
défaut passe sans une erreur et sans un avertissement**, comme les deux
templates d'affichage livrés. Un gardien qui avertirait sur le plan livré
apprendrait à l'utilisateur à ignorer ses avertissements.

Ce qui s'écarte du dessin ci-dessus, et pourquoi :

- **`verifier_rapport` accepte les éléments du tableau de bord en dictionnaire
  ou en simple liste.** Le dictionnaire en dit plus : lui seul permet de lire
  les `parameters` d'un élément, donc d'avertir qu'une liste explicite est
  reproduite par méthode. Et `None` vaut « liste inconnue », le gardien se
  taisant alors — ce qui règle un cas qu'il aurait fallu découvrir : un groupe
  sans `globaltemplate` enregistré affiche quand même un tableau de bord, celui
  par défaut, dont le serveur ne connaît pas les identifiants. Un ensemble vide
  aurait refusé un plan juste.
- **Un identifiant de section mal formé est une erreur**, là où un identifiant
  d'élément de tableau de bord n'est qu'un avertissement. Ce n'est pas un
  durcissement gratuit : l'export rastérise section par section en la cherchant
  par `querySelector('#…')`, qui **lève** sur un sélecteur invalide. Le rendu
  casse réellement, ce qui est le seul critère de ce gardien.
- **`{{methode.nom}}` est admis dans un chapitre fixé sur une méthode**
  (`kind_id` entier positif), pas seulement dans un `'chaque'` : la méthode y
  est connue, et l'interdire n'aurait protégé de rien. Il reste refusé sous
  `kind_id: -1`, la vue toutes méthodes, où aucune méthode n'est en cours.
- **`methode: 'kmeans2'`** et non `'kmeans'` : c'est le nom que
  `statistiques.croisement` rend dans son champ `methode`. Deux orthographes
  pour la même méthode finiraient par diverger.
- **Quatre placeholders ajoutés** au vocabulaire du § 9 :
  `{{parc.filtre_secondaire}}`, `{{croisement.effectif}}`,
  `{{classe:<n>.completude}}` et `{{indicateur:<nom>.renseignes}}`. Chacun se
  résout sur un champ que l'instantané rend déjà, et les quatre manquaient pour
  écrire une phrase complète sur ce qui a été analysé.
- **Deux avertissements de plus** : une synthèse dans un plan qui ne demande
  aucun croisement (elle n'aurait ni classes ni classement à montrer), et un
  `fiches.nombre` à zéro sous une section de fiches.
- **Le plafond des fiches est dans le schéma** (`maximum: 20`), pas dans un
  contrôle Python : une borne, un endroit.

**Un défaut du gardien corrigé au passage.** `_verifier_kind_parameters`
avertissait que la clé `"-1"` « ne sera jamais consulté », parce qu'il testait
`str(clef).isdigit()`. C'est faux : `activeParameters` lit
`kind_parameters[String(kind_id)]`, donc `"-1"` est la liste blanche de la vue
toutes méthodes — précisément celle dont le croisement du rapport se sert. La
clé est maintenant acceptée.

---

## 7. Lot 4 — un chapitre par méthode

Le rendu : `RapportPanelComponent`
(`frontend/src/app/shared/rapport/rapport-panel.component.ts`), qui pour chaque
section de type `chapitre` monte un `DashboardPanelComponent` avec

- un `template` dérivé : la grille du `globaltemplate` et **les seuls éléments
  cités** par la section, dans l'ordre où elle les cite ;
- un `data` pris dans la section correspondante de l'instantané (statistiques et
  distributions de cette méthode) ;
- `groupId`, `filtrePrincipal`, `filtreSecondaire` tels quels, pour que les blocs
  de module portent sur la même population que le reste.

### La règle des paramètres, qui mordrait sans elle

Un élément du tableau de bord nomme ses paramètres de deux faç: `'auto'` + une
expression régulière, ou une **liste explicite**. Reproduit sous une autre
méthode, un élément à liste explicite nommant les indicateurs de la méthode A
rendrait un graphique vide sous la méthode B.

La règle retenue :

1. un élément à `parameters: 'auto'` résout son motif contre
   `kind_parameters[kind_id]` de la méthode du chapitre — c'est le cas normal ;
2. un élément à liste explicite voit sa liste **intersectée** avec cette liste
   blanche ;
3. si l'intersection est vide, l'élément n'est **pas** dessiné et le rapport
   écrit une ligne à sa place : « *Aucun indicateur retenu pour cette méthode* ».
   Un blanc silencieux se lit comme une panne ;
4. le gardien avertit à l'enregistrement qu'un élément à liste explicite est
   reproduit par méthode, en nommant l'élément.

### Le piège des identifiants du DOM, et le mécanisme qui existait déjà

Un plan cite **le même élément dans plusieurs chapitres** — c'est tout l'intérêt
de `kind_id: 'chaque'` : un radar défini une fois, reproduit sous treize
méthodes. Or `DashboardPanelComponent` dérive ses identifiants de conteneur de
graphique de l'`id` de l'élément. Treize chapitres citant `radar_global`
produiraient donc **treize nœuds de même `id`**, et `getElementById` n'en
rendrait qu'un : douze radars resteraient vides, sans une erreur. C'est
exactement la faute que le gardien des templates refuse déjà entre deux éléments
d'un même tableau de bord.

**Rien à inventer pour l'éviter** : le panneau compose déjà ses identifiants
avec son `panelId` (`dash-radar-${panelId}-${el.id}`), entrée prévue pour que
l'aperçu de l'éditeur (`panelId = 9999`) puisse monter le même gabarit à côté du
vrai tableau de bord. Il suffit donc d'un `panelId` **distinct par chapitre**, ce
que `sectionsRendues` attribue en partant de `PANEL_ID_DEPART = 100` — hors de
portée du `0` de la page d'analyse comme du `9999` de l'aperçu.

Le plan, lui, a raison de citer deux fois le même élément, et le gardien ne l'en
empêche pas (`test_meme_element_dans_deux_chapitres_accepte`).

### Les blocs de module ne se répètent pas

`pr_dqc_recap`, `pr_gains_dist`, `pr_dh_dist` et `bt_meteo_dist` lisent les
tables des modules métier, pas les indicateurs d'une méthode : ils n'ont pas de
version « par kind ». Ils appartiennent à la section `modules`, dans le chapitre
transversal. Les besoins, degrés-heures et températures maximales du Bilan
thermique, eux, **sont** des colonnes du parc (« BT … ») : ils se donnent en
`parameters` d'un `stat_summary`, d'un `box_chart` ou d'un `dist_chart`, et
peuvent donc figurer dans un chapitre comme n'importe quel indicateur — sous
réserve du § 4 sur leurs catégories.

### État : fait (2026-11-27)

`RapportPanelComponent` et la logique de rendu sont en place
([rapport-rendu.ts](../../frontend/src/app/shared/rapport/rapport-rendu.ts),
[rapport-panel.component.ts](../../frontend/src/app/shared/rapport/rapport-panel.component.ts)),
avec le modèle de l'instantané
([rapport-instantane.model.ts](../../frontend/src/app/shared/rapport/rapport-instantane.model.ts))
et les trois méthodes de service (`getRapportTemplate`, `setRapportTemplate`,
`getParcInstantane`). `tsc` et **`ngc`** passent — ce dernier vérifie les types
*dans les gabarits*, `strictTemplates` étant actif ; les deux seuls
avertissements qu'il rend sont pré-existants et dans d'autres composants.

**Une correction à ce document.** Le § 7 prescrivait de préfixer les
identifiants d'éléments dans le template dérivé. C'était inutile :
`DashboardPanelComponent` compose déjà ses identifiants avec son `panelId`,
entrée faite pour l'aperçu de l'éditeur. Un `panelId` par chapitre suffit, et
c'est ce qui est fait. Le piège, lui, était réel.

Ce que le lot a demandé de décider en plus du dessin :

- **Les paramètres résolus sont figés dans l'élément dérivé.** Si on laissait
  `'auto'`, `DashboardPanelComponent.resolveParams` le résoudrait à nouveau
  contre `availableParameters` — **sans** la liste blanche de la méthode, qu'il
  ne lit pas. Figer est ce qui fait que la règle d'intersection s'applique
  vraiment ; sans cela elle n'aurait été qu'une intention.
- **`categories: null` aurait fait tomber la page.** Le panneau lit
  `stats.categories.incomplets` sans précaution ; un seul kWh dans un chapitre
  suffisait. `donneesDeSection` substitue des comptes nuls, et le chapitre écrit
  la raison du refus à côté. C'est la couture entre le lot 1 et le lot 4, et
  elle n'était pas prévue.
- **`sectionsADemander` fait du plan la source de la requête.** Un chapitre dont
  la méthode n'aurait pas été demandée à l'instantané s'afficherait vide, et
  personne ne saurait que c'est la requête qui était incomplète.
- **La synthèse et les fiches rendent déjà des tableaux** — classement, familles
  avec leurs distinctifs, écartés avec leur complétude, bâtiments désignés avec
  ce qui explique leur place. Le rapport produit donc quelque chose de complet
  **sans agent**, ce qui était l'objet de l'ordre de travail.
- **Le libellé fautif de la page d'analyse n'est pas repris ici** :
  `libellesDePopulation` n'écrit aucun nombre d'« exclus » au niveau du parc, la
  complétude étant propre à chaque indicateur. Le rapport est juste par
  construction, et le libellé de la page reste à arbitrer.

**Un trou comblé dans le gardien du lot 3.** Le `contenu` d'une section de texte
part dans `bypassSecurityTrustHtml` : il passe maintenant `verifier_html`, comme
l'élément `html` d'une carte d'identité et comme une bulle de page carte. Ce
n'est pas une précaution contre l'administrateur — c'est la condition pour
laisser l'agent du lot 6 proposer du texte.

**Et un miroir désormais tenu.** Le vocabulaire des placeholders existe des deux
côtés : fermé par le gardien, résolu par le rendu depuis l'instantané qu'il a
déjà en main. `MiroirTypeScriptTest` lit le modèle TypeScript et compare les
trois listes et le plafond des fiches aux constantes Python. C'est le seul
endroit où cet écart se verrait : il n'y a pas de banc de test TypeScript dans
ce dépôt.

### Le branchement sur la page d'analyse : fait (2026-11-27)

Un bouton « Produire le rapport de parc » sur la page d'analyse
([frontend_statsv2.component.ts](../../frontend/src/app/pages/batdata/analyse/frontend-stats-v2/frontend_statsv2.component.ts)),
et le document s'affiche sous le tableau de bord. Il n'exige pas que l'analyse
ait été lancée et ne la relance pas : il ne lit rien de `dashboardData`.

**Pourquoi un service** ([rapport.service.ts](../../frontend/src/app/shared/rapport/rapport.service.ts))
**et non trois appels dans la page.** L'enchaînement n'est pas linéaire : le
plan dit quelles méthodes interroger, les méthodes disent quelles colonnes
existent, et les colonnes seules disent ce que l'instantané doit calculer. Une
page qui le referait à la main finirait par demander les colonnes d'une méthode
que son plan ne cite pas, ou l'inverse — un chapitre vide dont personne ne
saurait dire si c'est le parc ou la requête qui manque. Trois étapes, trois
libellés à l'écran, et un plafond de méthodes côté client qui **tronque** au
lieu de laisser le serveur refuser tout l'appel par `TROP_DE_SECTIONS` : un
chapitre tombé écrit déjà « l'instantané ne porte pas de chapitre pour cette
méthode ».

Ce que le branchement a demandé de décider :

- **Ce que le parc offre comme paramètres** (`parametresDuParc`) : les
  indicateurs calculés numériques, **et eux seuls par défaut** — c'est
  exactement ce que la page d'analyse propose, et c'est la condition pour que le
  rapport soit « les graphiques dans les formes choisies dans l'analyse ». Les
  colonnes de saisie numériques, colonnes réservées des modules comprises, ne
  s'y ajoutent **que si un élément les nomme explicitement** : le tableau de
  bord livré emploie `auto_pattern: '.*'`, qui déverserait sinon dans chaque
  chapitre toutes les surfaces et toutes les années de construction du parc.
- **`kind_parameters["-1"]` atteint enfin le croisement.** L'endpoint du lot 1
  annonce que la liste blanche de la vue toutes méthodes arrive jusqu'à lui par
  `croisement.parameters`, « sans que le serveur ait à lire un template
  d'affichage ». C'est le service qui l'y porte ; sans cet appel, la phrase
  était fausse et un administrateur ayant restreint cette vue à cinq
  indicateurs aurait vu le classement en employer treize.
- **Les distributions ne sont demandées que si un `dist_chart` est cité.** C'est
  la seule forme qui les lise, et elles coûtent une requête par colonne et par
  population ; le tableau de bord livré n'en contient aucun.
- **Les méthodes du parc sont lues dans le sélecteur**, qui les a déjà filtrées
  sur le `calculation` du groupe avec la convention du serveur. Deux sources
  pour cette liste, et un rapport finit par porter un chapitre pour une méthode
  que le parc n'emploie pas.
- **Un rapport affiché se ferme à tout changement de parc, de méthode ou de
  filtre.** Il porte la date et la population de son instantané : le garder en
  ferait un document qui décrit autre chose que l'écran qui le surplombe.
- **Un jeton de requête**, parce qu'un changement de parc appelle
  `backendRequestManager.clean()`, qui rejette les requêtes en vol : sans lui,
  l'annulation s'afficherait comme une erreur du rapport après que
  l'utilisateur a déjà changé d'écran de travail.
- **Les refus de l'endpoint sont traduits** (`messageDeRapport`). Un
  `SECTION_SANS_PARAMETRE` affiché tel quel ne dit pas quoi corriger, alors que
  tous ces refus-là le sont, par le plan ou par le tableau de bord.
- **`@ViewChild` ne traverse pas la frontière d'un composant enfant** : les
  panneaux que le rapport monte pour ses chapitres appartiennent à sa vue. C'est
  ce qui permet de l'afficher sous l'analyse sans que « Exporter en PDF »
  emporte un chapitre du rapport à la place du tableau de bord.

Reste pour l'écran : le cinquième bloc de réglage du § 11, qui permettra de
modifier le plan autrement qu'en POSTant du JSON.

---

## 8. Lot 5 — les fiches des bâtiments critiques

La section `fiches` monte un `IdentityCardComponent` par bâtiment du classement,
**dans** le document — et non en fichiers séparés comme le fait aujourd'hui
`exportAllFiches()`.

Les données d'une fiche sont celles que `singularv2.buildCardData()` assemble :
quatre lectures par bâtiment plus une recherche du jumeau potentiel. Pour huit
bâtiments, une quarantaine d'appels : acceptable, et le code existe. Une
consolidation serveur (un endpoint rendant les N fiches en un appel) est une
amélioration possible, pas un préalable.

**Deux pièges, tous deux déjà documentés dans `frontend/README.md`, à ne pas
redécouvrir :**

- **`@defer` et son déclencheur.** Les vues 3D (`mesh-viewer`, three.js) sont en
  `@defer` pour rester hors du bundle initial. Un déclencheur `on viewport` ne
  s'armerait jamais sur une carte hors champ et l'export rendrait **un vide,
  sans erreur**. Le rapport doit employer `when <les données sont là>`, comme la
  page des fiches.
- **Le poids.** Chaque fiche porte ses graphiques Plotly, ses ECharts et
  éventuellement une scène three.js. D'où `fiches.nombre` **plafonné** (huit par
  défaut, vingt au maximum) et `fiches.elements_exclus`, qui permet de retirer
  les éléments 3D des fiches du rapport sans toucher au gabarit du groupe.

L'attente avant capture suit ce qui existe : `renderPromise` pour Plotly,
`attendreLesGraphiquesDeModule()` pour ECharts. Les deux sont déjà écrites dans
`dashboard-panel.component.ts` et `identity-card.component.ts` ; le rapport les
appelle, il ne les réécrit pas.

### État : fait (2026-11-27)

Le document monte une `IdentityCardComponent` par bâtiment du classement, sous
le tableau qui dit *pourquoi* ces bâtiments-là — une carte d'identité décrit un
bâtiment, elle ne le situe pas dans un classement.

**L'assemblage des données est désormais partagé**, dans
`shared/identity-card/fiche-data.service.ts`, et `singularv2` l'appelle au lieu
de le porter. C'est la décision la plus lourde de ce lot, et elle touche une page
qui marchait : elle se justifie par ce qu'une seconde copie aurait perdu, une par
une, les quatre corrections que les commentaires de `buildCardData`
expliquent — la recherche `ILIKE '%%'` qui rendait le parc entier et faisait
porter à une fiche l'adresse d'un autre bâtiment, les `batlist` par centaines, le
`-1` converti en `1` qui affichait « non évalué » exactement comme « excellent »,
et la chaîne vide prise pour une valeur. La *règle* « un gabarit parsable n'est
pas un gabarit de carte » y vit aussi ; seule la **formulation** du message reste
dans chaque page, parce que la page des fiches sait où l'utilisateur doit aller
corriger et que le rapport ne le sait pas.

Ce qui s'écarte du dessin ci-dessus, et pourquoi :

- **`fiches.nombre` est un budget pour tout le document**, pas par section. Ce
  qui coûte est le nombre total de fiches lues et rastérisées, non leur
  répartition : un plan à deux sections de fiches voit donc la seconde servie par
  ce qui reste, et une section à qui il ne reste rien l'écrit. `fichesDuPlan()`
  est la *seule* fonction qui applique ce budget, et ses deux appelants — le
  rendu et le service — en lisent le même résultat. L'appliquer deux fois aurait
  fini par afficher une carte de plus qu'on n'en avait lu.
- **Le plafond est replafonné côté navigateur.** Le schéma refuse
  `fiches.nombre > FICHES_MAX` à l'enregistrement, mais un plan écrit avant ce
  plafond, ou posé par un autre chemin, en porterait un plus grand.
- **`elements_exclus` n'est vérifié par personne côté serveur** : `verifier_rapport`
  reçoit les éléments du *tableau de bord*, jamais ceux de la carte d'identité.
  Un identifiant mal recopié écarterait donc zéro élément en silence — le rapport
  le dit. Et une liste qui écarterait **tout** emploie le gabarit tel quel, en
  l'écrivant : huit cartes vides se lisent comme un gabarit de groupe cassé.
- **Les fiches sont lues par le service, avant l'affichage**, et non par le
  panneau. Trois raisons : elles ne viennent pas de l'instantané ; un document
  doit être complet quand il s'affiche, sans quoi l'export du lot 7 trouverait
  `attendreLeRendu()` rendu la main sur des cartes encore vides ; et un plan sans
  section de fiches ne déclenche alors pas un seul appel.
- **Lues sous la méthode du croisement**, et non sous celle du sélecteur de la
  page : les bâtiments du classement ont été désignés sous celle-là, et en
  montrer les notes d'une autre méthode afficherait d'autres chiffres que ceux
  qui les ont classés.
- **Le balayage des conseils est borné aux méthodes du parc**, et sauté quand le
  gabarit ne porte aucun élément de conseils. Sous `kind_id = -1`, les colonnes
  `conseil…` ne se découvrent qu'en interrogeant chaque méthode : la page des
  fiches demande la liste complète du serveur, le rapport se contente des
  méthodes du groupe, qu'il a déjà en main.
- **Le piège du `@defer` était déjà réglé**, à l'intérieur de la carte
  (`@defer (when maillageDuFlux(el).triangles.length)`). Le rapport n'a donc rien
  à armer : il doit seulement ne pas poser de déclencheur de visibilité à lui, et
  il n'en pose pas. C'est écrit dans le gabarit du panneau pour que personne n'y
  « ajoute » un `@defer (on viewport)` en croyant optimiser.
- **Un défaut trouvé dans l'attente nouvellement exposée**, et corrigé :
  `ngAfterViewChecked` ne lève `chartsNeedRender` que s'il y a au moins un élément
  à dessiner. Sans la condition `templateIsEmpty`, une fiche sur gabarit vide
  attendait la borne entière — trois secondes, huit fois de suite.

**Limite assumée, et c'est la seule de ce lot** : les fiches **ne portent pas la
date de l'instantané**. Leurs chiffres sont lus bâtiment par bâtiment au moment
du rapport, pas extraits de l'instantané — c'est pourquoi `FichesDuRapport`
voyage à part. Un parc modifié entre les deux lectures peut donc donner, dans un
même document, une moyenne de l'instantané et une note de fiche qui ne
s'accordent pas. Les consolider demanderait un endpoint rendant les N fiches en
un appel, à la date de l'instantané : c'est l'amélioration nommée plus haut, et
elle reste une amélioration, pas un préalable.

---

## 9. Lot 6 — l'agent `rapport_parc`

### Place

Nouvelle valeur de page : `PAGES = ("parametrage", "import", "analyse")` dans
`agents/registre.py`, et `AgentPage` côté navigateur. Le panneau
(`shared/agent-panel/`) ne connaît pas la page : il suffit de l'accrocher à
droite de la page de parc avec `page="analyse"`, un `fournirContexte` qui rend
le plan affiché et le résumé de l'instantané, et un `(proposition)` que la page
applique **sans enregistrer**.

### Droits

Lire l'instantané ne demande que ce que demande déjà le tableau de bord :
appartenance au groupe. **Enregistrer** le plan reste ADMIN, par le même endpoint
que les autres templates. L'agent ne fait donc que poser un plan dans la page ;
un administrateur l'enregistre, ou ne l'enregistre pas. C'est la règle 1 du § 1
du document 08, sans exception nouvelle.

### Outils

| Outil | Effet |
|---|---|
| `lire_plan(section?)` | le plan affiché, son sommaire ou le détail d'une section |
| `lire_parc()` | populations, filtres lisibles, méthodes du groupe, complétude par indicateur |
| `lire_statistiques(kind_id?, indicateurs?)` | les chiffres de l'**instantané**, jamais recalculés |
| `lire_croisement(pires?)` | classes, profils, `distinctifs`, écarts au parc, classement, contributions |
| `lire_batiment(id)` | notes, conseils et alertes d'un bâtiment — **borné aux bâtiments du classement** |
| `proposer_plan(consigne)` | appelle un `rapport.agent.proposer` jumeau de `display.agent.proposer` → proposition `rapport` |
| `rediger(textes)` | remplit les sections `texte` → proposition `rapport` |

`lire_croisement` ne rend **jamais la matrice** : des profils, un classement
plafonné, des contributions. Six cents lignes de quinze colonnes rempliraient la
fenêtre du modèle sans rien lui apprendre.

`lire_batiment` est borné au classement pour une raison de principe autant que de
coût : un agent qui peut lire n'importe quel bâtiment du parc est un chemin de
lecture de plus, non demandé.

### Proposition

Forme reprise de celles du § 3 du document 08, afin que le panneau n'ait rien de
neuf à apprendre :

```jsonc
{"type": "rapport", "titre": "Plan du rapport",
 "plan": {}, "refuse": null, "commentaire": "…",
 "erreurs": [], "avertissements": [],
 "diff": {"ajoutes": ["ch-enveloppe"], "retires": [], "modifies": ["intro"],
          "ordre_modifie": true}}
```

`ordre_modifie` est explicite, et non déduit de `modifies` : **réorganiser est
précisément ce qu'on demande à cet agent**, et un réordonnancement doit se lire
d'un coup d'œil.

### L'invariant : l'agent ne produit aucun chiffre

Le texte d'une section est écrit avec un **vocabulaire fermé de placeholders**,
résolus par le rendu depuis l'instantané — le même mécanisme que les `{{champ}}`
et leurs `fields` dans la carte d'identité :

```
{{parc.effectif}} {{parc.filtre_principal}} {{parc.date}}
{{croisement.classes}} {{croisement.ecartes}} {{croisement.methode}}
{{classe:3.effectif}} {{classe:3.severite}} {{classe:3.distinctifs}}
{{pires.nombre}} {{pires.liste}}
{{methode.nom}}                                  (dans une section 'chaque')
{{indicateur:NOTE globale Enveloppe.moyenne}} .mediane .q1 .q3 .incomplets
```

Un placeholder hors vocabulaire est une **erreur** du gardien, pas un texte
affiché tel quel. Et un `contenu` portant un nombre **hors** placeholder lève un
**avertissement** nommé, montré à côté de la proposition : « cette phrase porte
un chiffre que le rapport ne saura pas recalculer ». Un refus serait trop
raide — une date, un « trois priorités » sont légitimes — mais le silence
laisserait passer un chiffre inventé dans un document qui a l'air vérifié.

La consigne de l'agent le dit en toutes lettres : *« Tu n'écris aucun chiffre.
Tu lis, tu nommes, tu ordonnes, et tu laisses les valeurs aux placeholders. »*

### État : fait (2026-11-27)

`agents/rapport.py` (les sept outils, la définition), `display/agent_rapport.py`
(le `proposer` jumeau), `schemas.fermer_le_plan`, et le panneau accroché à droite
de la page d'analyse avec `page="analyse"`.

**La décision qui tient tout le lot, et elle n'était pas dans le dessin :
l'agent ne lit pas le parc, il lit l'instantané que la page affiche**, transmis
dans le `contexte` de la requête. Un second `/v1/parcinstantane` côté serveur
coûterait un calcul complet de parc par tour, mais ce n'est pas la vraie raison :
il porterait une **autre date**, et l'agent décrirait alors un parc que le
document affiché ne montre pas, sans que personne puisse dire laquelle des deux
lectures a raison. « Un appel, une réponse, une date » vaut aussi pour ce qui
parle du rapport. Conséquence assumée : **sans rapport produit, l'agent n'a aucun
chiffre**, et il le dit au lieu d'en chercher.

Ce qui s'écarte du dessin ci-dessus, et pourquoi :

- **`contexteDeLAgent` (`shared/rapport/rapport-agent.ts`) décide ce qu'un modèle
  voit du parc**, et c'est une fonction pure parce que cette décision doit
  pouvoir se lire. Elle retire les distributions (vingt classes par colonne et
  par population : la partie la plus lourde, et elle ne sert qu'à dessiner) et
  **les statistiques des populations filtrées**. Ce second retrait n'est pas une
  économie, c'est une garantie : les placeholders d'indicateur résolvent tous sur
  la population **sans filtre**, et transmettre les autres laisserait l'agent
  commenter un chiffre que le document ne montrera jamais.
- **Une confusion est nommée partout** — dans la consigne, dans la note de
  `lire_parc` et dans celle de `lire_croisement` : les statistiques et
  `{{parc.effectif}}` décrivent le parc **entier**, tandis que le croisement
  porte sur la population la plus restreinte par les filtres (§ 5). C'est la
  phrase la plus facile à écrire de travers, et aucun gardien ne l'attraperait.
- **Deux comptes ne viennent jamais de la liste reçue.** La page plafonne le
  classement et les non-analysables transmis ; `lire_croisement` rend donc le
  nombre d'écartés depuis `ecartes` — jamais tronqué, et c'est aussi ce que
  résout `{{croisement.ecartes}}` — et distingue `classement_lu` (ce qu'il a) de
  `effectif_analyse` (le total). Un compte tiré d'une liste plafonnée aurait
  l'air juste.
- **Le diff porte une clé de plus que le dessin, `enveloppe`** : couverture,
  pied, sommaire, croisement, fiches, méthodes du chapitre répété. Sans elle, un
  plan dont le seul changement serait `fiches.nombre` rendrait un diff vide.
  `ordre_modifie`, lui, ne compte que les sections communes aux deux plans :
  sinon un ajout en tête le rendrait vrai à chaque fois, et le drapeau ne
  voudrait plus rien dire.
- **Le schéma ferme deux énumérations** (`fermer_le_plan`) : les éléments qu'un
  chapitre peut citer, et les méthodes de `chapitres_par_methode`. Ce sont
  exactement les deux fautes que le gardien refuse comme erreurs, et les fermer
  les rend impossibles au décodage. Le parcours est **ciblé et non récursif** :
  `fiches.elements_exclus` nomme des éléments de **carte d'identité**, et un
  parcours sur la clé `elements` les aurait fermés sur la liste du tableau de
  bord — plus aucune exclusion de fiche n'aurait passé, sans qu'on le voie.
- **La liste des éléments citables vient de la page, pas de la base.** Un groupe
  sans `globaltemplate` enregistré affiche quand même un tableau de bord, celui
  livré avec l'application ; `elements_du_tableau` rend alors `None` et le
  gardien se tait. Le contexte, lui, porte la liste réellement affichée. Elle ne
  peut que **restreindre** ce que l'agent a le droit de citer, jamais l'élargir :
  l'enregistrement revérifie sur la liste que le serveur lit lui-même.
- **`lire_batiment` est borné au classement, et ce n'est pas une frontière de
  droits** : un membre du groupe lit déjà n'importe quel bâtiment de son parc par
  la page des fiches. C'est une frontière de surface — un chemin de lecture de
  moins. C'est aussi le seul outil qui touche la base, pour les conseils et les
  alertes, que le croisement ne lit jamais (ce sont des colonnes de texte). Les
  notes, elles, ne sont pas relues : le classement les porte déjà, sous la méthode
  qui a désigné ce bâtiment.
- **`rediger` ne rappelle pas le modèle.** Les textes arrivent en arguments
  d'outil, l'outil les pose et passe le gardien : les avertissements « cette
  phrase porte un chiffre » reviennent donc **dans le même tour**, à côté de la
  proposition. Un second appel de génération aurait coûté deux fois pour le même
  résultat. Il ne touche que les sections `texte` ; changer le titre d'un
  chapitre passe par `proposer_plan`.
- **La page retient le plan proposé** (`planPropose`) et le dit à l'écran, avec
  « Revenir au plan du parc ». Sans cela, un second clic sur « Produire le
  rapport » serait revenu au plan du groupe sans un mot.

**Ce que l'application d'une proposition implique, et pourquoi rien ne s'y
contredit.** Reproduire le document sous un plan proposé demande un nouvel
instantané, donc une **nouvelle date** : le plan dicte les chapitres à calculer.
Les chiffres du document changent donc entre la lecture de l'agent et le document
qu'on obtient. C'est sans conséquence **parce que** l'agent n'écrit aucun
chiffre : tout ce qu'il a rédigé passe par des placeholders que le rendu résout
sur l'instantané du moment. L'invariant du § 9 n'est pas une précaution de
principe — c'est ce qui rend l'application d'une proposition possible.

---

## 10. Lot 7 — l'export

`ExportService` gagne une méthode voisine de `exportElementAsPdf`, et la garde :

- **une page de couverture** (titre, parc, date de l'instantané, filtres) ;
- **un sommaire** à partir des titres de sections ;
- **une rastérisation par section** — `html2canvas` sur chaque nœud de section,
  `pdf.addPage()` entre deux — au lieu d'une image unique tranchée à l'aveugle.
  Un graphique n'est plus coupé en deux ;
- **un pied de page** : numéro de page, et la date et les effectifs de
  l'instantané. C'est ce qui rend un rapport opposable : on sait sur quel parc et
  quand il a été produit ;
- **l'export HTML conservé** tel quel : c'est la version dont le texte reste
  sélectionnable et les tableaux copiables.

**Limite assumée, à écrire plutôt qu'à découvrir** : le PDF reste une image. Un
PDF à texte sélectionnable demanderait de dessiner le document en primitives
jsPDF, ou de le fabriquer côté serveur — ce qui obligerait à y refaire tout le
dessin, Plotly, ECharts et three.js vivant dans le navigateur. Hors de ce
chantier, et ce n'est pas un oubli.

### État : fait (2026-11-27)

`ExportService.exportDocumentAsPdf` et deux boutons sur la page d'analyse,
« Rapport en HTML » et « Rapport en PDF ». **Ni l'un ni l'autre ne recalcule
quoi que ce soit** : ils partent du document affiché, donc du même instantané.
C'est la différence avec les deux exports du tableau de bord, qui relancent
l'analyse et peuvent mettre côte à côte deux figures décrivant deux états du
parc.

Ce qui s'écarte du dessin ci-dessus, et pourquoi :

- **La couverture et le sommaire sont écrits en texte jsPDF, pas rastérisés.**
  Leur texte reste donc sélectionnable, et surtout le sommaire peut porter les
  **numéros de page réels** — qu'on ne connaît qu'une fois les sections posées.
  Ses pages sont réservées avant les sections et remplies après. Un sommaire sans
  numéro de page dans un PDF n'est qu'une liste.
- **Une section par fiche**, et non une section de huit fiches. La feuille de
  style du lot 5 l'annonçait, et il y avait une raison plus dure que
  l'esthétique : un `<canvas>` plafonne à 32 767 px de haut chez Chrome comme
  chez Firefox, et **au-delà le navigateur rend un canevas vide sans lever**.
  Huit cartes d'identité à l'échelle 2 y arrivent. Les fiches sont donc des
  `<section>` sœurs de celle qui les désigne, chacune sur sa page. Par sécurité,
  `echelleTenable()` réduit l'échelle d'un nœud qui resterait trop haut :
  une image moins nette se voit, un canevas vide non.
- **Un seul sommaire pour les deux documents.** `entreesDuSommaire` sert le
  sommaire HTML (ancres) et celui du PDF (numéros de page). Deux constructions
  séparées auraient fini par ne pas dire la même chose, et rien ne l'aurait
  signalé. Les fiches y figurent sous leur étiquette de bâtiment, en second
  niveau.
- **Un seul clone, un seul gel.** `freezeCharts` capture depuis les nœuds
  **vivants** : cloner et geler section par section rouvrirait la fenêtre où
  l'utilisateur démonte le document entre deux captures. Pour la même raison, le
  sélecteur de parc est désarmé le temps de l'export.
- **Le découpage d'une section trop haute se fait sur le canevas**, en tuiles, et
  non en posant l'image entière avec un décalage négatif comme le fait
  `exportElementAsPdf`. Ce décalage laisse l'image déborder sous la bande du pied
  de page, où le texte du pied vient s'imprimer par-dessus un graphique.
- **L'export rend les sections qu'il n'a pas pu poser**, et la page les nomme.
  Une section absente d'un PDF ne se voit pas : le document a l'air complet, il
  porte un sommaire, et seule l'entrée sans numéro de page trahit le manque.

**Deux limites, en plus de celle du PDF-image ci-dessus.** Une section plus haute
qu'une page est découpée : un chapitre qui cite six graphiques se coupera quelque
part, et le seul moyen de l'éviter est d'en citer moins — la pagination par
*élément* serait un autre chantier. Et le texte du PDF passe par les polices
standard de jsPDF, en encodage WinAnsi : le français y est couvert, un nom de
parc en alphabet non latin ne le serait pas.

**Ce qui n'a pas pu être vérifié ici**, et c'est le point à regarder d'abord au
navigateur : `html2canvas` est appelé sur un **descendant** du clone hors champ,
là où les deux exports existants l'appellent sur la racine de ce clone. Le
mécanisme est le même — recadrage aux bornes du nœud —, mais une section rendue
vide ou tronquée serait le signe que non. Les sections manquées sont remontées à
l'écran précisément pour que ce cas se dise.

---

## 11. Où vit chaque réglage

Un cinquième bloc « Rapport de parc » dans Admin → Paramétrer le groupe
(`pages/admin/group-settings/`, qui en portait déjà quatre, chacun avec son
éditeur et l'agent à droite) :

| Réglage | Où | État |
|---|---|---|
| Indicateurs analysés, par méthode | bloc Tableau de bord, `kind_parameters` | **inchangé** |
| Formes des graphiques | bloc Tableau de bord, `elements` | **inchangé** |
| Méthodes ayant un chapitre | bloc Rapport, `chapitres_par_methode` | fait |
| Ordre des sections, textes | bloc Rapport, `sections` | fait |
| Indicateurs du croisement | bloc Rapport, `croisement.kind_id` + `kind_parameters` de ce kind | fait |
| Méthode et nombre de classes | bloc Rapport, `croisement` | fait |
| Seuil de complétude | bloc Rapport, `croisement.completude_min` | fait |
| Nombre de bâtiments critiques | bloc Rapport, `croisement.pires` et `fiches.nombre` | fait |
| Seuils et sens d'un indicateur | table `indicators`, par la méthode | **inchangé**, enfin lus (§ 4) |

Le point important : **rien de ce qui est déjà réglable ne se règle une seconde
fois**. La liste blanche par méthode reste là où elle est, et le rapport la lit ;
le bloc Rapport y *renvoie* (un bouton « Aller au tableau de bord ») au lieu de
la redoubler.

### État : fait (2026-11-28)

[rapport-settings.component.ts](../../frontend/src/app/pages/admin/rapport-settings/rapport-settings.component.ts),
branché comme cinquième bloc de
[group-settings/](../../frontend/src/app/pages/admin/group-settings/).

**Quatre choix de forme, et chacun répond à une faute qu'on peut nommer.**

1. **Les éléments citables viennent du tableau de bord *enregistré*** — relu par
   `groupgetglobaltemplate`, et non pris dans l'éditeur du bloc 2. C'est sur
   l'enregistré que le serveur valide le plan (`elements_du_tableau`) : proposer
   un élément ajouté mais pas encore enregistré ferait composer un plan que
   l'enregistrement refuse. D'où le bouton « Relire », pour l'enchaînement
   « j'enregistre le bloc 2, puis je cite son nouvel élément ». Un groupe sans
   `globaltemplate` enregistré voit la liste du tableau de bord **livré**, qui
   est bien celle que la page d'analyse lui affiche, et l'écran le dit.
2. **Les éléments d'un chapitre sont une liste ordonnée**, montée et descendue
   à la main, et non des cases à cocher : l'ordre des éléments *est* l'ordre où
   le chapitre les montre.
3. **Les éléments écartés des fiches se cochent, ils ne se tapent pas.** C'est
   le seul réglage du plan que le gardien du serveur **ne peut pas** vérifier :
   il reçoit les éléments du tableau de bord, jamais ceux de la carte
   d'identité. Un identifiant mal recopié écarterait donc zéro élément en
   silence — `gabaritDeFiche` le dit, mais au rendu, c'est-à-dire trop tard. La
   liste cochable est lue par la **même** porte que le rapport
   (`FicheDataService.gabaritDuGroupe`, puis le choix `fiches.gabarit`), donc
   c'est bien le gabarit que les fiches emploieront ; changer ce choix la relit.
4. **Le vocabulaire des placeholders est écrit depuis les constantes du
   modèle**, jamais retapé dans le gabarit. Une aide qui divergerait du gardien
   serait un piège, et les constantes ont gagné pour cela leur propre miroir
   côté serveur (`MiroirTypeScriptTest`) : `PARTIES_SYNTHESE`, `TYPES_SECTION`,
   `METHODES_CROISEMENT` et les trois bornes du croisement.

**Deux fautes sont dites avant l'enregistrement et non après** : un identifiant
de section invalide ou dupliqué. Le gardien les refuse toutes deux — l'export
fait `querySelector('#…')`, qui lève sur un sélecteur invalide —, et les
découvrir après un clic sur « Enregistrer » obligerait à relire une liste de
chemins pour retrouver la section fautive. Le compte des chapitres demandés à
l'instantané est affiché de la même façon, en face de son plafond, parce qu'un
dépassement ne se voit sinon qu'à la production.

**Un échappement assumé : le plan reste visible et modifiable en JSON.** Cela
semble contredire la raison d'être du bloc, qui est précisément d'éviter d'avoir
à écrire du JSON ; c'est l'inverse. C'est par là qu'un plan **proposé par
l'assistant** de la page d'analyse se reprend : il y est appliqué sans être
enregistré (§ 9), et seul un administrateur peut l'enregistrer, ici. La page
d'analyse montre donc ce plan en JSON sous son bandeau « plan proposé », sans
toucher au presse-papiers — `navigator.clipboard` n'existe pas hors contexte
sécurisé, et un bouton « Copier » qui échoue sans un mot serait pire que pas de
bouton : la zone se sélectionne au clic, Ctrl+C fait le reste. Sans ce chemin,
l'écran disait d'aller enregistrer un plan sans donner le moyen de l'emporter.

**Ce que ce bloc ne fait pas, et pourquoi.** Il ne revalide rien dans le
navigateur au-delà de la forme JSON : refaire le travail du gardien donnerait
deux verdicts à tenir d'accord. Et il ne purge **pas** les clés inconnues d'un
plan relu, à l'inverse de `map-page-settings` — la différence tient à une chose :
là-bas, une clé inconnue rendait le template entier inenregistrable *sans offrir
le moyen de la retirer*, parce qu'aucun champ ne la montrait. Ici le message du
gardien la nomme et le plan est visible en JSON juste en dessous.

---

## 12. Ce que les fichiers existants gagnent

| Fichier | Changement |
|---|---|
| `endpoints/statistics/parc_instantane.py` | **fait** — l'instantané |
| `statistiques/seuils.py` + `test_seuils.py` | **fait** — module pur, sans dépendance : seuils, sens, classes, `-1` |
| `statistiques/croisement.py` + `test_croisement.py` | **fait** — module pur, numpy/scipy chargés par le seul regroupement |
| `endpoints/statistics/stats_get_data.py` | **fait** — les bornes des catégories deviennent un argument ; l'endpoint passe le découpage historique, ses chiffres sont inchangés |
| `api/__init__.py`, `run_pure_tests.py` | **fait** — routes `v1/parcinstantane`, `v1/group{get,set}rapporttemplate`, trois modules de tests purs |
| `display/guard.py` | **fait** — `verifier_rapport`, et la clé `kind_parameters["-1"]` qui n'est plus avertie à tort |
| `display/schemas.py` | **fait** — `RAPPORT_SCHEMA`, `SECTIONS_RAPPORT`, vocabulaire des placeholders, `schema_generation_rapport()`, et `fermer_le_plan()` : les deux énumérations qu'un agent ne peut pas inventer (§ 9) |
| `display/test_rapport.py` | **fait** — 82 tests : le plan par défaut sans erreur ni avertissement, la fermeture ciblée du schéma, la boucle de reprise, le diff |
| `display/agent_rapport.py` | **nouveau, fait** — le `proposer` jumeau de `display/agent.py` : fermeture, schéma de forme, gardien, une reprise, puis refus rendu |
| `agents/rapport.py` | **nouveau, fait** — les sept outils et la définition. Un seul touche la base (`lire_batiment`), les cinq lectures viennent du contexte |
| `agents/registre.py`, `agents/outils.py` | **faits** — `PAGES` gagne `analyse`, seule page dont les agents ne sont pas réservés à un rôle |
| `agents/test_rapport.py` | **nouveau, fait** — 60 tests, sans base : un instantané écrit à la main suffit à exercer cinq outils sur sept |
| `endpoints/groups/group_catalogue.py` | **fait** — `elements_du_tableau`, déplacée depuis `group_set_rapporttemplate` : l'endpoint d'écriture et l'agent ont besoin de la même lecture, et de son `None` |
| `endpoints/groups/group_{get,set}_rapporttemplate.py` | **faits**, sur le moule de `globaltemplate` : colonne `TEXT` créée à la volée, lecture ouverte aux membres, écriture ADMIN |
| `shared/rapport/rapport-template.model.ts`, `default-rapport-template.const.ts` | **faits** — et le modèle porte depuis les listes que l'éditeur du § 11 énumère (`PARTIES_SYNTHESE`, `TYPES_SECTION`, `METHODES_CROISEMENT`, bornes du croisement) : une union de types ne s'énumère pas à l'exécution |
| `shared/rapport/rapport-instantane.model.ts`, `rapport-rendu.ts` | **faits** — modèle de l'instantané, les trois règles de rendu en fonctions pures, et le budget de fiches du § 8 |
| `shared/rapport/rapport-panel.component.{ts,html,scss}` | **fait** — un `panelId` par chapitre et un `cardIndex` par fiche (§ 7 et § 8) |
| `shared/rapport/rapport.service.ts` | **fait** — plan, colonnes de chaque méthode, instantané, puis les fiches : l'enchaînement et ses refus traduits ; `plan` imposé, par où arrive une proposition d'agent |
| `shared/rapport/rapport-agent.ts` | **nouveau, fait** — le contexte transmis à l'agent, en fonction pure : ce qu'un modèle voit du parc, et ce qui en est retiré (§ 9) |
| `shared/agent-panel/` | **fait** — `AgentPage` gagne `analyse`, la proposition `rapport` et son diff, `propositionApplicable` en un seul endroit |
| `shared/identity-card/fiche-data.service.ts` | **nouveau, fait** — l'assemblage d'une fiche, extrait de `singularv2` et partagé : les quatre corrections du § 8 n'existent qu'une fois |
| `shared/identity-card/identity-card.component.ts` | **fait** — `attendreLeRendu()` et `identifiantsDesGraphiques` exposés, comme sur le panneau de tableau de bord |
| `shared/identity-card/identity-card-template.model.ts` | **fait** — `FicheAssemblee` : les données d'un bâtiment et l'identifiant de son jumeau voyagent ensemble |
| `analyse/singularv2/` | **fait** — délègue au service partagé ; comportement inchangé, deux indicateurs de chargement rendus insensibles à un échec |
| `services/group_service.ts` | **fait** — `getRapportTemplate`, `setRapportTemplate`, `getParcInstantane` |
| `services/kind_service.ts` | **fait** — `/v1/valuedatas` typé (`ColonnesValueDatas`), `col_name` enfin déclaré : c'est la clé de toutes les statistiques |
| `shared/dashboard/dashboard-panel.component.ts` | **fait** — `attendreLeRendu()` et `identifiantsDesGraphiques` exposés, pour que l'export du rapport puisse attendre et énumérer |
| `shared/export/export.service.ts` | **fait** — `exportDocumentAsPdf` : couverture et sommaire en texte jsPDF, une section par page, découpage en tuiles, pied daté, sections manquées remontées |
| `frontend-stats-v2/` | **fait** — bouton « Produire le rapport de parc », affichage du document, les deux exports, le panneau d'agent à droite, et le plan proposé montré en JSON pour être emporté vers l'écran d'administration ; reste le libellé d'« exclus » à arbitrer |
| `admin/rapport-settings/` | **nouveau, fait** — l'éditeur du plan : enveloppe, méthodes parcourues, sections ordonnées, croisement, fiches, et le plan en JSON (§ 11) |
| `admin/group-settings/` | **fait** — cinquième bloc, le compte des méthodes du parc lu dans le sélecteur, et `allerAuBloc` vers le tableau de bord |
| `shared/dashboard/dashboard-panel.component.ts` | rien, sinon accepter un template dérivé — c'est déjà une entrée |

Aucun des deux invariants de `display/` n'est touché : le paquet reste pur, et
toute écriture continue de passer par un gardien puis par un clic.

---

## 13. Ce qui est écarté, et pourquoi

- **`scikit-learn`** : `scipy.cluster` fait le travail ; une dépendance de plus
  dans l'image se paie à chaque build.
- **Un PDF fabriqué côté serveur** : il faudrait y refaire tout le dessin.
- **Faire calculer l'agent** : il lit, il ordonne, il nomme. Les chiffres
  viennent de l'instantané. C'est l'invariant du § 0 du document 06, et ce
  chantier ne le rediscute pas.
- **Classer sur des z-scores seuls** : désignerait « les pires de ce parc », pas
  « les pires ». Les deux grandeurs sont rendues, le classement par défaut suit
  les seuils de la méthode (§ 5).
- **Imputer sans le dire** : une valeur substituée ne justifie jamais un
  classement, et un bâtiment trop peu renseigné sort de l'analyse en étant
  compté.
- **Un rapport qui relance l'analyse à l'export** : c'est ce qui se passe
  aujourd'hui, et c'est ce que l'instantané supprime.

---

## 14. Ordre de travail

1. ~~**Lot 1 et 3 (seuils)**~~ — **fait le 2026-11-24.** `parcinstantane` rend
   les mêmes chiffres que les deux endpoints actuels, plus les seuils réels et
   la complétude. **Reste à faire, et c'est la seule vérification qui compte
   maintenant** : comparer les deux réponses sur un parc réel, chapitre par
   chapitre. Les tests purs ne peuvent pas la faire — il faut une base.
2. ~~**Lot 2**~~ — **fait le 2026-11-24.** 57 tests purs : orientation,
   imputation tracée, complétude, déterminisme de `ward`, bascule forcée vers
   `kmeans2`, choix de `classes`, et deux fautes interdites nommément (un
   bâtiment peu renseigné qui remonte dans les bons, une valeur imputée dans les
   `contributions`).
3. **Lot 3** — **fait le 2026-11-27.** Stockage, endpoints, schéma, gardien,
   modèle et plan par défaut, qui reproduit le tableau de bord actuel suivi d'un
   chapitre par méthode.
4. **Lot 4** — **fait le 2026-11-27**, branchement compris. `RapportPanelComponent`,
   la règle d'intersection des `parameters`, un `panelId` par chapitre, et le
   bouton « Produire le rapport de parc » sur la page d'analyse. Le rapport est
   produisible **sans agent**, et c'était l'objet de cette étape : un rapport qui
   n'existe que si Albert répond ne serait pas un rapport.
5. **Lot 5** — **fait le 2026-11-27.** Les fiches dans le document, le plafond
   en budget de document, et l'assemblage des données extrait en service partagé
   avec la page des fiches. Le `when` du `@defer` était déjà en place dans la
   carte : il n'y avait rien à armer, seulement à ne rien casser. **Reste à
   vérifier au navigateur** : qu'un bâtiment du classement porte bien, dans sa
   fiche, les notes qui l'ont classé — c'est le seul endroit où les deux lectures
   du parc se croisent, et un écart y serait silencieux.
6. **Lot 7** — **fait le 2026-11-27.** Les deux exports du rapport, sans aucun
   recalcul. Couverture et sommaire en texte, numéros de page réels, une section
   par page et une page par fiche. **Reste à vérifier au navigateur** : qu'une
   section rastérisée depuis le clone hors champ ne sort ni vide ni tronquée.
7. **Lot 6** — **fait le 2026-11-27.** L'agent, en dernier, et il ne fait que
   réordonner et rédiger ce que les cinq premiers lots savent déjà produire. Il
   ne lit pas le parc : il lit l'instantané que la page affiche. **Reste à
   vérifier au navigateur** : qu'un plan proposé, appliqué puis reproduit, ne
   contredise aucun chiffre du document — c'est ce que l'invariant « aucun
   chiffre écrit » garantit, et c'est donc le premier endroit où son échec se
   verrait.
8. **Le bloc de réglage du § 11** — **fait le 2026-11-28.** Le plan se modifie
   enfin sans POSTer du JSON, et la proposition d'un agent s'enregistre : c'est
   la boucle du lot 6 qui se ferme, puisque l'appliquer dans la page ne
   l'enregistre pas. **Reste à vérifier au navigateur**, et c'est à la fois le
   plus simple et le seul contrôle qui compte ici : qu'un plan composé au
   formulaire s'enregistre sans refus, puis produise le document attendu sur la
   page d'analyse. Les refus du gardien y arrivent par `details`, chemin par
   chemin.

### Tests

- Purs (`run_pure_tests.py`) : ~~`croisement.py` en entier~~ (fait, avec
  `seuils.py`) ; ~~`verifier_rapport` (section inconnue, élément inconnu,
  placeholder hors vocabulaire, nombre hors placeholder, `kind_id` hors
  groupe)~~ (fait, `display/test_rapport.py`, HTML exécutable compris) ; et
  l'accord des deux vocabulaires (`MiroirTypeScriptTest`), qui couvre maintenant
  non seulement les placeholders mais **tout ce que l'éditeur du § 11 énumère** :
  les parties d'une synthèse, les cinq types de section, les trois méthodes de
  regroupement et les trois bornes du croisement. Une liste ajoutée d'un seul
  côté serait soit cochable et refusée, soit calculée et jamais proposée.
  ~~L'agent du lot 6~~ (fait, `agents/test_rapport.py` : les sept outils sur un
  instantané écrit à la main, la borne de `lire_batiment`, et le chiffre écrit à
  la main signalé à côté de la proposition ; plus, dans
  `display/test_rapport.py`, la fermeture ciblée du schéma — la non-fermeture de
  `fiches.elements_exclus` y est un test à elle seule, parce que c'est la faute
  qu'un parcours récursif commettrait sans qu'on la voie).
  **Ce qui ne s'y vérifie pas** : la résolution des placeholders et la règle
  d'intersection des `parameters` vivent en TypeScript, et il n'y a pas de banc
  de test TypeScript dans ce dépôt. `ngc` type-vérifie les gabarits, ce qui
  n'est pas la même chose qu'exercer la règle. Les mettre côté serveur les
  rendrait testables au prix d'un aller-retour par texte à rendre : c'est à
  arbitrer, pas à glisser.
- Avec base : `parcinstantane` contre `statsgetdata` + `statsgetdistrib` sur le
  même parc et les mêmes filtres — les chiffres communs doivent être
  rigoureusement identiques, sans quoi le rapport et la page se contrediraient.
- Navigateur : un export de rapport avec une section `fiches` portant un élément
  3D, pour vérifier que le `@defer` s'est bien armé — c'est le défaut qui ne se
  signale par aucune erreur. Et le bloc du § 11 de bout en bout : composer un
  plan au formulaire, l'enregistrer, le produire — l'éditeur n'a aucun test
  automatique, faute de banc TypeScript, et `ngc` ne vérifie que ses types.

---

*Document rédigé le 2026-11-24 à partir du code de la branche `main`.*
