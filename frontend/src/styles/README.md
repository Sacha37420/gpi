# Socle stylistique

Référence du système de styles de l'application. **Toute règle de style s'écrit
ou se corrige ici**, pas dans une feuille de page.

Public visé : développeuses et développeurs — humains ou agents — qui ajoutent
ou modifient une page de ce frontend.

---

## 1. Les quatre fichiers

| Fichier | Contenu |
| --- | --- |
| `_tokens.scss` | Jetons sémantiques : statuts, élévation, rayons, espacement, typographie, focus, empilement, couleurs de données. Light + dark. |
| `_a11y.scss` | Anneau de focus universel, cible tactile, `prefers-reduced-motion`, texte lecteur d'écran. |
| `_buttons.scss` | Hiérarchie d'action : les cinq niveaux, l'état désactivé, l'état occupé, les bascules. |
| `_page.scss` | Coquille de page : cadre, en-tête, section, bandeau, états de chargement/vide/erreur, barre d'outils. |

Chargés par `src/styles.scss`, première feuille déclarée dans `angular.json`.
Chaque fichier porte en tête l'explication de ce qu'il corrige et pourquoi.

---

## 2. Ce qu'il faut savoir avant d'écrire une ligne de style

### 2.1 La racine est à 14px

`cerema-layout/styles/_main.scss` pose `html { font-size: 14px }` : **1rem =
14px**, pas 16px. Les échelles de `tailwind.config.js` et les jetons
`--app-space-*` / `--app-text-*` sont **recalibrés** pour que l'intention en
pixels soit respectée : `p-4` vaut bien 16px, `text-sm` vaut bien 14px.

N'écris jamais une valeur en `rem` à la main en supposant une racine à 16px.
Utilise les utilitaires ou les jetons.

### 2.2 Les calques de cascade

Ordre déclaré dans `src/styles.scss` **et** dans
`providePrimeNG({ theme.options.cssLayer })` — les deux doivent rester
synchronisés :

```
tailwind-base  →  primeng  →  tailwind-utilities     (puis : hors calque)
```

Hors calque — donc prioritaire sur tout ce qui précède — on trouve
`cerema-layout`, le socle, et les styles de composants Angular. Ces trois
strates se départagent à la spécificité.

Conséquence pratique : **un utilitaire Tailwind n'écrase pas une primitive du
socle.** Les primitives évitent donc les propriétés qu'on ajuste couramment —
aucune marge extérieure n'est posée, l'espacement interne passe par `gap`.

### 2.3 Les couleurs viennent des jetons

Jamais de `#rrggbb`, `rgb()`, `white`, `#333` dans une feuille de page.

| Besoin | À utiliser |
| --- | --- |
| Couleur primaire | `var(--p-primary-color)`, ou `bg-primary` / `text-primary-contrast` |
| Surfaces | `var(--p-content-background)`, `var(--p-surface-100)`, ou `bg-surface-*` |
| Texte | `var(--p-text-color)`, `var(--p-text-muted-color)`, ou `text-muted-color` |
| Liserés | `var(--p-content-border-color)`, ou `border-surface` |
| Danger / succès / avertissement / information | `var(--app-danger-*)` …, ou `bg-danger-subtle text-danger-fg border-danger-border` |
| Élévation | `var(--app-elevation-1|2|3)`, ou `shadow-sm|md|xl` |
| Séries de graphiques | `var(--app-chart-1..8)` |
| Échelle de qualité | `var(--app-quality-unknown|best|good|poor|worst)` |

Pour du **texte** colorié, toujours le suffixe `-text` / `-fg` : le ton plein
ne contraste pas assez en petite taille (WCAG AA).

---

## 3. Hiérarchie d'action — la règle la plus importante

Ce qui est actionnable doit se voir. Cinq niveaux, et rien d'autre.

```html
<!-- Niveau 1 — l'action pour laquelle la page existe. UNE SEULE par région. -->
<button type="button" class="ui-btn ui-btn--primary">Enregistrer</button>

<!-- Niveau 2 — accompagne, réversible. -->
<button type="button" class="ui-btn ui-btn--secondary">Annuler</button>

<!-- Niveau 3 — dense, en ligne de tableau ou d'en-tête. -->
<button type="button" class="ui-btn ui-btn--tertiary">Reprendre la proposition</button>

<!-- Niveau 4 — détruit. Rempli seulement si c'est l'action d'une confirmation. -->
<button type="button" class="ui-btn ui-btn--danger">Supprimer</button>

<!-- Niveau 5 — icône seule : uniquement en ligne répétée, TOUJOURS nommée. -->
<button type="button" class="ui-btn ui-btn--icon ui-btn--danger"
        aria-label="Supprimer la rangée">
  <i class="pi pi-trash" aria-hidden="true"></i>
</button>
```

### Les règles

1. **Une seule `--primary` par région.** Une région = l'en-tête de page, une
   `.ui-section`, un pied de dialogue.
2. **Le rouge est réservé à la destruction.** Supprimer, annuler
   définitivement, réinitialiser aux valeurs d'usine, interrompre un
   traitement. Rien d'autre ne porte `--danger`. Et toute action de ce genre
   le porte.
3. **`type="button"`** sur tout `<button>` qui n'est pas une soumission de
   formulaire. Sinon il soumet le formulaire par accident.
4. **Icône seule ⇒ `aria-label`**, et `aria-hidden="true"` sur l'icône.
5. **Jamais d'emoji comme icône.** Le glyphe est rendu par la police couleur
   du système : il ne peut pas être recoloré, donc il échappe à toute notion
   de gravité. Utilise `pi pi-*`.
6. **Jamais un `<div (click)>`.** Une action est un `<button>`, une navigation
   est un `<a>`. Si un conteneur générique (`<div>`, `<span>`) doit rester
   cliquable — parce que son contenu se répartit sur plusieurs lignes et ne
   tient pas dans un bouton — il lui faut `role="button"`, `tabindex="0"`,
   `(keydown.enter)` et `(keydown.space)` (avec `$event.preventDefault()` sur
   Espace, sinon la page défile au lieu d'activer).

   **Exception importante : jamais `role="button"` sur un `<tr>`, un `<td>` ou
   un `<li>`.** Ce rôle *remplace* celui de la ligne, de la cellule ou de
   l'élément de liste : un lecteur d'écran cesse alors d'annoncer la structure
   du tableau ou de la liste. Pour une ligne sélectionnable, mets un vrai
   `<button class="ui-btn ui-btn--tertiary" [attr.aria-pressed]="…">` dans la
   cellule porteuse du libellé — un seul arrêt de tabulation, clavier natif,
   sémantique de tableau préservée :

   ```html
   <tr *ngFor="let ligne of lignes" [class.font-semibold]="ligne === choisie">
     <td>
       <button type="button" class="ui-btn ui-btn--tertiary"
               [attr.aria-pressed]="ligne === choisie"
               (click)="choisir(ligne)">{{ ligne.libelle }}</button>
     </td>
     <td>{{ ligne.detail }}</td>
   </tr>
   ```

   Et ne rends pas plusieurs cellules de la même ligne cliquables avec la même
   action : cela crée autant d'arrêts de tabulation portant le même nom.
7. **Plancher de cible tactile : 32px** (`ui-btn--sm`, `ui-btn--icon`), 40px
   pour une action de premier plan.
8. **La couleur n'est jamais le seul signal.** Chaque niveau se distingue
   aussi par le remplissage, le liseré ou la graisse ; l'état désactivé ajoute
   un liseré en pointillés. Lisible en niveaux de gris.
9. **Un bouton principal désactivé s'accompagne de la raison** en texte
   adjacent. Un bouton grisé sans explication est une impasse.
10. **Ordre dans une barre** : secondaire à gauche, principal ou confirmation
    destructive à droite, le tout aligné à droite via `.ui-actions`.

### État occupé, état sélectionné

```html
<!-- Pendant un enregistrement : le libellé ne bouge pas, le socle dessine le rotateur -->
<button type="button" class="ui-btn ui-btn--primary"
        [disabled]="busy" [attr.aria-busy]="busy">Enregistrer</button>

<!-- Contrôle segmenté : l'état passe par aria-pressed, le style en découle -->
<div class="ui-segmented">
  <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
          [attr.aria-pressed]="saison === 'hiver'" (click)="saison = 'hiver'">Hiver</button>
  <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
          [attr.aria-pressed]="saison === 'ete'" (click)="saison = 'ete'">Été</button>
</div>
```

Un segment sélectionné **n'est pas** « l'action principale » : il décrit un
état. Ne lui donne pas `--primary`.

### Libellé long

`.ui-btn` interdit le retour à la ligne, ce qui est juste pour un verbe
(« Enregistrer ») mais faux dès que le libellé est une phrase ou contient une
valeur de longueur inconnue — un décompte, un nom de champ. Dans ce cas,
ajoute **`ui-btn--wrap`** plutôt que d'inventer une classe de géométrie locale.

---

## 4. Coquille de page

```html
<div class="ui-page ui-page--wide">
  <header class="ui-page__header">
    <div class="ui-page__heading">
      <h1 class="ui-page__title">Parc de bâtiments</h1>
      <p class="ui-page__subtitle">Sélection et lancement des calculs.</p>
    </div>
    <div class="ui-page__actions">
      <button type="button" class="ui-btn ui-btn--primary">Lancer</button>
    </div>
  </header>

  <section class="ui-section">
    <div class="ui-section__header">
      <h2 class="ui-section__title">Paramètres</h2>
    </div>
    …
  </section>

  <div class="ui-notice ui-notice--warn">
    <i class="pi pi-exclamation-triangle" aria-hidden="true"></i>
    Aucun groupe sélectionné.
  </div>
</div>
```

| Classe | Rôle |
| --- | --- |
| `.ui-page` | Cadre. **Aucune gouttière** : la coquille applicative la paie déjà. Variantes `--reading` (52rem), `--wide` (1504px), `--fill` (pleine hauteur). |
| `.ui-page__header` / `__heading` / `__title` / `__subtitle` / `__actions` / `__meta` | En-tête. `__title` se pose sur un `<h1>` — obligatoire, car la préflight Tailwind remet les titres à `font-size: inherit`. `__meta` accueille un sélecteur sous le titre. |
| `.ui-section` | **La** primitive de regroupement. Teintes `--info`, `--warn`, `--danger`, `--success`, `--plain`. |
| `.ui-notice` | Bandeau d'état **persistant** de la page. Pour un retour transitoire après une action, un toast. |
| `.ui-badge` | Étiquette courte non actionnable : nom de type, statut, décompte. Tons `--info`, `--success`, `--warn`, `--danger`. Remplace `badge bg-*` — dont `bg-secondary`, que `tailwindcss-primeui` ne fournit pas. Si c'est cliquable, c'est un `.ui-btn`. |
| `.ui-state` | Chargement / vide / erreur. Variantes `--empty`, `--error`. |
| `.ui-spinner` | Rotateur visible. `--sm` pour la version compacte. |
| `.ui-skeleton` | Ossature, pour un chargement qui ne casse pas la mise en page. |
| `.ui-toolbar` | Filtres et commandes au-dessus d'un tableau. |
| `.ui-with-panel` / `__main` / `__aside` | Contenu à côté d'un panneau qui reste à l'écran (assistant IA). Sous 1100px, le panneau passe sous le contenu. |

**Une section n'imbrique pas une section, et ne rouvre pas une page.**

---

## 5. Ce que ce socle remplace

À ne plus jamais écrire :

| Interdit | Pourquoi | À la place |
| --- | --- | --- |
| `class="p-button p-button-sm"` sur un `<button>` natif | PrimeNG n'injecte le CSS d'un composant qu'à sa première **instanciation** ; aucune page n'importe `ButtonModule`, donc ces boutons rendaient des boutons natifs nus — y compris la plupart des « Enregistrer » | `ui-btn ui-btn--*` |
| `class="btn btn-primary"`, `card-header`, `row`, `col-md-*`, `alert`, `badge`, `form-control`, `spinner-border` | **Bootstrap n'est pas une dépendance.** Inertes, sauf là où six fichiers SCSS les redéfinissaient chacun à leur façon | socle + Tailwind |
| `rp_ui.ts` et ses `boutonPrincipal()` | Système parallèle en TypeScript sur `bg-blue-600`, sans lien avec la couleur primaire du thème | `ui-btn ui-btn--*` |
| `style="background:#007bff"` sur un bouton | Six bleus « primaires » et cinq rouges « danger » coexistaient | jetons |
| `:focus { outline: none; box-shadow: … }` | Quinze anneaux en huit teintes, aucun suivant la couleur primaire | rien — `_a11y.scss` s'en charge |
| `.element-actions { opacity: 0 }` révélé au survol | Un utilisateur au clavier tabulait sur un bouton **Supprimer invisible** | actions toujours visibles |
| `<div (click)>` | Ni focus, ni clavier, ni sémantique | `<button>` / `<a>` |

---

## 6. État du chantier

**Fait** — socle et couche d'action :

- jetons sémantiques, élévation, rayons, espacement, typographie, empilement ;
- `cssLayer` configuré : PrimeNG est enfin calqué, les utilitaires Tailwind
  peuvent l'ajuster (c'était la cause mécanique de ~104 `!important`) ;
- échelles Tailwind recalibrées sur la racine 14px, pont vers les jetons ;
- anneau de focus universel, et suppression des `outline: none` du menu ;
- hiérarchie d'action appliquée aux pages ;
- `--font-family` auto-référent corrigé ; variables inexistantes
  (`--surface-0`, `--primary-600`, `--surface-100/200/300`) recâblées ;
- coquille sombre sans chrome corrigée ; double émission de Tailwind supprimée ;
- `.p-toast` ne passe plus derrière la barre supérieure sur mobile.

**Reste à faire**, par ordre de valeur :

1. **Sécurité** — `groups_manage.component.ts:51` supprime un groupe entier
   d'un clic, sans confirmation ni retour arrière, avec cascade côté serveur.
   Le modèle à reprendre existe déjà : `calculations_import.component.ts:150`
   exige de saisir le nom exact. Neuf autres suppressions persistées ne sont
   pas confirmées.
2. **Retour utilisateur** — 64 `alert()` et 24 `confirm()` ; les champs qui
   s'enregistrent au `blur` ne disent **rien** en cas de succès, si bien qu'on
   ne distingue pas « enregistré » de « perdu ». Introduire `MessageService` +
   `<p-toast>` et `ConfirmationService` + `<p-confirmdialog>`.
3. **Bandeaux et barres de progression invisibles** — même cause que les
   rotateurs déjà corrigés : les classes Bootstrap `alert alert-*`,
   `progress` / `progress-bar`, `badge bg-*` ne sont définies nulle part.
   Les barres de progression des quatre pages `analyse` et de `clean-data` ne
   s'affichent donc **nulle part**. Remède : `.ui-notice` et `.ui-badge` pour
   les bandeaux et les pastilles ; il manque encore une primitive de
   progression au socle.
4. **Composants PrimeNG** — 395 `<input>`/`<select>` bruts, 68 `<table>`
   manuels, 0 `p-table`. C'est le système déjà installé, thémé et prêt pour le
   sombre, et il ne sert aujourd'hui qu'à la coquille.
5. **Coquille de page** — porter les 42 gabarits sur `.ui-page` / `.ui-section`
   (~2 900 des 6 720 lignes de SCSS de page sont de la duplication
   structurelle).
6. **Couleurs restantes** — ~1 860 littéraux hex et ~950 utilitaires Tailwind
   bruts vers les jetons ; echarts, Plotly et Leaflet portent encore leurs
   propres palettes et ne réagissent pas au thème. `components/thermal/
   mesh-viewer` montre la bonne méthode : lire les variables CSS via
   `getComputedStyle` et repeindre sur changement de thème.
7. **Internationalisation** — Transloco est configuré (`fr`, `en`) mais
   `assets/i18n/` est vide et aucun gabarit n'utilise de clé : adopter ou
   retirer.
8. **Calquer `cerema-layout`** pour que les utilitaires Tailwind puissent
   écraser les primitives du socle.

---

## 7. Vérification

`node_modules` était absent de la machine où ce socle a été écrit : **rien
n'est validé par une compilation**. Avant de pousser :

```
cd frontend
npm install
npm run build        # inclut `npm run generate`
npm run start        # contrôle visuel
```

À regarder en premier, par ordre de risque :

1. Les boutons « Enregistrer » / « Lancer » de `thermal-balance`,
   `real-performances` et des éditeurs d'admin — ils étaient probablement
   **non stylés** avant ce chantier.
2. La densité des pages `thermal-balance` et `real-performances` : le
   recalibrage Tailwind les agrandit d'environ 14 % (voulu — `text-xs` passe
   de 10,5px à 12px).
3. L'anneau de focus au clavier dans le menu latéral.
4. Les calques : plus aucun `!important` ne devrait être nécessaire pour
   qu'une classe Tailwind agisse sur un composant PrimeNG.
