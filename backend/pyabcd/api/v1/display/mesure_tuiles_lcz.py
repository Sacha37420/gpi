# -*- coding: utf-8 -*-
"""
Mesure si les surfaces de LCZ peuvent être comptées sur les **tuiles** du
Cerema, faute de pouvoir l'être sur ses polygones.

**Pourquoi cette question se pose.** La couche nationale LCZ refuse de rendre
ses géométries — établi par onze requêtes, six combinaisons de paramètres, en
GET comme en POST, et depuis une session authentifiée. Mais son service de
tuiles fonctionne : c'est ce qu'affiche le tableau de bord du Cerema. Une tuile
LCZ est une image dont chaque pixel porte une couleur de la nomenclature, donc
**compter les pixels par couleur donne les surfaces par classe**.

Reste à savoir ce que vaut cette mesure, et c'est ce que ce fichier établit :

1. les couleurs des tuiles sont-elles **celles de la palette officielle** ?
2. quelle part des pixels est **inclassable** ? Le service déclare
   `AntialiasingMode: Fast`, donc les limites de classe sont lissées, et le
   rendu vectoriel dessine un contour blanc autour de chaque maille. Ces
   pixels-là ne valent aucune classe, et ils se comptent en non-couvert.

Ce n'est ni un test ni un outil de production : c'est une mesure, à relancer si
le Cerema restyle ses tuiles.

    python backend/pyabcd/api/v1/display/mesure_tuiles_lcz.py .aiw-downloads/8300
"""
import sys
from collections import Counter

from PIL import Image

#: La palette officielle, relevée dans `drawingInfo.renderer` du service du
#: Cerema — la même que celle qu'emploie le frontend (`lcz-cerema.ts`).
PALETTE = {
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

#: Distance maximale, en somme des écarts par canal, pour qu'un pixel soit
#: rattaché à une classe. Volontairement **serrée** : un pixel ambigu doit
#: compter en non-couvert, pas être attribué de force à la classe la moins
#: éloignée. C'est ce qui permet au seuil de couverture de 80 % de protéger le
#: calcul si la palette change.
TOLERANCE = 30


def classer(pixel):
    """La classe d'un pixel, ou None s'il est trop loin de toute couleur."""
    r, v, b = pixel[:3]
    meilleure, distance_min = None, None
    for code, (pr, pv, pb) in PALETTE.items():
        d = abs(r - pr) + abs(v - pv) + abs(b - pb)
        if distance_min is None or d < distance_min:
            meilleure, distance_min = code, d
    return meilleure if distance_min <= TOLERANCE else None


def main():
    chemin = sys.argv[1] if len(sys.argv) > 1 else ".aiw-downloads/8300"
    image = Image.open(chemin)
    print(f"Fichier : {chemin}")
    print(f"Format {image.format}, mode {image.mode}, taille {image.size}")

    rgba = image.convert("RGBA")
    pixels = list(rgba.getdata())
    total = len(pixels)

    transparents = sum(1 for p in pixels if p[3] < 128)
    opaques = [p for p in pixels if p[3] >= 128]
    couleurs = Counter(p[:3] for p in opaques)
    print(f"{total} pixels, dont {transparents} transparents "
          f"({100 * transparents / total:.1f} %)")
    print(f"{len(couleurs)} couleurs opaques distinctes")
    print()

    exacts = Counter()
    proches = Counter()
    inclassables = Counter()
    for couleur, compte in couleurs.items():
        code = classer(couleur)
        if code is None:
            inclassables[couleur] += compte
        elif couleur == PALETTE[code]:
            exacts[code] += compte
        else:
            proches[code] += compte

    n_exacts = sum(exacts.values())
    n_proches = sum(proches.values())
    n_inclassables = sum(inclassables.values())
    base = len(opaques) or 1

    print(f"{'Classe':<8}{'exacts':>10}{'approchés':>12}{'% des opaques':>15}")
    for code in PALETTE:
        e, p = exacts.get(code, 0), proches.get(code, 0)
        if e or p:
            print(f"{code:<8}{e:>10}{p:>12}{100 * (e + p) / base:>14.2f}%")
    print()
    print(f"Couleur exacte de la palette : {n_exacts} px "
          f"({100 * n_exacts / base:.2f} % des opaques)")
    print(f"Approchés (lissage, <= {TOLERANCE}) : {n_proches} px "
          f"({100 * n_proches / base:.2f} %)")
    print(f"**Inclassables** : {n_inclassables} px "
          f"({100 * n_inclassables / base:.2f} %)")

    if inclassables:
        print()
        print("Les dix couleurs inclassables les plus fréquentes :")
        for couleur, compte in Counter(inclassables).most_common(10):
            print(f"  rgb{couleur} : {compte} px ({100 * compte / base:.2f} %)")


if __name__ == "__main__":
    main()
