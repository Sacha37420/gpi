# Fiabiliser le remplissage automatique, et lire classeurs et documents Word

Document de **plan de travail et de suivi**. Trois chantiers menés ensemble :

- **A** — combler les lacunes du remplissage par Albert, relevées par lecture
  du code de `main` ;
- **B** — accepter les classeurs `.xlsx` et les documents `.docx` dans la
  chaîne documentaire, en les convertissant en texte et tableaux HTML ;
- **C** — comparer trois modèles de la DINUM sur le même document, et en
  produire un rapport d'incohérences et de taux de remplissage.

Un quatrième chantier s'y est ajouté, né d'une question d'Ivry — **D**, § 7 :
masquer dans le formulaire les champs selon **l'origine** de leur valeur,
réglable par groupe. Il suppose d'abord que toute écriture dise d'où elle
vient, ce qu'elle ne faisait que sur trois chemins sur sept.

**Public** : l'agent ou la personne qui reprend ce travail sans l'historique.
Le § 5 dit où en est chaque lot ; c'est la seule section qui bouge.

> **État au 2026-10-30.** **Les onze lots des chantiers A, B et C sont écrits
> et testés** — 651 tests par `run_pure_tests.py`, les 2 seules erreurs étant
> antérieures et sans rapport (cf. § 5). Reste à compiler le frontend, que ce
> document ne peut pas vérifier ici.
>
> Les **lots D1 et D2** (§ 7) sont **écrits, tests compris, mais ces tests
> n'ont pas encore été exécutés** : c'est la première chose à faire en
> reprenant (`cd backend && python run_pure_tests.py -q`).
>
> Rien n'a été exercé contre une vraie base, une vraie clé Albert, un vrai
> parc ni un vrai classeur d'audit : le § 6 dit ce que cela laisse ouvert, et
> pour le chantier C **c'est l'essentiel** — un banc d'essai ne vaut que par
> ce qu'il mesure en vrai.

---

## 0. À lire avant d'écrire une ligne

Dans cet ordre :

1. [04-integration-albert.md](04-integration-albert.md) § 2 — le socle de
   contexte et les six règles qui rendent une réponse vérifiable.
2. [05-enrichissement-automatique.md](05-enrichissement-automatique.md)
   § 2.2 — la porte unique d'écriture, et pourquoi l'appel d'outil par le
   modèle a été écarté.
3. [06-ia-erreurs-et-templates.md](06-ia-erreurs-et-templates.md) § 0 — les
   **invariants acquis**. Ils ne se rediscutent pas ici.

### Deux invariants que ce plan ajoute

- **Une étiquette rendue par le modèle n'est pas une donnée vérifiée.** La
  chaîne prouve depuis longtemps la *valeur* et sa *citation* ; elle croyait
  sur parole la *source* déclarée. Or c'est la source qui donne la maille et
  la fiabilité, donc qui décide de l'écriture. Toute métadonnée rendue par un
  modèle et utilisée pour décider doit être prouvée comme une valeur l'est, ou
  refusée.
- **Un format bureautique se convertit, il ne s'OCRise pas.** Un `.xlsx` et un
  `.docx` portent leur texte en clair. Les envoyer à `/v1/ocr` serait payer à
  la page une information qu'on possède déjà exactement, et perdre au passage
  ce que l'OCR ne retrouve jamais : la frontière des cellules.

### Tests

`SimpleTestCase`, sans base ni réseau, sur le patron de
[test_albert.py](../../backend/pyabcd/api/v1/albert/test_albert.py),
[test_documents.py](../../backend/pyabcd/api/v1/documents/test_documents.py) et
[test_enrichment.py](../../backend/pyabcd/api/v1/enrichment/test_enrichment.py).
Tout nouveau module de test s'ajoute à la liste `MODULES` de
[run_pure_tests.py](../../backend/run_pure_tests.py#L85) — sans quoi il ne
s'exécute jamais, ce qui est déjà arrivé trois fois dans ce dépôt.

```
cd backend && python run_pure_tests.py -q
```

---

## 1. Chantier A — ce qui manque au remplissage par Albert

Treize constats, regroupés en six lots. Le classement est par gravité : les
deux premiers lots laissent entrer des valeurs fausses, les suivants coûtent
de l'argent ou de l'information, le dernier est un manque de produit.

| # | Lacune | Où | Effet | Lot |
|---|---|---|---|---|
| L1 | La source déclarée par le modèle n'est pas vérifiée contre la section citée | [prefill.py:278](../../backend/pyabcd/api/v1/enrichment/prefill.py#L278) | Une valeur BDNB (maille **groupe**) peut être écrite sous l'appariement DPE (maille **bâtiment**, score 1,0) | **A1** |
| L2 | Un appariement inconnu est traité comme écrivable | [orchestrator.py:577](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L577) | Contourne l'exigence de fiabilité haute ; inverse de `WriteGuard.peut_ecraser` | **A1** |
| L3 | La clé BAN n'emporte pas la qualité du géocodage | [orchestrator.py:384](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L384), [sources.py:304](../../backend/pyabcd/api/v1/enrichment/sources.py#L304), [matching.py:240](../../backend/pyabcd/api/v1/enrichment/matching.py#L240) | Un `housenumber` à 0,62 produit une « jointure exacte » déclarée **haute, score 1,0** | **A2** |
| L4 | Aucune vérification qu'une source est écrivable **avant** d'appeler | [orchestrator.py:499](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L499) | Porte de typologie + sélection + paquets payés pour un bâtiment qui n'écrira rien | **A3** |
| L5 | 372 champs soumis, tous kinds confondus | [orchestrator.py:467](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L467) | Refus en `REFUS_CHAMP_INCONNU` après paiement, et trois « Surface… » mises en concurrence | **A3** |
| L6 | `SELECTION_MAX` : le code fait l'inverse de son commentaire | [prefill.py:46](../../backend/pyabcd/api/v1/enrichment/prefill.py#L46), [prefill.py:119](../../backend/pyabcd/api/v1/enrichment/prefill.py#L119) | Au-delà de 60 champs sélectionnés, le bâtiment est muet — et seul un WARNING le dit | **A3** |
| L7 | Une `AlbertError` arrête la phase pour tout le parc restant | `selectionner` non protégé, [judging.py:104](../../backend/pyabcd/api/v1/enrichment/judging.py#L104), [orchestrator.py:490](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L490) | Un seul hors-schéma perd les 400 bâtiments suivants | **A4** |
| L8 | `rapport.usage` perdu si la phase D s'interrompt | [orchestrator.py:489](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L489) | On ne sait plus ce qui a déjà été dépensé | **A4** |
| L9 | Aucun contrôle de budget avant lancement | `client.whoami()` jamais appelé hors `albert_status` | Arrêt au milieu d'un parc | **A4** |
| L10 | Branche morte sur `AlbertDisabled` | [enrichment_run.py:123](../../backend/pyabcd/api/v1/endpoints/enrichment/enrichment_run.py#L123) | Message promis jamais affiché ; et si elle était atteinte, la phase A recréerait des lignes | **A4** |
| L11 | La voie « moyenne → proposé » n'existe pas ; les rejets sont jetés | [matching.py:60](../../backend/pyabcd/api/v1/enrichment/matching.py#L60), [orchestrator.py:526](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L526) | L'interface annonce « les moyens sont proposés » ; rien ne les collecte | **A5** |
| L12 | La provenance est écrite et jamais relue dans le formulaire | [value_getrow.py:184](../../backend/pyabcd/api/v1/endpoints/values/value_getrow.py#L184) | Une valeur écrite par Albert est indiscernable d'une saisie humaine | **A6** |
| L13 | Scories : `user_email` ignoré, `champs_disponibles` mort, `est_absent` écrase les zéros légitimes | [orchestrator.py:481](../../backend/pyabcd/api/v1/enrichment/orchestrator.py#L481), [reference.py:177](../../backend/pyabcd/api/v1/enrichment/reference.py#L177), [reference.py:119](../../backend/pyabcd/api/v1/enrichment/reference.py#L119) | Traçabilité perdue sur la fonction la plus coûteuse ; `etage : 0` jamais transmis | **A3** |

### Lot A1 — prouver la source comme on prouve la valeur

`reference.fiche()` rend aujourd'hui une chaîne unique. Elle rendra un
`{source: texte_de_section}` **plus** la chaîne assemblée (pour la soumission),
et `prefill` vérifiera chaque groupe d'enregistrements contre **sa seule
section** :

- un enregistrement dont la `source` ne correspond à aucune section est
  rejeté, motif « source déclarée absente de la fiche » — il ne devient pas un
  candidat sans appariement ;
- `_trancher` refuse un candidat dont l'appariement est `None`, exactement
  comme `WriteGuard` refuse une provenance inconnue.

Règle établie : **une citation prouve une valeur dans la section de la source
qui la déclare, pas ailleurs dans la fiche.**

Tests : une fiche à deux sections, un enregistrement qui déclare `bdnb` en
citant la ligne du DPE → rejeté ; un candidat sans appariement → non écrit.

### Lot A2 — la clé BAN porte sa qualité

`CacheGeocodage.geocoder` rend déjà `(candidat, appariement, erreur)` ; la
phase C jette l'appariement. Elle le gardera, et le passera à `bdnb_fiche` et
`dpe_fiche`, qui plafonneront la fiabilité qu'ils déclarent : une jointure sur
une clé issue d'un géocodage `moyenne` vaut `moyenne`, pas `haute`, et son
score n'est pas 1,0 mais celui du géocodage.

C'est la lecture littérale du § 2.2 du document 05 — « la clé BAN du candidat
**retenu** est conservée ». La phase B applique le tableau de seuils, la phase
C doit le respecter aussi.

Tests : géocodage `housenumber` à 0,62 → BDNB jointe par clé rend `moyenne` ;
à 0,93 → `haute`. Un `municipality` ne fournit aucune clé aux phases suivantes.

### Lot A3 — ne pas payer pour ce qui ne peut rien produire

Quatre corrections indépendantes, toutes petites :

1. **Porte d'entrée de la phase D** : si aucun appariement du bâtiment n'est
   `ecrivable`, aucun appel n'est émis. Compté dans le rapport
   (`sans_source_ecrivable`), pas ignoré.
2. **Champs soumis = champs du parc.** `collect_fields` est intersecté avec
   les colonnes réelles de la table du groupe, que l'inventaire connaît déjà.
   Le catalogue soumis tombe de 372 à ce que le groupe porte vraiment, et deux
   champs homonymes de deux méthodes ne se disputent plus la même valeur.
3. **`SELECTION_MAX`** : faire ce que dit le commentaire — au-delà du plafond,
   traiter **tous** les champs par paquets plutôt que de rendre une liste
   vide — et le consigner dans le rapport. (Si l'on préfère l'autre conduite,
   c'est le commentaire qu'il faut corriger ; les deux ne peuvent pas rester.)
4. **Scories L13** : passer `user_email` au client Albert ; supprimer
   `champs_disponibles` ou l'employer ; ne traiter comme absence que les
   marques d'absence de l'ADEME (`\N`, vide) et les zéros des champs de
   surface ou de consommation, pas `etage : 0`.

### Lot A4 — un parcours qui ne meurt pas en route, et qui dit ce qu'il coûte

- `try/except AlbertError` **par bâtiment**, avec un disjoncteur sur les échecs
  *consécutifs* — le mécanisme existe dans
  [throttle.py](../../backend/pyabcd/api/v1/enrichment/throttle.py) pour les
  hôtes externes, il n'y a rien à inventer. Un bâtiment en échec est compté,
  motif compris ; les suivants continuent.
- `verifier_typologie` rattrape `AlbertSchemaViolation` comme `arbitrer` le
  fait, et rend `indeterminee` plutôt que de faire tomber la phase.
- `rapport.usage` renseigné en continu (ou dans un `finally`) : le coût déjà
  engagé se lit même après une interruption.
- Contrôle de budget avant lancement par `/v1/me`, avec une estimation du
  nombre d'appels prévus ; refus explicite plutôt qu'un arrêt à mi-parcours.
- Suppression de la branche morte de `enrichment_run.py` — relancer `executer`
  recréerait des lignes en phase A.

### Lot A5 — la voie « proposé », et le rapport qui va avec

C'est le lot le plus structurant du chantier A, parce qu'il rend tout le reste
mesurable. Trois sources d'information sont aujourd'hui produites puis jetées :
les candidats de fiabilité `moyenne`, les `rejected` de `prefill` (avec leurs
motifs), les motifs d'`indecidable`.

Le rapport portera donc, à côté des écritures, un bloc `propositions` :
`{bat_id, champ, valeur, source, maille, fiabilite, libelle_source, citation,
motif_de_non_ecriture}`. Rien de nouveau n'est calculé — tout existe déjà en
mémoire au moment où on le perd.

L'interface
([api-column-mapper.component.html:169](../../frontend/src/app/pages/batdata/auto-fill/api/api-column-mapper.component.html#L169))
annonce déjà « les *moyens* sont proposés » : ce lot rend la phrase vraie.

### Lot A6 — relire la provenance dans le formulaire

`value_getrow` ne lit la provenance que pour les colonnes réservées de la
transversalité. Elle la lira pour **toute** colonne, et le formulaire montrera,
sur une valeur d'origine `enrichissement` : la source, le libellé d'origine, la
citation, la fiabilité et la date. C'est le pendant du `provenance` de
l'extraction documentaire, déjà affiché côté PDF.

Sans ce lot, la garantie de fond du dispositif — « une valeur sans provenance
est une rumeur » — est tenue en base et invisible à la personne qui doit s'y
fier. **Tant qu'il n'est pas livré, `avec_prefill` reste décoché par défaut.**

---

## 2. Chantier B — classeurs et documents Word

### 2.1 Le contrat : produire exactement la sortie de l'OCR

`albert.ocr._assemble` rend un texte de la forme :

```
--- page 1 ---
<markdown de la page, tableaux en HTML>

--- page 2 ---
...
```

Et toute la chaîne en dépend :
[splitting.PAGE_MARKER](../../backend/pyabcd/api/v1/documents/splitting.py#L57)
découpe là-dessus, `extraction.EXTRACTION_SCHEMA` exige un `page` entier par
valeur, et `grounding` cherche les citations dans ce texte.

**La conversion bureautique produira donc ce même texte, et rien d'autre ne
changera.** C'est la décision qui rend ce chantier petit : pas de second
schéma, pas de second prompt, pas de seconde chaîne de vérification. Un
nouveau module
[bureautique.py](../../backend/pyabcd/api/v1/documents/bureautique.py) et une
branche dans `process_document_bytes` avant l'appel OCR.

| Format | Ce qui fait une « page » | Pourquoi |
|---|---|---|
| `.xlsx`, `.xlsm` | Une **feuille** | C'est l'unité qu'un auteur de classeur traite comme une fiche ; et c'est ce qui permet de dire « lu dans la feuille *Enveloppe* » |
| `.docx` | Un **saut de page explicite**, à défaut un titre de niveau 1 | Un `.docx` n'a pas de pages avant d'être rendu : inventer un numéro de page serait mentir sur l'endroit où l'utilisateur doit regarder |

Le marqueur portera donc son nom réel — `--- page 1 (feuille « Enveloppe ») ---`
— tout en restant reconnu par `PAGE_MARKER`. La citation renverra à quelque
chose que l'utilisateur peut rouvrir.

### 2.2 `.xlsx` — avec `openpyxl`, déjà présent

[openpyxl](../../backend/requirements.txt#L55) est déjà une dépendance (tout le
moteur Excel de pyabcd s'en sert). Aucune dépendance nouvelle.

Conduite, et les pièges qui comptent :

- **Une table HTML par plage utilisée**, `colspan`/`rowspan` restitués depuis
  les cellules fusionnées. C'est la raison d'être du chantier : un tableau
  linéarisé perd la correspondance ligne/colonne, et `extraction` prévient le
  modèle que « une valeur appartient à la ligne et à la colonne où elle se
  trouve ».
- **`data_only=True`**, donc la *valeur calculée* et non la formule. Piège
  connu : openpyxl ne rend ces valeurs que si le classeur a été enregistré par
  un tableur ; un fichier produit par un script porte `None` partout. Ce cas
  se **détecte** (cellules à formule et valeur nulle) et se **dit** —
  `CLASSEUR_SANS_VALEURS_CALCULEES` — au lieu de livrer une feuille vide.
- **Feuilles masquées** : incluses, en l'annonçant dans l'en-tête de section.
  Un auteur masque souvent la feuille de données brutes, qui est justement
  celle qui porte les chiffres.
- **Dates** : rendues à l'ISO. Un `datetime` affiché à l'américaine ferait
  extraire des mois pour des jours.
- **Plafonds** : nombre de cellules et taille du texte produit, bornés et
  signalés, sur le modèle de `ALBERT_MAX_RECORDS`. Un classeur de 200 000
  cellules ne doit pas devenir un prompt.
- **Cellules vides omises**, jamais rendues vides : même raison qu'au § sur la
  fiche de référence — une ligne « surface : » invite à inventer.

### 2.3 `.docx` — sans aucune dépendance

Un `.docx` est un ZIP ; son texte est dans `word/document.xml`. `zipfile` et
`xml.etree.ElementTree` sont dans la bibliothèque standard, et c'est tout ce
qu'il faut. Ne pas ajouter `python-docx` pour ça : la dépendance se justifierait
pour *écrire*, pas pour lire quatre balises.

- `w:p` avec `w:pStyle` en `Heading N` → `<h2>`…`<h6>` ; sinon `<p>`.
- `w:tbl` → `<table>`, avec `w:gridSpan` et `w:vMerge` → `colspan`/`rowspan`.
- `w:numPr` → `<ul><li>`.
- `w:br type="page"` et `w:lastRenderedPageBreak` → frontière de page.
- En-têtes, pieds de page, notes, images : **ignorés**, et le fait est dit.
  Une valeur lue dans un pied de page ne se retrouve pas dans le document
  qu'ouvre l'utilisateur au bon endroit.
- Texte des champs (`w:fldSimple`) et des zones de texte : pris quand il est
  présent en clair, jamais reconstitué.

### 2.4 Ce qui est refusé, et dit clairement

`.doc` et `.xls` (formats binaires d'avant 2007) sont **refusés** avec un motif
explicite et la conduite à tenir (« enregistrer en .docx / .xlsx »). Les lire
demanderait une dépendance lourde pour un gain marginal. `.csv` relève des
imports existants, pas de l'IA. Un refus franc vaut mieux qu'une conversion
approximative : c'est la même règle que partout ailleurs dans ce dépôt.

### 2.5 Où ça se branche

| Fichier | Changement |
|---|---|
| [bureautique.py](../../backend/pyabcd/api/v1/documents/bureautique.py) (nouveau) | `vers_texte(content, filename) -> (texte, pages, avertissements)`, et le portier `refus_de_format` partagé |
| [albert_pdf_process.py](../../backend/pyabcd/api/v1/endpoints/albert/albert_pdf_process.py) | Portier de format ; conversion locale **ou** `ocr_text` ; `source_label` passé à l'extraction |
| [albert_chunked_upload.py](../../backend/pyabcd/api/v1/endpoints/albert/albert_chunked_upload.py) | Même portier, appelé **à l'ouverture de la session** |
| [splitting.py](../../backend/pyabcd/api/v1/documents/splitting.py) | `PAGE_MARKER` accepte un intitulé ; le séparateur d'identifiant accepte une frontière de cellule |
| [extraction.py](../../backend/pyabcd/api/v1/documents/extraction.py) | `source_label` : ne pas annoncer « Document OCRisé » devant un classeur |
| [api-column-mapper.component.ts](../../frontend/src/app/pages/batdata/auto-fill/api/api-column-mapper.component.ts) et [.html](../../frontend/src/app/pages/batdata/auto-fill/api/api-column-mapper.component.html) | Filtre, `accept`, format de source et avertissements affichés |

La réponse porte `source_format` (`ocr` / `xlsx` / `docx`), les feuilles ou
sections lues, et les avertissements de conversion. Un classeur dont les
valeurs calculées manquent doit se voir **avant** qu'on s'étonne d'une
extraction vide : la page le dit en français, le backend ne rend que des codes.

### 2.6 Le piège à ne pas creuser : un classeur propre n'a rien à faire ici

pyabcd a déjà un import de parc par classeur
([bat_prepare_import.py](../../backend/pyabcd/api/v1/endpoints/buildings/bat_prepare_import.py),
[bat_add_xlsx.py](../../backend/pyabcd/api/v1/endpoints/buildings/bat_add_xlsx.py)),
avec mappage de colonnes et contrôles. **Une liste de bâtiments en lignes passe
par là, pas par un modèle de langage** : c'est moins cher, exact, et déjà
testé.

Le chemin IA sert aux classeurs que personne ne peut mapper : un classeur
d'audit à une feuille par lot, un tableau de relevés aux en-têtes sur trois
lignes fusionnées, un mélange de prose et de chiffres. La page devra le dire,
sans quoi des utilisateurs paieront de l'inférence pour un import.

---

## 3. Chantier C — comparer trois modèles de la DINUM

### 3.1 Ce qui existe déjà, et qu'il ne faut pas réécrire

Trois briques rendent ce chantier court :

- [`catalog.models_for_role(client, "text")`](../../backend/pyabcd/api/v1/albert/catalog.py#L86)
  liste les modèles de génération réellement servis par la clé — **aucun nom
  en dur**, c'est un invariant ;
- `extraction.extract_from_text(..., model=…)` accepte déjà un modèle par
  appel, et `plan_prompt` dimensionne le prompt sur la fenêtre *de ce modèle* ;
- `matching.valeurs_concordent` sait déjà dire si deux valeurs disent la même
  chose (« 1234,50 » et « 1234.5 » oui, 1945 et 1974 non). C'est le
  comparateur du banc d'essai : en écrire un second les ferait divergir.

### 3.2 L'invariant de coût : un OCR, trois extractions

Le document est OCRisé (ou converti) **une fois**, et le même texte source part
vers les trois modèles. Trois OCR du même PDF tripleraient la facture à la page
sans rien apprendre — et rendraient la comparaison invalide, puisque les
modèles ne liraient plus le même texte.

Corollaire : la comparaison ne mesure **que** l'extraction. Si l'on veut un
jour comparer des OCR, c'est un autre banc.

### 3.3 Le rapport, partie 1 — incohérences

Par **enregistrement** × **donnée d'entrée**, et seulement là où au moins un
modèle a répondu :

```json
{
  "enregistrement": 3,
  "champ": "Année de construction (ou dernière rénovation majeure)",
  "repondants": 2,
  "classes": [
    {"valeur": "1945", "modeles": ["A", "C"], "citations": {"A": "…", "C": "…"}},
    {"valeur": "1974", "modeles": ["B"], "citations": {"B": "…"}}
  ],
  "accord": "majoritaire",
  "ecart_relatif": 0.015,
  "libelles_source": {"A": "annee_construction", "B": "date_travaux"}
}
```

`accord` ∈ `unanime` (tous les modèles interrogés, même classe) ·
`majoritaire` · `partage` (égalité) · `unique` (un seul répondant) . Les
classes se forment par `valeurs_concordent`, pas par égalité de chaîne.

`libelles_source` est la colonne la plus instructive du rapport : deux modèles
qui rendent la même valeur en la lisant sous **deux libellés différents** ne
sont pas d'accord, ils ont eu de la chance. C'est précisément l'erreur que le
§ 2 du document 04 dit indétectable en aval.

Deux agrégats, qui sont ce qu'on vient chercher :

- **par donnée d'entrée** (sur tous les enregistrements) : nombre
  d'enregistrements où le champ a été proposé, répartition des `accord`, et un
  classement par dispersion. Un champ en tête de ce classement signale presque
  toujours une **aide de champ insuffisante** — donc une correction à faire
  dans `inputs.help`, pas dans le code.
- **par enregistrement** (sur tous les champs) : même répartition. Un
  enregistrement en tête signale un document illisible ou un découpage raté.

### 3.4 Le rapport, partie 2 — taux de remplissage

Dans le **même** rapport, et avec son dénominateur écrit en clair : *champs
soumis*, après l'intersection du lot A3 — jamais « 372 ».

| Grain | Par modèle | Union | Intersection |
|---|---|---|---|
| Par donnée d'entrée | % des enregistrements où ce modèle a rempli ce champ | ce qu'on obtiendrait en les combinant | ce que **les trois** remplissent à l'identique |
| Par enregistrement | % des champs soumis remplis | idem | idem |

**L'intersection est le chiffre qui décide.** C'est le taux de remplissage
qu'on pourrait écrire sans relecture humaine ; l'union est le plafond
théorique, à relire champ par champ.

S'y ajoutent, par modèle : les **rejets** groupés par motif (la chaîne de
vérification les produit déjà), et l'`usage` — jetons, euros, kWh, kgCO₂eq.
Un modèle qui propose beaucoup et se fait rejeter beaucoup n'est pas meilleur,
il est plus cher. Sans ces deux colonnes en face du taux de remplissage, le
rapport ferait choisir le plus bavard.

### 3.5 Ce que la comparaison ne dit pas

**L'unanimité n'est pas la vérité.** Trois modèles qui partagent une lignée de
pré-entraînement se trompent aux mêmes endroits, et un `geo_adresse` mal
rattaché le sera identiquement par les trois. Le rapport mesure une
**dispersion**, qui est un excellent signal d'« à relire », et une concordance,
qui n'est qu'une absence de signal.

Le rapport ne désignera donc **aucun gagnant** : il classe, chiffre le coût, et
la personne épingle `ALBERT_MODEL_TEXT`. Une extension utile, si le besoin s'en
fait sentir : fournir pour un document une **vérité de référence** saisie à la
main, et le rapport rend alors une justesse réelle plutôt qu'un accord. À faire
après, sur un ou deux documents, pas sur un parc.

### 3.6 Forme

Module `documents/bench.py` (à écrire) + endpoint `POST /v1/documentsbench` — rôle
GESTIONNAIRE (l'opération dépense trois fois), à soumettre par
`/v1/async/dispatch_file` comme l'extraction. Entrée : un document, un
`group_id`, et `modeles` (défaut : les trois premiers modèles de rôle `text`
du catalogue, dans l'ordre déterministe de `_auto_select`, ou le réglage
`ALBERT_MODELS_BENCH`). Sortie : le rapport des § 3.3 et 3.4, plus l'en-tête
qui dit quels modèles ont réellement répondu — un modèle retiré du catalogue en
cours de route se lit dans le rapport, il ne fait pas échouer le banc.

---

## 4. Ordre de mise en œuvre

| # | Lot | Pourquoi à ce rang | Dépend de |
|---|---|---|---|
| 1 | **A1** | Laisse entrer des valeurs fausses, et la correction est locale | — |
| 2 | **A2** | Même raison, un rang après car elle touche trois fichiers | — |
| 3 | **A3** | Divise la dépense sans toucher aux garanties | — |
| 4 | **A4** | Rend un parcours réel exploitable de bout en bout | — |
| 5 | **B** (conversion) | Indépendant de A, et c'est le gain le plus visible pour l'utilisateur | — |
| 6 | **A5** | Le rapport, qui rend tout le reste mesurable | A1–A4 |
| 7 | **C** | Le banc d'essai a besoin du dénominateur de A3 et des rejets de A5 | A3, A5, B |
| 8 | **A6** | Relecture de provenance : le plus gros côté page, et le dernier verrou avant un usage large | A5 |

B peut se mener en parallèle de A1–A4 : les deux chantiers ne partagent aucun
fichier. C vient en dernier parce qu'un banc d'essai qui mesure un taux de
remplissage sur un dénominateur faux ne mesure rien.

---

## 5. Avancement

**Dernière mise à jour : 2026-10-30.** États : `à faire` · `en cours` ·
`écrit` (code + tests écrits) · `testé` (`run_pure_tests.py` vert) · `vérifié`
(exercé contre une vraie base, une vraie clé, un vrai parc — **par
l'utilisateur**).

> Au 2026-10-30, `python run_pure_tests.py -q` rend 651 tests, dont 2 erreurs
> **antérieures et sans rapport** : les modules `real_performances` ne
> s'importent pas faute de `trimesh` dans l'environnement local (la
> dépendance est bien dans `requirements.txt`). Aucun échec par ailleurs. Les
> modules concernés par ce plan portent 278 cas — `enrichment` (114),
> `documents` (59), `albert` (57), `documents.test_bureautique` (28),
> `documents.test_bench` (20) — plus 2 cas de provenance ajoutés à
> `test_transversalite`.

| Lot | État | Tests | Note |
|---|---|---|---|
| A1 — source prouvée | **testé** | `SectionsTests`, `PrefillPreuveDeSourceTests`, `TrancherTests` | La fiche est devenue `{source: texte}` ; une citation prise dans une autre section est rejetée, une source inconnue aussi, et un candidat sans appariement n'est plus écrit |
| A2 — qualité de la clé BAN | **testé** | `QualiteDeLaCleBanTests` | `fiabilite_par_cle_ban` plafonne BDNB et DPE ; la clé n'est plus transmise du tout sous le seuil de la phase B |
| A3 — ne pas payer pour rien | **testé** | `ChampsSoumisTests`, `SelectionPlafondTests`, `PorteDEntreeDeLaPhaseDTests` | `_filtrer_champs` est testé isolément ; `_champs_soumis`, qui lit la base, ne l'est pas |
| A4 — parcours interruptible | **testé** | `BudgetTests`, `TypologieHorsSchemaTests` | La boucle de confinement elle-même vit dans `_phase_precompletion`, qui lit la base : non couverte, à voir au premier parcours réel |
| A5 — propositions et rapport | **testé** | `TrancherTests`, `RapportSortiesTests` | Trois sorties : écrit, proposé, rejeté ; agrégat par (champ, source) avec dix exemples |
| A6 — provenance relue | **testé** | 2 tests dans `test_transversalite` | `value_getrow` rend la provenance de **toute** valeur ; le formulaire l'affiche avec sa citation. Le TypeScript n'est pas compilé ici |
| B — conversion xlsx | **testé** | `ClasseurTests` (11 tests) | Une page par feuille, `colspan`/`rowspan`, dates ISO, feuille masquée lue et signalée, troncature dite, classeur sans valeurs calculées distingué d'un classeur vide |
| B — conversion docx | **testé** | `DocxTests` (9 tests) | `zipfile` + `ElementTree`, aucune dépendance ajoutée ; titres, listes, `gridSpan`/`vMerge`, sauts de page, codes de champ exclus |
| B — contrat avec la chaîne | **testé** | `ContratAvecLOcrTests` | Le texte converti se découpe par `splitting` comme un OCR, et une citation du classeur s'ancre bien |
| B — branchement et page | **écrit** | — | Portier de format partagé, `source_format` et avertissements rendus et affichés ; le TypeScript n'est pas compilé ici |
| C — banc d'essai | **testé** | `ModelesAComparerTests`, `ComparaisonTests` (20 tests) | Une lecture, un découpage, une extraction par couple (part × modèle) — un test lève si le banc OCRise |
| C — rapport | **testé** | idem | Incohérences par champ (classées par dispersion) et par enregistrement ; taux par modèle, union, intersection ; coût et modèles muets |
| C — endpoint et page | **écrit** | — | `/v1/albertdocumentbench`, et `mode=banc` sur l'upload fragmenté ; TypeScript non compilé ici |

### Trois décisions prises en écrivant A1–A4

Elles n'ont pas à être re-litigées ; elles sont ici pour qu'on sache qu'elles
ont été tranchées.

1. **La clé BAN n'est plus transmise du tout sous le seuil de la phase B.**
   Plafonner la fiabilité suffisait à ne pas écrire, mais un `municipality`
   rend un code INSEE, pas une clé d'adresse : l'envoyer à la BDNB en
   `cle_interop_adr` consomme un appel pour une réponse vide certaine. La clé
   ne part donc que si le géocodage est `haute` ou `moyenne`, et sa fiabilité
   voyage avec elle.
2. **Au-delà du plafond de sélection, tous les champs passent par paquets** —
   ce que disait le commentaire, et non ce que faisait le code. La sélection
   est un filtre d'économie ; la justesse est tenue en aval par la chaîne de
   vérification, qui s'applique identiquement à un champ sélectionné ou non.
   Rendre une liste vide, c'était rendre le bâtiment muet pour la faute du
   modèle.
3. **Le contrôle de budget refuse un budget épuisé, et n'estime rien.** Une
   estimation du coût à venir dépendrait du nombre de paquets par bâtiment,
   qui dépend des fiches, qu'on ne connaît qu'en les traitant. Un chiffre
   inventé ici ferait refuser des parcours finançables. `/v1/me` illisible ne
   bloque donc rien : c'est un diagnostic, pas un verrou.

### Deux décisions prises en écrivant B

1. **Le séparateur de la détection d'identifiants accepte une frontière de
   cellule HTML**, en plus du deux-points — et cela corrige un défaut du
   chemin PDF, pas seulement du nouveau. `splitting._motif` exigeait
   `libellé : valeur` ; or les tableaux arrivent en HTML **des deux côtés**
   (l'OCR d'Albert est appelé avec `table_format="html"`), donc un « Id
   Batiment » inscrit dans la cellule voisine de son libellé était invisible
   au découpage depuis le début. Une frontière de cellule est un séparateur
   *plus* explicite qu'un deux-points : elle ne peut pas être une coïncidence
   de ponctuation. C'est le test `test_le_texte_se_decoupe_comme_un_ocr` qui
   a mis le défaut au jour.
2. **Le format est refusé à l'ouverture de la session d'upload, pas à
   l'assemblage.** Refuser un `.doc` après en avoir reçu vingt mégaoctets par
   morceaux de 500 Ko, c'est faire payer au réseau et à l'utilisateur une
   réponse qu'on connaissait d'avance. Le portier
   (`bureautique.refus_de_format`) est appelé aux deux points d'entrée et par
   la page, pour que les trois refusent exactement les mêmes fichiers — un
   fichier accepté par la page et refusé par le serveur se présenterait comme
   une panne.

### Trois décisions prises en écrivant C

1. **Le banc passe par le dépôt fragmenté** (`mode=banc` sur
   `/v1/albertdocumentupload/complete`), et non par un POST direct. C'est le
   découpage en morceaux de 500 Ko qui tient les gros fichiers sous la limite
   de taille des passerelles en amont ; un second chemin direct aurait échoué
   en 413 sur les documents qui justifient précisément un banc d'essai.
   L'endpoint direct `/v1/albertdocumentbench` reste là pour un essai sur un
   petit fichier.
2. **Le rôle dépend du mode, et se vérifie à l'exécution.** L'extraction
   alimente une saisie : CONTRIBUTEUR. Le banc paie plusieurs extractions pour
   n'écrire aucune valeur : GESTIONNAIRE. Comme le mode n'est connu qu'à
   l'assemblage, c'est là que le rôle est contrôlé — un fichier déjà déposé en
   mode extraction ne doit pas permettre de franchir le seuil.
3. **Le chemin documentaire ordinaire continue de soumettre tous les champs.**
   La restriction aux colonnes du parc (lot A3) n'y a *pas* été portée, et pas
   par oubli : la résolution du bâtiment lit les valeurs extraites de « Nom
   établissement », « Adresse » et « Commune » pour retrouver la ligne du
   parc. Les retirer du catalogue soumis pour un groupe dont la table ne porte
   pas ces colonnes casserait la résolution. Le banc rend donc **deux
   dénominateurs** — champs soumis (comme en production) et champs du parc
   (les seuls applicables) — et calcule ses taux sur le second.

### Trois décisions prises en écrivant A5 et A6

1. **Une valeur dont la source n'est pas reconnue va dans les rejets, pas dans
   les propositions.** Une proposition est quelque chose qu'un humain peut
   accepter ; une valeur sans maille ni fiabilité n'est pas attribuable, donc
   pas acceptable. Les deux catégories ne doivent pas se mélanger, sans quoi
   la relecture perd son sens.
2. **Le détail est borné, le total reste exact.** Un parc de 500 bâtiments
   produit des milliers de propositions ; le rapport en garde 500 et compte
   tout. C'est la conduite déjà suivie pour les sites non découpés — borner un
   détail est légitime, arrondir un décompte ne l'est pas.
3. **La provenance ne s'affiche que pour une sélection d'un seul
   enregistrement.** Montrer « lu dans un DPE, sous le libellé *surface_utile*,
   citation à l'appui » devant une valeur fusionnée depuis cinq bâtiments
   serait une attribution fausse — exactement l'erreur que tout le dispositif
   combat. Et une provenance **inconnue** rend `null`, jamais « saisie à la
   main » : c'est le cas de toutes les valeurs écrites avant l'existence de la
   table, et le formulaire ne doit rien affirmer dessus.

---

## 6. Ce qui ne pourra pas être vérifié ici

À dire maintenant, pour que personne ne le découvre à la recette :

- **Aucun appel réel à Albert.** La clé vit dans un fichier d'environnement,
  dont la lecture est refusée par la passerelle. Les trois modèles, leurs
  fenêtres et leurs coûts ne se constatent qu'avec une clé : le banc d'essai
  sera écrit et testé contre une fausse `requests.Session`, et **calibré par
  l'utilisateur** au premier lancement réel.
- **Aucune base.** `WriteGuard.pour_groupe`, `provenance.lire/ecrire`,
  `orchestrator.executer` et les endpoints touchent PostgreSQL ; ils restent
  hors des tests purs, comme le dit déjà le § 7 du document 06.
- **Le frontend n'est jamais compilé** (pas de `node_modules` dans ce dépôt).
  Les lots A6, B et C côté page sont écrits et relus, jamais exécutés : la
  compilation est le premier filtre qui reste à passer.
- **La jointure BAN de bout en bout** reste non vérifiée (§ 2.5 du document
  05). Le lot A2 rend sa qualité *traçable* ; il ne prouve pas l'égalité
  littérale entre `properties.id`, `cle_interop_ban`, `cle_interop_adr` et
  `geo_id`. C'est un test à faire contre les API réelles, et il reste à faire.
- **Les classeurs et documents réels.** La conversion est testée sur des
  fichiers fabriqués dans les tests (openpyxl écrit un `.xlsx`, un `.docx`
  minimal se construit en ZIP). Un vrai classeur d'audit, avec ses cellules
  fusionnées sur trois niveaux, et un vrai rapport Word produit par Word
  lui-même, sont les deux premiers cas à passer en réel.
- **Le banc d'essai n'a jamais comparé deux modèles réels**, et c'est
  l'essentiel de ce qui reste : ses tests prouvent la *mécanique* du rapport —
  une lecture, un découpage, l'accord qualifié, les taux, les modèles muets
  retirés — mais aucun chiffre n'en est sorti. Le premier parcours réel dira
  trois choses qu'on ne peut pas deviner : quels modèles la clé sert, si leurs
  fenêtres tiennent un document d'audit sans troncature, et à quel point leur
  dispersion est informative. **À lancer d'abord sur un seul document et trois
  enregistrements**, le coût étant de « parts × modèles » extractions.

---

## 7. Chantier D — masquer selon l'origine de la valeur

**La demande.** Dans le paramétrage d'un groupe, choisir quelles **origines**
de valeurs sont cachées dans le formulaire de saisie, et si elles restent
modifiables. Une étude comme celle d'Ivry pré-remplit par l'IA depuis des
fiches, puis mobilise des agents : ceux-ci ne doivent voir que ce qui reste à
remplir.

Une première idée — figer le parc à un instant *t* dans une table
d'instantané — a été écartée au profit de celle-ci : **la provenance est déjà
le masque**, elle suit la valeur au lieu de suivre une date, et elle n'a rien
à maintenir en double.

### 7.1 Le constat qui commande le découpage

Avant ce chantier, `provenance.ecrire` n'était appelée que par **trois chemins
sur sept** :

| Chemin de remplissage | Avant | Après le lot D1 |
|---|---|---|
| Enrichissement (API, Albert) | `enrichissement` | inchangé |
| Transversalité (bilan thermique, performances réelles) | `bilan_thermique`, `performance_reelle` | inchangé |
| Déplacement d'un bâtiment sur la carte | `manuelle` | inchangé |
| Saisie au formulaire ou au tableau | **rien** | `manuelle` |
| Saisie par clé d'accès | **rien** | `manuelle`, voie `cle_acces` |
| Lecture IA d'un document | **calculée, affichée, jetée** | `document` + citation, page, libellé |
| « Appliquer » depuis une cartographie | **rien** | `cartographie` + carte, attribut, position |
| Import de classeur (trois portes) | **rien** | `import` + fichier, rang de l'enregistrement |

Le cas le plus gênant était le document : le modèle fournissait sa citation,
sa page et le libellé source, la page les affichait, et `value_set` les
perdait. En base, une valeur lue par l'IA dans une fiche BERIM était donc
**indiscernable d'une saisie humaine** — ni masquable, ni vérifiable, et
protégée à tort contre tout rafraîchissement, puisque `WriteGuard` traite une
origine inconnue comme humaine.

### 7.2 Lots

| Lot | État | Tests | Note |
|---|---|---|---|
| D1 — provenance universelle | **écrit** | `OrigineDeSaisieTests`, `EntreeDeSaisieTests`, `ProvenanceDesColonnesImporteesTests` — **écrits, non exécutés** | Les sept chemins déclarent leur origine. Le gros du chantier |
| D2 — paramétrage par groupe | **écrit** | `MasquageDecisionTest`, `MasquageGardienTest` — **écrits, non exécutés** | `display/masquage.py`, deux endpoints, `masquage` rendu par `value_getrow`, formulaire et écran de réglage |

### 7.3 Quatre décisions prises en écrivant D1

1. **L'origine est déclarée par l'appelant, mais filtrée par la provenance.**
   `provenance.origine_de_saisie` n'accepte que `manuelle`, `document`,
   `cartographie` et `import`. **`enrichissement` est refusé** : l'accepter
   permettrait à un corps de requête d'étiqueter une saisie humaine comme
   rafraîchissable, et le parcours suivant l'écraserait. Tout le reste retombe
   sur `manuelle`, qui est l'étiquette la plus **protectrice** — se tromper
   dans ce sens coûte un rafraîchissement manqué, se tromper dans l'autre
   coûte l'écrasement d'un travail humain.
2. **La porte publique impose son origine au lieu de l'accepter.**
   `value_set_public` n'est pas authentifiée — une clé d'accès identifie un
   bâtiment, pas une personne. Y lire l'origine dans le corps de requête
   laisserait n'importe quel porteur de clé étiqueter ses saisies comme venant
   d'un document.
3. **Un échec d'écriture de provenance n'annule pas la saisie.** La valeur est
   le travail de l'utilisateur, la trace n'en est que la mémoire : une trace
   perdue se relit comme « origine inconnue », ce que tout l'aval sait traiter,
   alors qu'une exception remontée ferait échouer un import réussi.
4. **Les origines inconnues restent nulles.** Aucune reprise d'historique :
   deviner qu'une valeur vient d'un import parce que c'est probable serait
   exactement la latitude que le reste du dispositif interdit. Le paramétrage
   du lot D2 porte donc une entrée explicite pour l'origine inconnue, visible
   par défaut, sans quoi le masquage serait incompréhensible sur un parc
   existant.

**Une conséquence à connaître** : une valeur d'origine `document`,
`cartographie` ou `import` n'est pas rafraîchie par un enrichissement
ultérieur, puisque `peut_ecraser` ne laisse réécrire que ce qui vient d'un
enrichissement. C'est défendable — une valeur prouvée par une citation du
document de l'utilisateur n'a pas à céder devant un référentiel national — et
ce n'est pas un cul-de-sac : le chemin documentaire passe par `value_set`, qui
ne regarde aucune origine, donc **repasser le document corrigé réécrit bien la
valeur**. Seul l'automate est tenu à l'écart.

Ces trois origines sont en revanche refusées **sous leur nom** :
`REFUS_ORIGINE_NON_REECRITE` les nomme, là où la première version de ce lot
les rangeait avec les origines inconnues. Un rapport qui aurait dit « origine
inconnue » d'une valeur dont la provenance porte le fichier, la page et la
citation aurait fait chercher un problème inexistant.

### 7.5 Quatre décisions prises en écrivant D2

1. **Trois états par origine, et non deux.** `visible`, `lecture_seule`,
   `cache`. Le choix qui compte est le deuxième : une valeur lue par l'IA
   affichée avec sa citation, mais non modifiable, se laisse contester sans se
   laisser écraser par distraction. Un réglage binaire aurait forcé à choisir
   entre noyer l'agent et l'aveugler.
2. **La décision est prise par le serveur, état par champ.** `value_getrow`
   rend un tableau `masquage` aligné sur `values`. La règle croise la valeur,
   sa provenance et le réglage du groupe — trois choses que seul le serveur a
   sous la main en même temps ; une page qui la reconstituerait finirait par en
   avoir une autre. La page ne fait que deux choses que le serveur ne peut pas
   faire : **combiner** les enregistrements d'une sélection (le moins
   restrictif gagne, sinon un champ vide sur un bâtiment et rempli sur un
   autre deviendrait inatteignable) et offrir le bouton « tout afficher ».
3. **Le formulaire hors ligne porte ce que l'écran porte.** Un champ masqué
   n'est pas exporté : c'est l'intérêt même du réglage pour une campagne de
   terrain, où une liasse de trois cents champs déjà renseignés ne se remplit
   pas. Sans risque d'effacement au réimport : l'import ne touche que les clés
   qu'il reçoit.
4. **Le réglage vit dans le paramétrage du groupe**, devenu une page unique à
   quatre blocs — carte d'identité, tableau de bord, page carte, masquage ; un
   cinquième s'y est ajouté depuis, le plan de rapport de parc (document 11,
   § 11). Tous portent sur le même groupe et vivent dans la même ligne de
   `usergroup` ; les deux pages d'avant obligeaient à choisir le groupe deux
   fois. Le sélecteur y est donc unique, et les deux gros éditeurs, qui
   portaient le leur, reçoivent la sélection de la page conteneur.

   **Un sommaire qui fait défiler, et non des onglets** : les éditeurs
   restent montés, de sorte qu'une modification non enregistrée ne se perd pas
   en passant de l'un à l'autre — et qu'un aperçu Plotly ne se dessine jamais
   dans un conteneur caché, donc sans dimensions. Chaque bloc se replie à la
   demande, ce qui est sans danger : il a déjà été affiché.

Et un défaut corrigé au passage : `provenanceNote`, côté formulaire, ne
connaissait que `document` et `enrichissement` — elle aurait affirmé qu'une
valeur prise dans une cartographie venait d'un enrichissement automatique, et
fait chercher un parcours qui n'a jamais eu lieu.

### 7.6 Ce que D1 et D2 ne couvrent pas

- **Aucun test de bout en bout.** Les sept portes touchent la base : seules
  les fonctions pures sont couvertes (filtre d'origine, dérivation de la voie,
  numéro de page, choix des colonnes d'un import). Le premier import réel et
  le premier passage de la page document sont ce qui dira si les provenances
  s'écrivent bien.
- **Le nom du classeur manque aux sessions d'import déjà préparées.** La
  colonne `filename` vient d'être ajoutée à la table temporaire ; une session
  ouverte avant restera traitable, mais sans source dans sa provenance — ce
  qui est exact, et préférable à un nom de fichier deviné.
- **Les deux endpoints de réglage ne sont pas couverts** : ils lisent et
  écrivent `usergroup`. Seuls le gardien et la décision de masquage le sont.
- **Le masquage n'a jamais été vu à l'écran.** Les deux cas à passer en
  premier, parce qu'ils sont ceux d'Ivry : un parc où presque tout est
  d'origine inconnue (le réglage doit y rester lisible), et un parc fraîchement
  pré-rempli par l'IA, où l'on vérifie que le décompte de champs masqués
  correspond bien à ce que l'extraction a écrit.
- **Le TypeScript n'est pas compilé** (sept fichiers touchés : deux services,
  la page document, le gestionnaire d'appels récursifs, le formulaire de
  saisie et son gabarit, l'écran de réglage et l'éditeur qui l'accueille).

---

*Rédigé le 2026-10-30 à partir du code de la branche `main` (995cce9). Les
constats du § 1 sont issus de la lecture du code, non d'une exécution. Le § 7
a été ajouté le 2026-10-30, après la question d'Ivry sur le masquage des
champs déjà remplis.*
