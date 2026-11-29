import { Injectable } from '@angular/core';
import { Observable, catchError, shareReplay, throwError } from 'rxjs';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { ApplicationConfigService } from '@cadriciel/core';

/** Un nom réservé, tel que le décrit `transversalite.documentation`. */
export interface ReservedName {
  nom: string;
  colonne: string;
  unite: string;
  type: string;
  echelle: 'batiment' | 'site';
  echelle_libelle: string;
  regle: string | null;
  regle_libelle: string;
  /** Nom de la colonne à tester avant d'utiliser cette valeur, ou null. */
  couverture: string | null;
  /** Aide HTML, celle que l'import pose sur l'input. */
  aide: string;
}

/** Réponse de `GET v1/transversalitecatalogueget`. */
export interface ReservedNamesCatalogue {
  prefixes: string[];
  pieges: { titre: string; texte: string }[];
  sources: { source: 'bilan_thermique' | 'performance_reelle'; libelle: string; entrees: ReservedName[] }[];
}

/**
 * Le catalogue des noms réservés (transversalité, lot 9). **Source unique** :
 * aucun nom n'est recopié dans le frontend (risque R14) — la page d'import des
 * méthodes et les pages d'aide le lisent ici. Lu une fois par session ; un
 * échec n'est pas gardé, l'appel suivant relit.
 */
@Injectable({ providedIn: 'root' })
export class TransversaliteService {
  private catalogue$?: Observable<ReservedNamesCatalogue>;

  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  getCatalogue(): Observable<ReservedNamesCatalogue> {
    this.catalogue$ ??= this.backendRequestManager.get<ReservedNamesCatalogue>(
      this.applicationConfigService.getEndpointFor('/v1/transversalitecatalogueget'),
    ).pipe(
      catchError(err => {
        this.catalogue$ = undefined;
        return throwError(() => err);
      }),
      shareReplay(1),
    );
    return this.catalogue$;
  }
}
