import { Injectable } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';
import { BackendRequestManager } from '../shared/backend-request-manager';

/**
 * Les blocs de module d'un affichage : résultats des Performances réelles et du
 * Bilan thermique, lus à travers les seuls éléments que l'administrateur du
 * groupe a posés dans le paramétrage.
 *
 * **Deux choses à savoir avant d'appeler.**
 *
 * 1. **Aucune requête ne nomme un bloc.** Il n'y a pas de paramètre pour le
 *    dire : le serveur lit le template du groupe et construit ce qu'il déclare.
 *    Un bloc absent de `blocs` se trouve dans `refuses`, avec la phrase qui
 *    explique quel geste l'ouvrirait. Ne pas confondre `refuses` (personne ne
 *    l'a affiché) avec `erreurs` (le bloc est déclaré mais illisible) :
 *    l'utilisateur n'a pas la même chose à faire dans les deux cas.
 * 2. **Le module Bilan thermique reste fermé.** Ces deux routes ne l'ouvrent
 *    pas : elles rendent des grandeurs, jamais les pages, les tâches ni les
 *    catalogues du module. Un membre du groupe y lit un flux par paroi parce
 *    qu'un administrateur l'a mis à l'écran, pas parce qu'il porte un rôle.
 */

/** Une distribution, même forme que celle de `statsgetdistrib`. */
export interface BlocDistribution {
  bins: { bin_start: number; bin_end: number; count: number }[];
  range: { min: number; max: number };
  count: number;
  valid_count: number;
  /** Bâtiments à `-1` : non lisibles, comptés à part, jamais dans les classes. */
  incomplets: number;
  min: number | null;
  max: number | null;
  mean: number | null;
  median: number | null;
  q1: number | null;
  q3: number | null;
}

/**
 * Les deux lectures d'une même grandeur : recoupée par le contrôle qualité, et
 * brute. Le serveur rend toujours les deux — `exclure_dqc_invalide` est un
 * réglage du template, et le laisser arriver de la requête permettrait à
 * n'importe quel appel de défaire le recoupement réglé par l'administrateur.
 */
export interface BlocDeuxLectures {
  distribution: BlocDistribution;
  distribution_sans_recoupement: BlocDistribution;
}

export interface ReponseBlocs {
  ok: boolean;
  group_id: number;
  /** Les blocs construits, indexés par leur nom (`bt.flux`, `pr.gains`…). */
  blocs: Record<string, any>;
  /** Les blocs qu'aucun élément du template ne déclare, avec le motif. */
  refuses: Record<string, string>;
  /** Les blocs déclarés dont la construction a échoué, avec la cause. */
  erreurs: Record<string, string>;
}

export interface ReponseBlocsFiche extends ReponseBlocs {
  bat_id: number;
  /** L'étude de bilan thermique retrouvée, ou `null` : la plupart n'en ont pas. */
  etude_id: number | null;
}

export interface ReponseBlocsParc extends ReponseBlocs {
  /**
   * `disponible: false` n'est pas une erreur. La population des blocs de parc
   * est celle du **filtre final** — les deux filtres —, et tant que le second
   * n'est pas posé elle n'existe pas. `motif` le dit en toutes lettres : il est
   * fait pour être affiché, pas pour être traduit.
   */
  population: { disponible: boolean; batiments: number; motif: string | null };
}

@Injectable({ providedIn: 'root' })
export class ModuleBlocksService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  /**
   * Les blocs de la carte d'identité d'un bâtiment.
   *
   * Un seul appel pour tous les blocs déclarés, et non un par bloc : c'est ce
   * qui permet à la requête de ne nommer aucun bloc.
   */
  blocsDeLaFiche(groupId: number, batId: number | string): Observable<ReponseBlocsFiche> {
    const params = new HttpParams()
      .set('group_id', String(groupId))
      .set('bat_id', String(batId));
    return this.backendRequestManager.get<ReponseBlocsFiche>(
      this.applicationConfigService.getEndpointFor('/v1/fichemodulesget'), { params });
  }

  /**
   * Les blocs du tableau de bord, sur la population des deux filtres.
   *
   * Les filtres sont passés tels que les reçoivent `statsgetdata` et
   * `statsgetdistrib` : la population décrite doit être **la même** que celle
   * des autres graphiques de la page, sans quoi deux histogrammes côte à côte
   * décriraient deux parcs. POST pour la même raison que ces deux routes : un
   * filtre dépasse vite la ligne de requête.
   */
  blocsDuParc(groupId: number, filtrePrincipal: any[], filtreSecondaire: any[],
              bins?: number): Observable<ReponseBlocsParc> {
    return this.backendRequestManager.post<ReponseBlocsParc>(
      this.applicationConfigService.getEndpointFor('/v1/parcmodulesget'),
      {
        group_id: groupId,
        filtre_principal: filtrePrincipal,
        filtre_secondaire: filtreSecondaire,
        ...(bins === undefined ? {} : { bins }),
      });
  }
}

/**
 * Le nom du bloc que déclare chaque type d'élément.
 *
 * **Miroir de `BLOCS_CARTE` et `BLOCS_TABLEAU` de `display/capacites.py`**, qui
 * est la source unique. La correspondance n'est pas mécanique — `pr_dqc_recap`
 * déclare `parc.pr.qualite` —, donc elle se recopie, et c'est le seul endroit
 * du frontend où elle le fait.
 *
 * Si les deux divergent, l'élément cherchera un bloc que le serveur ne rend
 * jamais : il s'affichera **vide, sans erreur**. C'est pourquoi tout renderer
 * passe par `blocDe()` plutôt que par une chaîne écrite sur place, et pourquoi
 * un bloc introuvable doit afficher le message de `refuses` et non un blanc.
 */
export const BLOC_DE_L_ELEMENT_DE_FICHE: Record<string, string> = {
  pr_releves: 'pr.releves',
  pr_qualite: 'pr.qualite',
  pr_gains: 'pr.gains',
  pr_degres_heures: 'pr.degres_heures',
  bt_besoins: 'bt.besoins',
  bt_flux: 'bt.flux',
  bt_meteo: 'bt.meteo',
  bt_enveloppe: 'bt.enveloppe',
  bt_sol: 'bt.sol',
};

/** Même miroir, pour le tableau de bord. */
export const BLOC_DE_L_ELEMENT_DE_PARC: Record<string, string> = {
  pr_dqc_recap: 'parc.pr.qualite',
  pr_gains_dist: 'parc.pr.gains',
  pr_dh_dist: 'parc.pr.degres_heures',
  bt_meteo_dist: 'parc.bt.meteo',
};

/**
 * Ce qu'il y a à montrer pour un élément de module : son bloc, ou la phrase qui
 * dit pourquoi il n'y en a pas.
 *
 * Les trois états sont distincts et aucun ne doit se rendre par un blanc :
 *
 * - `donnees` : le bloc est là ;
 * - `refus` : aucun élément du template ne le déclare — cela ne devrait pas
 *   arriver pour un élément présent à l'écran, et si cela arrive, c'est que le
 *   miroir ci-dessus a divergé du serveur. L'afficher le fait voir ;
 * - `erreur` : le bloc est déclaré et sa construction a échoué (table absente,
 *   étude supprimée). L'utilisateur peut agir, à condition qu'on le lui dise.
 */
export function blocDe(
  reponse: ReponseBlocs | null,
  typeElement: string,
  table: Record<string, string>,
): { donnees: any | null; refus: string | null; erreur: string | null } {
  const nom = table[typeElement];
  if (!reponse || !nom) {
    return { donnees: null, refus: null, erreur: null };
  }
  return {
    donnees: reponse.blocs?.[nom] ?? null,
    refus: reponse.refuses?.[nom] ?? null,
    erreur: reponse.erreurs?.[nom] ?? null,
  };
}
