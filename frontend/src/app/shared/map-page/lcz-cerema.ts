// ============================================================
// Les LCZ du Cerema : lecture du service, surfaces dans un tampon, formule
//
// Ce fichier ne connaît ni Angular ni Leaflet : il ne porte que la géométrie
// et l'arithmétique, pour qu'elles soient lisibles et vérifiables seules. La
// requête réseau et son cache vivent dans `services/lcz_cerema_service.ts`,
// l'affichage et le bouton « Appliquer » dans la page carte.
//
// **Pourquoi un calcul dans le navigateur.** Les LCZ ne sont pas un fond
// importé : elles sont lues à l'adresse où le Cerema les expose, et ne passent
// jamais par le backend. `/v1/mapgetvalue`, qui rend UNE valeur sous le point
// d'un bâtiment, ne peut donc rien en dire — et de toute façon ce n'est pas la
// question posée ici : on mesure un VOISINAGE, pas un point.
//
// **Où la donnée est lue : dans les TUILES, et il n'y a pas le choix.** La
// couche vectorielle nationale du Cerema refuse de rendre ses géométries —
// établi par onze requêtes, six combinaisons de paramètres, en GET comme en
// POST, et depuis une session authentifiée ; sa publication expose un
// `sourceSpatialReference` et aucun `spatialReference`. Son service de tuiles,
// lui, fonctionne : c'est ce qu'affiche le tableau de bord du Cerema. Une
// tuile LCZ est une image dont chaque pixel porte une couleur de la
// nomenclature, donc les compter donne les surfaces.
//
// Trois sondes gardent trace de tout cela, à relancer le jour où le Cerema
// répare sa publication ou restyle ses tuiles — la première recommencera alors
// à rendre des surfaces :
//   • `backend/pyabcd/api/v1/display/verif_script_lcz_utilisateur.py`
//   • `backend/pyabcd/api/v1/display/mesure_tuiles_lcz.py`
//   • `backend/pyabcd/api/v1/display/mesure_palette_lcz.py` — celle-ci relève
//     la palette que la Tile Layer déclare et la compare à celle écrite ici.
//     Vérifié le 19 novembre 2026 : **identique, écart 0 sur les 16 classes.**
//
// **Comment la surface est mesurée.** Par échantillonnage régulier du disque,
// chaque échantillon prenant la classe du pixel qui le contient.
//
//   • **l'arithmétique est mesurée, pas estimée** : 0,09 % d'écart par classe
//     sur un tampon de 200 m, 0,15 % sur 500 m, contre un calcul exact par
//     intersection shapely en projection azimutale équidistante
//     (`mesure_echantillonnage_lcz.py`). Cette mesure reste valide : le
//     passage des polygones aux pixels n'a changé que l'oracle, pas le calcul ;
//   • la **résolution** est celle des tuiles, 6,30 m au sol à Paris, soit
//     ~28 500 pixels dans un tampon de 600 m ;
//   • 7,4 % des pixels sont des bordures lissées, inclassables, et comptent en
//     non-couvert — où le seuil de couverture les voit.
//
// Ne pas confondre résolution et erreur : le poids d'un échantillon n'est pas
// la précision du résultat. Le total, lui, est exact par construction — il est
// ramené à π r², et les conversions Mercator s'y annulent.
//
// La méthode est écrite dans la citation de provenance de chaque valeur : une
// valeur calculée ici est relisable, et son tampon est reconstituable.
// ============================================================

import { LczCalcul, LczCerema, LczUnite } from './map-page-template.model';

/**
 * Les dix-sept classes de la nomenclature de Stewart & Oke : dix types de
 * bâti (`1`…`10`) et sept couvertures du sol (`A`…`G`).
 *
 * **Libellés et couleurs sont ceux du Cerema**, relevés dans le rendu que son
 * propre service déclare (`drawingInfo.renderer` de la couche nationale) : la
 * carte affichée ici porte donc les mêmes mots et les mêmes teintes que celles
 * du portail Cartagene. Ce sont des couleurs de DONNÉES — elles ne suivent pas
 * le thème et ne relèvent pas des jetons d'interface. Rien de ce qui est
 * calculé ne dépend d'elles.
 */
export const LCZ_TYPES: ReadonlyArray<{
  code: string;
  libelle: string;
  couleur: string;
  /**
   * Faux quand la couleur n'est **pas** celle du Cerema mais la nôtre, posée
   * pour que la classe ait une pastille dans la légende. Une telle couleur ne
   * peut pas servir à classer un pixel : elle ne désigne rien dans l'image.
   */
  rendue?: boolean;
}> = [
  { code: '1', libelle: 'Ensemble compact de tours', couleur: '#8c0000' },
  { code: '2', libelle: "Ensemble compact d'immeubles", couleur: '#d10000' },
  { code: '3', libelle: 'Ensemble compact de maisons', couleur: '#ff0000' },
  { code: '4', libelle: 'Ensemble de tours espacées', couleur: '#bf4d00' },
  { code: '5', libelle: "Ensemble d'immeubles espacés", couleur: '#fa6600' },
  { code: '6', libelle: 'Ensemble de maisons espacées', couleur: '#ff9955' },
  { code: '7', libelle: 'Ensemble dense de constructions légères', couleur: '#faee05' },
  { code: '8', libelle: 'Bâtiments de grande emprise', couleur: '#bcbcbc' },
  { code: '9', libelle: 'Implantation diffuse de maisons', couleur: '#ffccaa' },
  // La production nationale du Cerema **n'emploie pas la LCZ 10** : son rendu
  // ne la nomme pas, et le jeu de coefficients livré ne lui en donne pas. Elle
  // reste dans la nomenclature, à zéro, parce qu'une autre donnée LCZ peut
  // l'employer et qu'une classe absente du tableau serait une classe perdue.
  //
  // Sa couleur est la NÔTRE, d'où `rendue: false` : la mettre dans la palette
  // de classification ferait inventer la classe. Un pixel de bordure entre la
  // LCZ 8 (gris 188) et la LCZ E (noir) vaut environ 94 par canal, soit 27 de
  // ce gris-ci — sous le seuil, il serait compté « LCZ 10 ». Coefficient nul,
  // donc la valeur ne bougerait pas, mais la surface compterait en couvert :
  // le seuil de couverture serait trompé et l'unité « % » faussée.
  { code: '10', libelle: 'Industrie lourde', couleur: '#555555', rendue: false },
  { code: 'A', libelle: 'Espace densément arboré', couleur: '#006a00' },
  { code: 'B', libelle: 'Espace arboré clairsemé', couleur: '#00aa00' },
  { code: 'C', libelle: 'Espace végétalisé hétérogène', couleur: '#648525' },
  { code: 'D', libelle: 'Végétation basse', couleur: '#b9db79' },
  { code: 'E', libelle: 'Sol imperméable naturel ou artificiel', couleur: '#000000' },
  { code: 'F', libelle: 'Sol nu perméable', couleur: '#fbf7ae' },
  { code: 'G', libelle: 'Surface en eau', couleur: '#6a6aff' },
];

/** Les codes seuls, dans l'ordre de la nomenclature. */
export const CODES_LCZ: readonly string[] = LCZ_TYPES.map(t => t.code);

const PAR_CODE = new Map(LCZ_TYPES.map(t => [t.code, t] as const));

/** « LCZ 2 », « LCZ A » — le code tel qu'on l'écrit à l'écran. */
export function etiquetteLcz(code: string): string {
  return `LCZ ${code}`;
}

/** Le libellé français d'un code, ou le code lui-même s'il est inconnu. */
export function libelleLcz(code: string): string {
  return PAR_CODE.get(code)?.libelle ?? code;
}

/** La couleur d'affichage d'un code. Gris pour un code non reconnu. */
export function couleurLcz(code: string | null): string {
  return (code && PAR_CODE.get(code)?.couleur) || '#9aa0a6';
}

//: La palette en triplets, dérivée de `LCZ_TYPES` : **une seule source** pour
//: ce qui s'affiche et pour ce qui se mesure. Si l'une changeait sans l'autre,
//: la carte et le calcul cesseraient de parler de la même chose.
//:
//: **Seules les couleurs que le Cerema déclare y figurent** (`rendue !== false`).
//: Une couleur que nous avons posée nous-mêmes ne désigne aucun pixel de
//: l'image : la laisser classer inventerait une classe absente du lieu. Elle
//: garde sa pastille dans la légende, et c'est tout ce qu'elle fait.
const PALETTE_RGB: ReadonlyArray<{ code: string; rgb: readonly [number, number, number] }> =
  LCZ_TYPES.filter(t => t.rendue !== false).map(t => ({
    code: t.code,
    rgb: [
      parseInt(t.couleur.slice(1, 3), 16),
      parseInt(t.couleur.slice(3, 5), 16),
      parseInt(t.couleur.slice(5, 7), 16),
    ] as readonly [number, number, number],
  }));

//: Écart maximal, en somme des différences par canal, pour rattacher un pixel
//: à une classe. **Volontairement serré, et c'est le réglage le plus important
//: de ce fichier.**
//:
//: Un pixel de bordure est un mélange de deux classes, et ce mélange peut
//: tomber près d'une TROISIÈME couleur de la palette : l'attribuer à la moins
//: éloignée serait inventer une classe absente du lieu. Un pixel ambigu doit
//: donc compter en **non-couvert**, où le seuil de couverture le verra.
//:
//: C'est aussi ce qui protège le calcul d'un restylage du service : les pixels
//: cessent d'être classables, la couverture s'effondre, et les bâtiments ne
//: sont plus touchés — au lieu d'être écrits faux.
//:
//: **Pourquoi l'écart n'est surtout pas zéro.** Les tuiles sont des PNG en mode
//: palette, quantifiés à quelques dizaines de couleurs : un aplat de LCZ 1 y
//: est stocké `rgb(139, 0, 0)` et non `rgb(140, 0, 0)`. Avec une tolérance
//: nulle, cette classe-là ne serait **jamais** reconnue.
//:
//: Mesuré sur deux tuiles (`mesure_tuiles_lcz.py`, `mesure_palette_lcz.py`) :
//: 86 à 92 % des pixels portent exactement une couleur de la palette, 0,7 à
//: 2,4 % en sont proches à moins de 30, et **7,4 à 11,4 % sont des bordures
//: lissées**. La part varie d'une tuile à l'autre parce qu'elle dépend de la
//: longueur de contact entre les classes et la LCZ E, qui est noire : tous les
//: inclassables relevés sont une couleur de la palette fondue vers le noir —
//: `rgb(105, 0, 0)` est la LCZ 2 à 50 %, `rgb(52, 0, 0)` la même à 25 %. Dans
//: un centre dense, la voirie en LCZ E serpente à travers la LCZ 2 et cette
//: longueur de contact explose.
//:
//: La mesure vaut pour **cette** palette-ci, celle des seize couleurs que le
//: service déclare dans sa légende — relevée et vérifiée identique côté Tile
//: Layer. Lui en ajouter une rattacherait une partie de ces bordures à la
//: classe ajoutée, et la mesure serait à refaire.
export const ECART_COULEUR_MAX = 30;

/** La classe LCZ d'un pixel, ou `null` s'il est trop loin de toute couleur. */
export function classerCouleur(r: number, v: number, b: number): string | null {
  let meilleure: string | null = null;
  let minimum = Infinity;
  for (const { code, rgb } of PALETTE_RGB) {
    const ecart = Math.abs(r - rgb[0]) + Math.abs(v - rgb[1]) + Math.abs(b - rgb[2]);
    if (ecart < minimum) { minimum = ecart; meilleure = code; }
  }
  return minimum <= ECART_COULEUR_MAX ? meilleure : null;
}

// ── La grille de tuiles ──────────────────────────────────────────────────────
//
// Le Cerema sert ses LCZ en tuiles Web Mercator classiques : 256 × 256 pixels,
// origine au coin haut-gauche du monde. Son `tileInfo` déclare vingt-quatre
// niveaux, mais **seuls 1 à 14 existent** (`minLOD: 1`, `maxLOD: 14`) : le
// niveau 14 est donc la finesse maximale disponible, et elle n'est pas un
// choix mais une contrainte. Tout ce qui suit est relevé dans le `tileInfo` de
// `Hosted/l_lcz_spot_000_2022_tl/MapServer`, et nulle part deviné.

export const NIVEAU_TUILES = 14;

//: Résolution du niveau 14 en mètres Mercator par pixel, telle que le service
//: la déclare. Au sol, cela fait 6,30 m à la latitude de Paris — un tampon de
//: 600 m y compte environ 28 500 pixels de 39,6 m².
export const RESOLUTION_TUILE = 9.55462853563415;

export const TAILLE_TUILE_PX = 256;

//: Demi-circonférence terrestre : l'origine de la grille, au coin haut-gauche
//: du monde, telle que `tileInfo.origin` la donne.
const ORIGINE_MERCATOR = 20037508.342787;
const RAYON_TERRE = 6378137;

/** Les coordonnées Web Mercator d'un point géographique. */
export function versMercator(lat: number, lon: number): { x: number; y: number } {
  const phi = Math.max(-85, Math.min(85, lat)) * Math.PI / 180;
  return {
    x: (lon * Math.PI / 180) * RAYON_TERRE,
    y: Math.log(Math.tan(Math.PI / 4 + phi / 2)) * RAYON_TERRE,
  };
}

/**
 * La taille au sol d'un pixel de tuile, en mètres, à une latitude donnée.
 *
 * Mercator dilate les distances de `1 / cos(lat)` : un pixel de 9,55 m
 * Mercator couvre 6,30 m au sol à Paris. C'est cette taille qui fixe le pas
 * d'échantillonnage utile — échantillonner plus fin que le pixel ne mesure
 * rien de plus.
 */
export function tailleSolDuPixel(lat: number): number {
  return RESOLUTION_TUILE * Math.cos(Math.max(-85, Math.min(85, lat)) * Math.PI / 180);
}

/** Le pixel du monde, au niveau 14, qui contient un point Mercator. */
export function pixelDuMonde(x: number, y: number): { px: number; py: number } {
  return {
    px: (x + ORIGINE_MERCATOR) / RESOLUTION_TUILE,
    py: (ORIGINE_MERCATOR - y) / RESOLUTION_TUILE,
  };
}

/**
 * Le service de tuiles livré par défaut : la **Tile Layer** nationale du
 * Cerema, celle que son tableau de bord affiche à large échelle.
 *
 * **Le Cerema publie DEUX services pour la même donnée, et un seul a des
 * tuiles.** Ne pas les confondre, parce que le mauvais échoue en silence :
 *
 *   • `l_lcz_spot_000_2022_mil/MapServer` est une *Map Image Layer*
 *     **dynamique** : `singleFusedMapCache: false`, aucun `tileInfo`. C'est
 *     celle qu'on trouve en premier, et c'est un piège — `/tile/…` y répond 404
 *     en HTML, que Firefox bloque ensuite dans une balise `<img>`
 *     (`OpaqueResponseBlocking`). La carte reste vide sans message ;
 *   • `Hosted/l_lcz_spot_000_2022_tl/MapServer`, ci-dessous, est la *Tile
 *     Layer* : `singleFusedMapCache: true`, `minLOD: 1`, `maxLOD: 14`, PNG de
 *     256 px, origine `±20 037 508,342787`. Toutes les constantes de ce
 *     fichier sont relevées dans son `tileInfo`.
 *
 * **Pourquoi une valeur par défaut existe ici alors qu'il n'y en avait pas
 * avant.** Tant qu'on lisait les polygones, il fallait une couche par aire
 * urbaine et l'administrateur devait trouver celle de son territoire. Cette
 * Tile Layer couvre les 93 aires urbaines de plus de 50 000 habitants en une
 * seule adresse : le réglage livré fonctionne sans rien demander à personne.
 *
 * Elle reste **modifiable** — un service local, une production plus récente —
 * et c'est pour cela qu'elle est un défaut et non une constante en dur.
 */
export const URL_TUILES_LCZ_PAR_DEFAUT =
  'https://cartagene.cerema.fr/server/rest/services/Hosted/l_lcz_spot_000_2022_tl/MapServer';

/**
 * L'adresse qui ressemble à la bonne et ne l'est pas : la Map Image Layer
 * dynamique du même jeu de données. Nommée ici pour que le paramétrage puisse
 * la reconnaître et le dire, au lieu de laisser une carte vide.
 */
export const URL_LCZ_SANS_TUILES = 'l_lcz_spot_000_2022_mil';

/** Le niveau le plus grossier que le service possède (`minLOD`). */
export const NIVEAU_TUILES_MIN = 1;

/**
 * L'adresse d'une tuile.
 *
 * ArcGIS écrit la **ligne avant la colonne** — `/tile/{niveau}/{ligne}/{colonne}` —
 * contrairement aux services de tuiles usuels. Inverser les deux rend des
 * tuiles d'un autre endroit du monde, sans erreur.
 */
export function urlTuile(config: LczCerema, ligne: number, colonne: number): string {
  const base = (config.url ?? '').trim().replace(/\/+$/, '');
  if (!base) return '';
  return `${base}/tile/${NIVEAU_TUILES}/${ligne}/${colonne}`;
}

/** Le gabarit d'URL que Leaflet attend pour afficher la couche. */
export function gabaritTuilesLeaflet(config: LczCerema): string {
  const base = (config.url ?? '').trim().replace(/\/+$/, '');
  return base ? `${base}/tile/{z}/{y}/{x}` : '';
}

//: Mètres par degré, aux latitudes métropolitaines. Un degré de latitude vaut
//: 110,6 km, un degré de longitude 111,3 km fois le cosinus de la latitude.
//: Cette approximation locale suffit largement : sur un tampon de quelques
//: centaines de mètres, elle est exacte à mieux que le pas d'échantillonnage.
const M_PAR_DEGRE_LAT = 110574;
const M_PAR_DEGRE_LON = 111320;

function metresParDegreLon(lat: number): number {
  return Math.max(1, M_PAR_DEGRE_LON * Math.cos((lat * Math.PI) / 180));
}

//: Le pas d'échantillonnage est **proportionnel au rayon**, borné des deux
//: côtés. C'est ce qui rend le coût du calcul constant quel que soit le rayon,
//: et l'erreur relative constante elle aussi (0,09 % à 200 m, 0,15 % à 500 m,
//: mesurés contre un calcul exact).
//:
//:   • au plus grossier, r/40 — soit 5 024 échantillons ;
//:   • au plus fin, r/95 — soit 28 350, le plafond de coût ;
//:   • et jamais plus fin qu'un pixel de tuile : au-delà, on échantillonne
//:     plusieurs fois le même pixel sans rien mesurer de plus.
const PAS_MIN_M = 1;
const DIVISEUR_GROSSIER = 40;
const DIVISEUR_FIN = 95;

/**
 * Le pas retenu, en mètres. `tailleDuPixelM` est la finesse réelle de la
 * source : la donner évite d'échantillonner sous la résolution disponible.
 */
export function pasDEchantillonnage(rayonM: number, tailleDuPixelM?: number): number {
  const grossier = rayonM / DIVISEUR_GROSSIER;
  const voulu = tailleDuPixelM && tailleDuPixelM > 0
    ? Math.min(grossier, tailleDuPixelM)
    : grossier;
  return Math.max(PAS_MIN_M, Math.max(rayonM / DIVISEUR_FIN, voulu));
}

/**
 * Ce qui répond « quelle classe de LCZ y a-t-il ici ? », pour un point.
 *
 * `null` veut dire **rien de lisible ici** — hors couverture, ou pixel de
 * bordure trop ambigu pour être attribué. Ce n'est pas « pas de LCZ » : la
 * différence est portée par la couverture du tampon, et c'est elle que le
 * seuil de 80 % surveille.
 */
export type OracleLcz = (lat: number, lon: number) => string | null;

/** Ce que la mesure d'un tampon rend. */
export interface SurfacesLcz {
  /** Surface en m², par code LCZ. Un code absent n'y est pas représenté. */
  surfaces: Record<string, number>;
  /** π r² : la surface du tampon, à laquelle les pourcentages se rapportent. */
  surfaceTampon: number;
  /** Somme des surfaces attribuées. Inférieure au tampon dès qu'il y a un trou. */
  surfaceCouverte: number;
  /** Nombre d'échantillons retenus dans le disque. */
  echantillons: number;
}

/**
 * Surface de chaque type de LCZ dans le tampon d'un bâtiment.
 *
 * Le disque est pavé d'échantillons régulièrement espacés ; `oracle` dit la
 * classe de chacun, ou `null` quand il n'y en a pas. **Cette fonction ne sait
 * rien de la source** : c'est ce qui a permis de passer des polygones aux
 * pixels sans toucher à l'arithmétique, donc sans invalider la mesure d'écart
 * faite contre un calcul exact (0,09 % à 200 m, 0,15 % à 500 m).
 *
 * Le total des échantillons est ramené à π r² exactement : sans cela, un
 * pourcentage dépendrait du pas, et changer le rayon changerait la somme des
 * parts sans que rien de la donnée ait changé.
 *
 * **Les échantillons inclassables ne sont PAS redistribués, et c'est un choix
 * à connaître.** Sur une zone entièrement cartographiée, 7 à 11 % des pixels
 * sont des bordures lissées entre une classe et la LCZ E : ils comptent en
 * non-couvert, donc la somme des surfaces plafonne vers 89-93 % de π r² et
 * **chaque terme de la formule est minoré d'autant**. Les coefficients livrés,
 * eux, ont été ajustés sur des surfaces de polygones, qui pavent le tampon
 * entièrement — la valeur écrite est donc légèrement sous-estimée.
 *
 * La perte n'est pas répartie au hasard : elle frappe d'abord **la classe
 * dominante et la LCZ E**, puisque c'est leur contact qui produit ces pixels.
 * En centre dense, c'est donc la LCZ 2 qui est la plus minorée, et c'est elle
 * qui porte l'un des plus gros coefficients.
 *
 * Ne pas redistribuer est le choix prudent : un pixel de bordure est un
 * mélange, et le rattacher au prorata des classes du tampon serait une
 * hypothèse, pas une mesure. La corriger tiendrait en une ligne — diviser par
 * les échantillons CLASSÉS au lieu des échantillons retenus — mais il faudrait
 * alors calculer la couverture séparément, sans quoi elle vaudrait 100 % et le
 * seuil ne protégerait plus rien.
 */
export function surfacesDansTampon(
  oracle: OracleLcz,
  lat: number,
  lon: number,
  rayonM: number,
  pasM?: number
): SurfacesLcz {
  const pas = pasM && pasM > 0 ? pasM : pasDEchantillonnage(rayonM, tailleSolDuPixel(lat));
  const surfaceTampon = Math.PI * rayonM * rayonM;

  const degreLon = metresParDegreLon(lat);
  const comptes: Record<string, number> = {};
  const rayon2 = rayonM * rayonM;
  const n = Math.ceil(rayonM / pas);
  let retenus = 0;

  for (let i = -n; i < n; i++) {
    const x = (i + 0.5) * pas;
    if (x * x > rayon2) continue;
    const lonE = lon + x / degreLon;
    for (let j = -n; j < n; j++) {
      const y = (j + 0.5) * pas;
      if (x * x + y * y > rayon2) continue;
      retenus++;
      const code = oracle(lat + y / M_PAR_DEGRE_LAT, lonE);
      if (code) comptes[code] = (comptes[code] ?? 0) + 1;
    }
  }

  const parEchantillon = retenus > 0 ? surfaceTampon / retenus : 0;
  const surfaces: Record<string, number> = {};
  let couverte = 0;
  for (const [code, compte] of Object.entries(comptes)) {
    surfaces[code] = compte * parEchantillon;
    couverte += surfaces[code];
  }

  return { surfaces, surfaceTampon, surfaceCouverte: couverte, echantillons: retenus };
}

// ── La formule ───────────────────────────────────────────────────────────────

//: Part minimale du tampon couverte par des LCZ, en pourcent, pour qu'un
//: bâtiment soit écrit. Un voisinage à moitié cartographié donne une somme de
//: surfaces mécaniquement plus faible, qu'aucune relecture ne distinguerait
//: ensuite d'une mesure sur voisinage complet.
export const COUVERTURE_MIN_DEFAUT = 80;

/** Part du tampon effectivement couverte par des LCZ, en pourcent. */
export function couvertureDuTampon(surfaces: SurfacesLcz): number {
  if (!(surfaces.surfaceTampon > 0)) return 0;
  return (surfaces.surfaceCouverte / surfaces.surfaceTampon) * 100;
}

/**
 * Le seuil retenu par un calcul, borné à `[0, 100]`.
 *
 * Un seuil absent vaut le défaut, et non zéro : ouvrir l'écriture à un
 * voisinage vide parce qu'un réglage manque serait le contraire de ce que ce
 * seuil protège.
 */
export function couvertureMinimale(calcul: LczCalcul): number {
  const seuil = Number(calcul.couverture_min_pct);
  if (!isFinite(seuil)) return COUVERTURE_MIN_DEFAUT;
  return Math.min(100, Math.max(0, seuil));
}

/** La quantité qu'un coefficient multiplie : des m², ou une part du tampon. */
export function quantiteLcz(surfaces: SurfacesLcz, code: string, unite: LczUnite): number {
  const surface = surfaces.surfaces[code] ?? 0;
  if (unite !== 'pourcent') return surface;
  return surfaces.surfaceTampon > 0 ? (surface / surfaces.surfaceTampon) * 100 : 0;
}

/** Un terme de la formule, gardé pour la citation autant que pour la somme. */
export interface TermeLcz {
  lcz: string;
  coefficient: number;
  quantite: number;
  contribution: number;
}

/** Les termes non nuls de la formule, dans l'ordre de la nomenclature. */
export function termesDuCalcul(calcul: LczCalcul, surfaces: SurfacesLcz): TermeLcz[] {
  const termes: TermeLcz[] = [];
  for (const entree of calcul.coefficients ?? []) {
    const coefficient = Number(entree?.coefficient);
    if (!isFinite(coefficient) || coefficient === 0) continue;
    const quantite = quantiteLcz(surfaces, entree.lcz, calcul.unite);
    if (!quantite) continue;
    termes.push({ lcz: entree.lcz, coefficient, quantite, contribution: coefficient * quantite });
  }
  return termes;
}

/**
 * `Σ coefficient_i × quantité_i + constante`.
 *
 * Les coefficients illisibles (vides, non numériques) sont traités comme nuls
 * et non comme une erreur : un tableau de dix-sept lignes dont une est en
 * cours de saisie ne doit pas faire échouer tout un parc.
 */
export function valeurDuCalcul(calcul: LczCalcul, surfaces: SurfacesLcz): number {
  const constante = Number(calcul.constante);
  let total = isFinite(constante) ? constante : 0;
  for (const terme of termesDuCalcul(calcul, surfaces)) total += terme.contribution;
  return total;
}

function arrondi(valeur: number, decimales = 2): string {
  if (!isFinite(valeur)) return '—';
  // **Un coefficient de régression vaut couramment 1e-8.** L'arrondir à quatre
  // décimales l'écrirait « 0 », et la citation affirmerait alors que le terme
  // ne compte pas. Sous le millième, on passe donc en notation exponentielle :
  // une citation qui ment sur la formule ne sert plus à la vérifier.
  if (valeur !== 0 && Math.abs(valeur) < 1e-3) return valeur.toExponential(3);
  const arrondie = Number(valeur.toFixed(decimales));
  return String(arrondie);
}

//: Au-delà, la citation cesse d'être lisible dans un formulaire — et elle est
//: stockée avec CHAQUE valeur écrite.
const MAX_TERMES_CITES = 6;

/**
 * La citation de provenance d'une valeur calculée.
 *
 * Elle porte de quoi refaire le calcul à l'identique : le rayon, l'unité, les
 * parts mesurées et leurs coefficients. C'est la seule trace qui permette à
 * quelqu'un, six mois plus tard, de dire si la valeur de cette colonne vient
 * de là — et un simple « LCZ Cerema » ne le permettrait pas.
 */
export function citationDuCalcul(
  calcul: LczCalcul, surfaces: SurfacesLcz, valeur: number
): string {
  const unite = calcul.unite === 'pourcent' ? '%' : 'm²';
  const termes = termesDuCalcul(calcul, surfaces)
    .slice()
    .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));

  const cites = termes.slice(0, MAX_TERMES_CITES).map(
    t => `${etiquetteLcz(t.lcz)} ${arrondi(t.quantite, unite === '%' ? 1 : 0)} ${unite}`
       + ` × ${arrondi(t.coefficient, 4)}`
  );
  if (termes.length > MAX_TERMES_CITES) cites.push(`et ${termes.length - MAX_TERMES_CITES} autre(s)`);

  const constante = Number(calcul.constante);
  const partConstante = isFinite(constante) && constante !== 0
    ? ` ; constante ${arrondi(constante, 4)}` : '';

  const couverture = surfaces.surfaceTampon > 0
    ? (surfaces.surfaceCouverte / surfaces.surfaceTampon) * 100 : 0;
  const trou = couverture < 99 ? ` ; tampon couvert à ${arrondi(couverture, 0)} %` : '';

  const detail = cites.length ? cites.join(' ; ') : 'aucune LCZ coefficientée dans le tampon';
  return `LCZ Cerema, tampon ${calcul.rayon_m} m : ${detail}${partConstante}${trou}`
       + ` → ${arrondi(valeur, 4)}`;
}

// ── Le réglage livré, et ce qu'il faut pour s'en servir ──────────────────────

/**
 * Le calcul livré par défaut : le niveau d'îlot de chaleur urbain du Cerema.
 *
 * Ce sont les coefficients d'une **régression du surcroît de température
 * nocturne sur les surfaces de LCZ dans un rayon de 600 m**, fournis par
 * l'équipe. Ils s'appliquent donc à des **m²**, et non à des pourcentages :
 * changer l'unité sans les reprendre donnerait n'importe quoi. La colonne
 * `niveau_icu_cerema` existe déjà dans le parc (champ `float`), et c'est elle
 * que la méthode canicule lit quand le niveau Météo-France est vide.
 *
 * **La LCZ 10 (industrie lourde) n'a pas de coefficient** dans le jeu fourni :
 * elle est écrite à zéro, et non omise, pour que le tableau montre les
 * dix-sept classes et qu'un zéro délibéré ne se confonde pas avec un oubli.
 *
 * C'est une **fonction**, et non une constante : l'éditeur lie ses champs aux
 * objets de `coefficients`, et rendre deux fois le même objet ferait que
 * modifier un groupe modifierait les autres.
 */
export function calculLczParDefaut(): LczCalcul {
  const coefficients: Record<string, number> = {
    '1': 0.000015150153018758,
    '2': 2.89004506056206e-6,
    '3': 2.33506906717685e-6,
    '4': 6.85540586313303e-6,
    '5': 2.46873648390513e-6,
    '6': 1.51364561862684e-6,
    '7': 0,
    '8': 9.4982031774702e-7,
    '9': 7.20658274705543e-7,
    '10': 0,
    'A': -2.10123264864545e-8,
    'B': -8.58435939671231e-8,
    'C': -9.13103251685051e-8,
    'D': -4.16387262422858e-8,
    'E': 3.82213011762729e-7,
    'F': 6.8468737694371e-9,
    'G': 1.82063749302328e-7,
  };
  return {
    colonne: 'niveau_icu_cerema',
    rayon_m: 600,
    unite: 'm2',
    constante: 0.368086767329784,
    couverture_min_pct: COUVERTURE_MIN_DEFAUT,
    coefficients: CODES_LCZ.map(lcz => ({ lcz, coefficient: coefficients[lcz] ?? 0 })),
  };
}

/** Le libellé de l'entrée dans la liste des fonds. */
export function libelleDuFondLcz(config?: LczCerema | null): string {
  return (config?.libelle ?? '').trim() || 'LCZ Cerema';
}

/**
 * La configuration est-elle utilisable pour AFFICHER les LCZ ?
 *
 * Activée et pourvue d'une adresse. Sans adresse, l'entrée n'est pas ajoutée à
 * la liste : une entrée qui échoue à chaque clic est pire qu'une absence.
 */
export function lczAffichable(config?: LczCerema | null): boolean {
  return !!config?.actif && !!(config.url ?? '').trim();
}

/** Ce qui manque au calcul pour être applicable. Vide : il est applicable. */
export function manquesDuCalcul(calcul?: LczCalcul | null): string[] {
  const manques: string[] = [];
  if (!calcul) return ['aucun calcul n\'est défini'];
  if (!(calcul.colonne ?? '').trim()) manques.push('la colonne à modifier n\'est pas nommée');
  if (!(Number(calcul.rayon_m) > 0)) manques.push('le rayon de travail n\'est pas renseigné');
  const utiles = (calcul.coefficients ?? []).filter(c => Number(c?.coefficient));
  const constante = Number(calcul.constante);
  if (!utiles.length && !(isFinite(constante) && constante !== 0)) {
    manques.push('tous les coefficients et la constante sont nuls : le calcul écrirait 0 partout');
  }
  return manques;
}
