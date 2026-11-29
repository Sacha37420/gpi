import { Injectable, signal } from '@angular/core';
import { TbOpenResponse } from '../../services/thermal_balance_service';

/**
 * Sélection site + bâtiment partagée entre les quatre pages du module.
 *
 * Le groupe, lui, reste dans `FilterService.group_id`, comme pour le reste de
 * pyabcd : changer de groupe ailleurs dans l'application vaut aussi ici.
 * `groupId` mémorise le groupe auquel appartiennent `idSite` et `idBatiment`,
 * pour les oublier si le groupe a changé entre deux pages.
 *
 * Service racine : il survit à la navigation entre pages, pas au
 * rechargement du navigateur.
 */
@Injectable({ providedIn: 'root' })
export class TbSelectionService {
  groupId: number | null = null;
  idSite: string | null = null;
  idBatiment: string | null = null;

  /** Dernière étude ouverte pour la sélection courante. */
  readonly opened = signal<TbOpenResponse | null>(null);

  /** Étude existante du bâtiment choisi, **consultée sans être ouverte** :
   *  l'utilisateur n'a pas le rôle d'écrire (lot 6, page Calcul en lecture
   *  seule). null dès qu'une étude est ouverte, ou qu'il n'y en a pas. */
  readonly consulted = signal<number | null>(null);

  /** Oublie le site, le bâtiment et l'étude ; rattache la sélection à `groupId`. */
  reset(groupId: number | null): void {
    this.groupId = groupId;
    this.idSite = null;
    this.idBatiment = null;
    this.opened.set(null);
    this.consulted.set(null);
  }
}
