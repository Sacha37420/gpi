import { Observable, Subscription } from 'rxjs';
import { Injectable } from '@angular/core';
import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { ApplicationConfigService } from '@cadriciel/core';
import { OAuthService } from 'angular-oauth2-oidc';
import { AccessKeyService } from './access-key.service';

interface RetryState {
  totalAttempts: number;  // nombre total de tentatives (1 = première tentative)
  asyncAttempts: number;  // tentatives en mode async pour 504 / erreurs d'auth
  otherRetries: number;   // tentatives pour les autres erreurs
}

interface BackendRequest {
  id: number;
  method: 'get' | 'post' | 'put' | 'patch' | 'delete';
  url: string;
  options: any;
  priority: number;
  async: boolean;
  /** Ne jamais rejouer : voir `noRetry` dans `enqueueRequest`. */
  noRetry: boolean;
  resolve: (value: any) => void;
  reject: (reason?: any) => void;
  subscription?: Subscription;
  retryState: RetryState;
}

@Injectable({ providedIn: 'root' })
export class BackendRequestManager {
  private maxConcurrentRequests: number = 10;
  private asyncModeEnabled: boolean = false;
  private activeRequests: number = 0;
  // Optimiste par défaut : tant que /v1/async/dispatch-status n'a pas répondu,
  // on garde le comportement historique (retry vers Celery sur 504/401/403).
  private dispatchActive: boolean = true;

  get<T>(url: string, options?: any, priority?: number): Observable<T> {
    return new Observable<T>(observer => {
      this.enqueueRequest('get', url, options || {}, priority)
        .then((res: T) => { observer.next(res); observer.complete(); })
        .catch((err: any) => observer.error(err));
    });
  }

  post<T>(url: string, body: any, options?: any, priority?: number): Observable<T> {
    return new Observable<T>(observer => {
      this.enqueueRequest('post', url, { body, ...(options || {}) }, priority)
        .then((res: T) => { observer.next(res); observer.complete(); })
        .catch((err: any) => observer.error(err));
    });
  }

  put<T>(url: string, body: any, options?: any, priority?: number): Observable<T> {
    return new Observable<T>(observer => {
      this.enqueueRequest('put', url, { body, ...(options || {}) }, priority)
        .then((res: T) => { observer.next(res); observer.complete(); })
        .catch((err: any) => observer.error(err));
    });
  }

  patch<T>(url: string, body: any, options?: any, priority?: number): Observable<T> {
    return new Observable<T>(observer => {
      this.enqueueRequest('patch', url, { body, ...(options || {}) }, priority)
        .then((res: T) => { observer.next(res); observer.complete(); })
        .catch((err: any) => observer.error(err));
    });
  }

  delete<T>(url: string, options?: any, priority?: number): Observable<T> {
    return new Observable<T>(observer => {
      this.enqueueRequest('delete', url, options || {}, priority)
        .then((res: T) => { observer.next(res); observer.complete(); })
        .catch((err: any) => observer.error(err));
    });
  }

  private queue: BackendRequest[] = [];
  private isProcessing = false;
  private requestId = 0;
  private priority = 0;
  private currentSubscription: Subscription | null = null;
  private activeSubscriptions: Map<number, Subscription> = new Map();
  private activeRequestsMap: Map<number, BackendRequest> = new Map();
  private activePollingIntervals: Map<number, ReturnType<typeof setInterval>> = new Map();

  constructor(
    private http: HttpClient,
    private appConfig: ApplicationConfigService,
    private oauthService: OAuthService,
    private accessKeyService: AccessKeyService,
  ) {
    this.checkDispatchStatus();
  }

  setMaxConcurrentRequests(n: number) {
    this.maxConcurrentRequests = n;
  }

  getMaxConcurrentRequests(): number {
    return this.maxConcurrentRequests;
  }

  setAsyncMode(enabled: boolean) {
    this.asyncModeEnabled = enabled;
  }

  getAsyncMode(): boolean {
    return this.asyncModeEnabled;
  }

  /**
   * Vérifie si le dispatch asynchrone (Celery) est actif côté backend
   * (DISPATCH_ENABLED). Piloté par une variable d'environnement, sans
   * changement de code — voir .copilot/infrastructure.md. Échec de la
   * vérification = on ne fait pas confiance au dispatch.
   */
  async checkDispatchStatus(): Promise<void> {
    try {
      const res: any = await this.http.get(this.appConfig.getEndpointFor('/v1/async/dispatch-status')).toPromise();
      this.dispatchActive = !!res?.dispatch_active;
    } catch {
      this.dispatchActive = false;
    }
  }

  getDispatchActive(): boolean {
    return this.dispatchActive;
  }

  getEndpointFor(path: string): string {
    return this.appConfig.getEndpointFor(path);
  }

  /**
   * Dispatch une requête batch vers Celery et poll la progression.
   * Utilise this.http directement (bypass de la queue) pour éviter que
   * asyncModeEnabled=true n'encapsule récursivement le dispatch dans lui-même.
   */
  batchDispatch(
    payload: Record<string, any>,
    onProgress?: (progress: number, processed: number, total: number) => void
  ): Promise<any> {
    const dispatchUrl = this.appConfig.getEndpointFor('/v1/async/dispatch');
    const statusBase = this.appConfig.getEndpointFor('/v1/async/status');

    return new Promise<any>((resolve, reject) => {
      this.http.post<{ task_id: string }>(dispatchUrl, payload).subscribe({
        next: ({ task_id }) => {
          const intervalId = setInterval(() => {
            this.http.get<any>(`${statusBase}/${task_id}`).subscribe({
              next: (statusRes: any) => {
                if (statusRes.status === 'PROGRESS') {
                  onProgress?.(statusRes.progress ?? 0, statusRes.processed ?? 0, statusRes.total ?? 0);
                } else if (statusRes.status === 'SUCCESS') {
                  clearInterval(intervalId);
                  resolve(statusRes.result);
                } else if (statusRes.status === 'FAILURE') {
                  clearInterval(intervalId);
                  reject(new Error(statusRes.error || 'Batch dispatch failed'));
                }
              },
              error: (err: any) => { clearInterval(intervalId); reject(err); },
            });
          }, 1000);
        },
        error: (err: any) => reject(err),
      });
    });
  }

  enqueueRequest(method: 'get' | 'post' | 'put' | 'patch' | 'delete', url: string, options: any = {}, priority?: number): Promise<any> {
    let effectivePriority = typeof priority === 'number' ? priority : this.priority;
    if (url === '/v1/batlist' || url.endsWith('/v1/batlist')) {
      this.priority += 1;
      effectivePriority = this.priority;
    }

    const isAsync = !!options.async;
    // `noRetry` : pour un appel qui écrit, qui facture ou qui consomme une session.
    // Le rejouer après une erreur masquerait la vraie cause, ou ferait le travail deux fois.
    const noRetry = !!options.noRetry;
    const httpOptions = { ...options };
    delete httpOptions.async;
    delete httpOptions.noRetry;

    // En mode clé d'API (pas de JWT), l'ajouter systématiquement en query param
    if (!this.oauthService.hasValidAccessToken() && this.accessKeyService.hasKey()) {
      const key = this.accessKeyService.getKey()!;
      let params = httpOptions.params instanceof HttpParams
        ? httpOptions.params
        : new HttpParams({ fromObject: httpOptions.params || {} });
      httpOptions.params = params.set('access_key', key);
    }

    return new Promise((resolve, reject) => {
      const req: BackendRequest = {
        id: ++this.requestId,
        method,
        url,
        options: httpOptions,
        priority: effectivePriority,
        async: isAsync,
        noRetry,
        resolve,
        reject,
        retryState: { totalAttempts: 1, asyncAttempts: 0, otherRetries: 0 },
      };
      this.queue.push(req);
      this.queue.sort((a, b) => b.priority - a.priority);
      this.processQueue();
    });
  }

  updatePriority(requestId: number, newPriority: number) {
    const req = this.queue.find(r => r.id === requestId);
    if (req) {
      req.priority = newPriority;
      this.queue.sort((a, b) => b.priority - a.priority);
    }
  }

  clean() {
    for (const [id, intervalId] of this.activePollingIntervals.entries()) {
      clearInterval(intervalId);
      const req = this.activeRequestsMap.get(id);
      if (req) req.reject('Requête annulée par clean()');
    }
    this.activePollingIntervals.clear();

    for (const [id, sub] of this.activeSubscriptions.entries()) {
      try { sub.unsubscribe(); } catch (_) {}
      const req = this.activeRequestsMap.get(id);
      if (req) req.reject('Requête annulée par clean()');
    }
    this.activeSubscriptions.clear();
    this.activeRequestsMap.clear();

    while (this.queue.length > 0) {
      const req = this.queue.shift();
      if (req) req.reject('Requête annulée par clean()');
    }

    this.activeRequests = 0;
    this.isProcessing = false;
    this.currentSubscription = null;
  }

  waitForAllRequestsToComplete(): Promise<void> {
    return new Promise((resolve) => {
      const checkCompletion = () => {
        if (this.activeRequests === 0 && this.queue.length === 0) {
          resolve();
        } else {
          setTimeout(checkCompletion, 100);
        }
      };
      checkCompletion();
    });
  }

  // ─── Retry logic ────────────────────────────────────────────────────────────

  private extractErrorStatus(error: any): number | null {
    if (error && typeof error.status === 'number') return error.status;
    return null;
  }

  /**
   * Décide si la requête doit être réessayée et dans quel mode.
   * Appelé depuis les chemins d'erreur sync et async.
   * Gère lui-même activeRequests-- et processQueue().
   */
  private handleRequestError(req: BackendRequest, error: any) {
    const status = this.extractErrorStatus(error);
    const { totalAttempts, asyncAttempts, otherRetries } = req.retryState;
    if (!req.noRetry && totalAttempts < 10) {
      // 504 Gateway Timeout ou status 0 (nginx 504 sans en-tête CORS → navigateur bloque)
      // → basculer en async (2 essais max) si le dispatch est actif, sinon retry en direct.
      if ((status === 504 || status === 0) && asyncAttempts < 2) {
        this.retryRequest(req, this.dispatchActive);
        return;
      }
      // Erreur d'authentification → idem. Un retry en direct a de bonnes chances de
      // marcher si la requête est arrivée juste avant un renouvellement de token.
      if ((status === 401 || status === 403) && asyncAttempts < 2) {
        this.retryRequest(req, this.dispatchActive);
        return;
      }
      // Erreurs transitoires (réseau, rate-limit, service indisponible) → retry même mode
      // Les erreurs métier (4xx, 5xx) sont rejetées immédiatement : réessayer ne changerait rien.
      const isTransient = status === null || status === 429 || status === 503;
      if (isTransient && otherRetries < 5) {
        this.retryRequest(req, false);
        return;
      }
    }

    req.reject(error);
    this.activeRequests--;
    this.processQueue();
  }

  /**
   * Re-enqueue la requête en tête de queue.
   * Le subscriber original recevra la réponse de cette nouvelle tentative.
   */
  private retryRequest(req: BackendRequest, switchToAsync: boolean) {
    req.retryState.totalAttempts++;
    if (switchToAsync) {
      req.retryState.asyncAttempts++;
      req.async = true;
    } else {
      req.retryState.otherRetries++;
    }
    this.activeRequests--;
    this.activeRequestsMap.delete(req.id);
    this.queue.unshift(req); // priorité maximale pour le retry
    this.processQueue();
  }

  // ─── Queue processing ────────────────────────────────────────────────────────

  private processQueue() {
    while (this.activeRequests < this.maxConcurrentRequests && this.queue.length > 0) {
      const req = this.queue.shift();
      if (!req) return;
      this.activeRequests++;
      this.activeRequestsMap.set(req.id, req);

      if (req.async || this.asyncModeEnabled) {
        const body = req.options?.body;
        const hasFile = body instanceof FormData && this.formDataHasFile(body);
        if (hasFile) {
          this.dispatchAsyncFile(req);
        } else {
          this.dispatchAsync(req);
        }
      } else {
        this.executeDirectRequest(req);
      }
    }
  }

  private paramsToObject(params: any): Record<string, string> {
    if (!params) return {};
    if (params instanceof HttpParams) {
      const obj: Record<string, string> = {};
      params.keys().forEach(k => { obj[k] = params.get(k)!; });
      return obj;
    }
    return params;
  }

  private formDataHasFile(formData: FormData): boolean {
    let hasFile = false;
    formData.forEach((value) => { if (value instanceof File) hasFile = true; });
    return hasFile;
  }

  // ─── Async dispatch ──────────────────────────────────────────────────────────

  private dispatchAsync(req: BackendRequest) {
    let dispatchPath = req.url;
    try {
      const parsed = new URL(req.url);
      dispatchPath = parsed.pathname + parsed.search;
    } catch (_) {}
    let body = req.options?.body || null;
    if (body instanceof FormData) {
      const obj: Record<string, any> = {};
      (body as FormData).forEach((value, key) => { obj[key] = value; });
      body = obj;
    }
    const payload = {
      method: req.method,
      path: dispatchPath,
      params: this.paramsToObject(req.options?.params),
      body,
    };

    const dispatchSub = this.http.post<{ task_id: string }>(this.appConfig.getEndpointFor('/v1/async/dispatch'), payload).subscribe({
      next: ({ task_id }) => {
        this.activeSubscriptions.delete(req.id);
        const intervalId = setInterval(() => {
          this.http.get<any>(this.appConfig.getEndpointFor(`/v1/async/status/${task_id}`)).subscribe({
            next: (statusRes) => {
              if (!this.activePollingIntervals.has(req.id)) return;
              if (statusRes.status === 'SUCCESS') {
                this.resolveAsyncRequest(req, statusRes.result);
              } else if (statusRes.status === 'FAILURE') {
                this.rejectAsyncRequest(req, statusRes.error);
              }
            },
            error: (err) => this.rejectAsyncRequest(req, err),
          });
        }, 1000);
        this.activePollingIntervals.set(req.id, intervalId);
      },
      error: (err) => this.rejectAsyncRequest(req, err),
    });
    this.activeSubscriptions.set(req.id, dispatchSub);
  }

  private dispatchAsyncFile(req: BackendRequest) {
    const originalFormData = req.options.body as FormData;
    const dispatchFormData = new FormData();

    let dispatchPath = req.url;
    try {
      const parsed = new URL(req.url);
      dispatchPath = parsed.pathname + parsed.search;
    } catch (_) {}

    dispatchFormData.append('path', dispatchPath);
    dispatchFormData.append('method', req.method.toUpperCase());

    originalFormData.forEach((value, key) => {
      if (value instanceof File) {
        dispatchFormData.append('file', value);
        dispatchFormData.append('field_name', key);
      } else {
        dispatchFormData.append(key, value);
      }
    });

    const dispatchFileSub = this.http.post<{ task_id: string }>(this.appConfig.getEndpointFor('/v1/async/dispatch_file'), dispatchFormData).subscribe({
      next: ({ task_id }: { task_id: string }) => {
        this.activeSubscriptions.delete(req.id);
        const intervalId = setInterval(() => {
          this.http.get<any>(this.appConfig.getEndpointFor(`/v1/async/status/${task_id}`)).subscribe({
            next: (statusRes: any) => {
              if (!this.activePollingIntervals.has(req.id)) return;
              if (statusRes.status === 'SUCCESS') {
                this.resolveAsyncRequest(req, statusRes.result);
              } else if (statusRes.status === 'FAILURE') {
                this.rejectAsyncRequest(req, statusRes.error);
              }
            },
            error: (err) => this.rejectAsyncRequest(req, err),
          });
        }, 1000);
        this.activePollingIntervals.set(req.id, intervalId);
      },
      error: (err) => this.rejectAsyncRequest(req, err),
    });
    this.activeSubscriptions.set(req.id, dispatchFileSub);
  }

  private resolveAsyncRequest(req: BackendRequest, result: any) {
    this.clearAsyncRequest(req.id);
    if (result && typeof result === 'object' && 'status_code' in result && 'data' in result) {
      const { status_code, data } = result as { status_code: number; data: any };
      if (status_code >= 400) {
        // Les erreurs HTTP du endpoint cible passent aussi par la logique de retry
        this.handleRequestError(req, new HttpErrorResponse({ status: status_code, error: data, url: req.url }));
        return;
      }
      req.resolve(data);
    } else {
      req.resolve(result);
    }
    this.activeRequests--;
    this.processQueue();
  }

  private rejectAsyncRequest(req: BackendRequest, error: any) {
    this.clearAsyncRequest(req.id);
    this.handleRequestError(req, error);
  }

  private clearAsyncRequest(reqId: number) {
    const intervalId = this.activePollingIntervals.get(reqId);
    if (intervalId !== undefined) {
      clearInterval(intervalId);
      this.activePollingIntervals.delete(reqId);
    }
    this.activeSubscriptions.delete(reqId);
    this.activeRequestsMap.delete(reqId);
  }

  // ─── Direct (sync) request ───────────────────────────────────────────────────

  private executeDirectRequest(req: BackendRequest) {
    let obs: Observable<any>;
    try {
      switch (req.method) {
        case 'get':    obs = this.http.get(req.url, req.options); break;
        case 'post':   obs = this.http.post(req.url, req.options.body, req.options); break;
        case 'put':    obs = this.http.put(req.url, req.options.body, req.options); break;
        case 'patch':  obs = this.http.patch(req.url, req.options.body, req.options); break;
        case 'delete': obs = this.http.delete(req.url, req.options); break;
        default: throw new Error('Méthode HTTP non supportée');
      }
      const subscription = obs.subscribe({
        next: (res: any) => {
          this.activeSubscriptions.delete(req.id);
          this.activeRequestsMap.delete(req.id);
          req.resolve(res);
          this.activeRequests--;
          if (this.currentSubscription === subscription) this.currentSubscription = null;
          this.processQueue();
        },
        error: (err: any) => {
          this.activeSubscriptions.delete(req.id);
          this.activeRequestsMap.delete(req.id);
          if (this.currentSubscription === subscription) this.currentSubscription = null;
          this.handleRequestError(req, err);
        }
      });
      this.activeSubscriptions.set(req.id, subscription);
      this.currentSubscription = subscription;
    } catch (err) {
      req.reject(err);
      this.activeRequestsMap.delete(req.id);
      this.activeRequests--;
      this.currentSubscription = null;
      this.processQueue();
    }
  }
}
