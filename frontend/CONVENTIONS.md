# Conventions _frontend_tmp Cadriciel (Angular file-based)

> Doc destiné à un agent IA (Claude/Codex/…) qui ajoute du code. Ce _frontend_tmp est
> **répliqué dans chaque projet** quel que soit le backend → ces règles sont les
> mêmes partout. Dans le projet, ce dossier s'appelle `_frontend_tmp/`. Il décrit le
> PATTERN — applique-le à ce qui est demandé.

## Stack
- Angular **standalone components + signals** (pas de NgModule), Tailwind.
- **Routing & environnement générés par un processor** : `_frontend_tmp/scripts/processor.ts`
  (config `_frontend_tmp.config.ts`). Lancé par `npm run generate` (et en watch via `npm run start`).

## ⛔ Règles d'or
1. **Ne JAMAIS éditer les fichiers générés** : `src/app/app.routes.gen.ts` (routes) et
   `src/environments/environment.ts` (env). Réécrits par le processor — toute modif manuelle est perdue.
2. **Une page = un fichier** dans `src/app/pages/` (file-based). On ne déclare pas les routes à la main.
3. Après ajout/déplacement d'une page : **`npm run generate`** (régénère les routes). En dev, `npm run start` le fait en watch.
4. **Jamais d'accent grave (`` ` ``) dans un commentaire placé à l'intérieur d'un
   `template:` ou `styles:` en ligne.** Le littéral de gabarit se referme sur le
   premier accent grave rencontré, commentaire HTML ou CSS compris. Le message
   d'erreur ne désigne pas le fichier fautif — il ressemble à
   `FatalDiagnosticError: Code: 1010, Failed to resolve styles at position 1 to
   a string` — et il arrête toute la compilation Angular. Écris `"ui-btn"` avec
   des guillemets droits, ou échappe (`` \` ``) si l'accent grave est
   indispensable.

## Routing file-based (`src/app/pages/`)
Convention de nommage : fichier `<nom>.page.ts` → classe `<Nom>Page`, `selector: 'app-<nom>-page'`, `standalone: true`, route `/<nom>` en lazy `loadComponent`.

| Forme dans `pages/` | Effet sur la route |
|---|---|
| `<nom>.page.ts` | route `/<nom>` |
| `(groupe)/<nom>.page.ts` | route `/<nom>` **dans le layout** `groupe` (le `(…)` = layout, pas un segment d'URL) — layout par défaut `cerema` |
| `!<nom>.page.ts` (ou `(groupe)/!<nom>.page/…`) | route **sécurisée** (AuthGuard) — le préfixe **`!`** = protégée |
| `<nom>.page/<nom>.page.ts` | route imbriquée (dossier = segment) |

Squelette minimal (à adapter) :
```ts
import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  selector: 'app-<nom>-page',
  standalone: true,
  imports: [CommonModule],
  template: `...`,
})
export class <Nom>Page {}
```

## Environnement (`.env` → `environment.ts`)
- Variables **préfixées `CADRICIEL_CLIENT_`** dans `.env` → injectées (préfixe retiré, camelCasé) : `CADRICIEL_CLIENT_SERVER_API_URL=…` → `serverApiUrl`. ⚠️ L'`environment.ts` **généré** est volontairement minimal (`{ runtime: true }`) : la vraie config est chargée **au runtime** depuis `assets/config/environment.json` (fetch dans `main.ts`) puis exposée par **`ApplicationConfigService`** (`@cadriciel/core`). Donc **ne lis pas `environment.X` dans un service** — au build c'est `undefined`.
- **Jamais** de secret côté front ni d'édition de `environment.ts`. Nouvelle variable front = l'ajouter dans `.env` avec `CADRICIEL_CLIENT_`, puis `npm run generate`.

## Styles — lis `src/styles/README.md` avant d'écrire du CSS

Le socle stylistique vit dans **`src/styles/`** (jetons, accessibilité,
hiérarchie d'action, coquille de page). C'est la **seule** source de vérité :
une règle de style s'écrit ou se corrige là, jamais dans une feuille de page.

Le minimum à retenir :

- **Pas de couleur en dur.** Ni `#rrggbb`, ni `rgb()`, ni `white`, ni `#333`.
  Les jetons sont dans `src/styles/_tokens.scss` (`--app-danger-*`,
  `--app-success-*`, `--app-warn-*`, `--app-info-*`, `--app-elevation-*`,
  `--app-radius-*`, `--app-space-*`…), et Tailwind expose `bg-primary`,
  `bg-surface-*`, `text-muted-color`, `border-surface`, `bg-danger-subtle`…
- **La racine est à 14px** (`1rem = 14px`). Les échelles Tailwind et les jetons
  sont recalibrés pour que `p-4` fasse bien 16px. N'écris pas de `rem` à la
  main en supposant 16px.
- **Un élément actionnable passe par la hiérarchie d'action** :
  `ui-btn ui-btn--primary | --secondary | --tertiary | --danger | --icon`.
  Une seule action principale par région ; le rouge est réservé à la
  destruction ; `type="button"` sur tout bouton qui ne soumet pas ; une icône
  seule porte toujours un `aria-label`.
- **Jamais `<div (click)>`** : une action est un `<button>`, une navigation est
  un `<a>`.
- **N'écris jamais** `class="p-button…"` à la main sur un `<button>` natif
  (PrimeNG n'injecte son CSS qu'à l'instanciation du composant), ni une classe
  Bootstrap (`btn`, `card-header`, `row`, `col-md-*`, `alert`, `badge`,
  `form-control`, `spinner-border`) — **Bootstrap n'est pas une dépendance de
  ce projet**.
- **Ne supprime jamais l'anneau de focus.** Il est posé une fois pour toute
  l'application dans `src/styles/_a11y.scss`.

## Dossiers conventionnels (`src/app/`)
`pages/` (routes) · `services/` (HttpClient) · `guards/` · `interceptors/` · `pipes/` · `directives/` · `interfaces/` · `models/` · `components/` · `shared/`. Mets chaque artefact dans son dossier.

## Appeler le backend
- Un **service** (`src/app/services/`) injecte `HttpClient` **et `ApplicationConfigService`** (`@cadriciel/core`) et construit l'URL avec **`config.getEndpointFor('/v1/<ressource>')`** (= `serverApiUrl` + chemin → `https://…/api/v1/<ressource>`). **Pas** `environment.API_URL` (inexistant au build → `undefined`).
- Le **JWT est ajouté par un interceptor** — ne pose pas le header `Authorization` à la main.

## Ajouter une page
1. Créer `src/app/pages/<nom>.page.ts` (squelette ci-dessus). Sécurisée ? préfixe `!`. Dans un layout ? sous `(groupe)/`.
2. (option) un service `src/app/services/<nom>.service.ts` qui appelle le backend via `ApplicationConfigService.getEndpointFor(...)`.
3. **`npm run generate`** → la route apparaît dans `app.routes.gen.ts` (ne pas l'éditer).
4. Vérifier : **`npm run build`** (le `generate` est inclus).

## Commandes
- `npm run generate` — régénère routes + environnement.
- `npm run start` — dev : generate (watch) + `ng serve`.
- `npm run build` — generate + `ng build`.
