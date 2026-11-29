import { Component, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';
import { MenuSectionsService, SECTION, SectionKey } from '../../app.sections';
import packageJson from '../../../../package.json';

interface HomeCard {
    title: string;
    description: string;
    icon: string;
    routerLink: string;
}

interface ClimateHazard {
    label: string;
    icon: string;
}

/** Un module tel que la page d'accueil le présente. */
interface ModuleAccueil {
    key: SectionKey;
    /** Nom du module — celui qu'il donne à l'application, pas le libellé du menu. */
    nom: string;
    icon: string;
    /** La phrase qui dit ce que le module apporte, sous le grand titre. */
    baseline: string;
    raccourcis: HomeCard[];
}

/**
 * Contenu propre à chaque module : sa baseline et ses raccourcis.
 *
 * `Record<SectionKey, …>` et non un tableau : ajouter une section à
 * `app.sections.ts` ne compile plus tant que son contenu n'est pas écrit ici.
 * C'est voulu — une section montable dont l'accueil ne dirait rien passerait
 * inaperçue, alors qu'une erreur de compilation ne passe pas.
 *
 * Les routes visées sont celles du menu (`app.menu.ts`). Certaines demandent un
 * rôle de saisie : la page d'accueil ne filtre pas les raccourcis un par un —
 * c'est le `RoleGuard` de la route qui tranche, et le texte du raccourci dit
 * assez ce qu'il ouvre. Une section **entière** réservée à un rôle (Bilan
 * thermique : ADMIN) n'apparaît pas du tout sans ce rôle : `MenuSectionsService`
 * la retire des choix et des sections actives.
 */
const CONTENU_MODULES: Record<SectionKey, { baseline: string; raccourcis: HomeCard[] }> = {
    [SECTION.BATIMENTS]: {
        baseline: 'Adaptation des Bâtiments au Climat de Demain',
        raccourcis: [
            {
                title: 'Formulaire',
                description: "Saisir manuellement les données d'un site (bâtiment, section, indicateurs).",
                icon: 'pi pi-file-edit',
                routerLink: '/app/batdata/manual-fill/formulaires/siteform'
            },
            {
                title: 'Statistiques du parc',
                description: "Statistiques du parc : distributions et indicateurs agrégés sur l'ensemble des bâtiments.",
                icon: 'pi pi-chart-bar',
                routerLink: '/app/batdata/analyse/frontend-stats-v2'
            },
            {
                title: 'Carte',
                description: "Visualiser et croiser les données des bâtiments sur une carte interactive.",
                icon: 'pi pi-map',
                routerLink: '/app/batdata/auto-fill/map'
            }
        ]
    },
    [SECTION.PERFORMANCES_REELLES]: {
        baseline: 'Ce que les compteurs ont réellement mesuré',
        raccourcis: [
            {
                title: 'Consulter les relevés',
                description: "Les séries importées, compteur par compteur, avec leurs manques et leurs ruptures.",
                icon: 'pi pi-chart-line',
                routerLink: '/app/real-performances/view'
            },
            {
                title: 'Analyse de performance',
                description: "La consommation théorique ajustée sur les degrés-jours, et l'écart au relevé.",
                icon: 'pi pi-calculator',
                routerLink: '/app/real-performances/analysis'
            },
            {
                title: 'Degrés-heures',
                description: "L'écart cumulé à une température de référence, en °C·h, sur la période choisie.",
                icon: 'pi pi-sun',
                routerLink: '/app/real-performances/degree-hours'
            }
        ]
    },
    [SECTION.BILAN_THERMIQUE]: {
        baseline: "Le comportement thermique d'un bâtiment, heure par heure",
        raccourcis: [
            {
                title: 'Environnement',
                description: "Le bâtiment et ce qui l'entoure en 3D : accolés, voisins, arbres, relief.",
                icon: 'pi pi-map-marker',
                routerLink: '/app/thermal-balance/environment'
            },
            {
                title: 'Calcul et résultats',
                description: "Besoins de chaud et de froid, heures de surchauffe, flux paroi par paroi.",
                icon: 'pi pi-chart-bar',
                routerLink: '/app/thermal-balance/run'
            },
            {
                title: 'Parc',
                description: "Le mappage des données d'entrée, et la chaîne rejouée sur tout le groupe.",
                icon: 'pi pi-sitemap',
                routerLink: '/app/thermal-balance/parc'
            }
        ]
    }
};

/**
 * Page d'accueil.
 *
 * Rendue hors layout applicatif (empty-layout). Elle présente le choix des
 * sections du menu latéral, puis **un bloc par module retenu**, et rien pour un
 * module décoché : raccourcis et texte de présentation suivent les préférences,
 * comme le fait déjà le menu.
 *
 * C'est ici que se règlent les sections du menu, et nulle part ailleurs : la
 * page est la seule qui soit hors du layout, donc la seule depuis laquelle on
 * puisse décocher la section où l'on se trouve sans se couper le chemin du
 * retour.
 */
@Component({
    selector: 'app-home',
    standalone: true,
    imports: [CommonModule, RouterModule],
    templateUrl: './home.component.html',
    styleUrl: './home.component.scss'
})
export class HomeComponent {
    private readonly menuSections = inject(MenuSectionsService);

    /**
     * Sections proposées au choix, dans l'ordre du menu — celles que les rôles
     * de l'utilisateur ouvrent. Signal : la liste suit le chargement du profil.
     */
    readonly sectionsOptionnelles = this.menuSections.options;

    /** Sections retenues — signal : le template se rafraîchit de lui-même. */
    readonly sectionsActives = this.menuSections.sections;

    /** Nom composé des sections retenues, affiché en grand (cf app.sections.ts). */
    readonly nomApplication = this.menuSections.nomApplication;

    /** Version affichée dans le badge : celle du `package.json`, et non une saisie. */
    readonly version = packageJson.version;

    /** Exposé pour le `ngSwitch` du gabarit, qui compare la clé du module. */
    readonly SECTION = SECTION;

    /**
     * Modules à présenter, dans l'ordre du menu.
     *
     * `computed` et non un accesseur : un accesseur fabriquerait de nouveaux
     * objets à chaque passe de détection de changements, et le `*ngFor` du
     * gabarit détruirait puis recréerait ses vues sans fin (NG0103). Le
     * `trackBy` ci-dessous est la seconde ligne de défense.
     */
    readonly modulesRetenus = computed<ModuleAccueil[]>(() => {
        const actives = this.sectionsActives();
        return this.sectionsOptionnelles()
            .filter(section => actives.includes(section.key))
            .map(section => ({
                key: section.key,
                nom: section.nomApplication,
                icon: section.icon,
                ...CONTENU_MODULES[section.key]
            }));
    });

    /**
     * Vrai dès que deux modules sont retenus : le nom de chaque bloc n'est alors
     * plus une redite du grand titre, et s'affiche.
     */
    readonly plusieursModules = computed(() => this.modulesRetenus().length > 1);

    /**
     * Cible du bouton « Accéder à l'application » : la première section
     * retenue.
     *
     * `/app` redirige vers `batdata` (cf app.routes.ts) ; y envoyer un
     * utilisateur qui a décoché « Bâtiments » le ferait atterrir sur une page
     * absente de son propre menu, sans rien pour en sortir. Faute de section
     * retenue, on garde `/app` : il n'y a pas d'autre page d'application, et le
     * message d'avertissement dit ce qui se passe.
     */
    readonly cibleApplication = computed(() => {
        const premiere = this.sectionsOptionnelles().find(
            section => this.sectionsActives().includes(section.key)
        );
        return premiere ? premiere.accueil : '/app';
    });

    estActive(key: SectionKey): boolean {
        return this.sectionsActives().includes(key);
    }

    basculer(key: SectionKey): void {
        this.menuSections.basculer(key);
    }

    parCle(_index: number, module: ModuleAccueil): SectionKey {
        return module.key;
    }

    parLien(_index: number, card: HomeCard): string {
        return card.routerLink;
    }

    // Les 7 aléas climatiques couverts par la méthode ABCD du Cerema.
    readonly hazards: ClimateHazard[] = [
        { label: 'Vagues de chaleur', icon: 'pi pi-sun' },
        { label: 'Sécheresses', icon: 'pi pi-circle-off' },
        { label: 'Fortes pluies', icon: 'pi pi-cloud-download' },
        { label: 'Tempêtes et vents extrêmes', icon: 'pi pi-bolt' },
        { label: 'Épisodes de grêle', icon: 'pi pi-cloud' },
        { label: 'Montée du niveau de la mer', icon: 'pi pi-wave-pulse' },
        { label: 'Feux de forêt', icon: 'pi pi-exclamation-triangle' }
    ];
}
