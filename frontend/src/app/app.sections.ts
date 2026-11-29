import { Injectable, computed, inject, signal } from '@angular/core';
import { UserService } from '@cadriciel/core';
import { ROLE } from './app.policies';

/**
 * Sections applicatives que l'utilisateur monte ou démonte lui-même.
 *
 * Le menu latéral affiche trois choses, et dans cet ordre (cf app.menu.ts) :
 *  - la page d'accueil, toujours ;
 *  - les sections retenues ici, et elles seules ;
 *  - la section « Admin », seulement pour un ADMIN — c'est un rôle, pas une
 *    préférence : il n'est pas question de la décocher ni de la cocher.
 *
 * La clé est l'identifiant **stocké** : la renommer invalide la préférence déjà
 * enregistrée chez les utilisateurs (elle redeviendra le défaut, cf `relire`).
 * C'est elle que porte `section` sur l'entrée racine du menu ; le lien entre les
 * deux est explicite et non une coïncidence de libellés, précisément pour qu'un
 * libellé reste modifiable sans casser le tri.
 */
export const SECTION = {
    BATIMENTS: 'batiments',
    PERFORMANCES_REELLES: 'performances-reelles',
    BILAN_THERMIQUE: 'bilan-thermique',
} as const;

export type SectionKey = typeof SECTION[keyof typeof SECTION];

/** Une section proposée au choix sur la page d'accueil. */
export interface SectionOptionnelle {
    key: SectionKey;
    /** Libellé affiché — celui de l'entrée racine du menu. */
    label: string;
    /**
     * Nom que cette section donne à l'application, distinct du `label` qui
     * nomme l'entrée de menu : la section s'appelle « Bâtiments », l'outil
     * qu'elle ouvre s'appelle « ABCD ». Les noms des sections retenues se
     * composent pour former le nom affiché (cf `composerNomApplication`).
     */
    nomApplication: string;
    icon: string;
    description: string;
    /**
     * Page d'atterrissage de la section. Elle est **consultable sans rôle de
     * saisie** : la cible du bouton « Accéder à l'application » en dépend, et
     * elle ne doit pas tomber sur une page que le RoleGuard refuse.
     */
    accueil: string;
    /**
     * Rôles qui ouvrent la section, si elle en exige (au moins un, les rôles se
     * cumulent). Sans `roles`, la section est proposée à tous.
     *
     * Une section réservée n'est ni proposée au choix, ni affichée, ni comptée
     * dans le nom de l'application pour qui n'en porte aucun — même s'il l'avait
     * cochée auparavant : sa préférence est conservée, elle reprend effet si le
     * rôle lui est attribué.
     */
    roles?: string[];
}

/** Catalogue des sections facultatives, dans l'ordre du menu. */
export const SECTIONS_OPTIONNELLES: SectionOptionnelle[] = [
    {
        key: SECTION.BATIMENTS,
        label: 'Bâtiments',
        nomApplication: 'ABCD',
        icon: 'pi pi-building',
        description: "Tableau de données, carte, fiche bâtiment et statistiques du parc.",
        accueil: '/app/batdata/manual-fill/table'
    },
    {
        key: SECTION.PERFORMANCES_REELLES,
        label: 'Performances réelles',
        nomApplication: 'Performances réelles',
        icon: 'pi pi-bolt',
        description: "Relevés des capteurs, contrôle qualité, analyse de performance et degrés-heures.",
        accueil: '/app/real-performances/view'
    },
    {
        key: SECTION.BILAN_THERMIQUE,
        label: 'Bilan thermique',
        nomApplication: 'Bilan thermique',
        icon: 'pi pi-box',
        description: "Environnement 3D, enveloppe, météo horaire et calcul du bilan.",
        accueil: '/app/thermal-balance/run',
        // Tout le module est réservé à l'ADMIN, lecture comprise (backend :
        // endpoints/thermal_balance/_access.py). Les résultats projetés dans le
        // parc (colonnes « BT … ») restent lisibles par tous dans « Bâtiments ».
        roles: [ROLE.ADMIN]
    }
];

/** Vrai si la section est ouverte à un utilisateur portant ces rôles. Fonction pure. */
export function sectionAccessible(section: SectionOptionnelle, roles: readonly string[]): boolean {
    return !section.roles || section.roles.length === 0 || section.roles.some(role => roles.includes(role));
}

/**
 * Préférence par défaut : « Bâtiments » seul.
 *
 * C'est la section dont tout le reste dépend — sans parc décrit, ni les
 * performances réelles ni le bilan thermique n'ont de sujet.
 */
export const SECTIONS_PAR_DEFAUT: SectionKey[] = [SECTION.BATIMENTS];

/**
 * Séparateur des noms composés. Le point médian plutôt que « + » ou « et » :
 * l'application n'est pas la somme de trois produits, c'est un outil dont on
 * monte les parties, et le même séparateur sert déjà au badge de la page
 * d'accueil (« POC · v2.0.0 »).
 */
const SEPARATEUR_NOM = ' · ';

/**
 * Nom affiché quand **aucune** section n'est retenue — un choix valide, qui ne
 * laisse que l'accueil au menu.
 *
 * Il faut bien un nom : l'onglet du navigateur et le bandeau en portent un de
 * toute façon, et un nom vide y afficherait le repli du layout générique
 * (« Cadriciel »), qui ne dit rien de cette application. C'est le nom de la
 * section par défaut, celle vers laquelle le réglage revient.
 */
export const NOM_APPLICATION_SANS_SECTION = 'ABCD';

/**
 * Compose le nom de l'application à partir des sections retenues, dans l'ordre
 * du catalogue.
 *
 * Fonction pure, et exportée comme telle : c'est ce qui permet de la vérifier
 * sans instancier le service ni monter un composant.
 */
export function composerNomApplication(sections: readonly string[]): string {
    const noms = SECTIONS_OPTIONNELLES
        .filter(section => sections.includes(section.key))
        .map(section => section.nomApplication);
    return noms.length > 0 ? noms.join(SEPARATEUR_NOM) : NOM_APPLICATION_SANS_SECTION;
}

/**
 * Clé de stockage. Préfixée par l'application : le navigateur partage un même
 * `localStorage` entre tout ce qui est servi par l'origine.
 */
const CLE_STOCKAGE = 'pyabcd.menu.sections';

/**
 * Sections retenues par l'utilisateur, conservées dans le navigateur.
 *
 * Le choix est **par poste**, pas par compte : la page d'accueil est publique
 * (aucun `AuthGuard` sur la route `home`, cf app.routes.ts), et un visiteur non
 * connecté doit pouvoir la régler. Déménager cette préférence vers
 * `users.info` — déjà renvoyé par `/api/user` — demanderait un endpoint
 * d'écriture et ne dirait rien de l'utilisateur non authentifié.
 *
 * Toute lecture ou écriture du stockage est protégée : en navigation privée ou
 * avec les données de site bloquées, `localStorage` **lève** au lieu de rendre
 * `null`. Le défaut s'applique alors, et le réglage ne vaut que pour la session.
 */
@Injectable({ providedIn: 'root' })
export class MenuSectionsService {
    private readonly userService = inject(UserService);

    /** Préférence telle qu'enregistrée, sections réservées comprises. */
    private readonly etat = signal<SectionKey[]>(this.relire());

    /** Rôles de l'utilisateur courant — vide tant qu'il n'est pas chargé, ou hors connexion. */
    private readonly roles = computed<string[]>(() => this.userService.currentUser()?.roleActifList ?? []);

    /**
     * Sections que l'utilisateur peut choisir : celles que ses rôles ouvrent.
     * C'est la liste que la page d'accueil propose.
     */
    readonly options = computed<SectionOptionnelle[]>(
        () => SECTIONS_OPTIONNELLES.filter(section => sectionAccessible(section, this.roles()))
    );

    /**
     * Sections actives, dans l'ordre du menu : la préférence, restreinte à ce
     * que les rôles ouvrent. Signal dérivé — il suit le chargement du profil.
     */
    readonly sections = computed<SectionKey[]>(() => {
        const ouvertes = this.options().map(section => section.key);
        return this.etat().filter(key => ouvertes.includes(key));
    });

    /**
     * Nom de l'application, composé des sections retenues.
     *
     * Signal dérivé : le bandeau, l'onglet du navigateur (`app.ts`) et la page
     * d'accueil s'y abonnent et suivent d'eux-mêmes un changement de réglage.
     */
    readonly nomApplication = computed(() => composerNomApplication(this.sections()));

    estActive(key: SectionKey): boolean {
        return this.sections().includes(key);
    }

    /** Ajoute la section si elle est absente, la retire sinon. */
    basculer(key: SectionKey): void {
        const actives = this.etat();
        this.definir(actives.includes(key) ? actives.filter(k => k !== key) : [...actives, key]);
    }

    /** Fixe la liste des sections actives. Une liste vide est un choix valide. */
    definir(choix: readonly string[]): void {
        const sections = this.normaliser(choix);
        this.etat.set(sections);
        this.ecrire(sections);
    }

    /**
     * Ramène un choix quelconque à une liste de clés connues, dans l'ordre du
     * catalogue : les doublons disparaissent, et une clé devenue inconnue (une
     * section retirée de l'application) ne ressuscite pas une entrée de menu
     * qui n'existe plus.
     */
    private normaliser(choix: readonly string[]): SectionKey[] {
        return SECTIONS_OPTIONNELLES
            .filter(section => choix.includes(section.key))
            .map(section => section.key);
    }

    private relire(): SectionKey[] {
        let brut: string | null = null;
        try {
            brut = localStorage.getItem(CLE_STOCKAGE);
        } catch {
            return this.normaliser(SECTIONS_PAR_DEFAUT);
        }

        // Clé absente : l'utilisateur n'a jamais choisi, le défaut s'applique.
        // Une liste **vide** est au contraire un choix explicite — tout
        // décocher — et doit être rendue telle quelle, sans quoi la préférence
        // se réécrirait toute seule au rechargement de la page.
        if (brut === null) {
            return this.normaliser(SECTIONS_PAR_DEFAUT);
        }

        try {
            const lu: unknown = JSON.parse(brut);
            if (!Array.isArray(lu)) {
                return this.normaliser(SECTIONS_PAR_DEFAUT);
            }
            return this.normaliser(lu.filter((v): v is string => typeof v === 'string'));
        } catch {
            return this.normaliser(SECTIONS_PAR_DEFAUT);
        }
    }

    private ecrire(sections: SectionKey[]): void {
        try {
            localStorage.setItem(CLE_STOCKAGE, JSON.stringify(sections));
        } catch {
            // Stockage indisponible : le choix vaut pour la session en cours.
            // Échouer ici n'a pas à empêcher le menu de se mettre à jour.
        }
    }
}
