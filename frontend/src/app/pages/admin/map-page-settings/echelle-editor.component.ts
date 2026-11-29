import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import {
  RepresentationDonnee, RepresentationListe, RepresentationNumerique, RepresentationSeuils,
} from '../../../shared/map-page/map-page-template.model';
import { colorvalueDe, couleurDeColorvalue } from '../../../shared/map-page/regles-carto';
import { ClasseDeLegende, legendeDonnee } from '../../../shared/map-page/donnees-batiments';
import { STYLES_MPS } from './map-page-settings.styles';

type Zone = 'ordre' | 'hors_echelle';

/**
 * L'échelle de couleurs d'une représentation, modifiée en place :
 *
 *   • liste : les valeurs dans l'ordre de l'échelle — la valeur de rang i vaut
 *     i × 4 / (n − 1) —, à échanger en les faisant glisser l'une sur l'autre,
 *     ou à sortir de l'échelle (colorvalue -1, gris) ;
 *   • numérique : minimum, maximum, inversion ;
 *   • seuils : trois seuils croissants et un sens, quatre couleurs.
 *
 * Partagé par les règles des fonds et les données affichées sur les
 * bâtiments : c'est la même échelle, et deux éditeurs finiraient par ne plus
 * la décrire de la même façon.
 *
 * `modifiee` est émis après chaque geste : le parent recalcule ce qui en
 * dépend (couleurs du tableau de correspondance, légende).
 */
@Component({
  standalone: true,
  selector: 'app-echelle-editor',
  imports: [CommonModule, FormsModule],
  template: `
    <ng-container *ngIf="representation?.mode === 'liste'">
      <p class="mps-aide">
        Glissez une valeur sur une autre pour échanger leurs couleurs, ou dans la
        zone « hors échelle » pour la griser (colorvalue -1). La valeur de rang i
        vaut i × 4 / (n − 1), n comptant les seules valeurs de l'échelle.
      </p>
      <div class="ech-echelle" (dragover)="autoriser($event)" (drop)="deposerDansZone('ordre', $event)">
        <div class="ech-valeur" *ngFor="let v of liste.ordre; let r = index"
             draggable="true" (dragstart)="commencer(v, 'ordre', $event)"
             (dragover)="autoriser($event)" (drop)="deposerSur(v, 'ordre', $event)">
          <span class="mps-pastille" [style.background]="couleurDe(v)"></span>
          <span class="ech-nom">{{ v }}</span>
          <span class="ech-cv">{{ colorvalueLisible(v) }}</span>
          <button type="button" (click)="echangerAvecVoisin(r, -1)" [disabled]="r === 0"
                  aria-label="Monter">↑</button>
          <button type="button" (click)="echangerAvecVoisin(r, 1)"
                  [disabled]="r === liste.ordre.length - 1" aria-label="Descendre">↓</button>
          <button type="button" (click)="deplacer(v, 'ordre', 'hors_echelle')"
                  title="Hors échelle (-1)">-1</button>
        </div>
        <span class="mps-aide" *ngIf="!liste.ordre.length">aucune valeur sur l'échelle</span>
      </div>
      <div class="ech-hors" (dragover)="autoriser($event)" (drop)="deposerDansZone('hors_echelle', $event)">
        <span class="ech-zone">Hors échelle — colorvalue -1, gris</span>
        <div class="ech-valeur" *ngFor="let v of liste.hors_echelle"
             draggable="true" (dragstart)="commencer(v, 'hors_echelle', $event)"
             (dragover)="autoriser($event)" (drop)="deposerSur(v, 'hors_echelle', $event)">
          <span class="mps-pastille" [style.background]="gris"></span>
          <span class="ech-nom">{{ v }}</span>
          <button type="button" (click)="deplacer(v, 'hors_echelle', 'ordre')">Remettre sur l'échelle</button>
        </div>
      </div>
      <p class="mps-aide" *ngIf="oubliees.length">
        Ni sur l'échelle ni hors échelle, donc grises : {{ oubliees.join(', ') }}.
        <button type="button" (click)="rangerOubliees()">Les ajouter en fin d'échelle</button>
      </p>
    </ng-container>

    <ng-container *ngIf="representation?.mode === 'numerique'">
      <div class="ech-grille">
        <label>
          Minimum
          <input type="number" step="any" [ngModel]="numerique.min" (ngModelChange)="majBorne('min', $event)">
        </label>
        <label>
          Maximum
          <input type="number" step="any" [ngModel]="numerique.max" (ngModelChange)="majBorne('max', $event)">
        </label>
        <button type="button" *ngIf="libelleBornes" (click)="bornesDemandees.emit()">{{ libelleBornes }}</button>
      </div>
      <label class="mps-ligne">
        <input type="checkbox" [checked]="numerique.inverse" (change)="basculerInverse($event)">
        Inverser l'échelle : colorvalue = 4 − colorvalue (-1 reste -1)
      </label>
      <div class="ech-degrade" [style.background]="degrade"></div>
      <div class="ech-graduations">
        <span>{{ numerique.min }}</span>
        <span>{{ numerique.max }}</span>
      </div>
      <p class="mps-formule">
        colorvalue = (valeur − {{ numerique.min }}) / ({{ numerique.max }} −
        {{ numerique.min }}) × 4, bornée à [0, 4]{{ numerique.inverse ? ', puis 4 − colorvalue' : '' }}
      </p>
    </ng-container>

    <ng-container *ngIf="representation?.mode === 'seuils'">
      <div class="ech-grille">
        <label *ngFor="let s of seuils.seuils; let i = index; trackBy: parRang">
          Seuil {{ i + 1 }}
          <input type="number" step="any" [ngModel]="s" (ngModelChange)="majSeuil(i, $event)">
        </label>
        <label>
          Sens
          <select [ngModel]="seuils.sens" (ngModelChange)="majSens($event)">
            <option value="direct">direct — plus haut, plus défavorable</option>
            <option value="indirect">indirect — plus haut, plus favorable</option>
          </select>
        </label>
      </div>
      <p class="mps-ko" *ngIf="!seuilsCroissants">Les seuils doivent être croissants.</p>
    </ng-container>

    <div class="ech-legende" *ngIf="representation?.mode !== 'liste'">
      <span class="ech-classe" *ngFor="let c of legende" [style.background]="c.couleur">{{ c.libelle }}</span>
    </div>
  `,
  styles: [STYLES_MPS, `
    .ech-echelle, .ech-hors { border: 1px dashed #c9d1d9; border-radius: 4px; padding: 6px;
                              margin: 6px 0; min-height: 32px; display: flex; flex-direction: column; gap: 4px; }
    .ech-hors { background: #f5f5f5; }
    .ech-zone { font-size: 11px; color: #5b6770; }
    .ech-valeur { display: flex; align-items: center; gap: 6px; padding: 3px 6px; background: #fff;
                  border: 1px solid #eceff2; border-radius: 4px; cursor: grab; font-size: 12px; }
    .ech-nom { flex: 1; }
    .ech-cv { font-family: monospace; color: #5b6770; min-width: 36px; text-align: right; }
    .ech-grille { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
                  gap: 8px; align-items: end; font-size: 13px; }
    .ech-grille label { display: flex; flex-direction: column; gap: 2px; }
    .ech-degrade { height: 12px; border-radius: 3px; border: 1px solid #c9d1d9; margin-top: 6px; }
    .ech-graduations { display: flex; justify-content: space-between; font-size: 11px; color: #5b6770; }
    .ech-legende { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; font-size: 11px; }
    .ech-classe { color: #fff; padding: 2px 6px; border-radius: 3px; text-shadow: 0 0 2px rgba(0,0,0,.6); }
  `]
})
export class EchelleEditorComponent implements OnChanges {

  /** La représentation, modifiée en place. */
  @Input() representation: RepresentationDonnee | null = null;
  /** Les valeurs qu'une échelle en liste devrait ranger : celles qui n'y sont pas sont dites grises. */
  @Input() candidats: string[] = [];
  /** Libellé du bouton qui reprend les bornes ailleurs ; absent, pas de bouton. */
  @Input() libelleBornes = '';

  @Output() modifiee = new EventEmitter<void>();
  @Output() bornesDemandees = new EventEmitter<void>();

  readonly gris = couleurDeColorvalue(-1);

  /** Calculés à chaque geste, et non par des méthodes du gabarit (cf. VueRegle). */
  oubliees: string[] = [];
  degrade = '';
  legende: ClasseDeLegende[] = [];
  seuilsCroissants = true;

  private glisse: { valeur: string; depuis: Zone } | null = null;

  ngOnChanges(): void {
    this.recalculer();
  }

  parRang = (rang: number) => rang;

  get liste(): RepresentationListe {
    return this.representation as RepresentationListe;
  }

  get numerique(): RepresentationNumerique {
    return this.representation as RepresentationNumerique;
  }

  get seuils(): RepresentationSeuils {
    return this.representation as RepresentationSeuils;
  }

  private recalculer(): void {
    const representation = this.representation;
    this.oubliees = [];
    this.degrade = '';
    this.seuilsCroissants = true;
    if (representation?.mode === 'liste') {
      const rangees = new Set([...representation.ordre, ...representation.hors_echelle]);
      this.oubliees = [...new Set(this.candidats ?? [])].filter(v => !rangees.has(v));
    } else if (representation?.mode === 'numerique') {
      const debut = representation.inverse ? 4 : 0;
      const fin = representation.inverse ? 0 : 4;
      this.degrade = `linear-gradient(to right, ${couleurDeColorvalue(debut)}, `
        + `${couleurDeColorvalue(2)}, ${couleurDeColorvalue(fin)})`;
    } else if (representation?.mode === 'seuils') {
      const [a, b, c] = representation.seuils;
      this.seuilsCroissants = a <= b && b <= c;
    }
    this.legende = legendeDonnee(representation);
  }

  private apresGeste(): void {
    this.recalculer();
    this.modifiee.emit();
  }

  // ── Liste ────────────────────────────────────────────────────────────────

  couleurDe(valeur: string): string {
    return couleurDeColorvalue(colorvalueDe(this.liste, valeur));
  }

  colorvalueLisible(valeur: string): string {
    const cv = colorvalueDe(this.liste, valeur);
    return cv < 0 ? '-1' : (Math.round(cv * 100) / 100).toLocaleString('fr-FR');
  }

  commencer(valeur: string, depuis: Zone, evenement: DragEvent): void {
    this.glisse = { valeur, depuis };
    evenement.dataTransfer?.setData('text/plain', valeur);
    if (evenement.dataTransfer) evenement.dataTransfer.effectAllowed = 'move';
  }

  autoriser(evenement: DragEvent): void {
    evenement.preventDefault();
  }

  /**
   * Lâcher une valeur sur une autre : elles **échangent** leurs places, donc
   * leurs colorvalues — y compris entre l'échelle et la zone hors échelle.
   */
  deposerSur(cible: string, zone: Zone, evenement: DragEvent): void {
    evenement.preventDefault();
    evenement.stopPropagation();
    const glisse = this.glisse;
    this.glisse = null;
    if (!glisse || glisse.valeur === cible) return;
    const depart = this.liste[glisse.depuis];
    const arrivee = this.liste[zone];
    const i = depart.indexOf(glisse.valeur);
    const j = arrivee.indexOf(cible);
    if (i < 0 || j < 0) return;
    depart[i] = cible;
    arrivee[j] = glisse.valeur;
    this.apresGeste();
  }

  /** Lâcher une valeur dans le fond d'une zone : elle y passe, en dernier. */
  deposerDansZone(zone: Zone, evenement: DragEvent): void {
    evenement.preventDefault();
    const glisse = this.glisse;
    this.glisse = null;
    if (!glisse || glisse.depuis === zone) return;
    this.deplacer(glisse.valeur, glisse.depuis, zone);
  }

  deplacer(valeur: string, depuis: Zone, vers: Zone): void {
    const rang = this.liste[depuis].indexOf(valeur);
    if (rang < 0) return;
    this.liste[depuis].splice(rang, 1);
    this.liste[vers].push(valeur);
    this.apresGeste();
  }

  echangerAvecVoisin(rang: number, pas: -1 | 1): void {
    const ordre = this.liste.ordre;
    const voisin = rang + pas;
    if (voisin < 0 || voisin >= ordre.length) return;
    [ordre[rang], ordre[voisin]] = [ordre[voisin], ordre[rang]];
    this.apresGeste();
  }

  rangerOubliees(): void {
    this.liste.ordre.push(...this.oubliees);
    this.apresGeste();
  }

  // ── Numérique ────────────────────────────────────────────────────────────

  majBorne(borne: 'min' | 'max', valeur: unknown): void {
    const nombre = Number(valeur);
    if (valeur === null || valeur === '' || !Number.isFinite(nombre)) return;
    this.numerique[borne] = nombre;
    this.apresGeste();
  }

  basculerInverse(evenement: Event): void {
    this.numerique.inverse = (evenement.target as HTMLInputElement).checked;
    this.apresGeste();
  }

  // ── Seuils ───────────────────────────────────────────────────────────────

  majSeuil(rang: number, valeur: unknown): void {
    const nombre = Number(valeur);
    if (valeur === null || valeur === '' || !Number.isFinite(nombre)) return;
    this.seuils.seuils[rang] = nombre;
    this.apresGeste();
  }

  majSens(sens: string): void {
    this.seuils.sens = sens === 'indirect' ? 'indirect' : 'direct';
    this.apresGeste();
  }
}
