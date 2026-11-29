import { Injectable } from '@angular/core';
import { HttpHeaders, HttpParams } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable, forkJoin, of } from 'rxjs';
import { map, switchMap, catchError } from 'rxjs/operators';
import { Group } from '../components/groupEntities';
import { ValueMasquage } from './bat_service';
import { ApplicationConfigService } from '@cadriciel/core';
import { DemandeInstantane, InstantaneParc } from '../shared/rapport/rapport-instantane.model';
import { OrganisationFormulaire } from '../shared/form-layout/organisation-formulaire';

/**
 * Réglage de masquage d'un groupe, tel que `/v1/groupgetmasquage` le rend.
 *
 * `masquage` est ce qui est enregistré (null si le groupe n'a rien réglé) ;
 * `effectif` est ce que le formulaire appliquera, défaut compris. Les deux
 * diffèrent dès qu'un réglage ne nomme qu'une partie des origines.
 */
export interface GroupMasquage {
  masquage: string | null;
  effectif: { origines: { [origine: string]: ValueMasquage } };
  /** Vocabulaire du serveur, pour qu'un écran de réglage ne le recopie pas. */
  etats: ValueMasquage[];
  origines: string[];
}


@Injectable({ providedIn: 'root' })
export class GroupService {
  constructor(
      private backendRequestManager: BackendRequestManager,
      private applicationConfigService: ApplicationConfigService
    ) {}
  /**
   * Tous les groupes visibles : pour un ADMIN, l'ensemble de l'instance. À
   * réserver aux écrans d'administration ; une page de travail emploie
   * `getAccessibleGroups`.
   */
  getGroupList(): Observable<Group[]> {
    const url = "/v1/grouplist";
    return this.backendRequestManager.get<Group[]>(this.applicationConfigService.getEndpointFor(url));
  }

  /** Les groupes dont l'utilisateur est membre, administrateur compris. */
  getAccessibleGroups(): Observable<Group[]> {
    const url = "/v1/grouplist?scope=membre";
    return this.backendRequestManager.get<Group[]>(this.applicationConfigService.getEndpointFor(url));
  }
  setGroup(group: Group): Observable<any> {
    const url = "/v1/groupadd";
  
    // Crée un body x-www-form-urlencoded
    let body = new HttpParams()
      .set('group_name', group.name)
      .set('emails', group.emails || '')
      .set('calculation', group.calculation || '');
  
    return this.backendRequestManager.post(
      this.applicationConfigService.getEndpointFor(url),
      body.toString(),   // transforme en string "group_name=xxx&emails=yyy"
      {
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
      }
    );
  }
  
  /** Rend `thermal_studies_deleted` : études « Bilan thermique » supprimées avec le groupe. */
  removeGroup(group: Group): Observable<{ group_name: string; status: string; thermal_studies_deleted?: number }> {
    const url = "/v1/groupremove";
    return this.backendRequestManager.delete(this.applicationConfigService.getEndpointFor(url), {body:{"group_name": group.name}});
  }

  getIdTemplate(groupId: number): Observable<{ template: string | null }> {
    const url = `/v1/groupgetidtemplate?group_id=${groupId}`;
    return this.backendRequestManager.get<{ template: string | null }>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  getGlobalTemplate(groupId: number): Observable<{ globaltemplate: string | null }> {
    const url = `/v1/groupgetglobaltemplate?group_id=${groupId}`;
    return this.backendRequestManager.get<{ globaltemplate: string | null }>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  setGlobalTemplate(groupId: number, globaltemplate: object | null):
      Observable<{ message: string; avertissements: string[] }> {
    const url = '/v1/groupsetglobaltemplate';
    return this.backendRequestManager.post<{ message: string; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, globaltemplate: globaltemplate ? JSON.stringify(globaltemplate) : null },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /** `avertissements` : ce que le gardien absorbe sans refuser. À AFFICHER. */
  setIdTemplate(groupId: number, template: object | null):
      Observable<{ message: string; avertissements: string[] }> {
    const url = "/v1/groupsetidtemplate";
    return this.backendRequestManager.post<{ message: string; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, template: template ? JSON.stringify(template) : null },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Template de page carte géographique (usergroup.maptemplate) : sommaire à
   * catégories des fonds, bulles au clic et au survol, déplacement des points.
   * Troisième template du groupe, distinct de `template` et `globaltemplate`.
   */
  getMapTemplate(groupId: number): Observable<{ maptemplate: string | null }> {
    const url = `/v1/groupgetmaptemplate?group_id=${groupId}`;
    return this.backendRequestManager.get<{ maptemplate: string | null }>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  /**
   * `avertissements` est rendu avec le 200 : le gardien côté serveur refuse en
   * 400 ce qui casse le rendu, et signale sans bloquer ce qu'il absorbe
   * (fond inconnu, catégorie vide, infobulle trop longue). À AFFICHER :
   * un avertissement qu'on jette est un avertissement qu'on apprend à ignorer.
   */
  setMapTemplate(groupId: number, maptemplate: object | null):
      Observable<{ message: string; avertissements: string[] }> {
    const url = '/v1/groupsetmaptemplate';
    return this.backendRequestManager.post<{ message: string; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, maptemplate: maptemplate ? JSON.stringify(maptemplate) : null },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Masquage des champs du formulaire par **origine** de leur valeur
   * (`usergroup.masquage`). Quatrième réglage du groupe, à côté des trois
   * templates, et de même forme : JSON libre, gardien côté serveur.
   *
   * `effectif` est le réglage réellement appliqué, défaut compris : un écran
   * de réglage l'affiche sans avoir à reproduire la règle de repli. `etats` et
   * `origines` sont le vocabulaire, pour la même raison.
   */
  getMasquage(groupId: number): Observable<GroupMasquage> {
    const url = `/v1/groupgetmasquage?group_id=${groupId}`;
    return this.backendRequestManager.get<GroupMasquage>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  /**
   * `avertissements` est rendu avec le 200, comme pour les templates : le
   * serveur refuse en 400 ce qui ne se relirait pas (un état ou une origine
   * qui n'existe pas), et signale sans bloquer ce qui est légitime mais
   * piégeux — cacher ce qu'un agent a saisi lui-même, ou cacher les origines
   * inconnues sur un parc ancien. À AFFICHER.
   */
  setMasquage(groupId: number, masquage: object | null):
      Observable<{ message: string; effectif: GroupMasquage['effectif']; avertissements: string[] }> {
    const url = '/v1/groupsetmasquage';
    return this.backendRequestManager.post<{
      message: string; effectif: GroupMasquage['effectif']; avertissements: string[]
    }>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, masquage: masquage ? JSON.stringify(masquage) : null },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Organisation des formulaires de saisie (`usergroup.formtemplate`), sixième
   * réglage du groupe. `effectif` : le réglage appliqué, ou `null` — le
   * formulaire garde alors son organisation automatique (une section par
   * méthode). Lecture ouverte aux membres : c'est le formulaire qui la lit.
   */
  getFormTemplate(groupId: number):
      Observable<{ formtemplate: string | null; effectif: OrganisationFormulaire | null; section_reste: string }> {
    const url = `/v1/groupgetformtemplate?group_id=${groupId}`;
    return this.backendRequestManager.get<{
      formtemplate: string | null; effectif: OrganisationFormulaire | null; section_reste: string
    }>(this.applicationConfigService.getEndpointFor(url));
  }

  /**
   * `null` remet l'organisation automatique. Le serveur refuse en 400 un champ
   * rangé à deux endroits ou un titre vide (`details`), et rend en 200 ses
   * `avertissements` — section vide, champ inconnu du groupe, champs laissés
   * à « Autres champs ». À AFFICHER.
   */
  setFormTemplate(groupId: number, organisation: OrganisationFormulaire | null):
      Observable<{ message: string; avertissements: string[] }> {
    const url = '/v1/groupsetformtemplate';
    return this.backendRequestManager.post<{ message: string; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, formtemplate: organisation ? JSON.stringify(organisation) : null },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Le plan de rapport de parc (`usergroup.rapporttemplate`), cinquième réglage
   * du groupe. `null` : le groupe n'en a pas, et le rapport retombe sur
   * `DEFAULT_RAPPORT_TEMPLATE`.
   *
   * Lecture ouverte aux **membres**, comme le tableau de bord : un plan ne
   * porte aucune valeur, et le refuser à ceux pour qui le rapport est écrit
   * n'aurait pas de sens.
   */
  getRapportTemplate(groupId: number): Observable<{ rapporttemplate: string | null }> {
    const url = `/v1/groupgetrapporttemplate?group_id=${groupId}`;
    return this.backendRequestManager.get<{ rapporttemplate: string | null }>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  /**
   * Écriture ADMIN. `avertissements` est rendu avec le 200, comme pour les
   * autres réglages : le serveur refuse en 400 ce qui ne se rendrait pas (un
   * élément absent du tableau de bord, un placeholder hors vocabulaire, une
   * ancre invalide) et signale sans bloquer ce qui est légitime mais piégeux —
   * une section vide, un chiffre écrit à la main dans un texte. **À AFFICHER** :
   * ce dernier est le seul garde-fou contre un chiffre que le rapport ne saura
   * pas recalculer.
   */
  setRapportTemplate(groupId: number, rapporttemplate: object | null):
      Observable<{ message: string; avertissements: string[] }> {
    const url = '/v1/groupsetrapporttemplate';
    return this.backendRequestManager.post<{ message: string; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor(url),
      {
        group_id: groupId,
        rapporttemplate: rapporttemplate ? JSON.stringify(rapporttemplate) : null,
      },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * L'instantané de parc : **un appel, une réponse, une date**.
   *
   * Populations résolues une fois, catégories calculées avec les seuils et le
   * sens déclarés par chaque méthode, complétude par indicateur, et le
   * croisement des indicateurs finaux. C'est le seul chemin du rapport : la
   * page d'analyse, elle, garde `getStatsData` et `getDistribData`, qui n'ont
   * besoin ni de la matrice ni du croisement.
   *
   * Tous ses chiffres décrivent le même parc au même moment — c'est ce qui
   * manquait à l'export du tableau de bord, qui relançait l'analyse et pouvait
   * mettre côte à côte deux figures décrivant deux états.
   */
  getParcInstantane(demande: DemandeInstantane): Observable<InstantaneParc> {
    const url = '/v1/parcinstantane';
    return this.backendRequestManager.post<InstantaneParc>(
      this.applicationConfigService.getEndpointFor(url),
      demande,
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  getStatsData(
    groupId: number,
    parameters: string[],
    filtrePrincipal: any[],
    filtreSecondaire: any[],
    withPot: boolean = false,
    potOnly: boolean = false
  ): Observable<any> {
    const url = '/v1/statsgetdata';
    return this.backendRequestManager.post<any>(
      this.applicationConfigService.getEndpointFor(url),
      {
        group_id:          groupId,
        parameters,
        filtre_principal:  filtrePrincipal,
        filtre_secondaire: filtreSecondaire,
        with_pot:          withPot,
        pot_only:          potOnly
      }
    );
  }

  getDistribData(
    groupId: number,
    parameters: string[],
    bins: number,
    filtrePrincipal: any[],
    filtreSecondaire: any[],
    withPot: boolean = false,
    potOnly: boolean = false
  ): Observable<any> {
    const url = '/v1/statsgetdistrib';
    return this.backendRequestManager.post<any>(
      this.applicationConfigService.getEndpointFor(url),
      {
        group_id:          groupId,
        parameters,
        bins,
        filtre_principal:  filtrePrincipal,
        filtre_secondaire: filtreSecondaire,
        with_pot:          withPot,
        pot_only:          potOnly
      }
    );
  }

}