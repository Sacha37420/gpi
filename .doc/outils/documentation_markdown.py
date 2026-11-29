"""Conversion Markdown -> HTML pour assembler_documentation_html.py.

Sous-ensemble employé par la documentation, plus les encadrés typés, les
figures légendées et les directives décrites dans le script principal.
Sans dépendance."""
from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

MARQUEUR = re.compile(r'^(\s*)([-*]|\d+\.)\s+(.*)$')
TITRE = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')
# Une cellule de séparation : au moins un tiret, deux-points facultatifs (`:-:`).
SEPARATEUR = re.compile(r'^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
DIRECTIVE = re.compile(
    r'^\s*<!--\s*(option|pour|badge|etapes|html:debut-exclusion|html:fin-exclusion)\b:?\s*(.*?)\s*-->\s*$',
    re.IGNORECASE)
ALERTE = re.compile(r'^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$', re.IGNORECASE)
IMAGE_SEULE = re.compile(r'^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)$')
URL = re.compile(r'^[a-z][a-z0-9+.-]*:', re.IGNORECASE)
CLE = re.compile(r'^[a-z0-9-]+$')

ALERTES = {
    'NOTE': 'À savoir',
    'TIP': 'Conseil',
    'IMPORTANT': 'Important',
    'WARNING': 'Attention',
    'CAUTION': 'Danger',
}


@dataclass
class Option:
    cle: str
    titre: str
    description: str = ''
    detail: str = ''
    rendu: tuple = ()


@dataclass
class Bilan:
    """Ce que la page contient, et ce qui cloche."""

    avertissements: list = field(default_factory=list)
    ids: set = field(default_factory=set)
    ancres_visees: list = field(default_factory=list)
    compte: dict = field(default_factory=dict)

    def compter(self, quoi: str) -> None:
        self.compte[quoi] = self.compte.get(quoi, 0) + 1

    def avertir(self, message: str) -> None:
        self.avertissements.append(message)


def slug_gitlab(texte: str) -> str:
    """Ancre d'un titre, calculée comme GitLab : minuscules, ponctuation retirée,
    espaces changées en tirets, tirets successifs fusionnés."""
    s = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', texte.strip())
    s = re.sub(r'<[^>]+>', '', s).replace('`', '').replace('*', '')
    s = re.sub(r'[^\w\- ]', '', s.lower())
    return re.sub(r'-{2,}', '-', s.replace(' ', '-'))


class Contexte:
    """Ce qu'il faut pour convertir un fichier : liens, images, ancres."""

    def __init__(self, source: Path, dossier_sortie: Path, ancres: dict, bilan: Bilan):
        self.source = source
        self.dossier = source.parent
        self.dossier_sortie = dossier_sortie
        self.ancres = ancres
        self.prefixe = ancres[source]
        self.bilan = bilan
        self.vus: dict = {}

    def id_titre(self, texte: str) -> str:
        base = slug_gitlab(texte)
        rang = self.vus.get(base, 0)
        self.vus[base] = rang + 1
        ident = f'{self.prefixe}--{base}' + (f'-{rang}' if rang else '')
        self.bilan.ids.add(ident)
        return ident

    def interne(self, ancre: str) -> str:
        self.bilan.ancres_visees.append((self.source.name, ancre))
        return '#' + ancre

    def lien(self, cible: str) -> str:
        if URL.match(cible):
            return cible
        if cible.startswith('#'):
            return self.interne(f'{self.prefixe}--{unquote(cible[1:])}')
        chemin, _, fragment = cible.partition('#')
        fragment = unquote(fragment)
        absolu = (self.dossier / unquote(chemin)).resolve()
        if absolu in self.ancres:
            ancre = self.ancres[absolu]
            return self.interne(f'{ancre}--{fragment}' if fragment else ancre)
        if not absolu.exists():
            self.bilan.avertir(f'{self.source.name} : introuvable : {cible}')
        relatif = os.path.relpath(absolu, self.dossier_sortie).replace(os.sep, '/')
        return relatif + ('#' + fragment if fragment else '')


def en_ligne(texte: str, ctx: Contexte) -> str:
    """Mise en forme d'une ligne : code, images, liens, gras, italique."""
    codes: list = []

    def garder(m: re.Match) -> str:
        codes.append('<code>' + html.escape(m.group(1)) + '</code>')
        return f'\x00{len(codes) - 1}\x00'

    def image(m: re.Match) -> str:
        src = html.escape(ctx.lien(html.unescape(m.group(2))))
        return f'<img src="{src}" alt="{m.group(1).replace(chr(34), "&quot;")}">'

    def lien(m: re.Match) -> str:
        return f'<a href="{html.escape(ctx.lien(html.unescape(m.group(2))))}">{m.group(1)}</a>'

    s = re.sub(r'`([^`]+)`', garder, texte)
    s = html.escape(s, quote=False)
    s = re.sub(r'&lt;(https?://[^\s&]+)&gt;', r'<a href="\1">\1</a>', s)
    s = re.sub(r'!\[([^\]]*)\]\(([^)\s]+)\)', image, s)
    s = re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', lien, s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'<em>\1</em>', s)
    return re.sub('\x00(\\d+)\x00', lambda m: codes[int(m.group(1))], s)


def cellules(ligne: str) -> list:
    ligne = ligne.strip()
    if ligne.startswith('|'):
        ligne = ligne[1:]
    if ligne.endswith('|') and not ligne.endswith('\\|'):
        ligne = ligne[:-1]
    return [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', ligne)]


def indentation(ligne: str) -> int:
    return len(ligne) - len(ligne.lstrip(' '))


def est_cloture(ligne: str) -> bool:
    return ligne.lstrip().startswith('```')


def est_citation(ligne: str) -> bool:
    return ligne.lstrip().startswith('>')


def debut_de_bloc(lignes: list, i: int) -> bool:
    ligne = lignes[i]
    return bool(TITRE.match(ligne) or est_cloture(ligne) or est_citation(ligne) or DIRECTIVE.match(ligne)
                or MARQUEUR.match(ligne) or re.match(r'^-{3,}\s*$', ligne)
                or (ligne.startswith('|') and i + 1 < len(lignes) and SEPARATEUR.match(lignes[i + 1])))


def preparer(lignes: list, nom: str, bilan: Bilan):
    """Retire les passages exclus, les commentaires et les directives de
    fichier (`option`, `pour`), renvoyées à part. Une ligne retirée devient
    une ligne vide, pour ne pas souder deux paragraphes."""
    sortie, options, pour = [], [], []
    dans_code = exclusion = commentaire = False
    for numero, ligne in enumerate(lignes, 1):
        if dans_code or (est_cloture(ligne) and not exclusion and not commentaire):
            if est_cloture(ligne):
                dans_code = not dans_code
            sortie.append(ligne)
            continue
        if commentaire:
            commentaire = '-->' not in ligne
            continue
        directive = DIRECTIVE.match(ligne)
        if directive:
            genre, valeur = directive.group(1).lower(), directive.group(2)
            if genre == 'html:debut-exclusion':
                if exclusion:
                    bilan.avertir(f'{nom}:{numero} : exclusion ouverte deux fois')
                exclusion = True
                continue
            if genre == 'html:fin-exclusion':
                if not exclusion:
                    bilan.avertir(f"{nom}:{numero} : fin d'exclusion sans début")
                exclusion = False
                sortie.append('')
                continue
            if exclusion:
                continue
            if genre == 'option':
                champs = [c.strip() for c in valeur.split('|')]
                if len(champs) < 2 or not CLE.match(champs[0]) or not champs[1]:
                    bilan.avertir(f'{nom}:{numero} : option illisible (attendu « cle | Titre | … », '
                                  'cle en minuscules, chiffres et tirets)')
                else:
                    options.append(Option(*(champs + ['', ''])[:4]))
                sortie.append('')
                continue
            if genre == 'pour':
                pour += [c.strip() for c in valeur.split(',') if c.strip()]
                sortie.append('')
                continue
            sortie.append(ligne)
            continue
        if exclusion:
            continue
        if ligne.lstrip().startswith('<!--'):
            commentaire = '-->' not in ligne
            sortie.append('')
            continue
        sortie.append(ligne)
    if exclusion:
        bilan.avertir(f'{nom} : exclusion jamais refermée, la fin du fichier est omise')
    return sortie, options, pour


def encadre(lignes: list, ctx: Contexte) -> str:
    premiere = ALERTE.match(lignes[0].strip()) if lignes else None
    if not premiere:
        ctx.bilan.compter('encadrés sans type')
        return '<blockquote>' + convertir(lignes, ctx) + '</blockquote>'
    genre = premiere.group(1).upper()
    titre = premiere.group(2) or ALERTES[genre]
    ctx.bilan.compter(f'encadrés {genre}')
    return (f'<div class="alerte alerte-{genre.lower()}" role="note"><p class="alerte-titre">{en_ligne(titre, ctx)}</p>'
            + convertir(lignes[1:], ctx) + '</div>')


def figure(image: re.Match, legende: list, ctx: Contexte) -> str:
    alt, cible, titre = image.groups()
    texte = ' '.join(legende).strip() or (titre or '')
    entiere = re.fullmatch(r'\*(?!\*)(.+?)(?<!\*)\*', texte)
    if entiere and '*' not in entiere.group(1).replace('**', ''):
        texte = entiere.group(1)
    ctx.bilan.compter('figures')
    rendu = f'<figure><img src="{html.escape(ctx.lien(cible))}" alt="{html.escape(alt)}">'
    if texte:
        rendu += f'<figcaption>{en_ligne(texte, ctx)}</figcaption>'
    return rendu + '</figure>'


def liste(lignes: list, ctx: Contexte, etapes: bool = False) -> str:
    base = indentation(lignes[0])
    ordonnee = MARQUEUR.match(lignes[0]).group(2)[0].isdigit()
    elements, colonne = [], base + 2
    for ligne in lignes:
        m = MARQUEUR.match(ligne)
        if m and len(m.group(1)) == base:
            colonne = m.start(3)
            elements.append([m.group(3)])
        elif elements:
            elements[-1].append(ligne[min(colonne, indentation(ligne)):] if ligne.strip() else '')
    rendus = []
    for contenu in elements:
        interieur = convertir(contenu, ctx)
        if interieur.startswith('<p>') and interieur.count('<p>') == 1 and interieur.endswith('</p>'):
            interieur = interieur[3:-4]
        rendus.append('<li>' + interieur + '</li>')
    if ordonnee and etapes:
        ctx.bilan.compter('listes en étapes')
        return '<ol class="etapes">' + ''.join(rendus) + '</ol>'
    balise = 'ol' if ordonnee else 'ul'
    return f'<{balise}>' + ''.join(rendus) + f'</{balise}>'


def convertir(lignes: list, ctx: Contexte) -> str:
    sortie, paragraphe, i = [], [], 0
    etat = {'etapes': False}

    def emettre(fragment: str) -> None:
        sortie.append(fragment)
        etat['etapes'] = False

    def fermer() -> None:
        if not paragraphe:
            return
        image = IMAGE_SEULE.match(paragraphe[0])
        if image:
            emettre(figure(image, paragraphe[1:], ctx))
        else:
            emettre('<p>' + en_ligne(' '.join(paragraphe), ctx) + '</p>')
        paragraphe.clear()

    while i < len(lignes):
        ligne = lignes[i].rstrip('\n')
        directive = DIRECTIVE.match(ligne)
        if not ligne.strip():
            fermer()
            i += 1
        elif est_cloture(ligne):
            fermer()
            marge = indentation(ligne)
            code, i = [], i + 1
            while i < len(lignes) and not est_cloture(lignes[i]):
                code.append(lignes[i][marge:] if indentation(lignes[i]) >= marge else lignes[i].lstrip())
                i += 1
            emettre('<pre><code>' + html.escape('\n'.join(code)) + '</code></pre>')
            i += 1
        elif directive:
            fermer()
            genre, valeur = directive.group(1).lower(), directive.group(2)
            if genre == 'badge':
                emettre(f'<span class="badge">{en_ligne(valeur, ctx)}</span>')
                ctx.bilan.compter('pastilles')
            elif genre == 'etapes':
                etat['etapes'] = True
            i += 1
        elif TITRE.match(ligne):
            fermer()
            niveau, texte = TITRE.match(ligne).groups()
            n = len(niveau)
            emettre(f'<h{n} id="{html.escape(ctx.id_titre(texte))}">{en_ligne(texte, ctx)}</h{n}>')
            i += 1
        elif re.match(r'^-{3,}\s*$', ligne):
            fermer()
            emettre('<hr>')
            i += 1
        elif ligne.startswith('|') and i + 1 < len(lignes) and SEPARATEUR.match(lignes[i + 1]):
            fermer()
            entete, i = cellules(ligne), i + 2
            corps = []
            while i < len(lignes) and lignes[i].startswith('|'):
                corps.append(cellules(lignes[i]))
                i += 1
            th = ''.join(f'<th>{en_ligne(c, ctx)}</th>' for c in entete)
            tr = ''.join('<tr>' + ''.join(f'<td>{en_ligne(c, ctx)}</td>' for c in r) + '</tr>' for r in corps)
            emettre(f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>')
        elif est_citation(ligne):
            fermer()
            cite = []
            while i < len(lignes) and est_citation(lignes[i]):
                cite.append(re.sub(r'^\s*> ?', '', lignes[i]))
                i += 1
            emettre(encadre(cite, ctx))
        elif MARQUEUR.match(ligne):
            fermer()
            base, bloc = indentation(ligne), []
            while i < len(lignes):
                courante = lignes[i]
                if courante.strip() and (indentation(courante) > base or
                                         (MARQUEUR.match(courante) and indentation(courante) == base)):
                    bloc.append(courante)
                    i += 1
                elif not courante.strip() and i + 1 < len(lignes) and lignes[i + 1].strip() and (
                        indentation(lignes[i + 1]) > base or
                        (MARQUEUR.match(lignes[i + 1]) and indentation(lignes[i + 1]) == base)):
                    bloc.append('')
                    i += 1
                else:
                    break
            emettre(liste(bloc, ctx, etat['etapes']))
        else:
            if paragraphe and debut_de_bloc(lignes, i):
                fermer()
                continue
            paragraphe.append(ligne.strip())
            i += 1
    fermer()
    return '\n'.join(sortie)


def premier_titre(lignes: list) -> str:
    return next((TITRE.match(ligne).group(2) for ligne in lignes if TITRE.match(ligne)), '')


def sans_premier_titre(lignes: list) -> list:
    for rang, ligne in enumerate(lignes):
        if TITRE.match(ligne):
            return lignes[:rang] + lignes[rang + 1:]
    return lignes
