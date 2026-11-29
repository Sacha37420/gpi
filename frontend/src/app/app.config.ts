import { ApplicationConfig, provideZoneChangeDetection, APP_INITIALIZER, isDevMode } from '@angular/core';
import { environment } from '../environments/environment';
import { provideRouter } from '@angular/router';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { authInterceptor } from '@shared/auth/auth.interceptor';
import { cleAlbertInterceptor } from './shared/albert/albert-cle';
import { provideAnimations } from '@angular/platform-browser/animations';
import { provideOAuthClient } from 'angular-oauth2-oidc';
import { providePrimeNG } from 'primeng/config';
import Aura from '@primeng/themes/aura';
import { updatePreset } from '@primeuix/themes';
import { ApplicationConfigService, CADRICIEL_CORE_CONFIG } from '@cadriciel/core';
import { PyabcdApplicationConfigService } from './services/pyabcd-application-config.service';
import { LayoutService } from '@shared/layouts/cerema-layout/service/layout.service';
import { APP_LAYOUT_CONFIG } from './app.layout';
import { provideTransloco } from '@jsverse/transloco';
import { TranslocoHttpLoader } from './transloco-loader';
import { provideEchartsCore } from 'ngx-echarts';
import * as echarts from 'echarts/core';

import { routes } from './app.routes';

// Helper function to get the primary color preset extension
function getPrimaryColorPreset(colorName: string) {
  const palette = (Aura as any).primitive?.[colorName];
  if (!palette) return {};

  return {
    semantic: {
      primary: palette,
      colorScheme: {
        light: {
          primary: {
            color: '{primary.500}',
            contrastColor: '#ffffff',
            hoverColor: '{primary.600}',
            activeColor: '{primary.700}'
          },
          highlight: {
            background: '{primary.50}',
            focusBackground: '{primary.100}',
            color: '{primary.700}',
            focusColor: '{primary.800}'
          }
        },
        dark: {
          primary: {
            color: '{primary.400}',
            contrastColor: '{surface.900}',
            hoverColor: '{primary.300}',
            activeColor: '{primary.200}'
          },
          highlight: {
            background: 'color-mix(in srgb, {primary.400}, transparent 84%)',
            focusBackground: 'color-mix(in srgb, {primary.400}, transparent 76%)',
            color: 'rgba(255,255,255,.87)',
            focusColor: 'rgba(255,255,255,.87)'
          }
        }
      }
    }
  };
}

export const appConfig: ApplicationConfig = {
  providers: [
    { provide: CADRICIEL_CORE_CONFIG, useValue: environment },
    // Contournement documenté dans frontend/README.md (§ Bugs connus) : corrige
    // les URLs générées quand endpointPrefix pointe vers le frontend (app-...)
    // au lieu du backend (api-...).
    { provide: ApplicationConfigService, useClass: PyabcdApplicationConfigService },
    provideZoneChangeDetection({ eventCoalescing: true }),
    provideRouter(routes),
    provideHttpClient(withInterceptors([authInterceptor, cleAlbertInterceptor])),
    provideAnimations(),
    provideOAuthClient(),
    provideTransloco({
      config: {
        availableLangs: ['fr', 'en'],
        defaultLang: 'fr',
        // Remove this option if your application doesn't support changing language in runtime.
        reRenderOnLangChange: true,
        prodMode: !isDevMode(),
      },
      loader: TranslocoHttpLoader
    }),
    provideEchartsCore({ echarts }),
    {
      provide: APP_INITIALIZER,
      useFactory: (configService: ApplicationConfigService, layoutService: LayoutService) => () => {
        console.log('AppConfig: Initializing...');
        (configService as any).endpointPrefix = (environment as any).serverApiUrl;
        (configService as any).homePath = (environment as any).homePath || '/';
        (configService as any).authenticatedHomePath = (environment as any).redirectPage || '/app';
        layoutService.layoutConfig.update((config) => ({ ...config, ...(APP_LAYOUT_CONFIG as any) }));

        // Apply the primary color theme at startup
        const primaryColor = APP_LAYOUT_CONFIG.primary || 'blue';
        const preset = getPrimaryColorPreset(primaryColor);
        if (preset.semantic) {
          updatePreset(preset);
          console.log('AppConfig: Applied primary color:', primaryColor);
        }
      },
      deps: [ApplicationConfigService, LayoutService],
      multi: true
    },
    /*{
      provide: APP_INITIALIZER,
      useFactory: (registry: ComponentRegistryService) => () => {
        // Import widget dynamically to avoid circular dependencies
        import('./form-widgets').then(({ TextFieldWidgetComponent }) => {
          registry.register({
            type: 'text-field',
            label: 'Text Field',
            icon: 'pi pi-pencil',
            category: 'Input',
            componentType: TextFieldWidgetComponent,
            defaultProperties: {
              label: 'Text Field',
              placeholder: 'Enter text...',
              type: 'text'
            }
          });
          console.log('Form widgets registered');
        });
      },
      deps: [ComponentRegistryService],
      multi: true
    },*/
    providePrimeNG({
      theme: {
        preset: Aura,
        options: {
          darkModeSelector: '.app-dark',
          // Sans cette option, PrimeNG n'assigne son CSS à AUCUN calque. Or
          // une déclaration hors calque l'emporte sur toute déclaration
          // calquée, quelle que soit la spécificité — et Tailwind est le seul
          // CSS calqué de l'application. Tailwind était donc la chose la plus
          // faible de la cascade, l'inverse de ce à quoi sert un calque
          // d'utilitaires : aucune classe Tailwind ne pouvait ajuster un
          // composant PrimeNG. C'est la cause mécanique des 104 `!important`
          // accumulés dans les feuilles de page.
          //
          // `order` doit rester identique à la déclaration `@layer` de
          // src/styles.scss : les deux se complètent, aucune ne remplace
          // l'autre.
          cssLayer: {
            name: 'primeng',
            order: 'tailwind-base, primeng, tailwind-utilities'
          }
        }
      },
      // Paliers d'empilement. Auparavant non configurés, si bien que la barre
      // supérieure (z-index 1000, _topbar.scss) et quatre composants de page
      // revendiquaient le même palier, l'ordre DOM décidant seul qui
      // recouvrait quoi. Les tiroirs PrimeNG devaient alors se hisser à coups
      // de `!important` dans cerema-styles.scss. Ces valeurs se placent toutes
      // au-dessus de --app-z-topbar (voir src/styles/_tokens.scss §7).
      zIndex: {
        menu: 1100,
        overlay: 1100,
        modal: 1200,
        tooltip: 1300
      }
    })
  ]
};
