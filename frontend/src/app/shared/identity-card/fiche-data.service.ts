import { Injectable } from '@angular/core';

import { BatService } from '../../services/bat_service';
import { GroupService } from '../../services/group_service';
import { ColonnesValueDatas, KindService } from '../../services/kind_service';
import { DEFAULT_CARD_TEMPLATE } from './default-template.const';
import {
  AvailableCardParams, BuildingAdminData, CardBuildingData, CardTemplate, FicheAssemblee,
} from './identity-card-template.model';

/**
 * Les données d'une carte d'identité de bâtiment : **un seul assembleur**.
 *
 * Ce service est l'extraction de ce que `SingularAnalyseV2Component` faisait
 * seul. Il est partagé parce que le rapport de parc monte les mêmes fiches dans
 * son document (lot 5 du document 11), et qu'une seconde copie de cet assemblage
 * aurait perdu, une par une, les quatre corrections que ses commentaires
 * expliquent :
 *
 * 1. **le bâtiment réel se lit par son identifiant**, jamais par une recherche.
 *    Les filtres de recherche sont traduits en `ILIKE '%valeur%'`
 *    (`Utils/basic_extraction.get_bats_id`) : sur un `Id Section` vide — le cas
 *    de la plupart des bâtiments — `ILIKE '%%'` accepte TOUT le parc, et la
 *    première ligne venue était retenue. Une fiche portait l'adresse d'un autre
 *    bâtiment ;
 * 2. **une seule résolution du jumeau potentiel** par bâtiment, partagée par les
 *    notes, les conseils et les alertes — contre une recherche complète par bloc,
 *    soit des `batlist` par centaines ;
 * 3. **`-1` n'est pas `1`.** La sentinelle « non évalué » convertie en `1`
 *    donnait **la meilleure note** : « non évalué » et « excellent » étaient
 *    rigoureusement le même point ;
 * 4. **`''` n'est pas une valeur.** `valuegetrow` rend `''` — et jamais `null` —
 *    pour un paramètre absent de la ligne (`value_getrow.py`) : une chaîne vide
 *    se lit « non renseigné ».
 *
 * Il ne tient aucun état : le groupe et la méthode sont des arguments, pas un
 * `FilterService` capté au passage. C'est ce qui permet au rapport de lire des
 * fiches sous la méthode du croisement pendant que la page, elle, affiche la
 * méthode choisie dans son sélecteur.
 */

/**
 * Colonnes administratives de l'en-tête de fiche. Elles vivent sur la ligne
 * `inputs` du bâtiment : il n'y a aucun kind à préciser, `valuegetrow` lisant
 * par identifiant de bâtiment et non par type de données.
 */
export const ADMIN_PARAMS = [
  'Nom établissement',
  'Usage',
  'Adresse',
  'Commune',
  'Gestionnaire',
  'Année de construction (ou dernière rénovation majeure)',
  "Nombre d'occupants",
  'Surface (SDP en m²)',
  'photo',
];

/**
 * Comment reconnaître les trois familles de colonnes d'une fiche.
 *
 * Les motifs sont insensibles à la casse : les variantes `NOTE`/`Note`/`note`
 * que la page énumérait étaient déjà couvertes par le drapeau `i`.
 */
const MOTIF_NOTE = /^(NOTE|QUOTE|COTATION)/i;
const MOTIF_CONSEIL = /^conseil/i;
const MOTIF_ALERTE = /^alerte/i;

/** Les types que la fiche sait tracer. Même liste que la page d'analyse. */
const TYPES_NUMERIQUES = [
  'number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric',
];

/** Une colonne de conseils, et le libellé sous lequel la fiche la montre. */
export interface ColonneConseil {
  colonne: string;
  libelle: string;
}

/**
 * Ce qu'il faut savoir avant de lire une fiche : découvert **une fois**, puis
 * réemployé pour chaque bâtiment de la série.
 */
export interface ContexteDeFiche {
  /** Les trois familles de paramètres, telles que la carte les attend. */
  params: AvailableCardParams;
  /** Les colonnes de conseils à lire, déjà résolues pour la méthode demandée. */
  conseils: ColonneConseil[];
}

/** Aucun paramètre : la valeur de départ d'une page, et celle d'une entrée. */
export const PARAMS_FICHE_VIDES: AvailableCardParams = {
  noteParameters: [], adviceParameters: [], alertParameters: [],
};

/** Une méthode de calcul à balayer pour ses colonnes de conseils. */
export interface MethodeDeConseils {
  id: number;
  name?: string | null;
}

/** Le bâtiment dont on veut la fiche. */
export interface BatimentDeFiche {
  id: number;
  idSite: string;
  idBatiment: string;
  idSection: string;
  /**
   * Les notes **déjà lues**, quand l'appelant les tient d'un balayage de la
   * liste filtrée. Absentes, elles sont lues par identifiant, dans le même
   * appel que les conseils — les deux sont des valeurs calculées.
   */
  notes?: Record<string, number | string | null>;
}

/** D'où vient le gabarit employé, et pourquoi ce n'est pas celui du groupe. */
export interface GabaritDuGroupe {
  template: CardTemplate;
  origine: 'groupe' | 'defaut';
  /**
   * `null` quand le gabarit du groupe est pris tel quel. Sinon : `'absent'`
   * (aucun gabarit enregistré), `'json'` (illisible), `'vide'` (lisible mais
   * ne décrivant aucun élément), `'erreur'` (lecture en échec).
   */
  raison: 'absent' | 'json' | 'vide' | 'erreur' | null;
}

/**
 * Un gabarit parsable n'est pas un gabarit de carte.
 *
 * `usergroup.template` peut porter un `{}`, un gabarit d'une autre page ou un
 * JSON tronqué : le `JSON.parse` réussit, `elements` manque, et chaque fiche se
 * réduit à une grille vide — la carte d'identité « n'affiche plus rien », sans
 * un mot.
 */
export function estGabaritDeCarte(objet: unknown): objet is CardTemplate {
  const elements = (objet as CardTemplate | null)?.elements;
  return Array.isArray(elements) && elements.length > 0;
}

@Injectable({ providedIn: 'root' })
export class FicheDataService {

  constructor(
    private batService: BatService,
    private groupService: GroupService,
    private kindService: KindService,
  ) {}

  // ── Le gabarit ────────────────────────────────────────────────────────────

  /**
   * Le gabarit de carte du groupe, ou celui livré — avec la raison du repli.
   *
   * Les appelants formulent eux-mêmes leur message : la page des fiches renvoie
   * vers « Admin → Paramétrer le groupe → Carte d'identité », le rapport dit
   * simplement que les fiches suivent le gabarit livré. C'est la *règle* qui est
   * partagée, pas sa formulation.
   */
  gabaritDuGroupe(groupId: number): Promise<GabaritDuGroupe> {
    return new Promise(resolve => {
      this.groupService.getIdTemplate(groupId).subscribe({
        next: reponse => {
          if (!reponse?.template) {
            resolve({ template: DEFAULT_CARD_TEMPLATE, origine: 'defaut', raison: 'absent' });
            return;
          }
          let parse: unknown = null;
          try {
            parse = JSON.parse(reponse.template);
          } catch {
            resolve({ template: DEFAULT_CARD_TEMPLATE, origine: 'defaut', raison: 'json' });
            return;
          }
          if (estGabaritDeCarte(parse)) {
            resolve({ template: parse, origine: 'groupe', raison: null });
          } else {
            resolve({ template: DEFAULT_CARD_TEMPLATE, origine: 'defaut', raison: 'vide' });
          }
        },
        error: () => resolve({
          template: DEFAULT_CARD_TEMPLATE, origine: 'defaut', raison: 'erreur',
        }),
      });
    });
  }

  // ── Le contexte d'une série de fiches ─────────────────────────────────────

  /**
   * Les paramètres qu'une méthode offre à une fiche.
   *
   * Les notes et les conseils sont des valeurs **calculées** ; les alertes sont
   * des **entrées**. C'est cette différence qui impose deux lectures par
   * bâtiment plutôt qu'une (`prioritize_indicators`).
   */
  parametres(groupId: number, kindId: number): Promise<AvailableCardParams> {
    return this.colonnes(groupId, kindId).then(reponse => {
      const inputs = reponse.inputs ?? [];
      const calculated = reponse.calculated_values ?? [];
      return {
        noteParameters: calculated
          .filter(c => estNumerique(c.type) && MOTIF_NOTE.test(c.name)).map(c => c.name),
        adviceParameters: calculated
          .filter(c => MOTIF_CONSEIL.test(c.name)).map(c => c.name),
        alertParameters: inputs
          .filter(i => MOTIF_ALERTE.test(i.name)).map(i => i.name),
      };
    });
  }

  /**
   * Le contexte complet : les paramètres de la méthode, et les colonnes de
   * conseils à lire.
   *
   * **`kindId === -1` est le cas particulier**, et il coûte un appel de
   * métadonnées par méthode : la vue « toutes les méthodes » ne désigne aucune
   * méthode unique, donc aucune colonne `conseil…`, alors que chaque méthode en
   * déclare les siennes. `methodes` dit lesquelles balayer ; sans elle, la liste
   * complète du serveur est demandée, ce qui est le comportement de la page des
   * fiches.
   *
   * `avecConseils: false` saute ce balayage : c'est ce que passe un appelant
   * dont le gabarit ne porte aucun élément de conseils, et il n'y a alors rien
   * à aller chercher.
   *
   * `params` évite une seconde lecture des métadonnées à l'appelant qui les a
   * déjà — une page qui les affiche, par exemple.
   */
  async contexte(
    groupId: number,
    kindId: number,
    options: {
      params?: AvailableCardParams;
      methodes?: MethodeDeConseils[];
      avecConseils?: boolean;
    } = {},
  ): Promise<ContexteDeFiche> {
    const params = options.params ?? await this.parametres(groupId, kindId);
    if (options.avecConseils === false) {
      return { params, conseils: [] };
    }
    if (kindId !== -1) {
      return { params, conseils: params.adviceParameters.map(p => ({ colonne: p, libelle: p })) };
    }
    return { params, conseils: await this.conseilsDeToutesLesMethodes(groupId, options.methodes) };
  }

  /**
   * Les colonnes de conseils de toutes les méthodes, et sous quel libellé la
   * fiche les montre — préfixé du nom de la méthode.
   *
   * **Une même colonne déclarée par deux méthodes n'est retenue qu'une fois**
   * : elle ne porte qu'UNE valeur sur la ligne du bâtiment, et ni `batlist` ni
   * `valuegetrow` ne lisent jamais `kind_id`. La version qui interrogeait
   * méthode par méthode affichait donc deux fois le même conseil sous deux
   * étiquettes.
   */
  private async conseilsDeToutesLesMethodes(
    groupId: number, methodes?: MethodeDeConseils[],
  ): Promise<ColonneConseil[]> {
    const aBalayer = methodes ?? await this.toutesLesMethodes();
    const colonnes: ColonneConseil[] = [];
    const vues = new Set<string>();

    for (const methode of aBalayer) {
      // Une méthode inaccessible ne doit pas emporter la série : `colonnes()`
      // rend des listes vides plutôt que de rejeter.
      const reponse = await this.colonnes(groupId, methode.id);
      const nom = methode.name || `Kind ${methode.id}`;
      for (const calculee of reponse.calculated_values ?? []) {
        if (!MOTIF_CONSEIL.test(calculee.name) || vues.has(calculee.name)) { continue; }
        vues.add(calculee.name);
        colonnes.push({ colonne: calculee.name, libelle: `[${nom}] ${calculee.name}` });
      }
    }
    return colonnes;
  }

  private toutesLesMethodes(): Promise<MethodeDeConseils[]> {
    return new Promise(resolve => {
      this.kindService.getKindList().subscribe({
        next: kinds => resolve(kinds ?? []),
        error: () => resolve([]),
      });
    });
  }

  // ── Une fiche ─────────────────────────────────────────────────────────────

  /**
   * Assemble les données complètes d'un seul bâtiment : administratif, notes,
   * conseils, alertes, et les mêmes pour son jumeau potentiel.
   *
   * **Quatre lectures au plus, et un seul `batlist`.** Chacun des six blocs de
   * la fiche ouvrait auparavant sa propre recherche par identifiants — un
   * `doOperation` complet, soit ~3 `batlist` avant un `valuegetrow`, par bloc et
   * par bâtiment. Le bâtiment réel est ici lu par son identifiant, que
   * l'appelant connaît ; seul le jumeau doit être cherché, une fois.
   *
   * Ne rejette jamais : un bloc en échec rend `null`, et l'appelant obtient une
   * fiche incomplète plutôt que pas de fiche. C'est ce qui permet au rapport de
   * produire sept fiches sur huit quand une lecture échoue.
   */
  async fiche(
    groupId: number, bat: BatimentDeFiche, contexte: ContexteDeFiche,
  ): Promise<FicheAssemblee> {
    const { noteParameters, alertParameters } = contexte.params;
    const colonnesConseils = contexte.conseils.map(c => c.colonne);
    // Les notes du bâtiment réel sont déjà là quand l'appelant les tient d'un
    // balayage de la liste filtrée : les relire serait un appel pour rien.
    const notesALire = bat.notes ? [] : noteParameters;

    const potId = await this.jumeauPotentiel(
      groupId, bat.idSite, bat.idBatiment, bat.idSection);

    const calculeesDuReel = [...notesALire, ...colonnesConseils];
    const [reelEntrees, reelCalcule, potCalcule, potEntrees] = await Promise.all([
      this.valeursDe(groupId, bat.id, [...ADMIN_PARAMS, ...alertParameters], false),
      calculeesDuReel.length
        ? this.valeursDe(groupId, bat.id, calculeesDuReel, true)
        : Promise.resolve(null),
      potId !== null && (noteParameters.length || colonnesConseils.length)
        ? this.valeursDe(groupId, potId, [...noteParameters, ...colonnesConseils], true)
        : Promise.resolve(null),
      potId !== null && alertParameters.length
        ? this.valeursDe(groupId, potId, alertParameters, false)
        : Promise.resolve(null),
    ]);

    const adminData: BuildingAdminData | null = reelEntrees ? {
      nomEtablissement:  texte(reelEntrees[0]),
      usage:             texte(reelEntrees[1]),
      adresse:           texte(reelEntrees[2]),
      commune:           texte(reelEntrees[3]),
      gestionnaire:      texte(reelEntrees[4]),
      anneeConstruction: texte(reelEntrees[5]),
      nombreOccupants:   texte(reelEntrees[6]),
      surface:           texte(reelEntrees[7]),
      photo:             texte(reelEntrees[8]),
    } : null;

    const actualAlerts: Record<string, string | null> = {};
    alertParameters.forEach((p, i) => {
      actualAlerts[p] = reelEntrees ? texte(reelEntrees[ADMIN_PARAMS.length + i]) : null;
    });

    // Les notes lues par identifiant occupent le DÉBUT de la lecture des
    // valeurs calculées, les conseils la suite : l'ordre est celui de
    // `calculeesDuReel`, et le décalage s'en déduit.
    const actualValues: Record<string, number | string | null> = bat.notes ? { ...bat.notes } : {};
    notesALire.forEach((p, i) => { actualValues[p] = reelCalcule ? reelCalcule[i] : null; });

    const actualAdvices: Record<string, string | null> = {};
    contexte.conseils.forEach((c, i) => {
      actualAdvices[c.libelle] = reelCalcule
        ? texte(reelCalcule[notesALire.length + i]) : null;
    });

    const potentialValues: Record<string, number | null> = {};
    const potentialAdvices: Record<string, string | null> = {};
    if (potCalcule) {
      noteParameters.forEach((p, i) => {
        // `-1` signale « non évalué », et ne devient jamais une note : la
        // carte l'écarte du tracé puis le compte sous le graphique.
        const v = nombre(potCalcule[i]);
        potentialValues[p] = v === -1 ? null : v;
      });
      contexte.conseils.forEach((c, i) => {
        potentialAdvices[c.libelle] = texte(potCalcule[noteParameters.length + i]);
      });
    }

    const potentialAlerts: Record<string, string | null> = {};
    alertParameters.forEach((p, i) => {
      potentialAlerts[p] = potEntrees ? texte(potEntrees[i]) : null;
    });

    const building: CardBuildingData = {
      id: bat.id,
      idSite: bat.idSite,
      idBatiment: bat.idBatiment,
      idSection: bat.idSection,
      actualValues,
      potentialValues,
      hasPotential: potId !== null,
      adminData,
      actualAdvices,
      potentialAdvices,
      actualAlerts,
      potentialAlerts,
    };
    return { building, potentialId: potId };
  }

  // ── Lectures élémentaires ─────────────────────────────────────────────────

  /**
   * Les métadonnées d'une méthode. Une lecture en échec rend des listes vides :
   * une méthode inaccessible ne doit pas emporter la fiche entière.
   */
  private colonnes(groupId: number, kindId: number): Promise<ColonnesValueDatas> {
    return new Promise(resolve => {
      this.kindService.getColumns(kindId, groupId).subscribe({
        next: reponse => resolve({
          inputs: reponse?.inputs ?? [],
          calculated_values: reponse?.calculated_values ?? [],
        }),
        error: () => resolve({ inputs: [], calculated_values: [] }),
      });
    });
  }

  /**
   * Valeurs d'un bâtiment DONT ON CONNAÎT L'IDENTIFIANT : un seul appel, et
   * aucune liste.
   *
   * Rend `null` si la lecture échoue — l'appelant sait alors qu'il n'a rien,
   * plutôt que de prendre des valeurs vides pour des champs non renseignés.
   */
  private valeursDe(
    groupId: number, batId: number, names: string[], prioritizeIndicators: boolean,
  ): Promise<(string | number | null)[] | null> {
    if (!names.length) { return Promise.resolve([]); }
    return new Promise(resolve => {
      this.batService.getBatValues(groupId, batId, names, prioritizeIndicators).subscribe({
        next: (res: { values: (string | number | boolean | null)[] }) => {
          const vals = res?.values ?? [];
          resolve(names.map((_, i) => {
            const v = vals[i];
            return typeof v === 'boolean' ? String(v) : (v ?? null);
          }));
        },
        error: (err: unknown) => {
          console.error(`Lecture des valeurs du bâtiment ${batId} en échec :`, err);
          resolve(null);
        },
      });
    });
  }

  /**
   * Identifiant du jumeau potentiel (`*_POT`), ou `null` s'il n'y en a pas.
   *
   * Les trois identifiants sont envoyés suffixés : le serveur reconnaît ce motif
   * et bascule sur la recherche du jumeau (`basic_extraction.get_bats_id`), en
   * ignorant les autres filtres.
   */
  private jumeauPotentiel(
    groupId: number, idSite: string, idBatiment: string, idSection: string,
  ): Promise<number | null> {
    const filtres = [
      { filter_name: 'Id Site',     filter_type: 'exact', filter_value: [idSite + '_POT'] },
      { filter_name: 'Id Batiment', filter_type: 'exact', filter_value: [idBatiment + '_POT'] },
      { filter_name: 'Id Section',  filter_type: 'exact', filter_value: [idSection + '_POT'] },
    ];
    return new Promise(resolve => {
      this.batService.getBatList(groupId, filtres, [], 0, 1, false, false).subscribe({
        next: (res: { batiment_ids: number[] }) => resolve(res?.batiment_ids?.[0] ?? null),
        error: () => resolve(null),
      });
    });
  }
}

// ── Conversions ──────────────────────────────────────────────────────────────

function estNumerique(type: string | null | undefined): boolean {
  return !!type && TYPES_NUMERIQUES.includes(type.toLowerCase());
}

/**
 * `valuegetrow` rend `''` — et jamais `null` — pour un paramètre absent de la
 * ligne (`value_getrow.py`). Une chaîne vide n'est pas une valeur : elle se lit
 * « non renseigné ».
 */
function texte(v: string | number | null | undefined): string | null {
  return v === null || v === undefined || v === '' ? null : String(v);
}

function nombre(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined || v === '') { return null; }
  const n = Number(v);
  return Number.isNaN(n) ? null : n;
}
