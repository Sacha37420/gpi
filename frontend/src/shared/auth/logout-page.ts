import { Component, OnInit } from '@angular/core';
import { AuthService } from './auth.service';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';

@Component({
    selector: 'app-logout-page',
    standalone: true,
    imports: [CommonModule, RouterModule],
    template: `
    <div class="flex items-center justify-center min-h-screen bg-gray-100">
      <div class="p-8 bg-white rounded-lg shadow-xl text-center max-w-md">
        <ng-container *ngIf="isLoggingOut; else loggedOut">
          <!-- Rotateur du socle : il suit la couleur primaire du thème, là où
               "border-blue-500" ne suivait rien. -->
          <div class="ui-spinner mx-auto mb-4" aria-hidden="true"></div>
          <h1 class="text-2xl font-semibold text-gray-800 mb-2">Déconnexion en cours...</h1>
          <p class="text-gray-600">Veuillez patienter pendant que nous fermons votre session en toute sécurité.</p>
        </ng-container>

        <ng-template #loggedOut>
          <div class="text-blue-500 mb-4">
            <i class="pi pi-check-circle" style="font-size: 3rem" aria-hidden="true"></i>
          </div>
          <h1 class="text-2xl font-semibold text-gray-800 mb-2">Vous avez été déconnecté</h1>
          <p class="text-gray-600 mb-6">Votre session a été fermée avec succès. Merci de votre visite.</p>
          
          <!--
            Deux navigations véritables : elles restent des <a>, et portent la
            hiérarchie du socle — une seule action principale (« Se
            reconnecter »), l'autre en second plan. Elles étaient bâties sur
            "bg-blue-600" / "text-blue-600", sans lien avec le thème, et rien ne
            les distinguait l'une de l'autre en niveaux de gris.
            "ui-btn--block" car elles s'empilent sur toute la largeur.
          -->
          <div class="flex flex-col gap-3">
            <a routerLink="/login" class="ui-btn ui-btn--primary ui-btn--block">
              Se reconnecter
            </a>
            <a routerLink="/" class="ui-btn ui-btn--secondary ui-btn--block">
              Retour à l'accueil
            </a>
          </div>
        </ng-template>
      </div>
    </div>
  `,
    styles: []
})
export class LogoutPage implements OnInit {
    isLoggingOut = true;

    constructor(private authService: AuthService) { }

    ngOnInit() {
        // Si l'utilisateur est encore authentifié, on déclenche le flux de déconnexion
        if (this.authService.isAuthenticated()) {
            console.log('LogoutPage: User is authenticated, triggering logout flow.');
            this.authService.logout();
        } else {
            // Sinon, on affiche simplement le message de succès (on vient probablement d'être redirigé par Keycloak après logout)
            console.log('LogoutPage: User is already logged out, displaying confirmation.');
            this.isLoggingOut = false;
        }
    }
}
