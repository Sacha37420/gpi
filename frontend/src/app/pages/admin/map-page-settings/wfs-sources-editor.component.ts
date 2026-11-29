import { Component, EventEmitter, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';

import { CoucheWfs, MapService, URL_WFS_GEORISQUES } from '../../../services/map_service';
import { PropositionWfs } from '../../../shared/agent-panel/agent.service';
import { STYLES_MPS } from './map-page-settings.styles';

/** Une couche des capacités, avec ce que l'administrateur en fait ici. */
interface CoucheProposee extends CoucheWfs {
  cochee: boolean;
  libelle: string;
}

/**
 * Les flux WFS de l'instance : lire les couches d'un service, choisir celles
 * qui deviennent des fonds de la page carte, retirer celles qui n'en sont plus.
 *
 * **Communs à toute l'instance**, comme les fonds GeoJSON importés : une couche
 * ajoutée ici apparaît dans la liste des fonds de tous les groupes, et chaque
 * groupe la relie à ses données par ses propres règles. C'est aussi ce qui
 * permet à une règle par défaut de valoir partout.
 *
 * Le service de Géorisques est proposé par défaut. Ce qu'il impose est écrit
 * côté serveur (`map_wfs_pur.py`) : valeurs lues par `GetPropertyValue`,
 * objets allégés de leurs WKB avant d'aller au navigateur.
 */
@Component({
  standalone: true,
  selector: 'app-wfs-sources-editor',
  imports: [CommonModule, FormsModule],
  template: `
    <div class="wfs">
      <p class="mps-aide">
        Une couche d'un service WFS devient un fond de la page carte, pour tous
        les groupes : ses objets restent chez le service, qui est interrogé à
        l'affichage et sous chaque bâtiment au moment d'« Appliquer ». Chaque
        groupe la relie ensuite à ses données par une règle, comme un fond
        importé.
      </p>

      <div class="mps-ligne">
        <label class="wfs-url">
          Adresse du service
          <input type="text" [(ngModel)]="url" [placeholder]="urlParDefaut">
        </label>
        <button type="button" (click)="lireCouches()" [disabled]="lecture">
          {{ lecture ? 'Lecture…' : 'Lire les couches du service' }}
        </button>
        <button type="button" (click)="url = urlParDefaut" *ngIf="url !== urlParDefaut">Géorisques</button>
      </div>
      <ul class="mps-avertissements" *ngIf="messages.length">
        <li *ngFor="let m of messages">{{ m }}</li>
      </ul>

      <ng-container *ngIf="couches.length">
        <p class="mps-aide">
          {{ titreService || 'Service' }} — {{ couches.length }} couche(s).
          <span *ngIf="!getPropertyValue" class="mps-ko">
            Ce service ne propose pas GetPropertyValue : ses couches ne peuvent
            pas être ajoutées.
          </span>
        </p>
        <label class="mps-ligne">
          Filtrer
          <input type="text" [ngModel]="filtre" (ngModelChange)="filtrer($event)"
                 placeholder="une partie du titre ou du nom">
        </label>
        <div class="wfs-liste">
          <label class="wfs-couche" *ngFor="let c of couchesFiltrees; trackBy: parNom"
                 [class.wfs-indisponible]="!disponible(c)">
            <input type="checkbox" [(ngModel)]="c.cochee" [disabled]="!disponible(c)">
            <span class="wfs-titre">{{ c.titre }}</span>
            <code>{{ c.nom }}</code>
            <em *ngIf="!c.geojson">sans GeoJSON</em>
            <em *ngIf="c.deja_ajoutee">déjà ajoutée : « {{ c.deja_ajoutee }} »</em>
            <input *ngIf="c.cochee" type="text" class="wfs-libelle" [(ngModel)]="c.libelle"
                   title="Nom du fond dans la liste de la page carte">
          </label>
        </div>
        <button type="button" (click)="ajouter()" [disabled]="!nombreCochees || ajout">
          {{ ajout ? 'Ajout…' : 'Ajouter ' + nombreCochees + ' couche(s) aux fonds' }}
        </button>
      </ng-container>

      <h5 class="wfs-sous-titre">Fonds WFS de l'instance</h5>
      <p class="mps-aide" *ngIf="!existants.length">Aucun.</p>
      <table class="mps-table" *ngIf="existants.length">
        <thead><tr><th>Fond</th><th></th></tr></thead>
        <tbody>
          <tr *ngFor="let nom of existants">
            <td>{{ nom }}</td>
            <td><button type="button" (click)="retirer(nom)">Retirer</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
  styles: [STYLES_MPS, `
    .wfs-url { display: flex; flex-direction: column; gap: 2px; flex: 1; }
    .wfs-url input { width: 100%; box-sizing: border-box; }
    .wfs-liste { display: flex; flex-direction: column; gap: 2px; max-height: 260px; overflow-y: auto;
                 border: 1px solid #e3e7eb; border-radius: 4px; padding: 6px; margin: 6px 0; }
    .wfs-couche { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; }
    .wfs-couche code { font-size: 11px; color: #5b6770; }
    .wfs-couche em { font-style: normal; font-size: 11px; color: #8a6d00; }
    .wfs-indisponible { color: #8a8f94; }
    .wfs-libelle { flex-basis: 100%; margin-left: 22px; }
    .wfs-sous-titre { margin: 14px 0 4px; font-size: 13px; }
  `]
})
export class WfsSourcesEditorComponent implements OnInit {

  /** Une couche a été ajoutée ou retirée : la liste des fonds a changé. */
  @Output() fondsModifies = new EventEmitter<void>();

  readonly urlParDefaut = URL_WFS_GEORISQUES;
  url = URL_WFS_GEORISQUES;
  lecture = false;
  ajout = false;
  messages: string[] = [];

  titreService = '';
  getPropertyValue = true;
  couches: CoucheProposee[] = [];
  couchesFiltrees: CoucheProposee[] = [];
  filtre = '';
  existants: string[] = [];

  constructor(private mapService: MapService) {}

  ngOnInit(): void {
    this.chargerExistants();
  }

  parNom = (_: number, couche: CoucheProposee) => couche.nom;

  get nombreCochees(): number {
    return this.couches.filter(c => c.cochee).length;
  }

  disponible(couche: CoucheProposee): boolean {
    return this.getPropertyValue && !!couche.geojson && !couche.deja_ajoutee;
  }

  private chargerExistants(): void {
    this.mapService.getMapsList().subscribe({
      next: (reponse) => {
        this.existants = (reponse?.maps ?? []).filter(m => m.type === 'wfs').map(m => m.name);
      },
      error: () => { this.existants = []; }
    });
  }

  lireCouches(): void {
    this.lecture = true;
    this.messages = [];
    this.mapService.getWfsCapabilities(this.url.trim() || this.urlParDefaut).subscribe({
      next: (reponse) => {
        this.lecture = false;
        this.titreService = reponse?.titre ?? '';
        this.getPropertyValue = !!reponse?.get_property_value;
        this.couches = (reponse?.couches ?? []).map(c => ({ ...c, cochee: false, libelle: c.titre }));
        this.filtrer(this.filtre);
        if (!this.couches.length) this.messages = ['Le service ne déclare aucune couche.'];
      },
      error: (erreur: any) => {
        this.lecture = false;
        this.couches = [];
        this.couchesFiltrees = [];
        this.messages = [erreur?.error?.error ?? 'Les capacités du service n\'ont pas pu être lues.'];
      }
    });
  }

  filtrer(texte: string): void {
    this.filtre = texte ?? '';
    const cherche = this.filtre.trim().toLowerCase();
    this.couchesFiltrees = cherche
      ? this.couches.filter(c => c.titre.toLowerCase().includes(cherche) || c.nom.toLowerCase().includes(cherche))
      : this.couches.slice();
  }

  async ajouter(): Promise<void> {
    const cochees = this.couches.filter(c => c.cochee && this.disponible(c));
    if (!cochees.length) return;
    if (!confirm(`Ajouter ${cochees.length} couche(s) aux fonds de la page carte, pour tous les groupes ?\n\n`
        + cochees.map(c => `• ${c.libelle || c.titre}`).join('\n'))) return;
    this.ajout = true;
    this.messages = [];
    try {
      const bilan = await firstValueFrom(this.mapService.addWfsLayers(
        this.url.trim() || this.urlParDefaut,
        cochees.map(c => ({ nom: c.nom, libelle: (c.libelle || c.titre).trim() }))
      ));
      this.messages = [
        ...bilan.ajoutees.map(a => `Ajoutée : « ${a.libelle} » (${a.attributs.length} attribut(s) : ${a.attributs.join(', ')})`),
        ...bilan.refusees.map(r => `Refusée : ${r.nom} — ${r.motif}`),
      ];
      if (bilan.ajoutees.length) {
        this.fondsModifies.emit();
        this.chargerExistants();
        this.lireCouches();
      }
    } catch (erreur: any) {
      this.messages = [erreur?.error?.error ?? 'Les couches n\'ont pas pu être ajoutées.'];
    } finally {
      this.ajout = false;
    }
  }

  async retirer(nom: string): Promise<void> {
    if (!confirm(`Retirer le fond WFS « ${nom} » ?\n\nIl disparaît de la page carte de tous les groupes, `
        + 'avec ses règles par défaut. Les règles des groupes qui le nomment restent, sans effet.')) return;
    try {
      await firstValueFrom(this.mapService.deleteMap(nom));
      this.messages = [`Retiré : « ${nom} ».`];
      this.fondsModifies.emit();
      this.chargerExistants();
    } catch (erreur: any) {
      this.messages = [erreur?.error?.error ?? `« ${nom} » n'a pas pu être retiré.`];
    }
  }

  /**
   * Une proposition de l'assistant, validée dans son panneau.
   *
   * Elle vaut pour toute l'instance : elle se confirme donc ici comme un geste fait
   * à la main, puis passe par les mêmes endpoints, qui revérifient chaque couche.
   *
   * **Un retrait ne touche jamais aux valeurs par défaut.** Retirer un fond emporte
   * ses règles par défaut, pour tous les groupes ; l'assistant n'a pas ce droit. Le
   * serveur a déjà écarté un tel fond de la proposition, mais les règles par défaut
   * ont pu changer depuis : elles sont relues au moment du geste, et un fond qui en
   * porte n'est pas retiré. Seul un flux WFS de l'instance se retire ici.
   */
  async appliquerProposition(proposition: PropositionWfs): Promise<void> {
    const lignes = [
      ...proposition.ajouts.map(c => `• ajouter « ${c.libelle} » (${c.nom})`),
      ...proposition.retraits.map(nom => `• retirer « ${nom} »`),
    ];
    if (!lignes.length) return;
    if (!confirm('Appliquer la proposition de l\'assistant, pour TOUS les groupes ?\n\n' + lignes.join('\n'))) {
      this.messages = ['Proposition de l\'assistant non appliquée.'];
      return;
    }

    this.ajout = true;
    this.messages = [];
    const messages: string[] = [];
    let modifie = false;
    try {
      if (proposition.ajouts.length && proposition.url) {
        try {
          const bilan = await firstValueFrom(this.mapService.addWfsLayers(
            proposition.url, proposition.ajouts.map(c => ({ nom: c.nom, libelle: c.libelle }))
          ));
          messages.push(
            ...bilan.ajoutees.map(a => `Ajoutée : « ${a.libelle} » (${a.attributs.length} attribut(s))`),
            ...bilan.refusees.map(r => `Refusée : ${r.nom} — ${r.motif}`),
          );
          modifie = bilan.ajoutees.length > 0;
        } catch (erreur: any) {
          messages.push(erreur?.error?.error ?? 'Les couches n\'ont pas pu être ajoutées.');
        }
      }

      if (proposition.retraits.length) {
        let sources: Set<string> | null = null;
        try {
          const reponse = await firstValueFrom(this.mapService.getDefaultRules());
          sources = new Set((reponse?.regles ?? []).map(r => r.source));
        } catch {
          sources = null;
        }
        for (const nom of proposition.retraits) {
          if (sources === null) {
            messages.push(`Non retiré : « ${nom} » — les règles par défaut n'ont pas pu être relues.`);
          } else if (sources.has(nom)) {
            messages.push(`Non retiré : « ${nom} » porte des règles par défaut, que son retrait supprimerait `
              + 'pour tous les groupes. Retirez-le à la main si c\'est voulu.');
          } else if (!this.existants.includes(nom)) {
            messages.push(`Non retiré : « ${nom} » n'est pas un flux WFS de l'instance.`);
          } else {
            try {
              await firstValueFrom(this.mapService.deleteMap(nom));
              messages.push(`Retiré : « ${nom} ».`);
              modifie = true;
            } catch (erreur: any) {
              messages.push(erreur?.error?.error ?? `« ${nom} » n'a pas pu être retiré.`);
            }
          }
        }
      }
    } finally {
      this.ajout = false;
      this.messages = messages;
    }
    if (modifie) {
      this.fondsModifies.emit();
      this.chargerExistants();
    }
  }
}
