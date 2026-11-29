import { Component, EventEmitter, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { firstValueFrom } from 'rxjs';

import { MapListItem, MapService } from '../../../services/map_service';
import {
  lotDuFichier, lotParDefaut, lotValide, lotsLisibles, nomDeCarteParDefaut, nomDeCarteValide,
  nouvelIdentifiantImport,
} from '../../../shared/map-page/import-carte';
import { STYLES_MPS } from './map-page-settings.styles';

/** Une source importée, telle que la liste la montre. */
interface SourceImportee {
  nom: string;
  lots: { [lot: string]: number };
  objets: number;
  /** Règles par défaut que la source porte : sa suppression les emporte, pour tous. */
  reglesDefaut: number;
}

/** Taille d'un paquet envoyé à `/v1/mapadd`. */
const TAILLE_DE_PAQUET = 100;

/**
 * Les sources importées de l'instance : les fichiers GeoJSON, par lots.
 *
 * **Une source n'est pas une carte.** Importer un fichier n'ajoute rien à la
 * page carte : il y apparaît par les règles qu'on lui donne (« Règles des
 * fonds »), chacune sous son nom, et un même fichier peut en donner plusieurs.
 * C'est pourquoi l'import et la suppression vivent ici, et plus sur la page
 * carte : là-bas on consulte et on applique des cartes, ici on gère ce
 * qu'elles lisent.
 *
 * **Communes à toute l'instance**, comme les flux WFS : une source supprimée
 * disparaît pour tous les groupes, avec ses règles par défaut ; les règles des
 * groupes qui la lisent restent, sans effet.
 *
 * L'import suit le protocole de `/v1/mapadd` et `/v1/mapfinalize` : des paquets
 * de 100 objets sous un même identifiant d'import — le premier seul, les autres
 * une fois sa réponse reçue, parce que c'est lui qui crée la table d'une source
 * neuve —, puis la finalisation, qui ne remplace le lot que si tous les paquets
 * sont arrivés.
 */
@Component({
  standalone: true,
  selector: 'app-sources-editor',
  imports: [CommonModule],
  template: `
    <div class="src">
      <p class="mps-aide">
        Un fichier GeoJSON importé devient une <strong>source</strong>, commune à
        toute l'instance : il n'apparaît sur la page carte que par les règles qu'on
        lui donne ci-dessus, chacune sous son nom. Un fichier peut se compléter par
        lots — un département à la fois, par exemple — et réimporter un lot le
        remplace sans toucher aux autres.
      </p>

      <div class="mps-ligne">
        <input #fichier type="file" accept=".geojson,application/json" hidden
               (change)="fichierChoisi($event)">
        <button type="button" (click)="fichier.click()" [disabled]="importEnCours">
          {{ importEnCours ? 'Import en cours…' : 'Importer un fichier GeoJSON' }}
        </button>
        <span class="mps-aide" *ngIf="progression">{{ progression }}</span>
      </div>
      <ul class="mps-avertissements" *ngIf="messages.length">
        <li *ngFor="let m of messages">{{ m }}</li>
      </ul>

      <p class="mps-aide" *ngIf="!sources.length">
        {{ chargement ? 'Chargement…' : 'Aucune source importée.' }}
      </p>
      <table class="mps-table" *ngIf="sources.length">
        <thead><tr><th>Source</th><th>Objets</th><th>Lots</th><th></th></tr></thead>
        <tbody>
          <tr *ngFor="let s of sources; trackBy: parNom">
            <td>
              {{ s.nom }}
              <span class="src-defaut" *ngIf="s.reglesDefaut">
                {{ s.reglesDefaut }} règle(s) par défaut
              </span>
            </td>
            <td>{{ s.objets.toLocaleString('fr-FR') }}</td>
            <td class="src-lots">{{ lotsDe(s) }}</td>
            <td class="src-actions">
              <button type="button" *ngIf="nombreDeLots(s) > 1" (click)="supprimerLot(s)" [disabled]="importEnCours">
                Supprimer un lot
              </button>
              <button type="button" (click)="supprimerSource(s)" [disabled]="importEnCours">Supprimer</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
  styles: [STYLES_MPS, `
    .src-lots { font-size: 12px; color: #5b6770; }
    .src-actions { display: flex; flex-wrap: wrap; gap: 4px; }
    .src-defaut { margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 8px;
                  background: #e8eefc; color: #2c4a8a; }
  `]
})
export class SourcesEditorComponent implements OnInit {

  /** Une source a été importée, complétée ou supprimée : les fonds ont changé. */
  @Output() fondsModifies = new EventEmitter<void>();

  sources: SourceImportee[] = [];
  chargement = false;
  importEnCours = false;
  progression = '';
  messages: string[] = [];

  constructor(private mapService: MapService) {}

  ngOnInit(): void {
    this.charger();
  }

  parNom = (_: number, source: SourceImportee) => source.nom;

  lotsDe(source: SourceImportee): string {
    return lotsLisibles(source.lots);
  }

  nombreDeLots(source: SourceImportee): number {
    return Object.keys(source.lots ?? {}).length;
  }

  /** Les sources importées, et ce qu'elles portent de règles par défaut. */
  async charger(): Promise<void> {
    this.chargement = true;
    try {
      const [liste, defauts] = await Promise.all([
        firstValueFrom(this.mapService.getMapsList()),
        firstValueFrom(this.mapService.getDefaultRules()).catch(() => null),
      ]);
      const parSource = new Map<string, number>();
      for (const regle of defauts?.regles ?? []) {
        parSource.set(regle.source, (parSource.get(regle.source) ?? 0) + 1);
      }
      const cartes: MapListItem[] = liste?.maps ?? [];
      this.sources = cartes
        .filter(m => m.type !== 'wfs' && !!m.name)
        .map(m => ({
          nom: m.name,
          lots: m.lots ?? {},
          objets: Number(m.features_count) || 0,
          reglesDefaut: parSource.get(m.name) ?? 0,
        }));
    } catch {
      this.sources = [];
      this.messages = ['La liste des sources n\'a pas pu être lue.'];
    } finally {
      this.chargement = false;
    }
  }

  // ── Import ───────────────────────────────────────────────────────────────

  async fichierChoisi(evenement: Event): Promise<void> {
    const entree = evenement.target as HTMLInputElement;
    const fichier = entree.files?.[0];
    entree.value = '';
    if (!fichier || this.importEnCours) return;

    let geoJson: any;
    try {
      geoJson = JSON.parse(await fichier.text());
    } catch {
      this.messages = ['Le fichier n\'est pas un JSON lisible.'];
      return;
    }
    if (!geoJson || geoJson.type !== 'FeatureCollection' || !Array.isArray(geoJson.features)) {
      this.messages = ['Fichier GeoJSON invalide : il doit être un FeatureCollection avec des features.'];
      return;
    }
    if (!geoJson.features.length) {
      this.messages = ['Le fichier ne contient aucune feature.'];
      return;
    }

    const nom = this.demanderNom(fichier.name);
    if (!nom) return;
    const lot = this.demanderLot(nom, geoJson.features, fichier.name);
    if (!lot) return;

    this.importEnCours = true;
    this.messages = [];
    try {
      await this.importerLot(nom, lot, geoJson);
    } finally {
      this.importEnCours = false;
      this.progression = '';
      await this.charger();
      this.fondsModifies.emit();
    }
  }

  /**
   * Le nom de la source : celui d'une source existante pour y ajouter un lot,
   * ou un nouveau. `null` si l'administrateur renonce.
   */
  private demanderNom(nomFichier: string): string | null {
    let proposition = nomDeCarteParDefaut(nomFichier);
    const existantes = this.sources.length
      ? `\n\nSources existantes : ${this.sources.map(s => s.nom).join(', ')}` : '';
    for (;;) {
      const saisi = prompt(
        'Nom de la source. Donnez le nom d\'une source existante pour y ajouter ce fichier '
        + 'comme un lot, ou un nouveau nom. Ce n\'est pas le nom d\'une carte : les cartes sont '
        + 'les règles qu\'on donnera à cette source.' + existantes,
        proposition
      );
      if (saisi === null) return null;
      const nom = saisi.trim();
      if (nomDeCarteValide(nom)) return nom;
      alert('Le nom ne peut contenir que des lettres sans accent, des chiffres, des espaces, '
        + 'des tirets et des « _ », dont au moins une lettre ou un chiffre.');
      proposition = nom;
    }
  }

  /** Le lot (`spa_id`) du fichier. Le remplacement d'un lot existant se confirme à part. */
  private demanderLot(nom: string, features: any[], nomFichier: string): string | null {
    const deja = this.sources.find(s => s.nom === nom)?.lots ?? {};
    const commun = lotDuFichier(features);
    let proposition = lotValide(commun) ? commun : lotParDefaut(nomFichier);
    const origine = lotValide(commun)
      ? `Toutes les features du fichier portent le spa_id « ${commun} » : c'est le lot proposé.`
      : 'Le fichier n\'a pas de spa_id commun à toutes ses features : le nom du fichier est proposé.';
    const existants = Object.keys(deja).length
      ? `\n\nLots déjà importés dans « ${nom} » : ${lotsLisibles(deja)}` : '';
    for (;;) {
      const saisi = prompt(
        'Lot (spa_id) de ce fichier — par exemple le code du département.\n'
        + 'Réimporter un lot remplace sa version précédente, sans toucher aux autres lots.\n\n'
        + origine + existants,
        proposition
      );
      if (saisi === null) return null;
      const lot = saisi.trim();
      if (!lotValide(lot)) {
        alert('Un lot s\'écrit avec des lettres, des chiffres, des espaces, « _ », « . » et « - », '
          + '80 caractères au plus, sans commencer par un séparateur.');
        proposition = lot;
        continue;
      }
      if (deja[lot] !== undefined && !confirm(
        `Le lot « ${lot} » existe déjà dans « ${nom} » (${deja[lot].toLocaleString('fr-FR')} feature(s)).\n\n`
        + 'Il sera remplacé par ce fichier, une fois tous ses paquets arrivés. Continuer ?'
      )) {
        proposition = lot;
        continue;
      }
      return lot;
    }
  }

  private async importerLot(nom: string, lot: string, geoJson: any): Promise<void> {
    const features: any[] = geoJson.features;
    const paquets = Math.ceil(features.length / TAILLE_DE_PAQUET);
    const importId = nouvelIdentifiantImport();
    const entete = { ...geoJson };
    delete entete.features;

    const enEchec: number[] = [];
    const ecartees: any[] = [];
    let recus = 0;
    const envoyer = async (paquet: number): Promise<boolean> => {
      const morceau = { ...entete, features: features.slice(paquet * TAILLE_DE_PAQUET, (paquet + 1) * TAILLE_DE_PAQUET) };
      const fichier = new File(
        [new Blob([JSON.stringify(morceau)], { type: 'application/json' })],
        `${nom}.geojson`, { type: 'application/json' }
      );
      try {
        // Par BackendRequestManager : il borne le nombre d'envois simultanés
        // et rejoue les pannes passagères.
        const reponse = await firstValueFrom(this.mapService.addMap({ file: fichier, name: nom, lot, importId, paquet }));
        for (const e of reponse?.features_ecartees ?? []) {
          ecartees.push({ ...e, index: paquet * TAILLE_DE_PAQUET + e.index });
        }
        if (reponse?.success) return true;
      } catch (erreur: any) {
        console.error(`Paquet ${paquet + 1}/${paquets} refusé :`, erreur);
      } finally {
        recus++;
        this.progression = `${recus}/${paquets} paquet(s) traité(s)`;
      }
      enEchec.push(paquet);
      return false;
    };

    // Le premier paquet part SEUL : pour une source neuve, c'est lui qui crée
    // la ligne de registre et la table — chaque requête est une transaction
    // entière côté serveur, et un paquet parti en même temps ne verrait ni
    // l'une ni l'autre. Refusé, il arrête l'import : les autres rejoueraient
    // la même course, et la finalisation annulera de toute façon.
    let nonEnvoyes = 0;
    if (await envoyer(0)) {
      await Promise.all(Array.from({ length: paquets - 1 }, (_, rang) => envoyer(rang + 1)));
    } else {
      nonEnvoyes = paquets - 1;
    }
    if (ecartees.length) console.warn(`Features écartées à l'import du lot « ${lot} » de « ${nom} » :`, ecartees);

    try {
      const bilan = await firstValueFrom(this.mapService.finalizeMap({ name: nom, lot, importId, paquets }));
      const messages = [
        `Lot « ${lot} » importé dans « ${nom} » : ${bilan.features_lot.toLocaleString('fr-FR')} feature(s)`
          + (bilan.features_remplacees
            ? `, à la place des ${bilan.features_remplacees.toLocaleString('fr-FR')} de sa version précédente.`
            : '.'),
        `La source compte ${bilan.features_total.toLocaleString('fr-FR')} feature(s) en `
          + `${Object.keys(bilan.lots ?? {}).length} lot(s) : ${lotsLisibles(bilan.lots)}.`,
      ];
      if (bilan.features_ecartees) {
        messages.push(`${bilan.features_ecartees} feature(s) écartée(s) (géométrie absente ou projection `
          + 'impossible) — détail dans la console.');
      }
      messages.push('Pour qu\'elle apparaisse sur la page carte, donnez-lui une règle ci-dessus (« Ajouter une règle »).');
      this.messages = messages;
    } catch (erreur: any) {
      const corps = erreur?.error ?? {};
      const messages = [`Import du lot « ${lot} » annulé : ${corps.message || corps.error || 'la finalisation a échoué'}.`];
      if (enEchec.length) messages.push(`${enEchec.length} paquet(s) sur ${paquets} refusé(s) à l'envoi — détail dans la console.`);
      if (nonEnvoyes) messages.push(`Le premier paquet ayant été refusé, les ${nonEnvoyes} autres n'ont pas été envoyés.`);
      this.messages = messages;
    }
  }

  // ── Suppression ──────────────────────────────────────────────────────────

  async supprimerLot(source: SourceImportee): Promise<void> {
    const saisi = prompt(
      `La source « ${source.nom} » compte ${this.nombreDeLots(source)} lots : ${lotsLisibles(source.lots)}.\n\n`
      + 'Quel lot retirer ? Les autres restent.',
      ''
    );
    if (saisi === null) return;
    const lot = saisi.trim();
    if (!lot || source.lots[lot] === undefined) {
      this.messages = [`Aucun lot « ${lot} » dans « ${source.nom} ».`];
      return;
    }
    if (!confirm(`Supprimer définitivement le lot « ${lot} » de « ${source.nom} » `
        + `(${source.lots[lot].toLocaleString('fr-FR')} feature(s)) ? Les autres lots restent.`)) return;
    await this.supprimer(source, lot);
  }

  async supprimerSource(source: SourceImportee): Promise<void> {
    const defauts = source.reglesDefaut
      ? `\n\nElle porte ${source.reglesDefaut} règle(s) par défaut, supprimées avec elle pour TOUS les groupes.`
      : '';
    if (!confirm(`Supprimer définitivement la source « ${source.nom} » et ses `
        + `${source.objets.toLocaleString('fr-FR')} feature(s) ?\n\nElle disparaît pour tous les groupes ; `
        + 'les règles des groupes qui la lisent restent, sans effet.' + defauts)) return;
    await this.supprimer(source, '');
  }

  private async supprimer(source: SourceImportee, lot: string): Promise<void> {
    this.messages = [];
    try {
      const reponse: any = await firstValueFrom(this.mapService.deleteMap(source.nom, lot || undefined));
      this.messages = [reponse && !reponse.carte_supprimee
        ? `Lot « ${lot} » retiré de « ${source.nom} ». Restent ${reponse.features_restantes ?? 0} feature(s) : `
          + `${lotsLisibles(reponse.lots)}.`
        : `Source « ${source.nom} » supprimée (${reponse?.features_deleted ?? 0} feature(s)).`];
    } catch (erreur: any) {
      this.messages = [erreur?.error?.error ?? `« ${source.nom} » n'a pas pu être supprimée.`];
    }
    await this.charger();
    this.fondsModifies.emit();
  }
}
