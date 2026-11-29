import { Component, OnInit } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-login-page',
  standalone: true,
  imports: [],
  template: `
    <div class="flex items-center justify-center min-h-screen bg-gray-100">
      <div class="p-6 bg-white rounded shadow-md text-center">
        <h1 class="text-xl font-bold mb-4">Redirecting to Login...</h1>
        <p class="text-gray-600">Please wait while we redirect you to the authentication provider.</p>
        <!--
          Était un bouton bâti à la main sur la palette Tailwind brute
          ("bg-blue-500") : aucun lien avec la couleur primaire du thème, donc
          un sixième bleu « primaire » dans l'application. "ui-btn--primary"
          suit "--p-primary-color". "mt-4" reste : c'est de la géométrie, et le
          socle ne pose aucune marge extérieure.
        -->
        <button type="button" (click)="login()" class="ui-btn ui-btn--primary mt-4">
          Click here if not redirected
        </button>
      </div>
    </div>
  `,
  styles: ``,
})
export class LoginPage implements OnInit {
  constructor(
    private authService: AuthService,
    private route: ActivatedRoute
  ) { }

  ngOnInit() {
    this.authService.tryLogin().then(isLoggedIn => {
      if (isLoggedIn) {
        console.log('LoginPage: Logged in detected via tryLogin, finalizing redirect');
        this.authService.finalizeLoginRedirect();
      } else {
        this.login();
      }
    }).catch(err => {
      console.error('LoginPage: Error during tryLogin', err);
      this.login();
    });
  }

  login() {
    // Avoid infinite loop: do not trigger login if we are already in a callback (have code/state params)
    if (window.location.search.includes('code=') || window.location.search.includes('state=')) {
      console.log('LoginPage: OAuth callback detected, waiting for AuthService to process.');
      return;
    }

    const returnUrl = this.route.snapshot.queryParams['returnUrl'];
    console.log('LoginPage: Read returnUrl from queryParams:', returnUrl);
    this.authService.login(returnUrl);
  }
}
