import { Component, ElementRef, ViewChild, inject, effect } from '@angular/core';
import type { MenuItem } from 'primeng/api';
import { RouterModule } from '@angular/router';
import { CommonModule } from '@angular/common';
import { StyleClassModule } from 'primeng/styleclass';
import { LayoutService } from '../service/layout.service';
import { Ripple } from 'primeng/ripple';
import { InputText } from 'primeng/inputtext';
import { ButtonModule } from 'primeng/button';
import { IconField } from 'primeng/iconfield';
import { InputIcon } from 'primeng/inputicon';
import { FormsModule } from '@angular/forms';
import { UserService, ApplicationConfigService } from '@cadriciel/core';
import { ToolbarItem } from '../service/layout.models';
import { AuthService } from '@shared/auth/auth.service';

@Component({
    selector: '[app-topbar]',
    standalone: true,
    imports: [RouterModule, CommonModule, StyleClassModule, FormsModule, Ripple, InputText, ButtonModule, IconField, InputIcon],
    template: `
        <div class="layout-topbar">
            <a class="app-logo" [routerLink]="$any(configService).authenticatedHomePath">
                <div class="logo-wrapper">
                    <img [src]="layoutService.layoutConfig().logoUrl" [alt]="layoutService.layoutConfig().logoAlt || 'Logo'" class="app-logo-img" />
                    <span class="app-version" *ngIf="layoutService.layoutConfig().appVersion">v{{ layoutService.layoutConfig().appVersion }}</span>
                </div>
                <div class="app-title-wrapper">
                    <span class="app-name">{{ layoutService.layoutConfig().appName || 'Cadriciel' }}</span>
                </div>
            </a>

            <!--
                "p-link" était une classe PrimeNG v16, retirée depuis : elle ne
                rendait plus rien. Et le bouton n'enveloppait qu'un <span> vide
                (les deux barres du hamburger sont dessinées par ::before /
                ::after) : il n'avait donc AUCUN nom accessible — un lecteur
                d'écran annonçait « bouton », sans plus. D'où l'"aria-label", et
                l'"aria-expanded" qui dit si le menu est déployé.
                NB : pas d'accent grave dans ce commentaire — il est à
                l'intérieur du littéral de gabarit, et le fermerait.
            -->
            <button
                #menubutton
                class="topbar-menubutton"
                type="button"
                aria-label="Afficher ou masquer le menu"
                [attr.aria-expanded]="layoutService.isSidebarActive()"
                (click)="onMenuButtonClick()"
            >
                <span aria-hidden="true"></span>
            </button>

            <ul class="topbar-menu">
                <li *ngFor="let item of tabs; let i = index">
                    <a
                        [routerLink]="item.routerLink"
                        routerLinkActive="active-route"
                        [routerLinkActiveOptions]="item.routerLinkActiveOptions || { paths: 'exact', queryParams: 'ignored', fragment: 'ignored', matrixParams: 'ignored' }"
                        [fragment]="item.fragment"
                        [queryParamsHandling]="item.queryParamsHandling"
                        [preserveFragment]="item.preserveFragment!"
                        [skipLocationChange]="item.skipLocationChange!"
                        [replaceUrl]="item.replaceUrl!"
                        [state]="item.state"
                        [queryParams]="item.queryParams"
                    >
                        <span>{{ item.label }}</span>
                    </a>
                    <!--
                        La fermeture d'onglet était un <i (click)> : pas de rôle,
                        pas de tabulation, pas de nom accessible — donc
                        inatteignable au clavier. C'est un vrai <button>, nommé
                        avec le libellé de l'onglet qu'il ferme.
                    -->
                    <button
                        type="button"
                        class="ui-btn ui-btn--icon topbar-tab-close"
                        [attr.aria-label]="closeTabLabel(item)"
                        (click)="removeTab($event, item, i)"
                    >
                        <i class="pi pi-times" aria-hidden="true"></i>
                    </button>
                </li>
            </ul>

            <div class="topbar-actions">
                <!-- Les deux commandes ci-dessous sont des <p-button> à icône
                     seule : elles restent telles quelles (coupées par
                     showSettings / showSearch), mais reçoivent le nom
                     accessible qui leur manquait. -->
                <p-button *ngIf="layoutService.layoutConfig().showSettings !== false" icon="pi pi-palette" ariaLabel="Ouvrir les réglages d'affichage" rounded (onClick)="layoutService.showConfigSidebar()"></p-button>
                <div *ngIf="layoutService.layoutConfig().showSearch !== false" class="topbar-search" [ngClass]="{ 'topbar-search-active': searchActive }">
                    <!-- "aria-label" et non l'entrée "ariaLabel" : ici c'est la
                         DIRECTIVE pButton, qui ne l'expose pas — l'attribut HTML
                         se pose en revanche directement sur le <button>. -->
                    <button pButton [rounded]="true" severity="secondary" type="button" icon="pi pi-search" aria-label="Rechercher" (click)="activateSearch()"></button>

                    <div class="search-input-wrapper">
                        <p-icon-field>
                            <input #searchinput type="text" pInputText placeholder="Search" (blur)="deactivateSearch()" (keydown.escape)="deactivateSearch()" />
                            <p-inputicon class="pi pi-search" />
                        </p-icon-field>
                    </div>
                </div>

                <div class="topbar-profile">
                    <button class="topbar-profile-button" type="button" pStyleClass="@next" enterFromClass="hidden" enterActiveClass="animate-scalein" leaveToClass="hidden" leaveActiveClass="animate-fadeout" [hideOnOutsideClick]="true">
                        @if (layoutService.layoutState().userAvatarUrl) {
                            <img alt="avatar" [src]="layoutService.layoutState().userAvatarUrl" />
                        } @else {
                            <div class="flex items-center justify-center w-8 h-8 rounded-full bg-primary text-primary-contrast font-bold text-sm shrink-0 mr-2">
                                {{ userInitials }}
                            </div>
                        }

                        <span class="profile-details" *ngIf="currentUserSignal() as user">
                            <span class="profile-name">{{ user.prenom }} {{ user.nom }}</span>
                            <span class="profile-job">{{ formatRoles(user.roleActifList) }}</span>
                        </span>
                        <i class="pi pi-angle-down" aria-hidden="true"></i>
                    </button>
                    <ul class="list-none p-4 m-0 rounded-border shadow hidden absolute bg-surface-0 dark:bg-surface-900 origin-top w-full sm:w-48 mt-2 right-0 top-auto">
                        <li *ngFor="let item of profileMenuItems">
                            <a pRipple
                               class="flex p-2 rounded-border items-center hover:bg-emphasis transition-colors duration-150 cursor-pointer"
                               [routerLink]="item.routerLink"
                               (click)="onToolbarItemClick(item)">
                                <i [class]="item.icon + ' !mr-4'"></i>
                                <span class="hidden sm:inline">{{ item.label }}</span>
                            </a>
                        </li>
                    </ul>
                </div>
            </div>
        </div>
    `,
    // `_topbar.scss` pose `.topbar-menu > li i { display: none }` et ne la
    // révèle qu'au survol de l'onglet : la fermeture était donc invisible — et
    // le restait pour un utilisateur au clavier, qui n'a pas de survol. Comme
    // la commande est maintenant un <button>, la masquer la rendrait
    // focalisable mais vide ; on la laisse donc affichée.
    // La règle est neutralisée ICI, et non à sa source : cerema-layout est
    // répliqué d'un projet à l'autre (cf frontend/CONVENTIONS.md).
    styles: [
        `
            .topbar-menu > li > .topbar-tab-close,
            .topbar-menu > li > .topbar-tab-close > .pi {
                display: inline-flex;
            }
        `
    ],
    host: {
        class: 'layout-topbar'
    }
})
export class AppTopbar {
    menu: MenuItem[] = [];

    @ViewChild('searchinput') searchInput!: ElementRef;

    @ViewChild('menubutton') menuButton!: ElementRef;

    searchActive: boolean = false;

    layoutService = inject(LayoutService);
    userService = inject(UserService);
    configService = inject(ApplicationConfigService);
    authService = inject(AuthService);

    constructor() {
        effect(() => {
            console.log('AppTopbar: layoutConfig appName:', this.layoutService.layoutConfig().appName);
            console.log('AppTopbar: layoutConfig logoUrl:', this.layoutService.layoutConfig().logoUrl);
            console.log('AppTopbar: layoutConfig full:', this.layoutService.layoutConfig());
        });
    }

    // Expose the signal directly for the template
    currentUserSignal = this.userService.currentUser;

    formatRoles(roles: string[] | undefined): string {
        if (!roles || roles.length === 0) return 'Utilisateur';
        return roles.join(', ');
    }

    get userInitials(): string {
        const user = this.currentUserSignal();
        if (!user) return 'CK';
        const fp = user.prenom ? user.prenom.charAt(0).toUpperCase() : '';
        const fn = user.nom ? user.nom.charAt(0).toUpperCase() : '';
        return `${fp}${fn}`;
    }

    onMenuButtonClick() {
        this.layoutService.onMenuToggle();
    }

    activateSearch() {
        this.searchActive = true;
        setTimeout(() => {
            this.searchInput.nativeElement.focus();
        }, 100);
    }

    deactivateSearch() {
        this.searchActive = false;
    }

    /**
     * Nom accessible du bouton de fermeture d'un onglet.
     *
     * Composé en TypeScript et non dans le gabarit : l'apostrophe de
     * « l'onglet » devrait y être échappée deux fois (littéral de gabarit TS,
     * puis chaîne d'expression Angular), ce qui est exactement le genre de
     * détail qui casse sans bruit.
     */
    closeTabLabel(item: MenuItem): string {
        return item.label ? `Fermer l'onglet ${item.label}` : "Fermer l'onglet";
    }

    removeTab(event: any, item: MenuItem, index: number) {
        this.layoutService.onTabClose(item, index);
        event.preventDefault();
    }

    get layoutTheme(): string | undefined {
        return this.layoutService.layoutConfig().layoutTheme;
    }
    set layoutTheme(value: string) {
        this.layoutService.layoutConfig.update((state) => ({ ...state, layoutTheme: value }));
    }

    get logo(): string {
        const basePath = 'layout/logo-';
        const logo = this.layoutService.isDarkTheme() || this.layoutService.layoutConfig().layoutTheme === 'primaryColor' ? 'light.svg' : 'dark.svg';
        return basePath + logo;
    }

    get tabs(): MenuItem[] {
        return this.layoutService.tabs;
    }

    get profileMenuItems(): ToolbarItem[] {
        const rightItems = this.layoutService.layoutConfig().toolbarConfig?.rightItems || [];
        // Get sub-items from the first rightItem (profile dropdown)
        return rightItems[0]?.items || [];
    }

    onToolbarItemClick(item: ToolbarItem) {
        if (item.command) {
            item.command();
        } else if (item.label === 'Logout') {
            this.authService.logout();
        }
    }

    onConfigButtonClick() {
        this.layoutService.showConfigSidebar();
    }

    toggleConfigSidebar() {
        let layoutState = this.layoutService.layoutState();

        if (this.layoutService.isSidebarActive()) {
            layoutState.overlayMenuActive = false;
            layoutState.overlaySubmenuActive = false;
            layoutState.staticMenuMobileActive = false;
            layoutState.menuHoverActive = false;
            layoutState.configSidebarVisible = false;
        }
        layoutState.configSidebarVisible = !layoutState.configSidebarVisible;
        this.layoutService.layoutState.set(layoutState);
    }
}

