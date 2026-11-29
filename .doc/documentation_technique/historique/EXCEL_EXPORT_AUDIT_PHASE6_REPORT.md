# Audit export Excel — Phase 6 : détail des erreurs de réimport

**Statut : implémenté et validé.** Demande du 2026-08-04 : quand le réimport
(`POST /v1/calculationadd`) échoue, remonter à l'utilisateur autant de détail que possible sur la
cause, pour qu'il puisse corriger son fichier Excel — pas juste un message technique générique.

## 1. Constat de départ

Avant cette phase, la quasi-totalité des erreurs de réimport étaient de simples `raise
Exception("...")` sans contexte (pas de nom de feuille, pas de cellule, pas de texte de formule
d'origine), remontées au frontend sous forme d'un préfixe technique (`EXCEL_PROCESSING_ERROR:`,
`DATABASE_ERROR:`) suivi du message Python brut — parfois un message déjà peu clair
(`"La formule n'a pas pu être entièrement réduite : {170}..."`, avec des placeholders internes
sans rapport avec ce que l'utilisateur voit dans son fichier), parfois une pure absence d'erreur
(une feuille manquante référencée par une formule était silencieusement ignorée). Le frontend
affiche ce message tel quel dans une alerte (`calculations_import.component.ts::showError`).

## 2. Ce qui a été fait

### `excel_import_errors.py` (nouveau)

`ExcelImportError`, exception portant `message`/`sheet`/`cell`/`formula`/`hint`, dont `str()`
produit directement un message complet et lisible, prêt à afficher à l'utilisateur final.

### `ExcelParser.py`

- Feuille référencée par une formule mais absente du fichier : levait silencieusement aucune
  erreur (le `parse()` ne faisait rien) → lève désormais une erreur listant les feuilles
  disponibles.
- Formule non réduite entièrement (syntaxe non reconnue) : le message ne contenait que l'état
  interne partiellement réduit (placeholders `{n}`), illisible pour un utilisateur → inclut
  désormais la feuille, la cellule, et le texte de la formule **tel qu'écrit dans le fichier
  Excel** (avant toute transformation).

### `ExcelReader.py`

- `add_indicators`/`add_inputs` : feuille sélectionnée absente → erreur claire (au lieu d'un
  import silencieusement vide, 0 indicateur/input chargé sans aucun signal).
- `add_indicators` : un indicateur dont la cellule de formule est vide/non-formule levait un
  `KeyError` brut → message clair identifiant l'indicateur et la cellule attendue.
- `add_inputs` : feuille de référence `sheet_Ref` (types/aides) absente → `KeyError` brut →
  message expliquant ce que doit contenir cette feuille.
- `_get_unknown`/`get_unknown` : les erreurs "référence locale non supportée" ne disaient ni quelle
  référence ni dans quelle formule → incluent désormais la référence trouvée, la feuille, la
  cellule, la formule d'origine, et (repli en cas d'ambiguïté) le nom de l'indicateur/donnée
  concerné. **Bug corrigé au passage** : la boucle sur `self.datas` testait `ref=="locale"`/
  `ref=="distante"`, des valeurs que `__type_reference` ne renvoie jamais (il renvoie
  `"cell_locale"`/`"cell_distante"`) — ces branches étaient du code mort, jamais déclenchées côté
  données. Corrigé pour utiliser les mêmes constantes que la boucle sur les indicateurs (déjà
  correcte).
- `extand_all` : "Limite d'extension atteinte" ne disait pas lesquelles → liste désormais les
  références non résolues (jusqu'à 20, avec compteur du reste).

### `calculation_add.py`

- Messages des vérifications préalables (fichier manquant, feuilles non renseignées, mauvais type
  de fichier) reformulés en français clair.
- Fichier illisible par openpyxl (pas un vrai .xlsx) : séparé dans son propre bloc `try/except`
  avec message dédié (avant, cette erreur tombait dans le même message générique que les erreurs
  de contenu).
- `_save_calculation_data` : les erreurs d'enregistrement en base par ligne (inputs/indicateurs/
  données) identifiaient la ligne par un **index numérique** (`"INPUTS_SAVE_ERROR at index 12"`,
  sans rapport avec quoi que ce soit de visible dans le fichier Excel) → identifient désormais
  l'input/indicateur/donnée par son **nom** et sa **cellule d'origine**.
- Les blocs `try/except` de la vue distinguent maintenant `ExcelImportError` (déjà formatée,
  renvoyée telle quelle) des exceptions inattendues (message générique + `exc_info=True` dans les
  logs pour le débogage côté serveur).

## 3. Validation

Quatre scénarios réels construits à partir d'un export réel (kind 2) délibérément corrompu,
réimportés via le vrai point d'entrée HTTP (`POST /api/v1/calculationadd`, transaction annulée) :

| Scénario | Message obtenu |
|---|---|
| Feuille `sheet_hidden` supprimée (référencée par des formules) | *"Une formule référence une feuille absente du fichier importé. (feuille : sheet_hidden) Suggestion : Ajoutez une feuille nommée « sheet_hidden »... Feuilles présentes dans le fichier : sheet_Ref, sheet_Inputs, sheet_data, sheet_Defaults, sheet_indicators."* |
| Formule cassée (`=IF(sheet_hidden!A2,,,)`) | *"Cette formule utilise une syntaxe non reconnue... (feuille : sheet_indicators!A2) Formule dans le fichier : '=IF(sheet_hidden!A2,,,)' Suggestion : ..."* |
| Feuille `sheet_Ref` renommée | *"La feuille de référence (types et aides des inputs) est absente du fichier importé. (feuille : sheet_Ref) Suggestion : Ajoutez une feuille nommée « sheet_Ref »..."* |
| Nom de feuille d'inputs mal orthographié dans le formulaire | *"La feuille d'inputs sélectionnée n'existe pas dans le fichier importé. (feuille : sheet_Inputs_typo) Suggestion : Feuilles présentes dans le fichier : ..."* |

**Non-régression** : cycle complet export → réimport → recalcul revalidé sur les 9 kinds (méthode
des Phases 3-5) — toujours 0 divergence, 0 indicateur perdu/en trop sur les 9 kinds.

## 4. Fichiers modifiés

- `backend/pyabcd/api/v1/Excel/excel_import_errors.py` (nouveau)
- `backend/pyabcd/api/v1/Excel/ExcelParser.py`
- `backend/pyabcd/api/v1/Excel/ExcelReader.py`
- `backend/pyabcd/api/v1/endpoints/calculations/calculation_add.py`

## 5. Non traité / pistes pour aller plus loin

- Le réimport s'arrête à la **première** erreur trouvée (comportement inchangé) — un fichier avec
  plusieurs problèmes distincts nécessite plusieurs allers-retours import/correction/réimport
  plutôt qu'une liste unique de tous les problèmes. Collecter toutes les erreurs en une passe
  serait un chantier plus large (la plupart des fonctions s'arrêtent au premier `raise`
  rencontré) — non fait ici, à discuter si souhaité.
- Le frontend affiche le message via `alert()` (texte brut, une seule boîte de dialogue) — le
  nouveau message, plus long et structuré, reste lisible tel quel (déjà testé avec des messages
  multi-lignes existants dans ce composant), mais une présentation dédiée (zone d'erreur avec mise
  en forme) serait plus confortable pour des messages longs — non fait, hors périmètre backend.
