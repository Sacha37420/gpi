# -*- coding: utf-8 -*-
"""
Relève la palette que la **Tile Layer** du Cerema déclare, et dit ce qu'elle
change au dépouillement d'une tuile.

**Pourquoi cette sonde existe.** La palette employée par le frontend
(`frontend/src/app/shared/map-page/lcz-cerema.ts`) avait été relevée dans le
`drawingInfo.renderer` de la *Map Image Layer* `l_lcz_spot_000_2022_mil`. Or ce
n'est pas ce service-là qui sert les tuiles : c'est
`Hosted/l_lcz_spot_000_2022_tl`. Rien ne garantit que deux services distincts
portent la même symbologie, et `mesure_tuiles_lcz.py` a montré un signe
inquiétant sur une tuile d'Ivry : 11,35 % de pixels inclassables, dont 7,43 %
d'une seule couleur, `rgb(105, 0, 0)` — alors que la LCZ 1, dont elle est
proche, n'occupe que 2,16 % de la tuile. **Une classe à 2 % ne peut pas avoir
7,4 % de bordure** : il s'agit donc d'un aplat, et non d'un lissage.

Deux hypothèses, et cette sonde les sépare :

1. la Tile Layer emploie d'autres couleurs que la Map Image Layer — alors la
   palette du frontend est fausse et doit être reprise ;
2. elle emploie les mêmes, et `rgb(105, 0, 0)` vient d'autre chose — motif,
   transparence, quantification de la palette du PNG.

Les vignettes de légende sont **gravées ici en base64**, telles que
`…/MapServer/legend?f=json` les rendait le 19 novembre 2026. Les graver plutôt
que de les retélécharger a deux raisons : la sonde tourne sans réseau, donc
sans sortir de la passerelle ; et elle garde la trace de ce que le service
déclarait ce jour-là, ce qui est tout l'intérêt d'une sonde.

Ce n'est ni un test ni un outil de production : c'est une mesure, à relancer en
regravant les vignettes si le Cerema restyle sa production.

    python -I backend/pyabcd/api/v1/display/mesure_palette_lcz.py [tuile.png]
"""
import base64
import io
import sys
from collections import Counter

from PIL import Image

#: La palette transcrite depuis `lcz-cerema.ts`, c'est-à-dire celle que le
#: frontend emploie aujourd'hui pour classer les pixels. C'est elle qui est
#: mise en doute : elle vient du rendu de la Map Image Layer.
PALETTE_DU_FRONTEND = {
    "1": (140, 0, 0),
    "2": (209, 0, 0),
    "3": (255, 0, 0),
    "4": (191, 77, 0),
    "5": (250, 102, 0),
    "6": (255, 153, 85),
    "7": (250, 238, 5),
    "8": (188, 188, 188),
    "9": (255, 204, 170),
    "A": (0, 106, 0),
    "B": (0, 170, 0),
    "C": (100, 133, 37),
    "D": (185, 219, 121),
    "E": (0, 0, 0),
    "F": (251, 247, 174),
    "G": (106, 106, 255),
}

#: Écart maximal, en somme des différences par canal, pour rattacher un pixel à
#: une classe. Identique à `ECART_COULEUR_MAX` du frontend : la sonde doit
#: mesurer ce que le frontend fait, pas ce qu'elle ferait mieux.
TOLERANCE = 30

#: Les vignettes de `…/Hosted/l_lcz_spot_000_2022_tl/MapServer/legend?f=json`,
#: relevées le 19 novembre 2026. Seize classes : **la LCZ 10 n'y est pas**, ce
#: qui confirme que la production nationale ne l'emploie pas.
VIGNETTES = {
    "1": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAARElEQVQ4jWPpZmBwYIBgaoADLCDDGBkY6qlh2n8GBgaQgVQFLKMGUgxYKDcCFYwaSDlgoYIZKGDUwJEShgdAJS2VwAEA3jgGWqVRH6gAAAAASUVORK5CYII=",
    "2": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAR0lEQVQ4je3UsQ0AIAwDwRfyYGzGamzARhFCoqGOO/IDXOHCWtAbdAwFTF1sOMAGCHMqMJ3yxFuB+WQwngr8YsOAeZ7W0bE2/VYHoQJ8wugAAAAASUVORK5CYII=",
    "3": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAPElEQVQ4jWP5z8DgwADB1AAHWKCG1VPJQAaQgVQFLKMGUgxYKDcCFYwaSDlgoYIZKGDUwJEShgeoaN4BALmrBM+A5UK1AAAAAElFTkSuQmCC",
    "4": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASUlEQVQ4je3UsQ3AMAwDwYfBwTyAd8po0WSKkXSuxS76Aa5gQd2LyWDiKAl92MNlAQcIc2qwnOrEWYP1ZDCOGvzHhkm8T2spiQ1s9wjcGs8uJQAAAABJRU5ErkJggg==",
    "5": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAS0lEQVQ4je3UsQ3AMAwDwY/AwTxOtshq3iuAEKh0LXbRD3AFC+q9WZksDEWwVdgFjwPMBGFOA7ZTnzgbsJ8MxtGAv9gwgl1P66isD6wYDTDv5s8uAAAAAElFTkSuQmCC",
    "6": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASklEQVQ4je3UMREAIAxD0V4vwhCBH2Rgp8oCxzExNxv9At6QIVizN3NvpogMXGwNCehuMHEoMB3yxFuB+SAwngr8Y0MyztNKImMDWvIMvd+UFIUAAAAASUVORK5CYII=",
    "7": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAATElEQVQ4je3UsQ3AMAwDQZngYN7Mq3mjDBCAMVS6FrvoB7iCBfk+nBJmGAK0mdgY33KAEoJhjg2WY524a7AeDcZVg7/YENDOp3WU1gGEdxG9FpC85gAAAABJRU5ErkJggg==",
    "8": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAARUlEQVQ4je3UoQ0AQAhDUUg62G12g2HYjEslmrrjJ9gnKkBEHDPjKUoQc/er0KrKCErDguMwJ3oLzoPAaC34y4bJTysqH0gtC/4PBayCAAAAAElFTkSuQmCC",
    "9": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASElEQVQ4jWP5f3q1AwPDPwcGqgCmAyxgwxgZ66li3v9/DCwMVAYsowZSDFgoNwIVjBpIOWChghkoYNTAERKGTAdAJS11ANMBAC/XDEOfDKBZAAAAAElFTkSuQmCC",
    "A": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASElEQVQ4je3UsQ3AMAwDwYfAwTxQdshqmkwwDKRxLXbRD3AFC4qHRbFwFKQ+7LWABcKcBmynPnE3YD8ZjKsB/7FhkOdpLQW5AU+JCDqTyPNEAAAAAElFTkSuQmCC",
    "B": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASElEQVQ4je3UsQ3AMAwDwbfAwbxZBsoSmswI4s612Fk/wBUsKF4mi4mjILWxwWMBFwhzarCc6sRZg/VkMI4avGPDIP+ntRTkB+PDCHqTL+LxAAAAAElFTkSuQmCC",
    "C": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASklEQVQ4jWNJaVZxYGBicmCgBvj37wALxLD/9VQxkImJgYWByoBl1ECKAQvlRqCCUQMpByxUMAMFjBo4MsLw378DoJKWKuDfvwMA2L8L3uopZX0AAAAASUVORK5CYII=",
    "D": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAATElEQVQ4jWPZfrvCgYmByYGBCuAfw78DLBDD/tdTw0AmBiYGFgYqA5ZRAykGLJQbgQpGDaQcsFDBDBQwauCICMN/DP8OgEpaagCQWQAn1wzdkweunQAAAABJRU5ErkJggg==",
    "E": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAO0lEQVQ4jWNhYGBwgGJqgAMsUMPqqWQgA8hAqgKWUQMpBiyUG4EKRg2kHLBQwQwUMGrgSAnDA1Q07wAAbKQD0PF0BJsAAAAASUVORK5CYII=",
    "F": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAARklEQVQ4jWP5/X29AwPDPwcGqgCmAywQwxjrqWPgPwYWBioDllEDKQYslBuBCkYNpBywUMEMFDBq4AgJQ6YDoJKWOoDpAABFnwpwh7YY4gAAAABJRU5ErkJggg==",
    "G": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAASUlEQVQ4je3UsQ0AIAwDQSvyYAzEDqzGZAFFokkdd+QHuMKFOecZ7hgQZIbNhy0F6A4Q4thgOdaJXIP1KDBSDX6xoRl2PK2isC6B4Q2jlsQB4gAAAABJRU5ErkJggg==",
}


def couleurs_de_la_vignette(base64_png):
    """Les couleurs opaques d'une vignette, de la plus fréquente à la moins.

    Une vignette ArcGIS est un carré rempli, bordé d'un contour : la couleur la
    plus fréquente est donc le remplissage, et le contour vient ensuite. Rendre
    la liste entière permet de voir si une classe est dessinée en **motif** ou
    en **semi-transparence** plutôt qu'en aplat — ce qui expliquerait des
    couleurs intermédiaires dans les tuiles.
    """
    image = Image.open(io.BytesIO(base64.b64decode(base64_png))).convert("RGBA")
    pixels = list(image.getdata())
    opaques = [p for p in pixels if p[3] >= 128]
    transparents = len(pixels) - len(opaques)
    return Counter(p[:3] for p in opaques), transparents, image.size


def ecart(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def classer(pixel, palette):
    """La classe d'un pixel selon `palette`, ou None s'il en est trop loin."""
    meilleure, minimum = None, None
    for code, couleur in palette.items():
        d = ecart(pixel[:3], couleur)
        if minimum is None or d < minimum:
            meilleure, minimum = code, d
    return meilleure if minimum <= TOLERANCE else None


def relever_la_palette():
    """La palette du service, et sa comparaison avec celle du frontend."""
    print("=== La palette que la Tile Layer déclare ===")
    print(f"{'Classe':<8}{'remplissage':>18}{'frontend':>18}{'écart':>8}  contour / motif")
    palette = {}
    divergences = []
    for code, vignette in VIGNETTES.items():
        couleurs, transparents, taille = couleurs_de_la_vignette(vignette)
        if not couleurs:
            print(f"{code:<8}{'vignette vide':>18}")
            continue
        remplissage = couleurs.most_common(1)[0][0]
        palette[code] = remplissage
        attendue = PALETTE_DU_FRONTEND.get(code)
        d = ecart(remplissage, attendue) if attendue else None
        autres = [f"rgb{c}×{n}" for c, n in couleurs.most_common()[1:4]]
        marque = "" if d == 0 else "  <-- DIVERGE"
        if d:
            divergences.append((code, remplissage, attendue, d))
        print(f"{code:<8}{str(remplissage):>18}{str(attendue):>18}"
              f"{'' if d is None else d:>8}  {', '.join(autres) or '-'}{marque}")
        if transparents:
            print(f"{'':<8}({transparents} px transparents sur {taille[0]}x{taille[1]})")

    print()
    if divergences:
        print("**La palette du frontend est à corriger** :")
        for code, reelle, attendue, d in divergences:
            print(f"  LCZ {code} : le service dit rgb{reelle}, "
                  f"le frontend emploie rgb{attendue} (écart {d})")
    else:
        print("Aucune divergence : la palette du frontend est celle du service.")
    print()
    return palette


def depouiller(chemin, palette, nom_palette):
    """Classe une tuile avec `palette` et rend la part d'inclassables."""
    image = Image.open(chemin).convert("RGBA")
    pixels = list(image.getdata())
    opaques = [p for p in pixels if p[3] >= 128]
    base = len(opaques) or 1

    par_classe = Counter()
    inclassables = Counter()
    for couleur, compte in Counter(p[:3] for p in opaques).items():
        code = classer(couleur, palette)
        if code is None:
            inclassables[couleur] += compte
        else:
            par_classe[code] += compte

    n_inclassables = sum(inclassables.values())
    print(f"=== {chemin} avec la palette {nom_palette} ===")
    for code in palette:
        if par_classe.get(code):
            print(f"  LCZ {code:<3} {par_classe[code]:>8} px "
                  f"{100 * par_classe[code] / base:>6.2f}%")
    print(f"  **Inclassables** : {n_inclassables} px "
          f"({100 * n_inclassables / base:.2f}%)")
    for couleur, compte in Counter(inclassables).most_common(5):
        print(f"      rgb{couleur} : {compte} px ({100 * compte / base:.2f}%)")
    print()
    return 100 * n_inclassables / base


def main():
    palette_du_service = relever_la_palette()

    chemin = sys.argv[1] if len(sys.argv) > 1 else None
    if not chemin:
        print("Aucune tuile donnée : passe un chemin en argument pour mesurer "
              "ce que la palette change au dépouillement.")
        return

    avant = depouiller(chemin, PALETTE_DU_FRONTEND, "DU FRONTEND (actuelle)")
    apres = depouiller(chemin, palette_du_service, "DU SERVICE (relevée)")
    print(f"Inclassables : {avant:.2f}% avec la palette du frontend, "
          f"{apres:.2f}% avec celle du service.")


if __name__ == "__main__":
    main()
