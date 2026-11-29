# Audit export Excel — Phase 8 : chaîne formulaire offline → réimport JSON

**Statut : bug confirmé, corrigé, validé bout en bout via le vrai endpoint backend.** Demande du
2026-08-04 : "vérifier la chaîne de traitement entre export d'un formulaire offline et réimport
du résultat". Note : cette phase ne concerne pas l'export/import Excel des méthodes de calcul
(Phases 1-7) mais une fonctionnalité distincte — le formulaire HTML autonome (hors-ligne) de saisie
de site/bâtiment, et son réimport JSON en masse côté admin.

## 1. Cartographie de la chaîne

- **Export** : `site_form.component.ts::exportHTMLInternal` génère un fichier HTML autonome
  (`offline-templates.ts`, `htmlTemplate`/`cssContent`/`jsContent` injectés) téléchargeable et
  utilisable sans réseau. Dans la page générée, `exportJsonOffline()`
  (`offline-templates.ts:397-427`) collecte les champs `main_*` (bâtiment principal, toujours) et,
  si la case "inclure le bâtiment potentiel" est cochée, les champs `pot_*` — produit un JSON
  `{main_form, potential_form?}` téléchargé localement (aucun réseau).
- **Réimport** : page admin `bats_import` (`bats_import_simplified.component.ts`), carte "Import
  formulaire offline (JSON)". `onJsonFileSelected` valide le JSON, `startJsonImport` le convertit
  en `.xlsx` en mémoire (2 lignes : main + potentiel) puis réutilise le pipeline standard d'import
  Excel en masse (`/v1/batprepareimport` → `/v1/batprocessentity`, mêmes endpoints que l'import
  Excel classique).

## 2. Bug trouvé et confirmé (lecture directe du code, pas seulement l'exploration)

`exportJsonOffline()` **omet** `potential_form` du JSON quand la case n'est pas cochée (cas normal
et légitime). `onJsonFileSelected` (avant correctif, lignes 627-630) **rejetait tout JSON sans
`potential_form`** avec "Format invalide". Conséquence : un formulaire hors-ligne rempli sans
bâtiment potentiel ne pouvait **jamais** être réimporté. Même en contournant cette validation,
`startJsonImport` plantait ensuite sur `Object.keys(potForm)` avec `potForm` `undefined`.

## 3. Correctif

`bats_import_simplified.component.ts` :
- `onJsonFileSelected` : `potential_form` n'est vérifiée que si présente (son absence n'est plus
  un rejet, seul son type est vérifié si elle est fournie).
- `startJsonImport` : n'écrit une 2e ligne "potentiel" dans le classeur Excel généré en mémoire que
  si `potential_form` est réellement présente dans le JSON — pas de ligne vide (Id Site/Bâtiment/
  Section vides comprises) que le backend aurait tenté de traiter comme une entité réelle à
  importer. `fileInfo`/`rawExcelRows` ajustés en conséquence (1 ou 2 lignes).

## 4. Validation bout en bout

Contrairement à une simple relecture, la chaîne complète a été rejouée avec les **vrais outils** :

1. La logique de `startJsonImport()` reproduite dans un script Node autonome, avec la **vraie
   librairie `xlsx`** utilisée par le composant (`frontend/node_modules/xlsx`), pour produire de
   vrais octets `.xlsx` — pas une simulation approximative.
2. Ces fichiers envoyés au **vrai endpoint backend** `POST /v1/batprepareimport`
   (`bat_prepare_import.py`, via `django.test.Client`, authentification mockée, transaction
   annulée — aucune écriture persistée, groupe `bench_small` synthétique).

| Scénario | Résultat backend réel |
|---|---|
| Sans `potential_form` (1 ligne, impossible avant ce correctif) | `status 200`, `total_rows: 1`, données exactes du `main_form`, aucune ligne parasite |
| Avec `potential_form` (2 lignes, cas déjà fonctionnel) | `status 200`, `total_rows: 2`, les deux lignes (principale + `_POT`) correctement distinguées, non-régression confirmée |

`tsc --noEmit -p tsconfig.app.json` : sans erreur.

## 5. Non exploré (signalé, pas vérifié)

Comment le backend traite les identifiants suffixés `_POT` (création d'un nouveau site/bâtiment/
section potentiel vs tentative de correspondance) — aucune logique dédiée trouvée dans
`bat_prepare_import.py`, laissant penser à un traitement générique identique à un import Excel
classique (donc probablement déjà validé par ailleurs), mais non vérifié empiriquement dans cette
phase — se limite au traitement des 2 lignes en tant que telles (`bat_prepare_import`), pas à leur
traitement final (`bat_process_entity`, étape 2 du workflow, générique et non modifiée ici).

## 6. Fichiers modifiés

- `frontend/src/app/pages/admin/bats_import/bats_import_simplified.component.ts`
