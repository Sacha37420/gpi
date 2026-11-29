import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { AlbertService } from '../../services/albert_service';
import { CleAlbertService, ConservationCle, formeDeCleValide } from '../../shared/albert/albert-cle';
import { AlbertStatutService } from '../../shared/albert/albert-indisponible.component';

type SituationCle = 'desactivee' | 'application' | 'personnelle';

/** Les erreurs qui n'arrivent pas avec leur propre explication (`detail`). */
const MESSAGES_ERREUR: { [code: string]: string } = {
  ALBERT_DISABLED: "Albert est désactivé sur cette plateforme : la clé n'a pas pu être vérifiée.",
};

const MESSAGES_CONSERVATION: Record<Exclude<ConservationCle, 'impossible'>, string> = {
  navigateur: "Clé vérifiée par Albert et conservée dans ce navigateur : vos appels d'IA passent désormais par elle.",
  page: "Clé vérifiée par Albert, mais ce navigateur refuse de la conserver : elle ne vaudra que jusqu'au rechargement de la page.",
};

/**
 * « Mes paramètres » : les réglages propres à l'utilisateur connecté.
 *
 * Une section pour l'instant, la clé d'API Albert personnelle. **Elle reste dans ce
 * navigateur** (`CleAlbertService`) : le serveur la vérifie sans la conserver, et le
 * champ est vidé dès l'envoi.
 */
@Component({
  selector: 'app-settings',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './settings.component.html',
  styleUrls: ['./settings.component.scss'],
})
export class SettingsComponent implements OnInit {
  /** `null` tant que le serveur n'a pas répondu. */
  autorisee: boolean | null = null;
  chargement = false;
  erreurChargement = '';

  /** Fin de la clé retenue par ce navigateur, par exemple « …a1b2 ». */
  apercu: string | null = null;

  saisie = '';
  remplacement = false;
  confirmationRetrait = false;
  occupe = false;
  erreur = '';
  message = '';

  constructor(
    private albert: AlbertService,
    private cles: CleAlbertService,
    private statutAlbert: AlbertStatutService,
  ) {}

  ngOnInit(): void {
    this.apercu = this.cles.apercu();
    this.charger();
  }

  get situation(): SituationCle | null {
    if (this.autorisee === null) return null;
    if (!this.autorisee) return 'desactivee';
    return this.apercu ? 'personnelle' : 'application';
  }

  /** Sans clé, le formulaire est d'emblée la seule chose à faire. */
  get formulaireVisible(): boolean {
    return this.situation === 'application'
      || (this.situation === 'personnelle' && this.remplacement);
  }

  get libelleChamp(): string {
    return this.situation === 'personnelle' ? 'Nouvelle clé' : "Votre clé d'API Albert";
  }

  get libelleEnvoi(): string {
    return this.situation === 'personnelle' ? 'Remplacer la clé' : 'Utiliser cette clé';
  }

  charger(): void {
    this.chargement = true;
    this.erreurChargement = '';
    this.albert.getAutorisationCle().subscribe({
      next: ({ autorisee }) => {
        this.chargement = false;
        this.autorisee = autorisee;
      },
      error: err => {
        this.chargement = false;
        this.erreurChargement = this.messageErreur(err, "Cette page n'a pas pu être chargée.");
      },
    });
  }

  ouvrirRemplacement(): void {
    this.remplacement = true;
    this.confirmationRetrait = false;
    this.effacerRetours();
  }

  annulerRemplacement(): void {
    this.remplacement = false;
    this.saisie = '';
    this.effacerRetours();
  }

  enregistrer(): void {
    if (this.occupe) return;
    const cle = this.saisie.trim();
    // Vidé avant même la réponse : une clé refusée n'a pas à rester à l'écran.
    this.saisie = '';
    this.effacerRetours();
    if (!cle) {
      this.erreur = 'Collez votre clé dans le champ avant de valider.';
      return;
    }
    if (!formeDeCleValide(cle)) {
      this.erreur = "Ce texte ne ressemble pas à une clé d'API Albert : vérifiez que vous l'avez copiée en entier, sans espace.";
      return;
    }

    this.occupe = true;
    this.albert.verifierCle(cle).subscribe({
      next: () => {
        this.occupe = false;
        this.retenir(cle);
      },
      error: err => {
        this.occupe = false;
        this.erreur = this.messageErreur(err, "La clé n'a pas pu être vérifiée : elle n'a pas été retenue.");
        if (err?.error?.error === 'CLE_PERSONNELLE_DESACTIVEE') this.autorisee = false;
      },
    });
  }

  demanderRetrait(): void {
    this.confirmationRetrait = true;
    this.remplacement = false;
    this.saisie = '';
    this.effacerRetours();
  }

  annulerRetrait(): void {
    this.confirmationRetrait = false;
  }

  retirer(): void {
    this.cles.retirer();
    this.apercu = null;
    this.confirmationRetrait = false;
    this.effacerRetours();
    // La disponibilité d'Albert dépend de la clé : l'état mémorisé n'est plus le bon.
    this.statutAlbert.oublier();
    this.message = "Clé retirée de ce navigateur : vos appels d'IA repassent par la clé de l'application.";
  }

  private retenir(cle: string): void {
    const conservation = this.cles.enregistrer(cle);
    if (conservation === 'impossible') {
      this.erreur = "Votre compte n'a pas pu être identifié : la clé n'a pas été retenue. Reconnectez-vous, puis réessayez.";
      return;
    }
    this.apercu = this.cles.apercu();
    this.remplacement = false;
    this.statutAlbert.oublier();
    this.message = MESSAGES_CONSERVATION[conservation];
  }

  private effacerRetours(): void {
    this.erreur = '';
    this.message = '';
  }

  private messageErreur(err: any, defaut: string): string {
    return err?.error?.detail || MESSAGES_ERREUR[err?.error?.error] || defaut;
  }
}
