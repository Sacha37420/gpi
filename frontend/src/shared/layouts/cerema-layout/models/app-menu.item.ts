import { MenuItem } from 'primeng/api';

export interface AppMenuItem extends MenuItem {
    label: string;
    items?: AppMenuItem[];
    badgeClass?: string;
    class?: string;
    /**
     * Rôles qui donnent accès à cette entrée (OR). Absent = visible par tout
     * utilisateur authentifié. La visibilité effective est posée sur `visible`
     * par `applyMenuVisibility` (cf app.menu.ts) ; c'est `visible` que lit
     * AppMenuitem.
     */
    roles?: string[];
    /**
     * Section applicative dont dépend cette entrée (cf app.sections.ts). Absent
     * = l'entrée ne dépend d'aucune préférence. Comme `roles`, c'est une clé
     * en chaîne et non un type importé : le layout ne connaît pas les sections
     * de l'application qui l'utilise.
     */
    section?: string;
    // Add other custom properties if needed by AppMenuitem component
}
