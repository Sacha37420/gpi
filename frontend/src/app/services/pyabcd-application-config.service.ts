import { Injectable } from '@angular/core';
import { ApplicationConfigService } from '@cadriciel/core';

/**
 * Contournement documenté dans `frontend/README.md` (section « Bugs connus »).
 *
 * La config runtime (endpointPrefix) n'est pas toujours chargée correctement en
 * environnement déployé (cause probable : génération de `config.json` côté
 * plateforme, hors de portée de ce dépôt) — dans ce cas getEndpointFor() renvoie
 * un chemin relatif, que le navigateur résout contre l'origine du FRONTEND
 * (`app-...`) au lieu du backend (`api-...`).
 *
 * On résout systématiquement l'URL en absolu (contre window.location.origin si
 * besoin) puis on corrige le nom d'hôte. Hypothèse : le backend est toujours
 * joignable en remplaçant `app-` par `api-` dans le hostname du frontend — vrai
 * sur cet environnement, pas garanti en général. Cette substitution est un
 * no-op quand endpointPrefix est correctement chargé (l'URL contient déjà
 * `api-`, rien à remplacer).
 */
@Injectable()
export class PyabcdApplicationConfigService extends ApplicationConfigService {
  override getEndpointFor(api: string): string {
    const url = super.getEndpointFor(api);
    const absolute = new URL(url, window.location.origin).toString();
    return absolute.replace('app-', 'api-');
  }
}
