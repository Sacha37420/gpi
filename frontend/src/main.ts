import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { App } from './app/app';
import { environment } from './environments/environment';

const bootstrap = () => bootstrapApplication(App, appConfig).catch((err) => console.error(err));

if ((environment as any).runtime) {
  // Deux sources de config runtime, fusionnées dans cet ordre :
  // 1. assets/config.json — généré par processor.ts depuis les .env ; porte les
  //    valeurs en dev/devbox, mais les .env étant gitignorés, il est réduit à
  //    {"runtime": true} dans les images buildées par la plateforme (contexte git).
  // 2. assets/config/environment.json — écrit par l'entrypoint nginx de la
  //    plateforme au démarrage du pod, à partir des variables CADRICIEL_CLIENT_*
  //    de l'environnement déployé (recette/prod). Absent en dev. Il prime car
  //    c'est la seule source qui connaît l'environnement cible.
  const configUrls = [
    (environment as any).runtimeConfigUrl || 'assets/config.json',
    'assets/config/environment.json',
  ];

  // Un fetch raté (404, ou index.html renvoyé par le fallback SPA du dev-server)
  // vaut simplement « pas de config à cet endroit ».
  const loadConfig = (url: string): Promise<Record<string, unknown>> =>
    fetch(url)
      .then((response) => (response.ok ? response.json() : {}))
      .catch(() => ({}));

  Promise.all(configUrls.map(loadConfig))
    .then((configs) => {
      for (const config of configs) {
        // Le JSON du processor embarque un champ `runtimeConfigUrl` qui peut
        // pointer vers un chemin cassé ; un Object.assign naïf empoisonnerait
        // `environment.runtimeConfigUrl` pour toute exécution ultérieure de ce
        // bloc dans la même session (HMR Vite en dev) — on l'exclut du merge.
        const { runtimeConfigUrl: _ignored, ...safeConfig } = config || {};
        Object.assign(environment, safeConfig);
      }

      // La plateforme écrit serverApiUrl sans le suffixe /api, alors que les
      // services passent des chemins '/v1/...' à getEndpointFor (endpointPrefix
      // doit donc se terminer par /api, comme la valeur devbox).
      const serverApiUrl: string = (environment as any).serverApiUrl || '';
      const trimmed = serverApiUrl.replace(/\/+$/, '');
      if (trimmed && !trimmed.endsWith('/api')) {
        (environment as any).serverApiUrl = `${trimmed}/api`;
      }
    })
    .finally(bootstrap);
} else {
  bootstrap();
}
