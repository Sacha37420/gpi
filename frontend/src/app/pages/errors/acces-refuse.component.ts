import { Component, inject } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

/**
 * Page affichée quand un rôle manque pour ouvrir une page, ou quand le profil
 * n'a pas pu être chargé. Elle remplace le renvoi muet vers l'accueil, qui ne
 * permettait pas de distinguer un refus d'un lien cassé.
 */
@Component({
  selector: 'app-acces-refuse',
  standalone: true,
  imports: [RouterLink],
  template: `
    <div class="ui-page ui-page--reading">
      <header class="ui-page__header">
        <div class="ui-page__heading">
          <h1 class="ui-page__title">
            {{ profilIndisponible ? 'Profil indisponible' : 'Accès refusé' }}
          </h1>
        </div>
      </header>

      @if (profilIndisponible) {
        <div class="ui-notice ui-notice--danger">
          <i class="pi pi-times-circle" aria-hidden="true"></i>
          Vos droits n'ont pas pu être vérifiés, car votre profil n'a pas été chargé.
          Rechargez la page ; si le problème persiste, le service est peut-être indisponible.
        </div>
      } @else {
        <div class="ui-notice ui-notice--warn">
          <i class="pi pi-lock" aria-hidden="true"></i>
          Votre compte n'a pas le rôle nécessaire pour ouvrir cette page.
          Un administrateur peut vous l'attribuer depuis « Gestion des rôles ».
        </div>
      }

      @if (page) {
        <p class="text-muted-color">Page demandée : <code>{{ page }}</code></p>
      }

      <div class="ui-actions ui-actions--start">
        @if (page && profilIndisponible) {
          <a class="ui-btn ui-btn--primary" [href]="page">Réessayer</a>
        }
        <a class="ui-btn ui-btn--secondary" routerLink="/home">Retour à l'accueil</a>
      </div>
    </div>
  `,
})
export class AccesRefuseComponent {
  private readonly route = inject(ActivatedRoute);

  /** Adresse interne demandée ; toute autre valeur est ignorée, car elle vient de l'URL. */
  readonly page: string | null = this.lirePage();
  readonly profilIndisponible = this.route.snapshot.queryParamMap.get('raison') === 'profil';

  private lirePage(): string | null {
    const page = this.route.snapshot.queryParamMap.get('page');
    return page && page.startsWith('/') && !page.startsWith('//') ? page : null;
  }
}
