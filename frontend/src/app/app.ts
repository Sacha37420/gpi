import { Component, effect, inject, signal, untracked } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { Title } from '@angular/platform-browser';
import { MenuService, UserService } from '@cadriciel/core';
import { LayoutService } from '@shared/layouts/cerema-layout/service/layout.service';
import { AuthService } from '@shared/auth/auth.service';
import { APP_MENU, applyMenuVisibility } from './app.menu';
import { MenuSectionsService } from './app.sections';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.scss'
})
export class App {
  protected readonly title = signal('front2');

  private menuService = inject(MenuService);
  private layoutService = inject(LayoutService);
  private authService = inject(AuthService);
  private userService = inject(UserService);
  private menuSections = inject(MenuSectionsService);
  private titleService = inject(Title);

  constructor() {
    // Visibilité posée AVANT setMenu : un effect() ne s'exécute qu'après le
    // constructeur, et le menu serait alors publié sans aucun indicateur —
    // donc entièrement visible, « Admin » compris, le temps d'un cycle.
    applyMenuVisibility(APP_MENU, this.rolesCourants(), this.menuSections.sections());
    this.menuService.setMenu(APP_MENU);

    // Même raison, pour le nom : `APP_LAYOUT_CONFIG` n'en porte plus, donc le
    // bandeau afficherait le repli du layout générique (« Cadriciel ») le temps
    // d'un cycle si l'on attendait le premier passage de l'effect.
    this.appliquerNomApplication();

    // Le profil arrive ensuite : /api/user n'a pas encore répondu quand le
    // layout se construit. On réagit au signal plutôt que de lire les rôles une
    // fois pour toutes, sans quoi le menu resterait figé sur « aucun rôle ».
    //
    // Les sections sont lues dans le même effect, et pour la même raison :
    // l'utilisateur les règle depuis la page d'accueil, c'est-à-dire pendant
    // que cette instance d'App vit déjà.
    effect(() => {
      applyMenuVisibility(APP_MENU, this.rolesCourants(), this.menuSections.sections());
    });

    // Effect séparé du précédent : le nom ne dépend que des sections, pas des
    // rôles, et les deux écritures n'ont rien à voir l'une avec l'autre.
    effect(() => {
      this.appliquerNomApplication();
    });
  }

  private rolesCourants(): string[] {
    return this.userService.currentUser()?.roleActifList ?? [];
  }

  /**
   * Porte le nom composé des sections retenues dans le bandeau et dans l'onglet
   * du navigateur.
   *
   * Le nom est lu **suivi** — c'est lui qui abonne l'effect appelant — et la
   * configuration du layout est au contraire lue en `untracked`, pour deux
   * raisons distinctes : l'ajouter aux dépendances recalculerait le nom à chaque
   * changement de thème, et le layout a ses propres effects sur cette
   * configuration (thème, transition clair/sombre) qu'une réécriture inutile
   * relancerait — d'où aussi l'écriture conditionnelle.
   */
  private appliquerNomApplication(): void {
    const nom = this.menuSections.nomApplication();
    this.titleService.setTitle(nom);

    const affiche = untracked(() => this.layoutService.layoutConfig().appName);
    if (affiche !== nom) {
      this.layoutService.layoutConfig.update(config => ({ ...config, appName: nom }));
    }
  }
}
