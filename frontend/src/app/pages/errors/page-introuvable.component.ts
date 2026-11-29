import { Component, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

/**
 * Page affichée pour une adresse inconnue. Elle remplace le renvoi vers l'accueil :
 * l'utilisateur voit quelle adresse a échoué au lieu de se retrouver ailleurs sans
 * explication.
 */
@Component({
  selector: 'app-page-introuvable',
  standalone: true,
  imports: [RouterLink],
  template: `
    <div class="ui-page ui-page--reading">
      <header class="ui-page__header">
        <div class="ui-page__heading">
          <h1 class="ui-page__title">Page introuvable</h1>
          <p class="ui-page__subtitle">Cette adresse ne correspond à aucune page de l'application.</p>
        </div>
      </header>

      <p class="text-muted-color">Adresse demandée : <code>{{ adresse }}</code></p>

      <div class="ui-actions ui-actions--start">
        <a class="ui-btn ui-btn--primary" routerLink="/app">Ouvrir l'application</a>
        <a class="ui-btn ui-btn--secondary" routerLink="/home">Retour à l'accueil</a>
      </div>
    </div>
  `,
})
export class PageIntrouvableComponent {
  readonly adresse = inject(Router).url;
}
