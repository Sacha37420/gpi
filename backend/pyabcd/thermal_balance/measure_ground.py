#!/usr/bin/env python3
"""Note de calcul EXÉCUTABLE du lot 11 (D20/D23) : l'accord mensuel entre le
couplage terre-plein du module (colonne + résistance ISO + z_eff dérivé) et la
méthode mensuelle ISO 13370.

Sans Django, sans réseau, sans base — trois cas types sur une année
sinusoïdale (moyenne 11 °C, amplitude 8 °C, intérieur constant 19 °C) :

- A. petite maison (100 m², périmètre 40 m, plancher R = 1,0) ;
- B. grande dalle isolée (2 000 m², périmètre 180 m, R = 3,0) ;
- C. petite maison peu isolée (100 m², périmètre 40 m, R = 0,2).

Pour chaque mois : Φ_module = U₀·A·(Ti − T_colonne(z_eff, mois)) contre
Φ_ISO = U₀·A·(Ti − T̄e) + H_pe·(T̄e − Te(mois)), rendue avec décalage β = 0 et
β = 1 mois (les éditions d'ISO 13370 placent le terme extérieur entre les
deux). Critère d'acceptation (D23) : écart maximal ≤ 15 % du flux annuel
moyen, contre la variante ISO la plus proche.

Exécution, depuis `backend/` :
    python pyabcd/thermal_balance/measure_ground.py
"""
import math
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from pyabcd.thermal_balance import ground  # noqa: E402

T_INT = 19.0
T_MEAN = 11.0
T_AMP = 8.0
HOURS = 8760

CASES = [
    ("A. petite maison", {'area_m2': 100.0, 'perimeter_m': 40.0,
                          'exposed_perimeter_m': 40.0, 'b_prime_m': 100.0 / 20.0}, 1.0),
    ("B. grande dalle isolée", {'area_m2': 2000.0, 'perimeter_m': 180.0,
                                'exposed_perimeter_m': 180.0, 'b_prime_m': 2000.0 / 90.0}, 3.0),
    ("C. petite maison peu isolée", {'area_m2': 100.0, 'perimeter_m': 40.0,
                                     'exposed_perimeter_m': 40.0, 'b_prime_m': 100.0 / 20.0}, 0.2),
]


def monthly_means(hourly):
    """Douze moyennes, mois de 730 h (année sinusoïdale : la coupe exacte des
    mois civils ne change rien au propos)."""
    out = []
    step = HOURS // 12
    for m in range(12):
        chunk = hourly[m * step:(m + 1) * step]
        out.append(sum(chunk) / len(chunk))
    return out


def main():
    t_ext = [T_MEAN + T_AMP * math.sin(2.0 * math.pi * h / HOURS) for h in range(HOURS)]
    column = ground.simulate_column(t_ext, 'inconnu')
    lam, delta = column['lam'], column['delta_m']
    print(f"Colonne : sol « {column['soil_label']} », λ = {lam}, δ = {delta} m, "
          f"convergée en {column['loops']} tour(s) : {column['converged']}")

    te_months = monthly_means(t_ext)
    failures = []
    for name, geo, r_floor in CASES:
        coupling = ground.slab_coupling(geo, lam, delta, r_floor)
        u0, h_pe, z_eff = coupling['u0_w_m2k'], coupling['h_pe_w_k'], coupling['z_eff_m']
        area = geo['area_m2']
        # La même température de bord que le solveur : moyenne + périodique
        # recalé (D20 corrigée le 2026-10-07 — la lecture brute à un z_eff
        # d'amplitude emportait ~3 mois de phase sur une grande dalle).
        t_soil_months = monthly_means(list(ground.slab_boundary_series(column, coupling)))
        print(f"\n{name} — B′ = {geo['b_prime_m']:.1f} m, R_plancher = {r_floor}, "
              f"U₀ = {u0:.3f} W/(m²·K), H_pe = {h_pe:.1f} W/K, z_eff = {z_eff} m, "
              f"gain = {coupling['gain']}")
        print("  mois |  Φ module |  Φ ISO β=0 |  Φ ISO β=1 |  écart min")
        annual_mean = u0 * area * (T_INT - T_MEAN)
        worst = 0.0
        for m in range(12):
            phi_model = u0 * area * (T_INT - t_soil_months[m])
            phi_iso_0 = u0 * area * (T_INT - T_MEAN) + h_pe * (T_MEAN - te_months[m])
            phi_iso_1 = u0 * area * (T_INT - T_MEAN) + h_pe * (T_MEAN - te_months[(m - 1) % 12])
            gap = min(abs(phi_model - phi_iso_0), abs(phi_model - phi_iso_1))
            rel = gap / abs(annual_mean)
            worst = max(worst, rel)
            print(f"   {m + 1:3d} | {phi_model:9.0f} | {phi_iso_0:10.0f} | {phi_iso_1:10.0f} "
                  f"| {100.0 * rel:6.1f} %")
        verdict = "OK" if worst <= 0.15 else "HORS CRITÈRE (> 15 %)"
        print(f"  écart maximal : {100.0 * worst:.1f} % du flux annuel moyen — {verdict}")
        if worst > 0.15:
            failures.append(name)

    if failures:
        print(f"\nCritère D23 non tenu pour : {', '.join(failures)} — "
              "z_eff ou H_pe sont à revoir avant de maintenir la bascule D20.")
        return 1
    print("\nCritère D23 tenu sur les trois cas : la bascule D20 est fondée.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
