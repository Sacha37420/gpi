/** @type {import('tailwindcss').Config} */

/* =========================================================================
   Pourquoi ce fichier n'est plus vide
   =========================================================================

   `theme.extend` était `{}`. Deux conséquences majeures, relevées par
   l'audit :

   1. LA PALETTE TAILWIND ÉTAIT COUPÉE DU THÈME.
      `bg-blue-500`, `text-gray-700`, `border-gray-200` renvoient aux couleurs
      par défaut de Tailwind, sans aucun lien avec `--p-primary-*` ni avec les
      surfaces PrimeNG, et sans réaction au mode sombre. Mesure : ~950
      utilitaires de couleur Tailwind brute contre 20 utilitaires conscients du
      thème (`bg-primary`, `bg-surface-*`, fournis par `tailwindcss-primeui`,
      employés sur 5 lignes, toutes dans la coquille).

   2. L'ÉCHELLE REM ÉTAIT SILENCIEUSEMENT FAUSSE.
      `cerema-layout/styles/_main.scss:7` pose `html { font-size: 14px }`.
      Les échelles d'espacement, de taille de police et de rayon de Tailwind
      sont en `rem` et calibrées pour une racine à 16px. À 14px, `text-sm`
      rendait 12,25px au lieu de 14, `p-4` 14px au lieu de 16, `gap-2` 7px au
      lieu de 8. L'échelle avait donc l'air disponible et donnait de mauvaises
      réponses — c'est pourquoi les auteurs de pages l'ont délaissée au profit
      de `padding: 20px`, `margin-bottom: 25px`, `gap: 15px` en dur.

   Décision retenue : CONSERVER la racine à 14px (la densité visuelle actuelle
   et les ~25 mesures de la coquille restent intactes) et RECALIBRER les
   échelles Tailwind pour que les utilitaires veuillent dire ce qu'ils
   annoncent. `p-4` vaut donc 16px, `text-sm` 14px.

   EFFET VISIBLE À PRÉVOIR : les pages qui utilisaient déjà massivement les
   utilitaires Tailwind — `thermal-balance` et `real-performances`, les deux
   modules les plus récents — voient leurs espacements et leurs tailles de
   texte grandir d'environ 14 %. C'est voulu : `text-xs` passe de 10,5px à
   12px, ce qui est la limite basse de lisibilité, et les ~950 utilitaires
   concernés cessent de mentir sur leur valeur.

   Les jetons de `src/styles/_tokens.scss` suivent exactement la même
   convention : les deux échelles coïncident, délibérément.
   ========================================================================= */

const ROOT_PX = 14;

/** Convertit une intention en pixels vers des `rem` justes à cette racine. */
const rem = (px) => `${+(px / ROOT_PX).toFixed(4)}rem`;

/* Échelle d'espacement de Tailwind : chaque pas vaut `pas × 4px`. */
const SPACING_STEPS = [
    0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 20, 24,
    28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 72, 80, 96
];

const spacing = { px: '1px', 0: '0' };
for (const step of SPACING_STEPS) {
    spacing[step] = rem(step * 4);
}

/* Tailles de police : [taille, hauteur de ligne], intentions en pixels. */
const FONT_SIZES = {
    xs: [12, 16],
    sm: [14, 20],
    base: [16, 24],
    lg: [18, 28],
    xl: [20, 28],
    '2xl': [24, 32],
    '3xl': [30, 36],
    '4xl': [36, 40],
    '5xl': [48, 1],
    '6xl': [60, 1],
    '7xl': [72, 1],
    '8xl': [96, 1],
    '9xl': [128, 1]
};

const fontSize = {};
for (const [name, [size, leading]] of Object.entries(FONT_SIZES)) {
    fontSize[name] = [rem(size), leading === 1 ? '1' : rem(leading)];
}

module.exports = {
    content: ['./src/**/*.{html,ts}', './node_modules/@cadriciel/**/*.{html,ts}'],
    darkMode: ['selector', '[class*="app-dark"]'],
    theme: {
        extend: {
            spacing,
            fontSize,

            /* Marge, remplissage et dimensions réutilisent `spacing` par
               défaut ; `gap`, `inset` et `translate` aussi. Rien à redéclarer. */

            /* ---------------------------------------------------------------
               Couleurs sémantiques
               ---------------------------------------------------------------
               N'ÉCRASENT PAS la palette par défaut : `bg-gray-500` continue de
               fonctionner le temps de la convergence. Ces noms-ci sont la
               cible, car ils suivent le thème et le mode sombre.

               `tailwindcss-primeui` fournit déjà `bg-primary`,
               `text-primary-contrast`, `bg-surface-{0..950}`, `border-surface`,
               `text-muted-color`, `bg-emphasis`, `rounded-border` : ne pas les
               redéfinir ici, les utiliser.

               Suffixes : (défaut) = ton plein · `-subtle` = fond clair ·
               `-border` = liseré · `-fg` = texte lisible sur surface normale.
               Pour du TEXTE colorié, toujours `-fg` : le ton plein ne
               contraste pas assez en petite taille (WCAG AA).
            --------------------------------------------------------------- */
            colors: {
                danger: {
                    DEFAULT: 'var(--app-danger-color)',
                    subtle: 'var(--app-danger-subtle)',
                    border: 'var(--app-danger-border)',
                    fg: 'var(--app-danger-text)'
                },
                success: {
                    DEFAULT: 'var(--app-success-color)',
                    subtle: 'var(--app-success-subtle)',
                    border: 'var(--app-success-border)',
                    fg: 'var(--app-success-text)'
                },
                warn: {
                    DEFAULT: 'var(--app-warn-color)',
                    subtle: 'var(--app-warn-subtle)',
                    border: 'var(--app-warn-border)',
                    fg: 'var(--app-warn-text)'
                },
                info: {
                    DEFAULT: 'var(--app-info-color)',
                    subtle: 'var(--app-info-subtle)',
                    border: 'var(--app-info-border)',
                    fg: 'var(--app-info-text)'
                }
            },

            /* Rayons et ombres adossés aux jetons : une seule échelle pour le
               CSS écrit à la main et pour les utilitaires. 388 rayons et ~30
               recettes d'ombre en dur étaient en circulation. */
            borderRadius: {
                sm: 'var(--app-radius-sm)',
                DEFAULT: 'var(--app-radius-sm)',
                md: 'var(--app-radius-md)',
                lg: 'var(--app-radius-lg)',
                full: 'var(--app-radius-pill)'
            },
            boxShadow: {
                sm: 'var(--app-elevation-1)',
                DEFAULT: 'var(--app-elevation-1)',
                md: 'var(--app-elevation-2)',
                lg: 'var(--app-elevation-2)',
                xl: 'var(--app-elevation-3)',
                '2xl': 'var(--app-elevation-3)',
                none: 'none'
            },

            /* La préflight Tailwind pose `font-family: ui-sans-serif, …` sur
               `html`. `_main.scss` impose Lato sur `body` et ne l'emportait que
               parce qu'il est hors calque — si bien que `font-sans` sur un
               élément quelconque faisait silencieusement perdre Lato, et
               qu'aucun utilitaire ne signifiait « Lato ». Désormais si. */
            fontFamily: {
                sans: ['var(--app-font-family)'],
                mono: ['var(--app-font-family-mono)']
            },

            zIndex: {
                sticky: 'var(--app-z-sticky)',
                raised: 'var(--app-z-raised)',
                sidebar: 'var(--app-z-sidebar)',
                topbar: 'var(--app-z-topbar)'
            }
        },

        /* -------------------------------------------------------------------
           Points de rupture
           -------------------------------------------------------------------
           `lg` passe de 1024px à 992px pour coïncider avec le seuil de la
           coquille (`_responsive.scss`, `_sidebar_slim*.scss` et
           `layout.service.ts:159` → `innerWidth > 991`). Il existait sinon une
           zone morte de 992 à 1024px : le menu latéral s'était déjà replié
           alors que les grilles de page n'avaient pas encore changé de
           disposition. Les autres paliers restent ceux de Tailwind.
        ------------------------------------------------------------------- */
        screens: {
            sm: '640px',
            md: '768px',
            lg: '992px',
            xl: '1280px',
            '2xl': '1536px'
        }
    },
    plugins: [require('tailwindcss-primeui')]
};
