import { Component, Injectable, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApplicationConfigService } from '@cadriciel/core';
import { Observable, of } from 'rxjs';
import { catchError, map, shareReplay } from 'rxjs/operators';

import { BackendRequestManager } from '../backend-request-manager';
import { messageErreurIa } from './albert-erreurs';

interface AlbertStatut {
  enabled: boolean;
  error?: string;
}

/** État d'Albert pour l'utilisateur, demandé une fois par session de page. */
@Injectable({ providedIn: 'root' })
export class AlbertStatutService {
  private readonly requetes = inject(BackendRequestManager);
  private readonly configuration = inject(ApplicationConfigService);
  private statut$: Observable<AlbertStatut | null> | null = null;

  statut(): Observable<AlbertStatut | null> {
    this.statut$ ??= this.requetes
      .get<AlbertStatut>(this.configuration.getEndpointFor('/v1/albertstatus'))
      .pipe(
        // État inconnu : on n'annonce rien plutôt qu'une panne non établie.
        catchError(() => of(null)),
        shareReplay(1),
      );
    return this.statut$;
  }

  /** À appeler quand la clé de l'utilisateur change. */
  oublier(): void {
    this.statut$ = null;
  }
}

/**
 * Annonce, avant tout clic, que les fonctions d'IA ne peuvent pas répondre. Sans
 * cela, l'utilisateur ne l'apprend qu'après avoir lancé un traitement.
 */
@Component({
  selector: 'app-albert-indisponible',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div *ngIf="message$ | async as message" class="ui-notice ui-notice--warn">
      <i class="pi pi-exclamation-triangle" aria-hidden="true"></i>
      {{ message }}
    </div>
  `,
})
export class AlbertIndisponibleComponent {
  readonly message$ = inject(AlbertStatutService).statut().pipe(
    map(statut => {
      if (!statut) return null;
      if (statut.error) return messageErreurIa(statut.error);
      return statut.enabled ? null : messageErreurIa('ALBERT_DISABLED');
    }),
  );
}
