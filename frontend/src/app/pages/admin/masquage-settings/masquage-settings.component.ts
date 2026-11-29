import { Component, Input, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupService } from '../../../services/group_service';
import { ValueMasquage } from '../../../services/bat_service';

/**
 * Paramétrage du masquage des champs du formulaire par **origine** de leur
 * valeur, à placer sous les autres réglages du groupe
 * (cf. group-template-editor.component.html) : c'est la page où un groupe se
 * paramètre un par un, sélecteur de groupe à l'appui.
 *
 * À quoi ça sert : une étude pré-remplit le parc depuis des fiches, puis
 * mobilise des agents pour compléter. Ces agents ne doivent voir que ce qui
 * reste à remplir, sans quoi ils relisent des centaines de champs déjà connus.
 *
 * Trois états par origine, et le choix entre les deux derniers est le vrai :
 *
 * - **visible** : conduite d'aujourd'hui ;
 * - **lecture seule** : la valeur et sa citation s'affichent, mais ne se
 *   modifient pas — c'est l'état utile pour une valeur lue par l'IA, qu'un
 *   agent doit pouvoir contester sans pouvoir l'écraser par distraction ;
 * - **caché** : le champ disparaît du formulaire et du formulaire hors ligne.
 *
 * **Deux règles ne se règlent pas**, et le serveur les tient : un champ vide
 * est toujours visible (c'est celui qu'un agent doit remplir), et les valeurs
 * d'origine inconnue ont leur propre ligne — ce sont toutes celles écrites
 * avant que les portes de saisie ne déclarent leur origine, et elles ne seront
 * pas réattribuées après coup.
 */
@Component({
  standalone: true,
  selector: 'app-masquage-settings',
  imports: [CommonModule, FormsModule],
  template: `
    <section class="msq">
      <header class="msq-entete">
        <h3>Masquage des champs déjà renseignés</h3>
        <div class="msq-actions">
          <button type="button" (click)="enregistrer()" [disabled]="enregistrement || groupId < 0">
            {{ enregistrement ? 'Enregistrement…' : 'Enregistrer' }}
          </button>
          <button type="button" (click)="revenirAuDefaut()">Tout afficher</button>
          <span class="msq-ok" *ngIf="succes">Enregistré</span>
          <span class="msq-ko" *ngIf="erreur">{{ erreur }}</span>
        </div>
      </header>

      <p class="msq-aide">
        Pour chaque origine de valeur, ce que le formulaire de saisie fait d'un
        champ <strong>déjà rempli</strong>. Un champ vide reste toujours
        visible : c'est celui qui reste à remplir. Un bouton du formulaire
        permet toujours de tout réafficher — masquer n'est pas supprimer.
      </p>

      <ul class="msq-details" *ngIf="details.length">
        <li *ngFor="let d of details">{{ d }}</li>
      </ul>
      <ul class="msq-avertissements" *ngIf="avertissements.length">
        <li *ngFor="let a of avertissements">{{ a }}</li>
      </ul>

      <table class="msq-table">
        <thead>
          <tr>
            <th>Origine de la valeur</th>
            <th *ngFor="let etat of etats">{{ libelleEtat(etat) }}</th>
          </tr>
        </thead>
        <tbody>
          <tr *ngFor="let origine of origines">
            <td>
              <strong>{{ libelleOrigine(origine) }}</strong>
              <div class="msq-exemple">{{ exempleOrigine(origine) }}</div>
            </td>
            <td *ngFor="let etat of etats" class="msq-choix">
              <input type="radio" [name]="'masquage_' + origine"
                     [checked]="reglage[origine] === etat"
                     (change)="choisir(origine, etat)">
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  `,
  styles: [`
    .msq { border-top: 2px solid #d8dde3; margin-top: 24px; padding-top: 16px; }
    .msq-entete { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    .msq-entete h3 { margin: 0; font-size: 16px; }
    .msq-actions { display: flex; gap: 8px; align-items: center; }
    .msq-ok { color: #1e7b34; font-size: 12px; }
    .msq-ko { color: #b02020; font-size: 12px; }
    .msq-aide { font-size: 12px; color: #5b6770; margin: 8px 0; }
    .msq-details { margin: 8px 0; padding-left: 18px; color: #b02020; font-size: 12px; }
    .msq-avertissements { margin: 8px 0; padding-left: 18px; color: #8a6d00; font-size: 12px; }
    .msq-table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 8px 0; }
    .msq-table th, .msq-table td { border: 1px solid #eceff2; padding: 6px; text-align: left; }
    .msq-table th + th, .msq-choix { text-align: center; width: 110px; }
    .msq-exemple { color: #8a8f94; font-size: 11px; margin-top: 2px; }
  `]
})
export class MasquageSettingsComponent implements OnChanges {

  /** Groupe dont on paramètre le masquage. -1 : rien à charger. */
  @Input() groupId = -1;

  /**
   * Vocabulaire **rendu par le serveur**, et non recopié ici : les origines
   * suivront les portes d'écriture, et une liste figée côté page finirait par
   * proposer le réglage d'une origine qui n'existe plus — ou taire une
   * nouvelle.
   */
  etats: ValueMasquage[] = ['visible', 'lecture_seule', 'cache'];
  origines: string[] = [];

  reglage: Record<string, ValueMasquage> = {};

  enregistrement = false;
  succes = false;
  erreur = '';
  details: string[] = [];
  avertissements: string[] = [];

  private static readonly LIBELLE_ETAT: Record<string, string> = {
    visible: 'Visible',
    lecture_seule: 'Lecture seule',
    cache: 'Caché',
  };

  private static readonly LIBELLE_ORIGINE: Record<string, string> = {
    manuelle: 'Saisie à la main',
    document: 'Lue par l\'IA dans un document',
    cartographie: 'Lue dans une cartographie',
    import: 'Venue d\'un classeur importé',
    enrichissement: 'Enrichissement automatique',
    bilan_thermique: 'Projetée par le Bilan thermique',
    performance_reelle: 'Projetée par les Performances réelles',
    inconnue: 'Origine inconnue',
  };

  /** Ce que chaque origine désigne concrètement, pour choisir sans deviner. */
  private static readonly EXEMPLE_ORIGINE: Record<string, string> = {
    manuelle: 'Un agent a tapé la valeur dans ce formulaire. La cacher l\'empêcherait de corriger sa propre saisie.',
    document: 'Fiche, rapport ou classeur déposé, valeur prouvée par une citation du document.',
    cartographie: 'Valeur prise dans un fond cartographique à la position du bâtiment.',
    import: 'Import de parc : la provenance porte le fichier et le rang de l\'enregistrement.',
    enrichissement: 'Référentiels publics — adresse, RNB, BDNB, DPE.',
    bilan_thermique: 'Colonne réservée, déjà en lecture seule dans le formulaire.',
    performance_reelle: 'Colonne réservée, déjà en lecture seule dans le formulaire.',
    inconnue: 'Tout ce qui a été écrit avant que les portes de saisie ne déclarent leur origine. Sur un parc ancien, c\'est l\'essentiel du parc.',
  };

  constructor(private groupService: GroupService) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId'] && this.groupId >= 0) {
      this.charger();
    }
  }

  libelleEtat(etat: string): string {
    return MasquageSettingsComponent.LIBELLE_ETAT[etat] ?? etat;
  }

  libelleOrigine(origine: string): string {
    return MasquageSettingsComponent.LIBELLE_ORIGINE[origine] ?? origine;
  }

  exempleOrigine(origine: string): string {
    return MasquageSettingsComponent.EXEMPLE_ORIGINE[origine] ?? '';
  }

  choisir(origine: string, etat: ValueMasquage): void {
    this.reglage[origine] = etat;
    this.reinitialiserMessages();
  }

  private charger(): void {
    this.reinitialiserMessages();
    this.groupService.getMasquage(this.groupId).subscribe({
      next: (reponse) => {
        this.etats = reponse?.etats?.length ? reponse.etats : this.etats;
        this.origines = reponse?.origines ?? [];
        // Le réglage **effectif** et non celui enregistré : il porte déjà les
        // défauts des origines que personne n'a réglées, et c'est bien ce que
        // le formulaire applique. Afficher l'enregistré laisserait des cases
        // vides là où une conduite existe pourtant.
        this.reglage = { ...(reponse?.effectif?.origines ?? {}) };
      },
      error: () => {
        this.origines = [];
        this.reglage = {};
        this.erreur = "Le réglage de masquage n'a pas pu être chargé";
      }
    });
  }

  enregistrer(): void {
    if (this.groupId < 0 || this.enregistrement) return;
    this.enregistrement = true;
    this.reinitialiserMessages();

    this.groupService.setMasquage(this.groupId, { origines: this.reglage }).subscribe({
      next: (reponse) => {
        this.enregistrement = false;
        this.succes = true;
        // Les avertissements portent sur l'intention, pas sur la forme :
        // cacher ce qu'un agent a saisi lui-même, ou cacher les origines
        // inconnues d'un parc ancien. À montrer, sans bloquer.
        this.avertissements = reponse?.avertissements ?? [];
        if (reponse?.effectif?.origines) {
          this.reglage = { ...reponse.effectif.origines };
        }
        setTimeout(() => { this.succes = false; }, 3000);
      },
      error: (err: any) => {
        this.enregistrement = false;
        this.erreur = err?.error?.error ?? "Le réglage n'a pas pu être enregistré";
        this.details = err?.error?.details ?? [];
      }
    });
  }

  /**
   * Remet tout en « visible », ce qui est la conduite d'avant ce réglage. Le
   * serveur accepte `null` pour la même raison : un groupe sans réglage ne
   * doit rien voir changer.
   */
  revenirAuDefaut(): void {
    if (!confirm('Tout réafficher dans le formulaire de ce groupe ?')) return;
    for (const origine of this.origines) {
      this.reglage[origine] = 'visible';
    }
    this.reinitialiserMessages();
  }

  private reinitialiserMessages(): void {
    this.erreur = '';
    this.details = [];
    this.avertissements = [];
  }
}
