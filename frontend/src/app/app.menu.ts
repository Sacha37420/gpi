import { AppMenuItem } from '@shared/layouts/cerema-layout/models/app-menu.item';
import { ROLE, ROLES_SAISIE, ROLES_GESTION, ROLES_ANALYSE } from './app.policies';
import { SECTION } from './app.sections';

/**
 * Menu de l'application pyabcd.
 *
 * Injecté dans le MenuService par `app.ts` (setMenu). Toutes les sections
 * applicatives sont montées sous /app (layout Cerema) — cf `app.routes.ts`.
 *
 * Il affiche trois choses, et rien d'autre :
 *  - la page d'accueil, toujours ;
 *  - les sections retenues dans les préférences de l'utilisateur, qu'il règle
 *    depuis la page d'accueil (`section`, cf app.sections.ts) ;
 *  - la section « Admin », seulement pour un ADMIN (`roles`) ; la section
 *    « Bilan thermique » est elle aussi réservée à l'ADMIN, en plus d'être
 *    une préférence.
 *
 * Chaque entrée peut déclarer les `roles` qui y donnent accès. Une entrée sans
 * `roles` est visible par tout utilisateur authentifié — la consultation reste
 * ouverte, seules l'écriture et la configuration sont restreintes.
 *
 * ⚠️ Masquer une entrée de menu n'interdit pas d'atteindre la route au clavier :
 * les routes correspondantes portent un `RoleGuard` (cf pages/admin/routes.ts),
 * et les endpoints backend refusent de toute façon l'appel non autorisé. C'est
 * vrai aussi d'une section décochée : la préférence règle un affichage, elle
 * n'est pas un droit, et les routes de la section restent atteignables.
 */
export const APP_MENU: AppMenuItem[] = [
    {
        label: '',
        icon: '',
        items: [
            {
                label: 'Accueil',
                icon: 'pi pi-home',
            routerLink: ['/home']
            },
        ]
    },
    {
        label: 'Bâtiments',
        icon: 'pi pi-building',
        section: SECTION.BATIMENTS,
        items: [
            {
                label: 'Tableau de données',
                icon: 'pi pi-table',
                routerLink: ['/app/batdata/manual-fill/table']
            },
            {
                label: 'Carte',
                icon: 'pi pi-map',
                routerLink: ['/app/batdata/auto-fill/map']
            },
            {
                label: 'Fiche bâtiment pour le groupe',
                icon: 'pi pi-id-card',
                routerLink: ['/app/batdata/analyse/singularv2']
            },
            {
                label: 'Statistiques du parc',
                icon: 'pi pi-chart-bar',
                routerLink: ['/app/batdata/analyse/frontend-stats-v2']
            },
            {
                label: 'Formulaire bâtiment',
                icon: 'pi pi-file-edit',
                routerLink: ['/app/batdata/manual-fill/formulaires/siteform'],
                roles: ROLES_SAISIE
            },
            {
                label: 'Usage avancé',
                icon: 'pi pi-cog',
                items: [
                    {
                        label: 'Collecte via API',
                        icon: 'pi pi-globe',
                        routerLink: ['/app/batdata/auto-fill/api'],
                        roles: ROLES_SAISIE
                    },
                    {
                        // Vue d'analyse des valeurs distinctes : ANALYSTE.
                        // Le remapping qu'elle propose est réservé à l'ADMIN,
                        // et masqué dans le composant.
                        label: 'Résumé des colonnes select',
                        icon: 'pi pi-list',
                        routerLink: ['/app/batdata/auto-fill/select-summary'],
                        roles: ROLES_ANALYSE
                    },
                    {
                        label: 'Importer des bâtiments',
                        icon: 'pi pi-building',
                        routerLink: ['/app/admin/bats_import'],
                        roles: ROLES_GESTION
                    },
                    {
                        label: 'Édition',
                        icon: 'pi pi-pencil',
                        roles: [ROLE.ADMIN],
                        items: [
                            {
                                label: 'Champs de données',
                                icon: 'pi pi-list',
                                routerLink: ['/app/admin/edition/inputs']
                            },
                            {
                                label: 'Indicateurs calculés',
                                icon: 'pi pi-calculator',
                                routerLink: ['/app/admin/edition/indicators']
                            },
                            {
                                label: 'Méthodes de calcul',
                                icon: 'pi pi-calculator',
                                routerLink: ['/app/admin/edition/calculations_import']
                            },
                            {
                                label: 'Formules de calcul',
                                icon: 'pi pi-sitemap',
                                routerLink: ['/app/admin/edition/formula-viewer']
                            },
                            {
                                label: 'Dérivation des valeurs',
                                icon: 'pi pi-table',
                                routerLink: ['/app/admin/edition/formula-derivation']
                            },
                            {
                                // Icônes volontairement prises parmi celles
                                // déjà utilisées ailleurs dans ce fichier : une
                                // icône PrimeIcons inexistante ne rend aucun
                                // glyphe, en silence.
                                label: 'Conseils — inventaire',
                                icon: 'pi pi-list',
                                routerLink: ['/app/admin/edition/conseils-inventaire']
                            },
                            {
                                label: 'Conseils — règles d\'affichage',
                                icon: 'pi pi-pencil',
                                routerLink: ['/app/admin/edition/conseils-regles']
                            }
                        ]
                    }
                ]
            }
        ]
    },
    {
        label: 'Performances réelles',
        icon: 'pi pi-bolt',
        section: SECTION.PERFORMANCES_REELLES,
        items: [
            {
                label: 'Import capteurs',
                icon: 'pi pi-upload',
                routerLink: ['/app/real-performances/import'],
                roles: ROLES_SAISIE
            },
            {
                label: 'Consulter les relevés',
                icon: 'pi pi-chart-line',
                routerLink: ['/app/real-performances/view']
            },
            {
                label: 'Contrôle qualité',
                icon: 'pi pi-check-circle',
                routerLink: ['/app/real-performances/quality-check'],
                roles: ROLES_SAISIE
            },
            {
                label: 'Météo — DJU / DJF',
                icon: 'pi pi-cloud',
                routerLink: ['/app/real-performances/weather'],
                roles: ROLES_SAISIE
            },
            {
                label: 'Analyse performance',
                icon: 'pi pi-chart-line',
                routerLink: ['/app/real-performances/analysis']
            },
            {
                label: 'Degrés-heures',
                icon: 'pi pi-sun',
                routerLink: ['/app/real-performances/degree-hours']
            },
            {
                label: 'Aide',
                icon: 'pi pi-question-circle',
                routerLink: ['/app/real-performances/help']
            }
        ]
    },
    {
        // Tout le module est réservé à l'ADMIN, lecture comprise : un calcul
        // occupe le pod de l'API et le verrou « un seul travail lourd » bloque
        // la plateforme pendant ce temps. Le rôle est porté par le parent, comme
        // pour « Admin » ; les enfants n'en déclarent pas, un rôle propre ne
        // pourrait qu'être plus permissif sans effet. Les routes portent le même
        // RoleGuard et le serveur refuse tout non-ADMIN
        // (endpoints/thermal_balance/_access.py). Les résultats repris dans le
        // parc (colonnes « BT … ») se lisent, eux, dans « Bâtiments ».
        label: 'Bilan thermique',
        icon: 'pi pi-box',
        section: SECTION.BILAN_THERMIQUE,
        roles: [ROLE.ADMIN],
        items: [
            {
                label: 'Environnement',
                icon: 'pi pi-map-marker',
                routerLink: ['/app/thermal-balance/environment']
            },
            {
                label: 'Bâtiment',
                icon: 'pi pi-building',
                routerLink: ['/app/thermal-balance/building']
            },
            {
                label: 'Météo',
                icon: 'pi pi-sun',
                routerLink: ['/app/thermal-balance/weather']
            },
            {
                label: 'Calcul et résultats',
                icon: 'pi pi-chart-bar',
                routerLink: ['/app/thermal-balance/run']
            },
            {
                // Transversalité, lot 7 — tous les bâtiments d'un site, une légende.
                label: 'Carte du site',
                icon: 'pi pi-map',
                routerLink: ['/app/thermal-balance/site']
            },
            {
                // Lot 9 — page de groupe : mappage des inputs, pipeline sur tout le parc.
                label: 'Parc (orchestration)',
                icon: 'pi pi-sitemap',
                routerLink: ['/app/thermal-balance/parc']
            },
            {
                label: 'Aide',
                icon: 'pi pi-question-circle',
                routerLink: ['/app/thermal-balance/help']
            }
        ]
    },
    {
        label: 'Admin',
        icon: 'pi pi-shield',
        roles: [ROLE.ADMIN],
        items: [
            {
                label: 'Gestion des groupes',
                icon: 'pi pi-users',
                routerLink: ['/app/admin/groups_manage']
            },
            {
                label: 'Gestion des rôles',
                icon: 'pi pi-id-card',
                routerLink: ['/app/admin/roles_manage']
            },
            {
                // Lot 10 du Bilan thermique : plafond de triangles (global).
                label: 'Bilan thermique (réglages)',
                icon: 'pi pi-box',
                routerLink: ['/app/admin/thermal_settings']
            },
            {
                // Outils venus d'« Usage avancé » (section Bâtiments). Les y
                // laisser les rendait invisibles à qui décoche « Bâtiments », et
                // ils ne décrivent aucun bâtiment : ils configurent l'affichage
                // du groupe et surveillent les tâches de fond.
                //
                // ⚠️ Ce déplacement les réserve à l'ADMIN. Ils portaient
                // ROLES_GESTION ; sous un parent en `roles: [ROLE.ADMIN]`, un
                // GESTIONNAIRE ne les voit plus — les enfants n'ont donc pas de
                // `roles` propre, qui ne pourrait qu'être plus permissif sans
                // effet. Les routes gardent leur RoleGuard d'origine.
                label: 'Dev',
                icon: 'pi pi-wrench',
                items: [
                    {
                        // Une entrée et non deux : les quatre réglages (carte
                        // d'identité, tableau de bord, page carte, masquage des
                        // champs) portent sur le même groupe et vivent dans la
                        // même ligne de `usergroup`. Deux pages obligeaient à
                        // choisir le groupe deux fois.
                        label: 'Paramétrer le groupe',
                        icon: 'pi pi-palette',
                        routerLink: ['/app/admin/group_settings']
                    },
                    {
                        label: 'Tâches asynchrones',
                        icon: 'pi pi-list-check',
                        routerLink: ['/app/admin/async_tasks']
                    }
                ]
            }
        ]
    }
];

/**
 * Pose `visible` sur chaque entrée en fonction des rôles de l'utilisateur et
 * des sections qu'il a retenues.
 *
 * Trois règles, et chacune compte autant que les autres :
 *  - une entrée qui déclare des `roles` n'est visible que si l'utilisateur en
 *    porte au moins un (les rôles se cumulent) ;
 *  - une entrée qui déclare une `section` n'est visible que si cette section
 *    est retenue dans les préférences (cf app.sections.ts) — une entrée sans
 *    `section`, comme l'accueil ou « Admin », ne dépend d'aucun réglage ;
 *  - un **parent dont aucun enfant n'est visible est masqué** : sans cela, la
 *    section « Admin » resterait affichée, vide, et donnerait à croire à une
 *    panne plutôt qu'à une absence de droits.
 *
 * Les deux premières règles se cumulent, elles ne s'arbitrent pas : décocher
 * une section masque la section entière, quels que soient les rôles, et un rôle
 * manquant masque l'entrée même dans une section cochée.
 *
 * Les objets du menu sont **mutés sur place** : `AppMenu` capture le tableau
 * une seule fois (ngOnInit) et `AppMenuitem` lit `item.visible` à chaque cycle
 * de détection. Remplacer le tableau ne serait pas répercuté ; le muter l'est.
 *
 * @returns true si au moins une entrée du niveau reste visible.
 */
export function applyMenuVisibility(
    items: AppMenuItem[] | undefined,
    roles: string[],
    sections: readonly string[]
): boolean {
    if (!items || items.length === 0) {
        return false;
    }

    let auMoinsUnVisible = false;

    for (const item of items) {
        const autoriseParRole = !item.roles || item.roles.length === 0
            || item.roles.some(role => roles.includes(role));
        const retenueParPreference = !item.section || sections.includes(item.section);
        const autorise = autoriseParRole && retenueParPreference;

        if (!autorise) {
            item.visible = false;
            // On descend quand même pour laisser les enfants dans un état
            // cohérent si les rôles ou les préférences changent ensuite
            // (reconnexion, rechargement du profil, section recochée) : un
            // enfant resté `visible: true` sous un parent masqué réapparaîtrait
            // seul.
            applyMenuVisibility(item.items, roles, sections);
            continue;
        }

        if (item.items && item.items.length > 0) {
            // Un parent ne vaut que par ses enfants visibles.
            item.visible = applyMenuVisibility(item.items, roles, sections);
        } else {
            item.visible = true;
        }

        if (item.visible) {
            auMoinsUnVisible = true;
        }
    }

    return auMoinsUnVisible;
}
