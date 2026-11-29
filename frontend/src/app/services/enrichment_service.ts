import { Injectable } from '@angular/core';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';

/** Les deux parcours d'enrichissement. */
export type EnrichmentScenario = 'parc' | 'sites';

/**
 * Rapport d'un parcours. Les compteurs sont volontairement libres : le backend
 * en ajoute au fil des phases, et un front qui exigerait une forme fermée
 * casserait à chaque enrichissement du rapport.
 */
export interface EnrichmentReport {
  /** Compteurs par phase : inventaire, decouverte_rnb, geolocalisation, references, precompletion. */
  phases: { [phase: string]: { [compteur: string]: any } };
  /** Échecs d'appel, par `source:code`. **Un compteur non vide n'est pas « rien trouvé ».** */
  pannes: { [cle: string]: number };
  /**
   * Répartition des fiabilités d'appariement, par source. La clé
   * `injoignable` n'est **pas** un niveau de fiabilité : ce sont les bâtiments
   * qu'on n'a pas pu interroger du tout, et qui se confondaient auparavant
   * avec les `ecarte`.
   */
  appariements: { [source: string]: any };
  /** Jetons, coût et empreinte Albert de la phase de pré-complétion. */
  usage: { total_tokens: number; cost: number; kWh: number; kgCO2eq: number } | null;
  /**
   * Ce que le cadencement des appels a coûté et évité. `attente_s` est du
   * temps attendu **volontairement** pour rester sous les quotas : le voir
   * monter n'est pas un défaut, c'est le prix de ne pas être repoussé.
   */
  cadencement: {
    appels: number;
    attente_s: number;
    refus: { [hoteEtCode: string]: number };
    reprises_reussies: number;
    hotes_injoignables: string[];
  } | null;
  messages: string[];
  /**
   * Valeurs **prouvées mais non écrites** : appariement de fiabilité moyenne,
   * ou arbitrage indécidable entre deux sources crédibles à leur maille.
   *
   * `par_champ` est la forme à afficher : une ligne par (champ, source) avec
   * son nombre et dix exemples. Le relecteur juge **une règle** — « Surface
   * utile, 280 bâtiments depuis le DPE, maille bâtiment » — et non 280 cas.
   * `detail` est borné côté serveur ; `total` compte tout.
   */
  propositions?: {
    total: number;
    detail: EnrichmentProposition[];
    par_champ: EnrichmentPropositionsParChamp[];
  };
  /**
   * Valeurs écartées **avec leur motif**. Un rejet n'est pas une absence de
   * donnée : un champ très rejeté signale le plus souvent son aide.
   */
  rejets?: {
    total: number;
    detail: EnrichmentProposition[];
    par_motif: { [motif: string]: number };
  };
}

export interface EnrichmentProposition {
  bat_id: number | null;
  champ: string | null;
  valeur: string | null;
  source: string | null;
  fiabilite: string | null;
  maille: string | null;
  libelle_source: string | null;
  citation: string | null;
  motif: string | null;
}

export interface EnrichmentPropositionsParChamp {
  champ: string | null;
  source: string | null;
  fiabilite: string | null;
  maille: string | null;
  motif: string | null;
  nombre: number;
  exemples: {
    bat_id: number | null;
    valeur: string | null;
    libelle_source: string | null;
    citation: string | null;
  }[];
}

@Injectable({ providedIn: 'root' })
export class EnrichmentService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService
  ) {}

  /**
   * Lance un parcours d'enrichissement sur tout un groupe.
   *
   * Remplace les quatre enrichissements par API de l'ancienne page, qui
   * faisaient un appel backend par couple (bâtiment × champ). Ici un seul
   * appel : l'orchestration est côté serveur, et la réponse est un rapport.
   *
   * `avecPrefill` à faux arrête le parcours après la géolocalisation et le
   * constat des données de référence. C'est le mode à employer d'abord : il ne
   * coûte aucun budget d'inférence et permet de mesurer la qualité des
   * appariements avant de pré-compléter quoi que ce soit.
   *
   * **Appel long, et qui écrit.** Il part en tâche de fond quand c'est possible,
   * et n'est jamais rejoué : une reprise après un délai dépassé relancerait un
   * parcours peut-être encore en cours sur le serveur.
   */
  run(groupId: number, scenario: EnrichmentScenario, avecPrefill: boolean): Observable<EnrichmentReport> {
    return this.backendRequestManager.post<EnrichmentReport>(
      this.applicationConfigService.getEndpointFor('/v1/enrichmentrun'),
      { group_id: groupId, scenario, avec_prefill: avecPrefill },
      { async: this.backendRequestManager.getDispatchActive(), noRetry: true }
    );
  }
}
