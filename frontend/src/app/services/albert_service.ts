import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { ENTETE_CLE_ALBERT } from '../shared/albert/albert-cle';
import { Observable, firstValueFrom } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';

export interface AlbertPdfTriplet {
  id_site: string;
  id_batiment: string;
  id_section: string;
}

export interface AlbertBuildingMatch {
  status: 'matched' | 'ambiguous' | 'no_match' | 'fuzzy_match';
  strategy:
    | 'triplet' | 'site_batiment' | 'batiment_section' | 'batiment' | 'section'
    | 'site_nom' | 'site_adresse' | 'site'
    | 'nom_adresse_commune' | 'nom_commune' | 'adresse_commune'
    | 'nom_adresse' | 'nom' | 'adresse' | 'none';
  candidates_count: number;
  bat_id?: number;
  distance_score?: number;
  admin_values?: { [inputName: string]: string };
  debug?: string;
}

/** Valeur écartée par la chaîne de vérification, avec le motif du rejet. */
export interface AlbertRejectedValue {
  name: string;
  value: string;
  reason: string;
}

/**
 * D'où vient une valeur retenue. `libelle_source` est le libellé sous lequel
 * le DOCUMENT désignait l'information : c'est lui qui permet de repérer un
 * mauvais rattachement (« Surface de la parcelle » rangée dans « Surface
 * (SDP en m²) »), qu'aucun contrôle automatique ne peut détecter.
 */
export interface AlbertProvenance {
  citation: string;
  page: number | null;
  libelle_source: string;
}

/** Accord entre modèles sur un champ. Il ne prouve pas que la valeur est juste. */
export type AlbertNiveau = 'fiable' | 'concordant' | 'a_relire' | 'conflit';

export interface AlbertParNiveau {
  fiable: number;
  concordant: number;
  a_relire: number;
  conflit: number;
}

/** Une valeur vérifiée, et les modèles qui l'ont rendue. */
export interface AlbertClasseValeur {
  valeur: string;
  modeles: string[];
  citation: string | null;
  libelle_source: string | null;
  page: number | null;
}

export interface AlbertChampCompare {
  champ: string;
  niveau: AlbertNiveau;
  /** Valeur proposée. `null` en cas de conflit : le choix revient à l'utilisateur. */
  valeur: string | null;
  repondants: number;
  interroges: number;
  classes: AlbertClasseValeur[];
}

/** Un enregistrement : un bâtiment, et la portion de document qui en parle. */
export interface AlbertRecord {
  index: number;
  pages: number[];
  intitule: string;
  identifiants: { [label: string]: string };
  statut: 'ok' | 'erreur';
  erreur?: string;
  modeles_repondants: string[];
  triplets: AlbertPdfTriplet[];
  /** Valeurs appliquées par défaut : niveaux `fiable` et `concordant`. */
  values: { [inputName: string]: string };
  /** Valeurs à relire, appliquées seulement si l'utilisateur les coche. */
  propositions: { [inputName: string]: string };
  provenance: { [inputName: string]: AlbertProvenance };
  comparaison: AlbertChampCompare[];
  rejected: AlbertRejectedValue[];
  match: AlbertBuildingMatch | null;
}

interface AlbertTauxRapport {
  cases: number;
  renseignes: number;
  par_niveau: AlbertParNiveau;
  taux_remplissage: number | null;
  taux_applicable: number | null;
  taux_a_verifier: number | null;
}

export interface AlbertRapportFichier extends AlbertTauxRapport {
  fichier: string;
  statut: 'ok' | 'partiel' | 'erreur';
  erreur: string | null;
  detail: string | null;
  batiments: number;
  batiments_en_erreur: number;
  batiments_non_traites: number;
  rattaches: number;
  valeurs_ecartees: number;
}

/** Rapport de fin d'import : ce que l'extraction a trouvé, pas ce qui a été appliqué. */
export interface AlbertRapportImport {
  global: AlbertTauxRapport & {
    fichiers: number;
    fichiers_en_erreur: number;
    batiments: number;
    batiments_en_erreur: number;
    batiments_non_traites: number;
    rattaches: number;
    valeurs_ecartees: number;
    cout: number;
  };
  par_fichier: AlbertRapportFichier[];
  champs_a_verifier: { champ: string; a_relire: number; conflit: number }[];
  modeles: {
    modele: string;
    fichiers_repondus: number;
    fichiers_muets: number;
    parts_tronquees: number;
    erreurs: { [code: string]: number };
    cout: number;
  }[];
  avertissements: string[];
}

/** Jetons, coût et empreinte de l'ensemble des appels d'un traitement. */
export interface AlbertUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost: number;
  kWh: number;
  kgCO2eq: number;
}

/**
 * Réponse de l'extraction documentaire.
 *
 * `records` est toujours là, une entrée par enregistrement détecté. Les champs
 * plats `triplets` / `values` / `match` ne sont remplis que lorsqu'il n'y en a
 * **qu'un** ; sinon ils restent vides et `multi_record` vaut vrai. Les remplir
 * depuis le premier d'un lot attribuerait ses valeurs à tout le document.
 */
export interface AlbertDocumentResult {
  records: AlbertRecord[];
  records_detected: number;
  records_processed: number;
  records_skipped: { index: number; pages: number[]; intitule: string }[];
  split_method: 'identifiants' | 'segmentation' | 'document_entier';
  multi_record: boolean;

  triplets: AlbertPdfTriplet[];
  values: { [inputName: string]: string };
  match: AlbertBuildingMatch | null;

  rejected: AlbertRejectedValue[];
  ocr_truncated: boolean;
  usage: AlbertUsage;
  message?: string;

  /**
   * D'où vient le texte soumis au modèle. `ocr` : PDF ou image passés par
   * `/v1/ocr`, facturés à la page. `xlsx` / `docx` : convertis sur le serveur,
   * sans appel sortant.
   */
  source_format?: 'ocr' | 'xlsx' | 'docx';

  /** Feuilles ou sections lues, pour un fichier converti. */
  source_pages?: { numero: number; intitule: string | null }[];

  /**
   * Ce que la conversion a dû sacrifier : `FEUILLE_TRONQUEE:<nom>`,
   * `FEUILLES_IGNOREES:<n>`, `CLASSEUR_SANS_VALEURS_CALCULEES`.
   * **À afficher** : une feuille tronquée qu'on ne montre pas se lit comme
   * une absence de données.
   */
  conversion_avertissements?: string[];
}

// 500 Ko : reste sous la limite par défaut (souvent 1 Mo) des passerelles/proxys en
// amont du backend, que ce dépôt ne gère pas forcément (ingress, devbox, etc.).
const UPLOAD_CHUNK_SIZE = 500 * 1024;

// ═══════════════════════════════════════════════════════════════════════
// Banc d'essai des modèles
// ═══════════════════════════════════════════════════════════════════════

export interface AlbertBenchOptions {
  /** Noms de modèles. Vide : les trois premiers du catalogue, ordre déterministe. */
  modeles?: string[];
  /** Enregistrements comparés. Le coût est de « parts × modèles » extractions. */
  maxParts?: number;
  allowSegmentation?: boolean;
}

/** Une valeur, et les modèles qui l'ont rendue. */
export interface AlbertBenchClasse {
  valeur: string;
  modeles: string[];
  citations: { [modele: string]: string | null };
  libelles_source: { [modele: string]: string | null };
}

export interface AlbertBenchChamp {
  champ: string;
  repondants: number;
  interroges: number;
  /** `unanime` · `concordant` (d'accord, mais tous n'ont pas répondu) · `majoritaire` · `partage` · `unique` */
  accord: string;
  ecart_relatif: number | null;
  classes: AlbertBenchClasse[];
}

export interface AlbertBenchEnregistrement {
  enregistrement: number;
  intitule: string;
  pages: number[];
  champs_renseignes: number;
  champs_en_desaccord: number;
  champs: AlbertBenchChamp[];
}

export interface AlbertBenchChampAgrege {
  champ: string;
  enregistrements_renseignes: number;
  en_desaccord: number;
  /** Part des enregistrements où les modèles se contredisent sur ce champ. */
  dispersion: number;
  accords: { [accord: string]: number };
  exemples: { enregistrement: number; classes: AlbertBenchClasse[]; ecart_relatif: number | null }[];
}

/** `union` : rempli par au moins un modèle. `intersection` : par tous, et d'accord. */
export interface AlbertBenchTaux {
  par_modele: { [modele: string]: number | null };
  union: number | null;
  intersection: number | null;
}

export interface AlbertBenchReport {
  modeles: {
    modele: string;
    repondu: boolean;
    erreurs: { [code: string]: number };
    parts_tronquees: number;
    usage: AlbertUsage | null;
  }[];
  denominateurs: { champs_soumis: number; champs_du_parc: number; enregistrements: number };
  incoherences: {
    par_enregistrement: AlbertBenchEnregistrement[];
    par_champ: AlbertBenchChampAgrege[];
  };
  remplissage: {
    par_champ: ({ champ: string } & AlbertBenchTaux)[];
    par_enregistrement: ({ enregistrement: number } & AlbertBenchTaux)[];
    global: AlbertBenchTaux;
  };
  avertissements: string[];
  source_format?: 'ocr' | 'xlsx' | 'docx';
  split_method?: string;
  enregistrements_detectes?: number;
}

// ═══════════════════════════════════════════════════════════════════════
// Clé d'API personnelle
// ═══════════════════════════════════════════════════════════════════════

/** Ce que le serveur sait des clés personnelles : il n'en conserve aucune. */
export interface AlbertCleAutorisation {
  /** Faux : l'administrateur a désactivé les clés personnelles. */
  autorisee: boolean;
}

@Injectable({ providedIn: 'root' })
export class AlbertService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
    private http: HttpClient,
  ) {}

  /** Les clés personnelles sont-elles permises sur cette plateforme ? */
  getAutorisationCle(): Observable<AlbertCleAutorisation> {
    return this.backendRequestManager.get<AlbertCleAutorisation>(
      this.applicationConfigService.getEndpointFor('/v1/albertuserkey')
    );
  }

  /**
   * Fait vérifier une clé par Albert. Le serveur ne la conserve pas : c'est le
   * navigateur qui la retient, une fois acceptée (`CleAlbertService`).
   *
   * **Sans passer par `BackendRequestManager`, volontairement.** Il garde ses requêtes
   * pour les rejouer et, sur un 401, un 403 ou un 504, les renvoie en tâche de fond.
   * Ici, un seul envoi, dont l'échec revient tel quel à l'utilisateur.
   */
  verifierCle(cle: string): Observable<AlbertCleAutorisation> {
    return this.http.post<AlbertCleAutorisation>(
      this.applicationConfigService.getEndpointFor('/v1/albertuserkey'), null,
      { headers: { [ENTETE_CLE_ALBERT]: cle } }
    );
  }

  private initUpload(groupId: number, totalChunks: number, filename: string): Observable<{ session_id: string }> {
    const formData = new FormData();
    formData.append('group_id', groupId.toString());
    formData.append('total_chunks', totalChunks.toString());
    formData.append('filename', filename);
    return this.backendRequestManager.post<{ session_id: string }>(
      this.applicationConfigService.getEndpointFor('/v1/albertdocumentupload/init'), formData
    );
  }

  private uploadChunk(sessionId: string, chunkIndex: number, chunk: Blob): Observable<{ received: number; total_received: number }> {
    const formData = new FormData();
    formData.append('session_id', sessionId);
    formData.append('chunk_index', chunkIndex.toString());
    formData.append('chunk', chunk, 'chunk.bin');
    return this.backendRequestManager.post<{ received: number; total_received: number }>(
      this.applicationConfigService.getEndpointFor('/v1/albertdocumentupload/chunk'), formData
    );
  }

  private completeUpload(sessionId: string, allowSegmentation: boolean, importId?: string): Observable<AlbertDocumentResult> {
    const formData = new FormData();
    formData.append('session_id', sessionId);
    formData.append('allow_segmentation', allowSegmentation ? 'true' : 'false');
    if (importId) formData.append('import_id', importId);
    return this.backendRequestManager.post<AlbertDocumentResult>(
      this.applicationConfigService.getEndpointFor('/v1/albertdocumentupload/complete'), formData,
      this.completeOptions()
    );
  }

  /**
   * L'assemblage clôt la session de dépôt : il ne se rejoue pas. Comme
   * l'extraction dépasse le délai des passerelles, il part d'emblée en tâche de
   * fond plutôt que d'attendre un 504 pour y basculer.
   */
  private completeOptions(): { async: boolean; noRetry: boolean } {
    // `noRetry` : la session est consommée au premier essai. Rejouer ne pourrait que
    // répondre « session expirée », à la place de la vraie erreur.
    return { async: this.backendRequestManager.getDispatchActive(), noRetry: true };
  }

  private completeBench(sessionId: string, options: AlbertBenchOptions): Observable<AlbertBenchReport> {
    const formData = new FormData();
    formData.append('session_id', sessionId);
    formData.append('mode', 'banc');
    formData.append('allow_segmentation', options.allowSegmentation === false ? 'false' : 'true');
    if (options.modeles?.length) formData.append('modeles', options.modeles.join(','));
    if (options.maxParts) formData.append('max_parts', String(options.maxParts));
    return this.backendRequestManager.post<AlbertBenchReport>(
      this.applicationConfigService.getEndpointFor('/v1/albertdocumentupload/complete'), formData,
      this.completeOptions()
    );
  }

  /**
   * Envoie un document à l'OCR + extraction Albert pour un groupe donné, en le
   * découpant en petits fragments pour contourner les limites de taille de requête
   * des passerelles/proxys en amont du backend (413 Request Entity Too Large).
   *
   * Aucune clé à fournir à l'appel : c'est celle retenue dans « Mes paramètres », que
   * `cleAlbertInterceptor` joint à la requête, sinon la clé institutionnelle
   * (ALBERT_API_KEY). C'est la différence avec l'ancien chemin Mistral, où il fallait
   * saisir la sienne à chaque document.
   *
   * `allowSegmentation` autorise le découpage assisté d'un document qui parle de
   * plusieurs bâtiments sans imprimer d'identifiant par section. Le découpage
   * déterministe, lui, s'applique toujours.
   */
  async processDocument(
    groupId: number,
    file: File,
    allowSegmentation: boolean = true,
    importId?: string,
  ): Promise<AlbertDocumentResult> {
    const totalChunks = Math.max(1, Math.ceil(file.size / UPLOAD_CHUNK_SIZE));
    const { session_id } = await firstValueFrom(this.initUpload(groupId, totalChunks, file.name));

    for (let i = 0; i < totalChunks; i++) {
      const start = i * UPLOAD_CHUNK_SIZE;
      const chunk = file.slice(start, start + UPLOAD_CHUNK_SIZE);
      await firstValueFrom(this.uploadChunk(session_id, i, chunk));
    }

    return firstValueFrom(this.completeUpload(session_id, allowSegmentation, importId));
  }

  /** Rapport de remplissage et de fiabilité de l'import. */
  getImportReport(importId: string, groupId: number): Promise<AlbertRapportImport> {
    return firstValueFrom(this.backendRequestManager.get<AlbertRapportImport>(
      this.applicationConfigService.getEndpointFor('/v1/albertimportreport'),
      { params: { import_id: importId, group_id: String(groupId) } },
    ));
  }

  /** Même rapport, en classeur Excel détaillé valeur par valeur. */
  downloadImportReport(importId: string, groupId: number): Promise<Blob> {
    return firstValueFrom(this.backendRequestManager.get<Blob>(
      this.applicationConfigService.getEndpointFor('/v1/albertimportreport'),
      { params: { import_id: importId, group_id: String(groupId), sortie: 'xlsx' }, responseType: 'blob' },
    ));
  }

  /**
   * Compare plusieurs modèles de la DINUM sur un même document.
   *
   * Même dépôt fragmenté que `processDocument` — c'est lui qui tient les gros
   * fichiers sous la limite des passerelles —, mais le document assemblé part
   * au banc d'essai : lu une fois, découpé une fois, et seule l'extraction est
   * répétée par modèle. **Rien n'est écrit**, et le rapport ne désigne pas de
   * gagnant : l'unanimité de trois modèles n'est pas une preuve de justesse.
   *
   * Rôle GESTIONNAIRE requis côté serveur : l'opération paie plusieurs
   * extractions sans rien produire en base.
   */
  async benchDocument(groupId: number, file: File, options: AlbertBenchOptions = {}): Promise<AlbertBenchReport> {
    const totalChunks = Math.max(1, Math.ceil(file.size / UPLOAD_CHUNK_SIZE));
    const { session_id } = await firstValueFrom(this.initUpload(groupId, totalChunks, file.name));

    for (let i = 0; i < totalChunks; i++) {
      const start = i * UPLOAD_CHUNK_SIZE;
      const chunk = file.slice(start, start + UPLOAD_CHUNK_SIZE);
      await firstValueFrom(this.uploadChunk(session_id, i, chunk));
    }

    return firstValueFrom(this.completeBench(session_id, options));
  }
}
