import { AfterViewInit, Component, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';

import { FilterService } from '../../../shared/filter_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';
import { GroupTemplateEditorComponent } from '../group-template-editor/group-template-editor.component';
import { DashboardTemplateEditorComponent } from '../dashboard-template-editor/dashboard-template-editor.component';
import { MapPageSettingsComponent } from '../map-page-settings/map-page-settings.component';
import { MasquageSettingsComponent } from '../masquage-settings/masquage-settings.component';
import { RapportSettingsComponent } from '../rapport-settings/rapport-settings.component';
import { FormLayoutSettingsComponent } from '../form-layout-settings/form-layout-settings.component';
import { AgentPanelComponent, PropositionPourLaPage } from '../../../shared/agent-panel/agent-panel.component';
import { CardTemplate } from '../../../shared/identity-card/identity-card-template.model';
import { DashboardTemplate } from '../../../shared/dashboard/dashboard-template.model';
import { MapPageTemplate } from '../../../shared/map-page/map-page-template.model';
import { MethodeDuRapport } from '../../../shared/rapport/rapport-rendu';
import { OrganisationFormulaire } from '../../../shared/form-layout/organisation-formulaire';

/** Section de cette page qui montre le travail de chaque agent. */
const SECTION_DE_AGENT: Record<string, string> = {
  carte: 'carte',
  tableau: 'tableau',
  page_carte: 'carto',
  formulaires: 'formulaires',
};

/**
 * Paramétrage d'un groupe, en une seule page et six blocs distincts :
 *
 * 1. la **carte d'identité** d'un bâtiment (`usergroup.template`) ;
 * 2. le **tableau de bord statistique** (`usergroup.globaltemplate`) ;
 * 3. la **page carte géographique** (`usergroup.maptemplate`) ;
 * 4. le **masquage des champs** par origine de leur valeur
 *    (`usergroup.masquage`) ;
 * 5. le **plan du rapport de parc** (`usergroup.rapporttemplate`) ;
 * 6. l'**organisation des formulaires de saisie** — sections, sous-sections
 *    et champs rangés dans chacune (`usergroup.formtemplate`). Sans réglage,
 *    le formulaire garde son organisation automatique.
 *
 * Les cinq réglages vivent dans la même ligne de `usergroup` et portent tous
 * sur le groupe sélectionné : les séparer en deux pages obligeait à choisir le
 * groupe deux fois, et laissait croire qu'il s'agissait de deux objets
 * différents.
 *
 * **Les blocs 2 et 5 se tiennent par la main**, et c'est pour cela qu'ils sont
 * sur la même page : un plan de rapport ne définit aucun graphique, il **cite**
 * les éléments du tableau de bord par identifiant. Le bloc 5 renvoie donc au
 * bloc 2 (`allerAuBloc`) plutôt que de redoubler ses réglages.
 *
 * **Deux choix de forme, et chacun a sa raison :**
 *
 * - un **sommaire qui fait défiler**, et non des onglets : les cinq éditeurs
 *   restent montés, donc une modification non enregistrée ne se perd pas en
 *   passant de l'un à l'autre. C'est aussi ce qui évite qu'un aperçu Plotly se
 *   dessine dans un conteneur caché, donc sans dimensions ;
 * - un **sélecteur de groupe unique**, en tête. Les deux éditeurs embarquaient
 *   le leur ; ils ne l'ont plus, et reçoivent la sélection de cette page.
 *
 * Chaque bloc peut être replié par l'utilisateur. Le replier après coup est
 * sans danger : l'éditeur a déjà été affiché, et ses aperçus dessinés.
 *
 * L'assistant IA occupe la colonne de droite. Il lit le template affiché par
 * l'éditeur concerné et lui rend ses propositions : **rien n'est enregistré**,
 * l'utilisateur juge l'aperçu puis enregistre lui-même dans le bloc.
 */
@Component({
  standalone: true,
  selector: 'app-group-settings',
  imports: [
    CommonModule, GroupKindSelectorComponent,
    GroupTemplateEditorComponent, DashboardTemplateEditorComponent,
    MapPageSettingsComponent, MasquageSettingsComponent,
    RapportSettingsComponent, FormLayoutSettingsComponent, AgentPanelComponent,
  ],
  templateUrl: './group-settings.component.html',
  styleUrls: ['./group-settings.component.scss']
})
export class GroupSettingsComponent implements AfterViewInit {

  constructor(public filterService: FilterService) {}

  readonly sections = [
    { cle: 'carte',   numero: 1, titre: "Carte d'identité" },
    { cle: 'tableau', numero: 2, titre: 'Tableau de bord' },
    { cle: 'carto',   numero: 3, titre: 'Page carte' },
    { cle: 'masques', numero: 4, titre: 'Masquage' },
    { cle: 'rapport', numero: 5, titre: 'Rapport de parc' },
    { cle: 'formulaires', numero: 6, titre: 'Formulaires' },
  ];

  replie: Record<string, boolean> = {};

  /**
   * Les méthodes du parc, lues dans le sélecteur plutôt que redemandées — même
   * parti que la page d'analyse (`frontend_statsv2.methodesDuParc`). Il les a
   * déjà filtrées sur le `calculation` du parc, avec la convention du serveur
   * (liste vide = toutes les méthodes).
   *
   * Posées dans un champ et non rendues par un getter : un getter rendrait un
   * tableau neuf à chaque cycle, donc une entrée `[methodes]` toujours
   * « changée » — `ngOnChanges` du bloc 5 se déclencherait sans fin. Le
   * sélecteur met `kinds` à jour **avant** d'émettre `groupChanged`
   * (`applyGroupChange`), si bien que les lire ici est exact.
   */
  methodesDuGroupe: MethodeDuRapport[] = [];

  /**
   * Les deux gros éditeurs n'ont plus de sélecteur : ils reçoivent la
   * sélection d'ici. Les deux panneaux de réglage, eux, la reçoivent par leur
   * `[groupId]`, qu'Angular met à jour tout seul.
   *
   * Appels explicites plutôt qu'un service observable : `FilterService` ne
   * publie rien, il porte des champs. Les câbler ici est honnête et visible ;
   * un observable ajouté pour l'occasion aurait touché toutes les pages qui
   * lisent ce service.
   */
  @ViewChild(GroupTemplateEditorComponent) private carte?: GroupTemplateEditorComponent;
  @ViewChild(DashboardTemplateEditorComponent) private tableau?: DashboardTemplateEditorComponent;
  @ViewChild(MapPageSettingsComponent) private pageCarte?: MapPageSettingsComponent;
  @ViewChild(FormLayoutSettingsComponent) private formulaires?: FormLayoutSettingsComponent;
  @ViewChild(GroupKindSelectorComponent) private selecteur?: GroupKindSelectorComponent;

  private derniereSelection: { groupId: number; kindId: number } | null = null;

  /**
   * Ce que voit l'utilisateur, modifications non enregistrées comprises : c'est
   * cela que l'agent doit lire et modifier. `null` : l'éditeur n'a pas fini de
   * charger, le serveur repart du template enregistré.
   */
  readonly fournirContexte = (agentId: string): unknown => {
    switch (agentId) {
      case 'carte': return { template: this.carte?.templateAffiche() ?? null };
      case 'tableau': return { template: this.tableau?.templateAffiche() ?? null };
      case 'page_carte': return { template: this.pageCarte?.templateAffiche() ?? null };
      case 'formulaires': return { template: this.formulaires?.organisationAffichee() ?? null };
      default: return {};
    }
  };

  /** Pose la proposition dans son éditeur et l'y montre : l'aperçu permet de la juger. */
  appliquerProposition({ agentId, proposition }: PropositionPourLaPage): void {
    if (proposition.type === 'wfs') {
      // Écrite pour toute l'instance : c'est la section des flux qui la demande
      // à confirmer et dit ce que le service a accepté.
      if (agentId !== 'page_carte') return;
      this.aller(SECTION_DE_AGENT[agentId]);
      this.pageCarte?.appliquerPropositionWfs(proposition);
      return;
    }
    if (proposition.type !== 'template' || !proposition.template) return;

    switch (agentId) {
      case 'carte':
        this.carte?.appliquerProposition(proposition.template as CardTemplate);
        break;
      case 'tableau':
        this.tableau?.appliquerProposition(proposition.template as DashboardTemplate);
        break;
      case 'page_carte':
        this.pageCarte?.appliquerProposition(proposition.template as MapPageTemplate, proposition.diff);
        break;
      case 'formulaires':
        this.formulaires?.appliquerProposition(proposition.template as OrganisationFormulaire);
        break;
      default:
        return;
    }
    this.aller(SECTION_DE_AGENT[agentId]);
  }

  /**
   * Rejoue la sélection si elle est arrivée avant que les blocs n'existent.
   *
   * Aujourd'hui elle ne peut pas : le sélecteur l'émet depuis ses réponses
   * HTTP, donc après la création de la vue. Mais le jour où la liste des
   * groupes serait servie depuis un cache, les deux éditeurs resteraient
   * vides sans que rien ne le dise — c'est une panne muette, et deux lignes
   * suffisent à l'écarter.
   */
  ngAfterViewInit(): void {
    if (this.derniereSelection) {
      this.onSelectionReady(this.derniereSelection);
    }
  }

  onSelectionReady(selection: { groupId: number; kindId: number }): void {
    this.derniereSelection = selection;
    this.carte?.onSelectionReady(selection);
    this.tableau?.onSelectionReady(selection);
    this.relireLesMethodes();
  }

  onGroupChanged(groupId: number): void {
    this.carte?.onGroupChanged(groupId);
    this.tableau?.onGroupChanged(groupId);
    this.relireLesMethodes();
  }

  private relireLesMethodes(): void {
    this.methodesDuGroupe = (this.selecteur?.kinds ?? [])
      .map(kind => ({ kind_id: kind.id, nom: kind.name }));
  }

  onKindChanged(kindId: number): void {
    this.carte?.onKindChanged(kindId);
    this.tableau?.onKindChanged(kindId);
  }

  basculer(cle: string): void {
    this.replie[cle] = !this.replie[cle];
  }

  aller(cle: string): void {
    const section = document.getElementById(`gs-${cle}`);
    if (!section) return;
    // Déplier avant de faire défiler : amener l'utilisateur devant un bloc
    // replié passerait pour une page cassée.
    this.replie[cle] = false;
    section.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}
