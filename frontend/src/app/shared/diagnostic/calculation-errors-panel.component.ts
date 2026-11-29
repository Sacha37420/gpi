import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

import { BatService } from '../../services/bat_service';
import { CalculationErrorsExplanation } from '../../models/diagnostic.model';
import { resumerConsommation } from '../albert/albert-consommation';
import { messageErreurIa } from '../albert/albert-erreurs';
import { AlbertIndisponibleComponent } from '../albert/albert-indisponible.component';

/**
 * Panneau « expliquer pourquoi ce bâtiment ne calcule pas ».
 *
 * Il ne recalcule rien et n'écrit rien : il reprend le rapport de
 * `/v1/calculationerrors` et le rend lisible — un résumé, puis les champs à
 * renseigner, **ordonnés de celui qui débloque le plus d'éléments à celui qui
 * en débloque le moins**.
 *
 * Deux choses que l'affichage doit respecter :
 *
 * 1. **`appel_effectue` à faux n'est pas un échec** : il signifie qu'il n'y
 *    avait rien à expliquer, ou aucun champ sur lequel agir. Une panne répond
 *    en 5xx et s'affiche en rouge ; confondre les deux ferait croire que tout
 *    va bien.
 * 2. **Aucune valeur n'est proposée**, jamais, même en exemple : le champ
 *    décrit un bâtiment réel que le modèle ne connaît pas. S'il en suggérait
 *    une, la vérification l'aurait écartée et elle apparaîtrait dans les
 *    `rejets` — d'où l'intérêt de les montrer.
 *
 * `bloque` est la liste des éléments que le champ débloque **d'après les
 * formules du kind**, pas d'après le modèle : nous connaissons la relation, il
 * n'y a aucune raison de relayer la version citée.
 */
@Component({
  standalone: true,
  selector: 'app-calculation-errors-panel',
  imports: [CommonModule, AlbertIndisponibleComponent],
  template: `
    <div class="diag-panel">
      <app-albert-indisponible></app-albert-indisponible>
      <!-- Cette action déclenche un appel facturé : elle doit se voir comme
           une commande, pas comme du texte. Le bouton ne portait aucune classe
           et rendait donc un bouton natif nu. -->
      <div class="ui-actions ui-actions--start">
        <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                (click)="expliquer()"
                [attr.aria-busy]="enCours"
                [disabled]="enCours || groupId < 0 || batId < 0">
          Expliquer les erreurs de calcul
        </button>
        <span class="diag-cout" *ngIf="cout">{{ cout }}</span>
      </div>

      <div class="diag-erreur" *ngIf="erreurAppel">{{ erreurAppel }}</div>

      <ng-container *ngIf="explication as e">
        <p class="diag-neutre" *ngIf="!e.appel_effectue">
          Rien à expliquer pour ce bâtiment{{ e.erreur ? ' (' + e.erreur + ')' : '' }}.
        </p>

        <ng-container *ngIf="e.appel_effectue">
          <p class="diag-resume" *ngIf="e.resume">{{ e.resume }}</p>

          <ol class="diag-actions-liste" *ngIf="e.actions.length">
            <li *ngFor="let action of e.actions">
              <span class="diag-champ">{{ action.champ }}</span>
              <span class="diag-debloque" *ngIf="action.bloque_total">
                débloque {{ action.bloque_total }} élément(s)
              </span>
              <p class="diag-pourquoi">{{ action.pourquoi }}</p>
              <p class="diag-bloque" *ngIf="action.bloque.length">
                {{ action.bloque.join(', ') }}
              </p>
            </li>
          </ol>

          <p class="diag-neutre" *ngIf="sansAction.length">
            Champs en cause pour lesquels aucune action n'a été retenue :
            {{ sansAction.join(', ') }}.
          </p>

          <ul class="diag-avertissements" *ngIf="e.avertissements.length">
            <li *ngFor="let w of e.avertissements">{{ w }}</li>
          </ul>

          <details class="diag-rejets" *ngIf="e.rejets.length">
            <summary>{{ e.rejets.length }} élément(s) écarté(s) par la vérification</summary>
            <ul>
              <li *ngFor="let r of e.rejets"><em>{{ r.quoi }}</em> — {{ r.motif }}</li>
            </ul>
          </details>
        </ng-container>
      </ng-container>
    </div>
  `,
  styles: [`
    .diag-panel { border: 1px solid #d8dde3; border-radius: 6px; padding: 12px; margin: 12px 0; }
    /* La barre d'actions vient du socle (\`.ui-actions\`) : \`.diag-actions\`
       disposait le conteneur mais ne stylait jamais le bouton. */
    .diag-cout { font-size: 11px; color: #5b6770; }
    .diag-erreur { margin-top: 8px; color: #b02020; font-size: 13px; }
    .diag-neutre { margin: 8px 0 0; font-size: 13px; color: #5b6770; }
    .diag-resume { margin: 10px 0 8px; font-size: 14px; }
    .diag-actions-liste { margin: 8px 0 0; padding-left: 20px; }
    .diag-actions-liste li { margin-bottom: 10px; }
    .diag-champ { font-weight: 600; font-size: 13px; }
    .diag-debloque {
      margin-left: 8px; font-size: 11px; color: #155724;
      background: #d4edda; border-radius: 10px; padding: 1px 8px;
    }
    .diag-pourquoi { margin: 3px 0; font-size: 13px; }
    .diag-bloque { margin: 0; font-size: 11px; color: #5b6770; }
    .diag-avertissements { margin: 8px 0 0; padding-left: 18px; font-size: 12px; color: #8a6d00; }
    .diag-rejets { margin-top: 8px; font-size: 12px; color: #5b6770; }
    .diag-rejets summary { cursor: pointer; }
  `]
})
export class CalculationErrorsPanelComponent {

  @Input() groupId = -1;
  @Input() batId = -1;
  /** -1 : tous les kinds du bâtiment. */
  @Input() kindId = -1;

  enCours = false;
  erreurAppel = '';
  explication: CalculationErrorsExplanation['explication'] | null = null;
  cout = '';

  constructor(private batService: BatService) {}

  expliquer() {
    if (this.enCours || this.groupId < 0 || this.batId < 0) return;
    this.enCours = true;
    this.erreurAppel = '';
    this.explication = null;
    this.cout = '';

    this.batService.explainCalculationErrors(this.groupId, this.batId, this.kindId).subscribe({
      next: (reponse) => {
        this.enCours = false;
        this.explication = reponse.explication;
        this.cout = resumerConsommation(reponse.usage);
      },
      error: (err) => {
        this.enCours = false;
        this.erreurAppel = messageErreurIa(err, "L'explication n'a pas pu être obtenue.");
      }
    });
  }

  /** Champs en cause qu'aucune action ne couvre. Un constat, pas un échec. */
  get sansAction(): string[] {
    return this.explication?.decomptes?.champs_sans_action ?? [];
  }
}
