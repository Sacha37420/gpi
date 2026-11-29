import {
    Directive,
    Input,
    TemplateRef,
    ViewContainerRef,
    OnInit,
    effect,
    inject
} from '@angular/core';
import { UserService } from '@cadriciel/core';
import { Policy } from './policy';

/**
 * PolicyDirective - Structural directive for conditional rendering based on policies
 *
 * Usage:
 * ```html
 * <!-- With a Policy object -->
 * <app-admin-panel *policy="adminPolicy"></app-admin-panel>
 *
 * <!-- With else template -->
 * <app-admin-panel *policy="adminPolicy; else noAccess"></app-admin-panel>
 * <ng-template #noAccess>
 *     <p>You don't have access to this section.</p>
 * </ng-template>
 * ```
 */
@Directive({
    selector: '[policy]',
    standalone: true
})
export class PolicyDirective implements OnInit {
    private templateRef = inject(TemplateRef<any>);
    private viewContainer = inject(ViewContainerRef);
    private userService = inject(UserService);

    private _policy: Policy | null = null;
    private elseTemplateRef: TemplateRef<any> | null = null;
    private hasView = false;
    private isElseView = false;

    constructor() {
        // Les rôles n'arrivent qu'avec la réponse de /api/user, après
        // l'initialisation de la directive. Sans ce suivi du signal, un élément
        // évalué trop tôt resterait figé dans son état de départ — masqué pour
        // un utilisateur qui y a pourtant droit.
        effect(() => {
            this.userService.currentUser();
            this.updateView();
        });
    }

    @Input()
    set policy(value: Policy) {
        this._policy = value;
        this.updateView();
    }

    @Input()
    set policyElse(templateRef: TemplateRef<any> | null) {
        this.elseTemplateRef = templateRef;
        this.updateView();
    }

    ngOnInit() {
        this.updateView();
    }

    private updateView() {
        if (!this._policy) {
            this.showView();
            return;
        }

        const user = this.getCurrentUser();
        const shouldShow = this._policy.evaluate(user);

        if (shouldShow) {
            this.showView();
        } else {
            this.showElseView();
        }
    }

    private getCurrentUser(): any {
        try {
            // currentUser is a Signal, call it as a function
            const currentUser = this.userService.currentUser();
            if (!currentUser) return null;
            // Map roleActifList to roles for Policy compatibility
            return {
                ...currentUser,
                roles: currentUser.roleActifList || []
            };
        } catch {
            return null;
        }
    }

    private showView() {
        if (!this.hasView || this.isElseView) {
            this.viewContainer.clear();
            this.viewContainer.createEmbeddedView(this.templateRef);
            this.hasView = true;
            this.isElseView = false;
        }
    }

    private showElseView() {
        if (this.hasView && !this.isElseView) {
            this.viewContainer.clear();
            this.hasView = false;
        }

        if (this.elseTemplateRef && !this.isElseView) {
            this.viewContainer.createEmbeddedView(this.elseTemplateRef);
            this.isElseView = true;
            this.hasView = true;
        } else if (!this.elseTemplateRef && this.hasView) {
            this.viewContainer.clear();
            this.hasView = false;
        }
    }
}

/**
 * HasRolesDirective - Shorthand directive for role-based access
 *
 * Usage:
 * ```html
 * <!-- Single role -->
 * <button *hasRoles="'admin'">Delete</button>
 *
 * <!-- Multiple roles (OR) -->
 * <button *hasRoles="['admin', 'manager']">Edit</button>
 *
 * <!-- Multiple roles (AND) -->
 * <button *hasRoles="['admin', 'verified']; operator: 'AND'">Super Action</button>
 *
 * <!-- With else -->
 * <button *hasRoles="'admin'; else noPermission">Delete</button>
 * <ng-template #noPermission>
 *     <button disabled>Delete (no permission)</button>
 * </ng-template>
 * ```
 */
@Directive({
    selector: '[hasRoles]',
    standalone: true
})
export class HasRolesDirective implements OnInit {
    private templateRef = inject(TemplateRef<any>);
    private viewContainer = inject(ViewContainerRef);
    private userService = inject(UserService);

    private roles: string[] = [];
    private operator: 'OR' | 'AND' = 'OR';
    private elseTemplateRef: TemplateRef<any> | null = null;
    private hasView = false;
    private isElseView = false;

    constructor() {
        // Même raison que pour PolicyDirective : les rôles arrivent après
        // l'initialisation, la vue doit se réévaluer quand ils changent.
        effect(() => {
            this.userService.currentUser();
            this.updateView();
        });
    }

    @Input()
    set hasRoles(roles: string | string[]) {
        this.roles = Array.isArray(roles) ? roles : [roles];
        this.updateView();
    }

    @Input()
    set hasRolesOperator(operator: 'OR' | 'AND') {
        this.operator = operator;
        this.updateView();
    }

    @Input()
    set hasRolesElse(templateRef: TemplateRef<any> | null) {
        this.elseTemplateRef = templateRef;
        this.updateView();
    }

    ngOnInit() {
        this.updateView();
    }

    private updateView() {
        const userRoles = this.getUserRoles();
        let shouldShow = false;

        if (this.roles.length === 0) {
            shouldShow = true;
        } else if (this.operator === 'AND') {
            shouldShow = this.roles.every(role => userRoles.includes(role));
        } else {
            shouldShow = this.roles.some(role => userRoles.includes(role));
        }

        if (shouldShow) {
            this.showView();
        } else {
            this.showElseView();
        }
    }

    private getUserRoles(): string[] {
        try {
            // currentUser is a Signal, call it as a function
            return this.userService.currentUser()?.roleActifList || [];
        } catch {
            return [];
        }
    }

    private showView() {
        if (!this.hasView || this.isElseView) {
            this.viewContainer.clear();
            this.viewContainer.createEmbeddedView(this.templateRef);
            this.hasView = true;
            this.isElseView = false;
        }
    }

    private showElseView() {
        if (this.hasView && !this.isElseView) {
            this.viewContainer.clear();
            this.hasView = false;
        }

        if (this.elseTemplateRef && !this.isElseView) {
            this.viewContainer.createEmbeddedView(this.elseTemplateRef);
            this.isElseView = true;
            this.hasView = true;
        } else if (!this.elseTemplateRef && this.hasView) {
            this.viewContainer.clear();
            this.hasView = false;
        }
    }
}
