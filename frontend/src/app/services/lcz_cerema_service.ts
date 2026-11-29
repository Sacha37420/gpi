import { Injectable } from '@angular/core';

import { LczCerema } from '../shared/map-page/map-page-template.model';
import {
  CODES_LCZ, NIVEAU_TUILES, OracleLcz, TAILLE_TUILE_PX, classerCouleur,
  gabaritTuilesLeaflet, pixelDuMonde, urlTuile, versMercator,
} from '../shared/map-page/lcz-cerema';

/**
 * Une tuile, **déjà classée** : un octet par pixel, l'indice de sa classe dans
 * `CODES_LCZ` plus un, et zéro pour « inclassable ».
 *
 * Classer au chargement plutôt qu'à chaque échantillon divise la mémoire par
 * quatre (64 Ko au lieu de 256 Ko par tuile) et ramène la lecture d'un
 * échantillon à un accès de tableau. Sur un parc, le calcul fait des dizaines
 * de milliers de lectures par bâtiment : c'est là que ça compte.
 */
interface TuileClassee {
  /** `TAILLE_TUILE_PX²` octets. 0 = inclassable, sinon indice + 1. */
  classes: Uint8Array;
  /** Pixels classables, pour dire si la tuile porte de la donnée. */
  classables: number;
}

/**
 * Une erreur déjà écrite pour l'utilisateur, rendue telle quelle.
 *
 * La distinction compte : un `TypeError` du navigateur doit être traduit, un
 * message que ce service a lui-même rédigé ne doit surtout pas l'être une
 * seconde fois.
 */
class ErreurLcz extends Error {
  /**
   * Vrai quand le service **a répondu**, même pour dire 404 ; faux quand rien
   * n'est revenu.
   *
   * Ce n'est pas une nuance de journal : un 404 est le comportement normal
   * d'un cache de tuiles là où il n'y a pas de donnée — au-dessus de la mer,
   * hors du territoire produit. Confondre les deux ferait prendre une tuile
   * absente pour une panne de service, et arrêter un calcul que les bâtiments
   * voisins auraient très bien supporté.
   */
  constructor(message: string, readonly repondu = false) {
    super(message);
  }
}

//: Garde-fou de l'application à tout un parc. Une tuile couvre 1,6 km de côté
//: au sol : 900 tuiles, c'est un parc étalé sur une région entière. Passé ce
//: seuil, mieux vaut arrêter et le dire que de marteler un service public.
const MAX_TUILES_SESSION = 900;

//: Un service tiers peut être lent ; il ne doit pas pour autant retenir
//: l'application sur un parc entier.
const DELAI_MAX_MS = 20000;

//: Deux téléchargements à la fois, pas onze.
//:
//: Un tampon de 600 m touche jusqu'à quatre tuiles, et un parc communal en
//: demande une dizaine. Les lancer toutes ensemble a deux défauts, et le
//: second s'est payé cher :
//:
//:   • c'est une rafale sur un service public, que ce fichier dit par ailleurs
//:     vouloir ménager ;
//:   • le navigateur n'ouvre qu'un petit nombre de connexions par hôte, **et ce
//:     budget est déjà partagé avec les tuiles que Leaflet affiche**. Au-delà,
//:     les requêtes attendent leur tour sans que rien ne le dise — et le délai
//:     ci-dessus, mesuré depuis l'appel, accusait alors le service de ne pas
//:     répondre à une requête qui n'était même pas partie.
//:
//: Deux à la fois suffit à recouvrir l'attente réseau, et garantit que le délai
//: mesure bien le service et non notre propre file.
const TUILES_SIMULTANEES = 2;

/**
 * Les LCZ du Cerema, lues dans ses tuiles.
 *
 * **Ce service ne passe pas par le backend** : c'est le navigateur qui lit les
 * tuiles, ce que le paramétrage demande explicitement. Trois conséquences
 * portées ici, et nulle part ailleurs :
 *
 * 1. **un cache par tuile, classée une fois.** Appliquer un calcul à un parc,
 *    c'est un tampon par bâtiment ; sans cache ce serait une image par
 *    bâtiment. Les tuiles d'un même quartier étant partagées, un parc communal
 *    tient en quelques téléchargements ;
 * 2. **la lecture des pixels exige CORS, et ce n'est PAS acquis.**
 *    `createImageBitmap` sur un blob obtenu par `fetch` ne contourne rien : si
 *    la lecture entre domaines est refusée, `fetch` échoue. Cette ligne
 *    affirmait « celui du Cerema l'autorise — vérifié » ; c'était faux. Ce qui
 *    avait été vérifié, c'est qu'une tuile s'obtient en 200 depuis une
 *    machine — un `GET` sans en-tête `Origin`, exactement ce que la carte
 *    fait et exactement ce que le calcul ne fait pas. L'affichage ne prouve
 *    donc rien sur la mesure, et c'est `eprouverSansLecture` qui tranche,
 *    dans le navigateur, au moment de l'échec ;
 * 3. **l'échec est franc.** Pas de repli silencieux : une tuile manquante doit
 *    être dite, parce qu'aucune valeur ne doit s'écrire sur un voisinage
 *    partiellement lu.
 */
@Injectable({ providedIn: 'root' })
export class LczCeremaService {

  private config: LczCerema | null = null;
  /** Empreinte de la configuration : un changement vide tout le cache. */
  private empreinte = '';

  private tuiles = new Map<string, TuileClassee>();
  private enCours = new Map<string, Promise<TuileClassee>>();
  /** Tuiles dont la lecture a échoué, et pourquoi. Rejouées sur `oublierLesEchecs`. */
  private echecs = new Map<string, { message: string; repondu: boolean }>();

  /** Les téléchargements qui attendent un créneau, et ceux qui sont en vol. */
  private enAttente: Array<() => void> = [];
  private enVol = 0;

  private requetes = 0;
  /**
   * Tuiles effectivement lues **et** classées.
   *
   * Séparé de `requetes` pour une raison précise : le bilan d'une application
   * annonçait « 11 tuile(s) lue(s) » sur un calcul où aucune n'avait répondu,
   * parce qu'il comptait les requêtes parties. Un compteur qui s'incrémente
   * avant la réponse ne mesure pas une lecture.
   */
  private lues = 0;
  /**
   * Pixels classables lus depuis la configuration, toutes tuiles confondues.
   *
   * Sert à un seul diagnostic, mais il est décisif : **zéro partout** veut dire
   * que la couche réglée ne couvre pas ce territoire. Sans ce compteur, la page
   * dirait « aucune LCZ ici », ce qu'un utilisateur lit comme une propriété du
   * lieu alors que c'est une propriété du réglage.
   */
  private classablesVus = 0;

  /**
   * Ce qu'une épreuve a appris sur la cause des échecs, une fois pour la
   * session. `inconnu` tant qu'aucun échec n'a eu lieu.
   *
   *   • `lecture_refusee` — la même tuile revient quand on ne demande PAS à
   *     lire ses pixels, et reste sans réponse quand on le demande ;
   *   • `service_muet` — elle ne revient dans aucun des deux cas.
   */
  private verdict: 'inconnu' | 'lecture_refusee' | 'service_muet' = 'inconnu';

  /**
   * Fixe la configuration. Changer d'adresse vide le cache : garder des tuiles
   * lues ailleurs ferait calculer sur la carte précédente sans que rien ne le
   * signale.
   */
  configurer(config: LczCerema | null | undefined): void {
    const empreinte = (config?.url ?? '').trim();
    if (empreinte !== this.empreinte) {
      this.empreinte = empreinte;
      this.tuiles.clear();
      this.enCours.clear();
      this.echecs.clear();
      this.requetes = 0;
      this.lues = 0;
      this.classablesVus = 0;
      this.verdict = 'inconnu';
    }
    this.config = config ?? null;
  }

  /** Nombre de tuiles demandées au service depuis la configuration. */
  get nombreDeRequetes(): number {
    return this.requetes;
  }

  /** Nombre de tuiles reçues, lues et classées depuis la configuration. */
  get nombreDeTuilesLues(): number {
    return this.lues;
  }

  /**
   * La couche réglée a-t-elle rendu au moins un pixel classable ? Faux après
   * plusieurs lectures veut dire qu'elle ne couvre pas ce territoire — et non
   * qu'il n'y a pas de LCZ ici.
   */
  get aRienRendu(): boolean {
    return this.classablesVus === 0 && this.tuiles.size > 0;
  }

  /** Oublie les échecs — pas les succès : c'est le geste « réessayer ». */
  oublierLesEchecs(): void {
    this.echecs.clear();
  }

  /**
   * Le gabarit d'URL à donner à Leaflet pour afficher la couche.
   *
   * La forme de l'adresse d'une tuile est écrite **une seule fois**, dans
   * `lcz-cerema.ts` : l'affichage et la mesure doivent demander exactement les
   * mêmes images, sans quoi la carte montrerait un endroit et le calcul
   * compterait un autre.
   */
  get gabaritLeaflet(): string {
    return this.config ? gabaritTuilesLeaflet(this.config) : '';
  }

  /** Le niveau de zoom au-delà duquel le service n'a plus de tuile. */
  get niveauMaximal(): number {
    return NIVEAU_TUILES;
  }

  /**
   * Charge les tuiles couvrant le tampon d'un bâtiment, puis rend l'oracle qui
   * répond, pour un point, la classe du pixel qui le contient.
   *
   * Le chargement est fait **avant** que l'oracle serve : celui-ci est appelé
   * des dizaines de milliers de fois par bâtiment et doit rester synchrone,
   * sinon chaque échantillon deviendrait une promesse.
   */
  async oracleAutour(lat: number, lon: number, rayonM: number): Promise<OracleLcz> {
    const centre = versMercator(lat, lon);
    // Le rayon se dilate comme Mercator : un mètre au sol vaut 1/cos(lat)
    // mètre Mercator. L'oublier donnerait un tampon trop petit d'un tiers à
    // nos latitudes.
    const rayonMercator = rayonM / Math.cos(lat * Math.PI / 180);
    const coins = [
      pixelDuMonde(centre.x - rayonMercator, centre.y + rayonMercator),
      pixelDuMonde(centre.x + rayonMercator, centre.y - rayonMercator),
    ];

    const colonneMin = Math.floor(coins[0].px / TAILLE_TUILE_PX);
    const colonneMax = Math.floor(coins[1].px / TAILLE_TUILE_PX);
    const ligneMin = Math.floor(coins[0].py / TAILLE_TUILE_PX);
    const ligneMax = Math.floor(coins[1].py / TAILLE_TUILE_PX);

    const attendues: Array<{ cle: string; ligne: number; colonne: number }> = [];
    for (let ligne = ligneMin; ligne <= ligneMax; ligne++) {
      for (let colonne = colonneMin; colonne <= colonneMax; colonne++) {
        attendues.push({ cle: `${ligne}/${colonne}`, ligne, colonne });
      }
    }
    // `allSettled` et non `all` : `all` rejette au premier échec et laisse les
    // autres promesses rejeter dans le vide, ce que le navigateur signale par
    // des « Uncaught (in promise) » qui noient la console au moment précis où
    // on y cherche la cause. Ici chaque tuile est attendue, chaque échec est
    // enregistré, et c'est le premier dans l'ordre des tuiles qui est rapporté
    // — pas le premier arrivé, qui dépendait de la file.
    const resultats = await Promise.allSettled(
      attendues.map(t => this.tuile(t.cle, t.ligne, t.colonne))
    );
    const refuse = resultats.find(r => r.status === 'rejected');
    if (refuse) throw (refuse as PromiseRejectedResult).reason;

    return (latE: number, lonE: number) => {
      const m = versMercator(latE, lonE);
      const { px, py } = pixelDuMonde(m.x, m.y);
      const colonne = Math.floor(px / TAILLE_TUILE_PX);
      const ligne = Math.floor(py / TAILLE_TUILE_PX);
      const tuile = this.tuiles.get(`${ligne}/${colonne}`);
      if (!tuile) return null;
      const x = Math.floor(px) - colonne * TAILLE_TUILE_PX;
      const y = Math.floor(py) - ligne * TAILLE_TUILE_PX;
      const indice = tuile.classes[y * TAILLE_TUILE_PX + x];
      return indice ? CODES_LCZ[indice - 1] : null;
    };
  }

  /**
   * Éprouve le service sur **un** point, pour qu'une panne se dise une fois.
   *
   * Rend `null` quand le calcul peut commencer, et sinon la phrase à montrer.
   *
   * **Un 404 rend `null`.** Une tuile absente du cache est le comportement
   * normal d'un service de tuiles là où il n'y a pas de donnée produite ;
   * arrêter le parc entier pour ça priverait de leur valeur tous les bâtiments
   * dont les tuiles existent. Ce qui justifie d'arrêter, c'est l'absence de
   * réponse — pas une réponse qui dit « rien ici ».
   *
   * Les tuiles lues ici restent en cache : l'épreuve ne coûte pas une requête
   * de plus au Cerema, elle avance le travail.
   */
  async epreuve(lat: number, lon: number, rayonM: number): Promise<string | null> {
    try {
      await this.oracleAutour(lat, lon, rayonM);
      return null;
    } catch (erreur: any) {
      if (erreur instanceof ErreurLcz && erreur.repondu) return null;
      return String(erreur?.message ?? 'Lecture des tuiles LCZ impossible.');
    }
  }

  // ── Détail ───────────────────────────────────────────────────────────────

  private tuile(cle: string, ligne: number, colonne: number): Promise<TuileClassee> {
    const prete = this.tuiles.get(cle);
    if (prete) return Promise.resolve(prete);

    const echec = this.echecs.get(cle);
    if (echec) return Promise.reject(new ErreurLcz(echec.message, echec.repondu));

    const enCours = this.enCours.get(cle);
    if (enCours) return enCours;

    const url = urlTuile(this.config ?? {} as LczCerema, ligne, colonne);
    const refus = this.refusImmediat(url);
    if (refus) {
      this.echecs.set(cle, { message: refus, repondu: false });
      return Promise.reject(new ErreurLcz(refus));
    }

    const promesse = this.lire(cle, url);
    this.enCours.set(cle, promesse);
    return promesse;
  }

  /** Ce qui empêche de télécharger une tuile, sans la télécharger. */
  private refusImmediat(url: string): string | null {
    if (!url) return "Aucune adresse n'est renseignée pour les LCZ du Cerema.";
    if (this.tuiles.size + this.enCours.size >= MAX_TUILES_SESSION) {
      return `Plus de ${MAX_TUILES_SESSION} tuiles LCZ demandées : le parc est trop `
           + `étalé pour être traité en une fois. Filtrez-le par territoire.`;
    }
    return null;
  }

  private async lire(cle: string, url: string): Promise<TuileClassee> {
    try {
      const tuile = this.classer(await this.recuperer(url));
      this.classablesVus += tuile.classables;
      this.lues++;
      this.tuiles.set(cle, tuile);
      return tuile;
    } catch (erreur: any) {
      const repondu = erreur instanceof ErreurLcz && erreur.repondu;
      const message = await this.message(erreur, url);
      this.echecs.set(cle, { message, repondu });
      throw new ErreurLcz(message, repondu);
    } finally {
      this.enCours.delete(cle);
    }
  }

  /**
   * Classe une tuile pixel par pixel, une fois pour toutes.
   *
   * Un pixel transparent est inclassable, comme un pixel de bordure : hors de
   * la zone cartographiée, la tuile est vide, et compter ce vide comme une
   * classe serait inventer de la donnée.
   */
  private classer(image: ImageData): TuileClassee {
    const octets = image.data;
    const classes = new Uint8Array(TAILLE_TUILE_PX * TAILLE_TUILE_PX);
    let classables = 0;
    for (let i = 0; i < classes.length; i++) {
      const o = i * 4;
      if (octets[o + 3] < 128) continue;
      const code = classerCouleur(octets[o], octets[o + 1], octets[o + 2]);
      if (code === null) continue;
      classes[i] = CODES_LCZ.indexOf(code) + 1;
      classables++;
    }
    return { classes, classables };
  }

  /**
   * Télécharge une tuile et rend ses pixels.
   *
   * `fetch` puis `createImageBitmap` plutôt qu'une balise `<img>` : la lecture
   * des pixels exige l'autorisation entre domaines dans les deux cas, mais par
   * `fetch` l'échec est une exception qu'on peut nommer, là où une image
   * verrouillerait le canvas et ferait lever `getImageData` bien plus loin,
   * sans dire pourquoi.
   */
  private async recuperer(url: string): Promise<ImageData> {
    const liberer = await this.tour();
    // Le minuteur ne démarre qu'une fois le créneau obtenu. C'est tout le
    // point de la file : un délai mesuré depuis l'appel compte l'attente que
    // nous avons nous-mêmes créée, et fait dire « le service n'a pas répondu »
    // d'une requête qui n'était pas partie.
    const abandon = new AbortController();
    const minuteur = setTimeout(() => abandon.abort(), DELAI_MAX_MS);
    this.requetes++;
    try {
      // Aucun en-tête ajouté, et aucun cookie envoyé : un en-tête
      // supplémentaire déclencherait une requête préalable CORS que beaucoup
      // de services refusent, et un service tiers n'a rien à savoir de la
      // session de l'utilisateur.
      const reponse = await fetch(url, {
        method: 'GET',
        credentials: 'omit',
        signal: abandon.signal,
      });
      if (!reponse.ok) {
        throw new ErreurLcz(
          `Le service LCZ a répondu ${reponse.status} ${reponse.statusText}.`,
          true
        );
      }
      const image = await createImageBitmap(await reponse.blob());
      try {
        const toile = new OffscreenCanvas(image.width, image.height);
        const contexte = toile.getContext('2d');
        if (!contexte) throw new ErreurLcz('Le navigateur refuse de lire les pixels.');
        contexte.drawImage(image, 0, 0);
        return contexte.getImageData(0, 0, image.width, image.height);
      } finally {
        image.close();
      }
    } finally {
      clearTimeout(minuteur);
      liberer();
    }
  }

  /**
   * Attend un créneau de téléchargement, et rend de quoi le rendre.
   *
   * La boucle `while` n'est pas une précaution de style : entre le moment où un
   * créneau est rendu et celui où le dormeur réveillé reprend la main, un
   * nouvel appelant peut passer le test. Sans la boucle, le réveillé partirait
   * quand même et il y aurait trois téléchargements pour deux créneaux.
   */
  private async tour(): Promise<() => void> {
    while (this.enVol >= TUILES_SIMULTANEES) {
      await new Promise<void>(resoudre => this.enAttente.push(resoudre));
    }
    this.enVol++;
    let rendu = false;
    return () => {
      if (rendu) return;
      rendu = true;
      this.enVol--;
      this.enAttente.shift()?.();
    };
  }

  /**
   * Redemande la même tuile **sans demander à la lire**, pour savoir laquelle
   * des deux causes tient. Une seule fois par configuration.
   *
   * C'est l'épreuve qui manquait, et elle vient d'une observation : la carte
   * affiche les tuiles, le calcul ne les obtient pas. Or la seule différence
   * entre les deux requêtes n'est pas l'adresse — elle est identique, ce
   * fichier s'en assure — mais le droit demandé. Leaflet charge ses tuiles dans
   * une balise `<img>` anonyme, qui n'envoie **aucun** en-tête `Origin` ; notre
   * `fetch` doit en envoyer un, parce que lire les pixels d'une image d'un
   * autre domaine exige une autorisation explicite.
   *
   * `mode: 'no-cors'` refait exactement la requête de l'affichage : pas
   * d'`Origin`, et une réponse opaque dont on ne lira rien. Elle ne sert qu'à
   * répondre à une question : **les octets reviennent-ils ?**
   *
   *   • ils reviennent → ce n'est pas le service qui est muet. Quelque chose
   *     entre le navigateur et lui écarte la requête qui demande le droit de
   *     lire, et aucun réglage de notre côté ne le changera ;
   *   • ils ne reviennent pas → le service a cessé de nous répondre, et c'est
   *     la cadence ou le réseau qu'il faut regarder.
   *
   * Aucune des deux branches ne devine : chacune rapporte ce qui a été tenté.
   */
  private async eprouverSansLecture(url: string): Promise<void> {
    if (this.verdict !== 'inconnu') return;
    const abandon = new AbortController();
    const minuteur = setTimeout(() => abandon.abort(), DELAI_MAX_MS);
    try {
      await fetch(url, {
        method: 'GET',
        mode: 'no-cors',
        credentials: 'omit',
        signal: abandon.signal,
      });
      this.verdict = 'lecture_refusee';
    } catch {
      this.verdict = 'service_muet';
    } finally {
      clearTimeout(minuteur);
    }
  }

  /**
   * Le message d'un échec, **après avoir éprouvé sa cause**.
   *
   * `fetch` ne distingue pas un refus de lecture entre domaines d'une panne
   * réseau — le navigateur rend un « TypeError: Failed to fetch » dans les deux
   * cas, le détail n'étant écrit que dans la console. Et un délai dépassé ne
   * dit rien du tout : la requête a été acceptée, puis plus rien.
   *
   * La version précédente nommait donc « la cause la plus fréquente », et elle
   * s'est trompée : sur un parc entier, le message annonçait un service qui ne
   * répond pas alors que la même tuile s'ouvrait en 200 dans un navigateur, à
   * la même seconde, depuis la même machine. Une statistique ne diagnostique
   * rien. Ce qui suit décrit une mesure.
   *
   * **Et il dit l'adresse.** Sans elle, on cherche la faute dans le code alors
   * qu'elle est dans le template enregistré.
   */
  private async message(erreur: any, url: string): Promise<string> {
    if (erreur instanceof ErreurLcz) return erreur.message;

    const abandon = erreur?.name === 'AbortError';
    const brut = String(erreur?.message ?? erreur ?? '');
    const reseau = /failed to fetch|networkerror|load failed/i.test(brut);
    if (!abandon && !reseau) return `Lecture des tuiles LCZ impossible : ${brut}`;

    await this.eprouverSansLecture(url);
    if (this.verdict === 'lecture_refusee') {
      return 'Le service du Cerema rend bien cette tuile, mais seulement quand on '
           + "ne demande pas à la lire : la carte peut l'afficher, le calcul ne "
           + "peut pas la mesurer. Lire les pixels d'une image venue d'un autre "
           + "domaine exige une autorisation explicite (CORS) que cette requête "
           + "n'obtient pas. Cela ne se corrige pas de notre côté. Tuile "
           + `essayée : ${url}`;
    }
    return abandon
      ? `Le service LCZ n'a pas répondu en ${DELAI_MAX_MS / 1000} s, ni à la `
        + `requête du calcul ni à celle de l'affichage, qui a été refaite pour `
        + `vérifier. Tuile essayée : ${url}`
      : 'Le service de tuiles LCZ est injoignable depuis le navigateur, dans les '
        + `deux modes de requête. Tuile essayée : ${url}`;
  }
}
