import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { UserService } from '@cadriciel/core';
import { RolesService, RoleRow, UserRoles } from '../../../services/roles_service';

/**
 * Gestion des rôles de tous les utilisateurs (réservée aux administrateurs).
 *
 * Les rôles sont **cumulables** : chaque case cochée est un rôle attribué, et
 * les droits sont l'union de ce qu'ils accordent. Chaque changement est envoyé
 * immédiatement, et la ligne est remise à l'état renvoyé par le serveur —
 * jamais à l'état qu'on croyait avoir posé : c'est la seule façon de voir un
 * refus (retrait du dernier administrateur, rôle inconnu) plutôt que de
 * l'afficher comme un succès.
 *
 * La page ne protège rien par elle-même : les endpoints qu'elle appelle sont
 * refusés à qui ne porte pas le rôle ADMIN, et la route porte un RoleGuard.
 */
@Component({
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './roles_manage.component.html',
    styleUrls: ['./roles_manage.component.scss'],
})
export class RolesManageComponent implements OnInit {
    private rolesService = inject(RolesService);
    private userService = inject(UserService);

    roles: RoleRow[] = [];
    users: UserRoles[] = [];

    chargement = true;
    /** Erreur de chargement de la page (droits, réseau). */
    erreurGlobale: string | null = null;
    /** Erreur par utilisateur, affichée sur sa ligne. */
    erreurs: Record<number, string> = {};
    /** Utilisateur en cours d'enregistrement (ses cases sont désactivées). */
    enCours: number | null = null;
    /** Dernière modification réussie, pour l'accusé de réception visuel. */
    confirme: number | null = null;

    /** Filtre de recherche sur l'email. */
    filtre = '';

    ngOnInit() {
        this.charger();
    }

    private charger() {
        this.chargement = true;
        this.erreurGlobale = null;
        forkJoin({
            roles: this.rolesService.getRoles(),
            users: this.rolesService.getUsers(),
        }).subscribe({
            next: ({ roles, users }) => {
                this.roles = roles;
                this.users = users;
                this.chargement = false;
            },
            error: (err) => {
                this.chargement = false;
                this.erreurGlobale = this.messageDErreur(
                    err,
                    "Impossible de charger les rôles. Cette page est réservée aux administrateurs."
                );
            },
        });
    }

    /** Email de l'utilisateur connecté, pour signaler sa propre ligne. */
    get emailCourant(): string | null {
        const user = this.userService.currentUser() as { email?: string } | null;
        return user?.email ?? null;
    }

    estMoi(user: UserRoles): boolean {
        return !!this.emailCourant && user.email === this.emailCourant;
    }

    get usersFiltres(): UserRoles[] {
        const terme = this.filtre.trim().toLowerCase();
        if (!terme) return this.users;
        return this.users.filter(u => u.email.toLowerCase().includes(terme));
    }

    /** Nombre d'administrateurs, affiché pour rendre lisible le garde-fou. */
    get nombreAdmins(): number {
        return this.users.filter(u => u.roles.includes('ADMIN')).length;
    }

    estCoche(user: UserRoles, roleName: string): boolean {
        return user.roles.includes(roleName);
    }

    basculer(user: UserRoles, roleName: string, event: Event) {
        const coche = (event.target as HTMLInputElement).checked;
        const cible = coche
            ? [...user.roles, roleName]
            : user.roles.filter(r => r !== roleName);

        // Se retirer soi-même l'administration est légitime (passer la main),
        // mais c'est irréversible depuis cette page : on le fait confirmer.
        //
        // On ne rejoue pas ici la règle du « dernier administrateur » : elle vit
        // dans le backend, et la dupliquer côté écran est exactement ce qui a
        // produit la divergence que ce chantier corrige. Le message dit donc ce
        // qui peut arriver, sans le préjuger.
        if (!coche && roleName === 'ADMIN' && this.estMoi(user)) {
            const ok = window.confirm(
                "Vous êtes sur le point de retirer votre propre rôle ADMIN.\n"
                + "Si un autre compte est administrateur, vous perdrez l'accès à cette page "
                + "dès le rechargement ; si vous êtes le dernier, l'opération sera refusée."
                + "\n\nContinuer ?"
            );
            if (!ok) {
                this.rafraichirAffichage();
                return;
            }
        }

        this.erreurs = { ...this.erreurs };
        delete this.erreurs[user.id];
        this.enCours = user.id;
        this.confirme = null;

        this.rolesService.setUserRoles(user.id, cible).subscribe({
            next: (maj) => {
                // On reprend les rôles renvoyés par le serveur, pas ceux qu'on
                // a demandés : c'est l'état réel qui doit s'afficher.
                user.roles = maj?.roles ?? cible;
                this.enCours = null;
                this.confirme = user.id;
                this.rafraichirAffichage();
            },
            error: (err) => {
                this.enCours = null;
                this.erreurs = {
                    ...this.erreurs,
                    [user.id]: this.messageDErreur(err, "Échec de la mise à jour des rôles."),
                };
                // La case doit revenir à l'état réel : on force le rendu, sans
                // quoi elle resterait sur la valeur refusée.
                this.rafraichirAffichage();
            },
        });
    }

    /**
     * Force *ngFor à reconstruire les lignes.
     *
     * Une case à cocher modifiée par l'utilisateur puis refusée par le serveur
     * garde son état visuel : la valeur liée n'ayant pas changé, Angular ne
     * réécrit pas la propriété DOM. Changer l'identité du tableau la réécrit.
     */
    private rafraichirAffichage() {
        this.users = [...this.users];
    }

    private messageDErreur(err: any, defaut: string): string {
        const corps = err?.error;
        if (typeof corps === 'string' && corps.trim()) return corps;
        if (corps?.error) return corps.error;
        if (err?.status === 403) return "Accès refusé : droits administrateur requis.";
        if (err?.status === 401) return "Session expirée : reconnectez-vous.";
        return defaut;
    }

    recharger() {
        this.charger();
    }
}
