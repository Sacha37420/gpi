// ============================================================
// Modèle du template de page carte géographique
// Stocké en JSON dans usergroup.maptemplate
//
// Objet distinct de CardTemplate (carte d'identité) et de
// DashboardTemplate : une fiche en grille et une page de carte n'ont rien en
// commun. Il est gardé côté serveur par api/v1/display/guard.py
// (verifier_page_carte), qui refuse en 400 et rend ses avertissements.
//
// Le mécanisme de bulle est CELUI de HtmlCardElement — contenu HTML, table
// `fields`, placeholders {{...}} — volontairement : il y a déjà un langage de
// template dans ce dépôt, documenté et typé. En inventer un second
// doublerait la surface à garder.
// ============================================================

/**
 * Référence de champ dans une bulle. Mêmes conventions que `HtmlFieldRef`,
 * à deux différences près :
 *
 *   $id_site / $id_batiment / $id_section → le triplet du bâtiment
 *   $parametre                            → nom du paramètre affiché sur la carte
 *   $valeur                                → sa valeur pour ce bâtiment
 *   <nom_colonne>                          → valeur de la colonne du parc
 *
 * `admin.*` n'existe PAS ici : la page carte ne charge pas les données
 * administratives, elle lit des colonnes par `getBatValues`. Le gardien le
 * refuse, plutôt que de laisser une bulle afficher toujours son repli.
 */
export interface MapFieldRef {
  placeholder: string;   // ex: "{{commune}}"
  field: string;         // ex: "Commune", "$valeur"
  fallback?: string;     // valeur si null (le défaut livré emploie "N/A")
}

/** Un contenu de bulle : HTML + les champs que ses placeholders consomment. */
export interface MapBubble {
  content: string;
  fields: MapFieldRef[];
}

/**
 * Une catégorie du sommaire de la liste déroulante des cartes.
 * `cartes` porte les NOMS des cartes de la liste — celui de chaque règle
 * (`entreesDeLaListe`), et le libellé des LCZ : c'est par son nom qu'on choisit
 * une carte, un identifiant changerait au réimport.
 */
export interface MapCategory {
  nom: string;
  ordre?: number;
  cartes: string[];
}

/** Unité dans laquelle l'administrateur saisit les coefficients LCZ. */
export type LczUnite = 'm2' | 'pourcent';

/** Le coefficient d'UN type de LCZ dans la formule. */
export interface LczCoefficient {
  /** Code normalisé : `1`…`10` pour le bâti, `A`…`G` pour les couvertures. */
  lcz: string;
  /** Multiplicateur de la surface (en m²) ou du pourcentage de tampon. */
  coefficient: number;
}

/**
 * Ce que « Appliquer » fait quand les LCZ sont affichées.
 *
 * Pour chaque bâtiment : surface de chaque type de LCZ dans un tampon de
 * `rayon_m`, puis écriture dans `colonne` de
 * `Σ coefficient_i × quantité_i + constante`, où la quantité est la surface en
 * m² (`unite: 'm2'`) ou la part du tampon en pourcent (`unite: 'pourcent'`).
 *
 * **Ce n'est pas le même geste que « Appliquer » sur un fond ordinaire**, qui
 * lit UNE valeur sous le point du bâtiment (`/v1/mapgetvalue`). Ici rien n'est
 * lu sous le point : c'est un voisinage qui est mesuré, et le serveur n'a pas
 * les LCZ — elles ne passent jamais par lui.
 */
export interface LczCalcul {
  /** Colonne du parc que le calcul écrase. */
  colonne: string;
  /** Rayon du tampon, en mètres. */
  rayon_m: number;
  /** Unité de saisie des coefficients. */
  unite: LczUnite;
  /** Un coefficient par type de LCZ. Les types absents valent 0. */
  coefficients: LczCoefficient[];
  /** Partie constante de la formule. */
  constante: number;

  /**
   * Part minimale du tampon qui doit être couverte par des LCZ, en pourcent,
   * pour qu'un bâtiment soit écrit. Absent : 80.
   *
   * **Pourquoi ce seuil existe.** Un bâtiment en bordure de la zone
   * cartographiée a un voisinage à moitié vide : la somme des surfaces y est
   * mécaniquement plus faible, et la valeur écrite serait sous-estimée sans
   * que rien ne la distingue d'une valeur mesurée sur un voisinage complet.
   * En dessous du seuil, le bâtiment n'est donc **pas touché** — ni son
   * enregistrement actuel, ni son potentiel — et il est compté comme ignoré,
   * pas comme une erreur.
   *
   * Le seuil borne aussi le biais de l'unité `pourcent`, où les parts sont
   * rapportées au disque entier et non à sa partie couverte.
   */
  couverture_min_pct?: number;
}

/**
 * Les LCZ du Cerema, lues **directement** sur son service de tuiles.
 *
 * Elles ne sont pas un fond GeoJSON de l'instance : rien n'est importé, rien
 * n'est stocké, le navigateur demande les images au Cerema.
 *
 * **Pourquoi des tuiles et non des polygones.** La couche nationale du Cerema
 * refuse de rendre ses géométries : elle déclare un `sourceSpatialReference`
 * et aucun `spatialReference`, si bien que toute requête avec géométrie répond
 * « Failed to execute query » — établi par onze requêtes, six combinaisons de
 * paramètres, en GET comme en POST, et depuis une session authentifiée. Son
 * WFS annonce une liste de types vide, son OGC API Features rend les attributs
 * sans géométrie. Son service de tuiles, lui, fonctionne : c'est ce qu'affiche
 * le tableau de bord du Cerema. Une tuile LCZ est une image dont chaque pixel
 * porte une couleur de la nomenclature, donc **compter les pixels par couleur
 * donne les surfaces par classe** — mesuré à 0,1 % près contre une
 * intersection exacte.
 *
 * `url` n'a **pas** de valeur livrée par défaut : l'administrateur règle
 * l'adresse du service de son territoire.
 */
export interface LczCerema {
  /** Ajoute l'entrée à la liste des fonds. Sans `url`, elle n'apparaît pas. */
  actif: boolean;
  /** Libellé dans la liste déroulante. Défaut : « LCZ Cerema ». */
  libelle?: string;
  /**
   * Adresse du **service de tuiles**, jusqu'à `/MapServer` — sans `/tile`, sans
   * `{z}/{y}/{x}`, sans paramètre. Les images sont demandées sous
   * `…/MapServer/tile/{z}/{ligne}/{colonne}`. Vide : rien n'est affiché.
   */
  url?: string;
  /** Le calcul au clic sur « Appliquer ». Absent : le bouton refuse. */
  calcul?: LczCalcul;
}

/**
 * Une valeur lue sur la carte, et ce qu'elle écrit. `ecrite: null` : la valeur
 * est ignorée — le bâtiment est laissé intact, et compté comme ignoré.
 *
 * Une liste de paires et non un objet : le gardien côté serveur ne sait
 * vérifier que des propriétés nommées, et une liste se vérifie entièrement.
 */
export interface CorrespondanceValeur {
  lue: string;
  ecrite: string | null;
}

/**
 * Les valeurs écrites, rangées sur l'échelle : la valeur de rang i a pour
 * colorvalue `i × 4 / (n − 1)` (0 seule si n = 1). Les valeurs `hors_echelle`
 * valent -1, et sont grises. On range l'ordre, pas les colorvalues : c'est la
 * formule qui les donne, et glisser un élément revient à échanger deux rangs.
 */
export interface RepresentationListe {
  mode: 'liste';
  ordre: string[];
  hors_echelle: string[];
}

/**
 * colorvalue = `(v − min) / (max − min) × 4`, bornée à [0, 4] ; avec
 * `inverse`, `4 − colorvalue`. Une valeur illisible vaut -1, et le reste.
 */
export interface RepresentationNumerique {
  mode: 'numerique';
  min: number;
  max: number;
  inverse: boolean;
}

export type RepresentationRegle = RepresentationListe | RepresentationNumerique;

/**
 * Trois seuils croissants découpent l'échelle en quatre couleurs, du meilleur
 * au pire en sens `direct`, l'inverse en `indirect` : la forme des seuils d'un
 * indicateur (`indicators.seuils`, `indicators.sens`).
 */
export interface RepresentationSeuils {
  mode: 'seuils';
  seuils: number[];
  sens: 'direct' | 'indirect';
}

/** Comment une donnée affichée colore les points des bâtiments. */
export type RepresentationDonnee = RepresentationSeuils | RepresentationListe | RepresentationNumerique;

/**
 * Une donnée que la page carte propose d'afficher sur les bâtiments.
 * Vérifiée côté serveur par `api/v1/display/donnees_batiments.py`, appliquée
 * par `donnees-batiments.ts`.
 */
export interface DonneeAffichee {
  /** `inputs.name` ou `indicators.name`. */
  nom: string;
  nature: 'entree' | 'indicateur';
  /** Type au réglage : `float`, `int`, ou une liste `a\b\c`. Sert à voir une dérive. */
  type: string;
  /** Catégorie de la liste. Absente ou vide : « Autres ». */
  categorie?: string;
  /** Nom dans la liste. Absent : `nom`. */
  libelle?: string;
  /**
   * Absente pour un indicateur : les seuils et le sens de sa méthode, suivis
   * si la méthode est réimportée. La poser, c'est surcharger.
   */
  representation?: RepresentationDonnee;
}

export interface CategorieDonnees {
  nom: string;
}

/** Ce que la liste « paramètre affiché » de la page carte propose. */
export interface DonneesBatiments {
  /** L'ordre des catégories. Une catégorie nommée par une donnée sans être déclarée vient après. */
  categories?: CategorieDonnees[];
  donnees?: DonneeAffichee[];
  /** Les données par défaut que ce groupe écarte pour lui seul, par leur nom. */
  defaut_retirees?: string[];
}

/**
 * Une règle cartographique : ce qu'un attribut d'un fond écrit dans une donnée
 * d'entrée, et comment ce fond se colore.
 *
 * **C'est elle qui fait une carte de la page carte.** Un fond importé ou une
 * couche WFS n'est qu'une source : il n'apparaît dans la liste qu'à travers
 * ses règles, chacune sous son `nom`. Un même fond peut donc donner plusieurs
 * cartes.
 *
 * Elle remplace l'ancienne convention, où une carte écrivait son attribut
 * `value` dans la donnée qui portait son nom. Il peut y avoir plusieurs règles
 * par fond, mais **une seule par clé** (`cleDeRegle`) : la donnée écrite, ou
 * le nom pour une règle qui n'écrit rien. C'est aussi la clé qui fait qu'une
 * règle de groupe remplace une règle par défaut.
 *
 * Vérifiée côté serveur par `api/v1/display/regles_carto.py`, appliquée par
 * `regles-carto.ts`.
 */
export interface RegleCarto {
  id: string;
  /**
   * Nom de la carte dans la liste de la page carte. Absent : un nom provisoire
   * (`entreesDeLaListe`) — celui du fond, suivi de la donnée écrite quand le
   * fond a plusieurs règles.
   */
  nom?: string;
  /** Nom du fond, tel que `/v1/maplist` le rend. */
  source: string;
  /** Propriété des features lue sous le bâtiment. */
  attribut: string;
  /**
   * Nom de la donnée d'entrée écrite (`inputs.name`). Vide : la règle ne fait
   * qu'afficher et colorer le fond, et « Appliquer » n'écrit rien.
   */
  cible: string;
  /**
   * Type de la donnée au moment du réglage : `float`, `int`, `str`, ou une
   * liste `a\b\c`. Gardé pour voir une dérive — si le type a changé depuis, la
   * correspondance ne vaut plus, et la règle n'est pas appliquée.
   */
  type_cible: string;
  correspondances?: CorrespondanceValeur[];
  representation: RepresentationRegle;
}

export interface MapPageTemplate {
  version: string;

  /** Sommaire de la liste des fonds. Absent ou vide : liste plate. */
  categories?: MapCategory[];

  /**
   * Groupe de repli des fonds qu'aucune catégorie ne cite. Il n'y a
   * volontairement PAS de drapeau d'affichage : une carte sans catégorie doit
   * rester atteignable, et offrir l'option de la masquer serait offrir
   * l'option de la perdre.
   */
  sans_categorie?: { libelle: string };

  /** Fiche complète, au clic, qui reste à l'écran. Obligatoire. */
  bulle_clic: MapBubble;

  /** Résumé court, au survol, qui suit la souris. Absent : aucune infobulle. */
  bulle_survol?: MapBubble;

  /**
   * Déplacement d'un point à la souris. Faux par défaut : deux groupes n'ont
   * pas la même maturité de donnée. Le serveur refuse l'écriture quand ce
   * drapeau est faux (POST /v1/batsetposition), donc ce n'est pas qu'un
   * réglage d'interface.
   */
  deplacement?: { actif: boolean; confirmer?: boolean };

  /**
   * Les LCZ du Cerema dans la liste des fonds, et ce que « Appliquer » en
   * fait. Absent : l'entrée n'existe pas, la page carte est celle d'avant.
   */
  lcz_cerema?: LczCerema;

  /**
   * Ce que chaque fond écrit dans quelle donnée d'entrée, et comment il se
   * colore. Absent : aucun fond n'écrit rien, « Appliquer » renvoie au
   * paramétrage. La génération de template ne les produit pas : l'assistant
   * les règle par gestes vérifiés côté serveur (`display/operations_carto.py`),
   * comme les données affichées.
   */
  regles?: RegleCarto[];

  /**
   * Les règles par défaut que ce groupe a retirées pour lui seul, nommées par
   * leur couple (fond, donnée). Les règles par défaut elles-mêmes ne bougent
   * pas : elles valent toujours pour les autres groupes.
   */
  regles_defaut_retirees?: RetraitRegleDefaut[];

  /**
   * Les données que la liste « paramètre affiché » propose sur les bâtiments,
   * rangées par catégorie. Absent, et sans donnée par défaut : la liste
   * d'avant (indicateurs « cotation », « note », « quote »).
   */
  donnees_batiments?: DonneesBatiments;
}

/**
 * Une règle par défaut écartée par un groupe, nommée par sa clé : (fond,
 * donnée), ou — pour une règle qui n'écrit rien — `cible` vide et son `nom`.
 */
export interface RetraitRegleDefaut {
  source: string;
  cible: string;
  nom?: string;
}

/** Les champs spéciaux, pour l'éditeur comme pour le renderer. */
export const MAP_CHAMPS_SPECIAUX = ['$id_site', '$id_batiment', '$id_section',
                                    '$parametre', '$valeur'] as const;
