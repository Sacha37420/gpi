import { Injectable } from '@angular/core';

@Injectable({ providedIn: 'root' })
export class AccessKeyService {
  private readonly STORAGE_KEY = 'access_key';

  constructor() {
    // Extraire la clé de l'URL au premier chargement et la persister
    const params = new URLSearchParams(window.location.search);
    const key = params.get('access_key');
    if (key) {
      sessionStorage.setItem(this.STORAGE_KEY, key);
    }
  }

  getKey(): string | null {
    return sessionStorage.getItem(this.STORAGE_KEY);
  }

  hasKey(): boolean {
    return !!this.getKey();
  }

  clearKey(): void {
    sessionStorage.removeItem(this.STORAGE_KEY);
  }
}
