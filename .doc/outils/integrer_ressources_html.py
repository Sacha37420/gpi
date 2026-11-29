#!/usr/bin/env python3
"""Produit une version autoportante d'un fichier HTML.

Remplace chaque `src="chemin/relatif"` par une URI `data:` portant le
contenu du fichier encode en base64. Le HTML produit ne depend plus
d'aucun fichier voisin : il s'ouvre hors ligne, se deplace et s'envoie
en piece jointe sans emporter de dossier d'images.

Le fichier source n'est jamais modifie. La sortie porte le suffixe
`_completed`.

Le script traite les attributs `src=` pointant sur une image locale. Il
n'intervient pas sur les feuilles de style externes ni sur les `url(...)`
CSS : si le HTML en contient, il le signale au lieu de les ignorer en
silence. Une ressource referencee mais introuvable fait echouer le script
plutot que de produire un HTML dont une image manque sans le dire.
"""

from __future__ import annotations

import base64
import re
import sys
from pathlib import Path

TYPES_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

# src="..." dont la valeur n'est ni une URL absolue ni deja une URI data:
REFERENCE = re.compile(r'src="(?!https?:|data:|//)([^"]+)"')


def signaler_references_non_traitees(html: str) -> None:
    restes = []
    if re.search(r"<link\s", html):
        restes.append("<link ...> : feuille de style ou icone externe")
    if re.search(r"url\(\s*['\"]?(?!data:)[^)]", html):
        restes.append("url(...) dans le CSS")
    if restes:
        print("  AVERTISSEMENT - references hors du perimetre de ce script :")
        for reste in restes:
            print(f"    - {reste}")


def integrer(source: Path) -> int:
    html = source.read_text(encoding="utf-8")
    dossier = source.parent
    integrees = 0
    octets_source = 0
    problemes: list[str] = []

    def remplacer(correspondance: re.Match) -> str:
        nonlocal integrees, octets_source
        reference = correspondance.group(1)
        chemin = dossier / reference
        if not chemin.is_file():
            problemes.append(f"{reference} : introuvable")
            return correspondance.group(0)
        mime = TYPES_MIME.get(chemin.suffix.lower())
        if mime is None:
            problemes.append(f"{reference} : extension non geree par ce script")
            return correspondance.group(0)
        donnees = chemin.read_bytes()
        integrees += 1
        octets_source += len(donnees)
        encode = base64.b64encode(donnees).decode("ascii")
        return f'src="data:{mime};base64,{encode}"'

    resultat = REFERENCE.sub(remplacer, html)

    print(f"{source.name}")
    if problemes:
        print("  ECHEC - rien n'a ete ecrit :")
        for probleme in problemes:
            print(f"    - {probleme}")
        return 1

    cible = source.with_name(f"{source.stem}_completed{source.suffix}")
    cible.write_text(resultat, encoding="utf-8")

    print(f"  -> {cible.name}")
    print(f"  images integrees : {integrees}"
          f" ({octets_source / 1024:.0f} Kio avant encodage)")
    print(f"  taille : {len(html) / 1024:.0f} Kio"
          f" -> {len(resultat.encode('utf-8')) / 1024 / 1024:.2f} Mio")
    signaler_references_non_traitees(html)
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("usage : integrer_ressources_html.py <fichier.html> [...]")
        return 2
    code = 0
    for argument in sys.argv[1:]:
        source = Path(argument)
        if not source.is_file():
            print(f"ECHEC : {argument} introuvable")
            return 1
        code |= integrer(source)
    return code


if __name__ == "__main__":
    sys.exit(main())
