import { AfterViewInit, Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { TB_SOURCES } from '../../../components/thermal/tb_sources.component';
import { ReservedNamesComponent } from '../../../shared/reserved-names/reserved-names.component';

/**
 * Aide du module « Bilan thermique » (lot 7) : parcours, lecture des chiffres,
 * limites du modèle, sources, droits.
 *
 * Les limites reprennent la page Théorie du module d'origine, vérifiées une à
 * une contre ce que fait le code de pyabcd (to_do_bilan_thermique.md, § 5,
 * lot 7). Les mentions de source sont celles de `tb_sources.component.ts`,
 * les mêmes que sous la scène, la météo et les résultats.
 *
 * Réservée à l'ADMIN, comme tout le module (`RoleGuard`, cf routes.ts).
 *
 * Le routeur de l'application ne fait pas défiler vers les ancres
 * (`anchorScrolling` n'est pas activé) : la page le fait elle-même, pour son
 * sommaire et pour un fragment reçu d'une autre page (`#limites` depuis la
 * page Calcul).
 */
@Component({
  standalone: true,
  imports: [CommonModule, RouterLink, ReservedNamesComponent],
  templateUrl: './tb_help.component.html',
})
export class TbHelpComponent implements AfterViewInit {
  readonly sources = TB_SOURCES;

  constructor(private route: ActivatedRoute) {}

  ngAfterViewInit(): void {
    const fragment = this.route.snapshot.fragment;
    if (fragment) setTimeout(() => this.goTo(fragment));
  }

  goTo(id: string): void {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}
