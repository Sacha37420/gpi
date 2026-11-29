import { LayoutConfig } from '@cadriciel/core';
import packageJson from '../../package.json';

/**
 * Application Layout Configuration (Abstract)
 *
 * This is the single source of truth for layout configuration.
 * Each layout component reads these values and interprets them
 * according to its own implementation.
 *
 * To switch layouts, change the layout component in app.routes.ts
 * The config stays the same - layouts adapt to it.
 */
export const APP_LAYOUT_CONFIG = {
    // Theme
    preset: 'Aura',
    primary: 'blue',
    surface: null,
    darkTheme: false,
    layoutTheme: 'primaryColor',

    // Menu
    menuMode: 'static',

    // Branding
    logoUrl: 'layout/logo-cerema.svg',
    logoAlt: 'Cerema Logo',
    // `appName` n'est PAS posé ici : il se compose des sections retenues par
    // l'utilisateur (app.sections.ts) et c'est `app.ts` qui le porte dans cette
    // configuration, à la construction puis à chaque changement de réglage. Une
    // valeur fixe ici serait écrasée au premier cycle, ce qui donnerait à croire
    // que `package.json` règle le nom affiché — il ne règle plus que la version.
    appVersion: (packageJson as any).version,

    // UI Elements visibility
    showBreadcrumb: false,
    showFooter: false,
    showSearch: false,
    showSettings: false,

    // Toolbar configuration
    toolbarConfig: {
        leftItems: [],
        rightItems: [
            {
                icon: 'pi pi-user',
                label: 'Profile',
                items: [
                    {
                        label: 'Mes paramètres',
                        icon: 'pi pi-cog',
                        routerLink: ['/app/settings']
                    },
                    {
                        label: 'Logout',
                        icon: 'pi pi-sign-out'
                    }
                ]
            }
        ]
    }
};
