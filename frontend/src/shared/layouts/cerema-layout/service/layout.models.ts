import { MenuItem } from 'primeng/api';

export type MenuMode = 'static' | 'overlay' | 'slim' | 'slim-plus' | 'horizontal' | 'reveal' | 'drawer';

export type ColorScheme = 'light' | 'dark' | 'dim';

export interface AppConfig {
    inputStyle: string;
    colorScheme: ColorScheme;
    theme: string;
    ripple: boolean;
    menuMode: MenuMode;
    scale: number;
}

export interface ToolbarItem {
    label?: string;
    icon?: string;
    command?: (event?: any) => void;
    url?: string;
    routerLink?: any[];
    items?: ToolbarItem[];
    visible?: boolean;
    disabled?: boolean;
    separator?: boolean;
    badge?: string;
    badgeClass?: string;
}

export interface ToolbarConfig {
    leftItems?: ToolbarItem[];
    rightItems?: ToolbarItem[];
}

export interface LayoutConfig {
    preset: string;
    primary: string;
    surface: string | null | undefined;
    darkTheme: boolean;
    menuMode: MenuMode;
    layoutTheme: string;
    logoUrl?: string;
    logoAlt?: string;
    miniLogoUrl?: string;
    appName?: string;
    appDescription?: string;
    appVersion?: string;
    showBreadcrumb?: boolean;
    showFooter?: boolean;
    showSearch?: boolean;
    showSettings?: boolean;
    toolbarConfig?: ToolbarConfig;
}

export interface LayoutState {
    staticMenuDesktopInactive: boolean;
    overlayMenuActive: boolean;
    configSidebarVisible: boolean;
    staticMenuMobileActive: boolean;
    menuHoverActive: boolean;
    rightMenuActive: boolean;
    topbarMenuActive: boolean;
    sidebarActive: boolean;
    activeMenuItem: any;
    overlaySubmenuActive: boolean;
    profileSidebarVisible?: boolean;
    userAvatarUrl?: string;
}

export interface MenuChangeEvent {
    key: string;
    routeEvent?: boolean;
}

export interface TabCloseEvent {
    tab: MenuItem;
    index: number;
}
