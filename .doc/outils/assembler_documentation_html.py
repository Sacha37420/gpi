#!/usr/bin/env python3
"""Assemble des fichiers Markdown en une seule page HTML mise en forme.

Usage :
    python .doc/outils/assembler_documentation_html.py \
        --titre "pyabcd — Documentation utilisateur" \
        --sous-titre "Mise à jour le 2026-11-26" \
        --sortie .doc/documentation_utilisateur/documentation-utilisateur.html \
        [--theme vert|bleu] [--lien-application URL] \
        [--question "Quel est votre profil ?"] [--intro "..."] [--choix-unique] \
        page1.md page2.md ... [--annexe annexe1.md --annexe annexe2.md]

Les fichiers Markdown font foi : cette page n'en est qu'une mise en forme, et
se régénère après chaque modification. Un lien vers un fichier inclus devient
une ancre interne, ancre de titre comprise (calculée comme le fait GitLab) ;
vers un fichier non inclus, il reste un lien relatif. Les chemins d'images
sont recalculés depuis le dossier de la sortie. Ensuite,
`integrer_ressources_html.py` produit la version autoportante.

Sans dépendance. Markdown reconnu : titres, paragraphes, listes imbriquées,
tableaux, citations, blocs de code, gras, italique, code, liens, images. En plus :

* encadrés typés, syntaxe des alertes GitLab et GitHub : une citation dont la
  première ligne est `> [!NOTE]`, `[!TIP]`, `[!IMPORTANT]`, `[!WARNING]` ou
  `[!CAUTION]` ; une citation sans type est rendue en bleu, sans titre ;
* figure légendée : un paragraphe dont la première ligne n'est qu'une image ;
  les lignes suivantes du paragraphe forment la légende ;
* directives, en commentaire HTML seul sur sa ligne (invisibles sur GitLab) :

    <!-- option: cle | Titre | Description | Détail -->
        une case du sélecteur ; le fichier qui la porte s'affiche quand elle
        est choisie (Description et Détail sont facultatifs) ;
    <!-- pour: cle1, cle2 -->
        le fichier s'affiche quand l'une de ces cases est choisie ;
    <!-- badge: texte -->
        une pastille ;
    <!-- etapes -->
        la liste numérotée qui suit est dessinée en étapes ;
    <!-- html:debut-exclusion --> ... <!-- html:fin-exclusion -->
        passage omis de la page (il reste lisible sur GitLab).

  Un fichier sans `option` ni `pour` est toujours affiché ; rien de choisi,
  tout est affiché. Les annexes (`--annexe`) sont repliées et toujours
  affichées.

La page est écrite dans tous les cas. Le script signale les fichiers et images
introuvables, les ancres internes sans cible et les cases inconnues, et rend
alors 1.

La conversion vit dans documentation_markdown.py, la feuille de style et le
script du sélecteur dans documentation_habillage.py, à côté de ce fichier.
"""
from __future__ import annotations

import argparse
import datetime
import html
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from documentation_habillage import CSS, SCRIPT  # noqa: E402
from documentation_markdown import (  # noqa: E402
    Bilan, Contexte, convertir, en_ligne, preparer, premier_titre, sans_premier_titre,
)


def lire_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--titre', required=True)
    parser.add_argument('--sous-titre', default='')
    parser.add_argument('--sortie', required=True)
    parser.add_argument('--theme', choices=('bleu', 'vert'), default='bleu')
    parser.add_argument('--lien-application', default='',
                        help='URL posée sur la partie du titre qui précède « — »')
    parser.add_argument('--question', default='Que cherchez-vous ?', help='titre du sélecteur')
    parser.add_argument('--intro', default='', help='texte sous le titre du sélecteur')
    parser.add_argument('--choix-unique', action='store_true', help='un seul choix à la fois')
    parser.add_argument('--bouton-tout', default='Tout afficher')
    parser.add_argument('--annexe', action='append', default=[],
                        help='fichier rendu replié en fin de page (répétable)')
    parser.add_argument('sources', nargs='+')
    return parser.parse_args()


def selecteur(options: list, args: argparse.Namespace) -> str:
    if not options:
        return ''
    genre = 'radio' if args.choix_unique else 'checkbox'
    intro = args.intro or ('Choisissez : seule la partie correspondante reste affichée, avec les parties communes.'
                           if args.choix_unique else
                           'Cochez une ou plusieurs cases : seules les pages concernées restent affichées, '
                           'avec les pages communes.')
    cases = ''.join(
        f'<div class="opt"><input type="{genre}" name="choix" id="choix-{o.cle}" value="{o.cle}">'
        f'<label for="choix-{o.cle}"><span class="t">{o.rendu[0]}</span>'
        + (f'<span class="d">{o.rendu[1]}</span>' if o.rendu[1] else '')
        + (f'<span class="eff">{o.rendu[2]}</span>' if o.rendu[2] else '')
        + '</label></div>\n' for o in options)
    return (f'<section id="choix" aria-labelledby="choix-titre">\n'
            f'<h2 id="choix-titre">{html.escape(args.question)}</h2>\n'
            f'<p class="lede">{html.escape(intro)}</p>\n<div class="opts">\n{cases}</div>\n'
            f'<div class="actions"><button type="button" id="tout">{html.escape(args.bouton_tout)}</button>'
            '<span id="etat" aria-live="polite"></span></div>\n</section>\n')


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    args = lire_arguments()

    sortie = Path(args.sortie).resolve()
    pages = [(Path(s).resolve(), False) for s in args.sources] + [(Path(s).resolve(), True) for s in args.annexe]
    manquants = [str(s) for s, _ in pages if not s.is_file()]
    if manquants:
        print('ECHEC - introuvable : ' + ', '.join(manquants))
        return 1
    ancres = {s: 'doc-' + re.sub(r'[^a-z0-9]+', '-', os.path.relpath(s, sortie.parent).lower()).strip('-')
              for s, _ in pages}
    bilan = Bilan()
    bilan.ids.update(ancres.values())
    bilan.ids.add('sommaire')

    options, declarees, pour_par_fichier = [], {}, []
    sommaire, sommaire_annexes, sections = [], [], []
    for source, annexe in pages:
        lignes, opts, pour = preparer(source.read_text(encoding='utf-8').splitlines(), source.name, bilan)
        titre = premier_titre(lignes) or source.stem
        ctx = Contexte(source, sortie.parent, ancres, bilan)
        ancre = ancres[source]
        if annexe:
            if opts or pour:
                bilan.avertir(f'{source.name} : une annexe est toujours affichée, « option » et « pour » ignorés')
            corps = convertir(sans_premier_titre(lignes), ctx)
            sections.append(f'<section class="doc annexe" id="{ancre}"><details><summary>'
                            f'<span class="annexe-label">Annexe</span>{en_ligne(titre, ctx)}</summary>\n'
                            f'{corps}\n</details></section>')
            sommaire_annexes.append(f'<li><a href="#{ancre}">{en_ligne(titre, ctx)}</a></li>')
            continue
        for option in opts:
            if option.cle in declarees:
                bilan.avertir(f'{source.name} : case « {option.cle} » déjà déclarée dans {declarees[option.cle]}')
                continue
            declarees[option.cle] = source.name
            option.rendu = tuple(en_ligne(t, ctx) for t in (option.titre, option.description, option.detail))
            options.append(option)
        pour_par_fichier.append((source.name, pour))
        cles = list(dict.fromkeys([o.cle for o in opts] + pour))
        attribut = f' data-pour="{" ".join(cles)}"' if cles else ''
        corps = convertir(lignes, ctx)
        sections.append(f'<section class="doc" id="{ancre}"{attribut}>\n{corps}\n'
                        '<p class="haut"><a href="#sommaire">↑ Sommaire</a></p></section>')
        sommaire.append(f'<li{attribut}><a href="#{ancre}">{en_ligne(titre, ctx)}</a></li>')

    for nom, pour in pour_par_fichier:
        for cle in pour:
            if cle not in declarees:
                bilan.avertir(f"{nom} : « pour » vise une case qui n'existe pas : {cle}")
    for nom, cible in bilan.ancres_visees:
        if cible not in bilan.ids:
            bilan.avertir(f'{nom} : ancre sans cible : #{cible}')

    # Liste à puces : les titres des pages portent souvent déjà leur numéro.
    nav = ('<nav class="sommaire" id="sommaire" aria-label="Sommaire"><h2>Sommaire</h2>\n<ul>\n'
           + '\n'.join(sommaire) + '\n</ul>\n'
           + (('<p><strong>Annexes</strong> (repliées)</p>\n<ul>\n' + '\n'.join(sommaire_annexes) + '\n</ul>\n')
              if sommaire_annexes else '')
           + '</nav>\n')

    titre_page = html.escape(args.titre)
    tete, separateur, reste = args.titre.partition(' — ')
    if args.lien_application and separateur:
        titre_page = (f'<a href="{html.escape(args.lien_application)}" target="_blank" rel="noopener" '
                      f'title="Ouvrir l\'application">{html.escape(tete)}</a> — {html.escape(reste)}')
    parents = [str(s.parent) for s, _ in pages]
    try:
        dossier = os.path.relpath(os.path.commonpath(parents), Path.cwd())
    except ValueError:
        dossier = os.path.commonpath(parents)
    pied = (f'<footer>Page générée le {datetime.date.today().isoformat()} par '
            '<code>.doc/outils/assembler_documentation_html.py</code> à partir de '
            f'{len(pages)} fichier{"s" if len(pages) > 1 else ""} Markdown de <code>{html.escape(dossier.replace(os.sep, "/"))}/</code>. '
            "Ce sont eux qu'il faut corriger : cette page est réécrite à chaque génération.</footer>\n")

    page = (
        '<!DOCTYPE html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{html.escape(args.titre)}</title>\n<style>{CSS}</style>\n</head>\n'
        f'<body class="theme-{args.theme}">\n'
        f'<header class="top"><div class="wrap"><h1>{titre_page}</h1>'
        f'<p>{html.escape(args.sous_titre)}</p></div></header>\n<div class="wrap">\n'
        + selecteur(options, args) + nav + '\n'.join(sections) + '\n' + pied
        + f'</div>\n<script>{SCRIPT}</script>\n</body>\n</html>\n'
    )
    with open(sortie, 'w', encoding='utf-8', newline='\n') as fichier:
        fichier.write(page)

    compte = ', '.join(f'{nombre} {quoi}' for quoi, nombre in sorted(bilan.compte.items()))
    print(f'{sortie.name} : {len(pages)} fichier(s) dont {len(args.annexe)} annexe(s), '
          f'{len(options)} case(s) ; {compte} ; {len(page) // 1024} Kio')
    for avertissement in bilan.avertissements:
        print('AVERTISSEMENT - ' + avertissement)
    return 1 if bilan.avertissements else 0


if __name__ == '__main__':
    sys.exit(main())
