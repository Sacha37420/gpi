"""
Classeurs et documents Word lus **sans OCR**, convertis en texte et tableaux HTML.

**Pourquoi ne pas les OCRiser.** Un `.xlsx` et un `.docx` portent leur texte en
clair. Les envoyer à `/v1/ocr`, ce serait payer à la page une information qu'on
possède déjà exactement, et perdre au passage ce qu'un OCR ne retrouve jamais
tout à fait : la frontière des cellules. La conversion a lieu ici, sur la
machine, gratuitement et sans appel sortant.

**Le contrat, et c'est lui qui rend ce module petit.** La sortie est exactement
celle d'`albert.ocr._assemble` :

```
--- page 1 (feuille « Enveloppe ») ---
<h2>…</h2>
<table>…</table>

--- page 2 (feuille « Consommations ») ---
…
```

Donc `splitting.parse_pages` la découpe, `extraction` y lit les mêmes
marqueurs, et `grounding` vérifie les citations contre le même texte. Rien en
aval ne distingue un document converti d'un document OCRisé — c'est voulu :
une seconde chaîne d'extraction, c'est une seconde chaîne à maintenir et deux
jeux de garanties qui divergent.

Le marqueur **nomme ce qu'il désigne** (la feuille, la section), parce qu'une
citation doit renvoyer à quelque chose que l'utilisateur peut rouvrir. Dire
« page 3 » d'un classeur de douze feuilles ne renvoie à rien.

**Ce qui est converti, et ce qui ne l'est pas.** On rend la *valeur* d'une
cellule, pas son *format d'affichage* : openpyxl ne restitue pas fidèlement les
formats de nombre, et une date ambiguë est l'erreur d'extraction la plus
coûteuse — « 03/15/2024 » et « 15/03/2024 » ne se départagent pas. Les dates
sortent donc à l'ISO. Les booléens sortent en « VRAI » / « FAUX », qui est le
vocabulaire du classeur lui-même.

**Ce qui est refusé.** `.doc` et `.xls`, les formats binaires d'avant 2007 :
les lire demanderait une dépendance lourde pour un gain marginal, et un refus
franc vaut mieux qu'une conversion approximative. `.csv` relève des imports
existants, pas de l'IA.

**Et le piège à ne pas creuser.** Une liste de bâtiments en lignes passe par
l'import de parc (`bat_prepare_import`), pas par un modèle de langage : c'est
exact, contrôlé, et gratuit. Ce chemin-ci sert aux classeurs que personne ne
peut mapper — une feuille par lot, des en-têtes sur trois lignes fusionnées, de
la prose et des chiffres mêlés.
"""

import html as html_lib
import io
import logging
import re
import zipfile
from datetime import date, datetime, time, timedelta
from xml.etree import ElementTree

logger = logging.getLogger("pyabcd.albert")

#: Formats convertis ici.
EXTENSIONS_CLASSEUR = (".xlsx", ".xlsm")
EXTENSIONS_TEXTE = (".docx",)
EXTENSIONS = EXTENSIONS_CLASSEUR + EXTENSIONS_TEXTE

#: Formats qui partent à l'OCR d'Albert.
EXTENSIONS_OCR = (".pdf", ".png", ".jpg", ".jpeg")

#: Formats binaires d'avant 2007 — refusés, avec la conduite à tenir. Les
#: autres formats non lus (`.ppt`, `.odt`, `.csv`…) tombent dans le refus
#: générique : il n'y a pas de « réenregistrer en » qui vaille pour eux.
EXTENSIONS_ANCIENNES = (".doc", ".dot", ".xls", ".xlt")

#: Cellules lues par feuille. Au-delà, la feuille est **tronquée par le haut**
#: — en-têtes et premiers enregistrements conservés — et le rapport le dit. La
#: tronquer vaut mieux que la sauter : on garde la partie qui porte le sens.
MAX_CELLULES_PAR_FEUILLE = 50_000

#: Feuilles lues. Un classeur qui en porte davantage est presque toujours un
#: outil de calcul, pas un document à lire.
MAX_FEUILLES = 50

#: Codes de refus, remontés tels quels au front comme partout ailleurs.
FORMAT_INCONNU = "FORMAT_NON_SUPPORTE"
FORMAT_ANCIEN = "FORMAT_BINAIRE_ANCIEN"
ARCHIVE_ILLISIBLE = "FICHIER_ILLISIBLE"
DOCX_SANS_CORPS = "DOCX_SANS_CORPS"
OPENPYXL_ABSENT = "OPENPYXL_ABSENT"

#: Avertissement : un classeur jamais ouvert par un tableur ne porte aucune
#: valeur calculée, seulement ses formules. Ce n'est pas un classeur vide, et
#: il ne faut surtout pas le présenter comme tel.
SANS_VALEURS_CALCULEES = "CLASSEUR_SANS_VALEURS_CALCULEES"


class ConversionImpossible(Exception):
    """Le fichier ne peut pas être converti. Porte un `code` et un `detail`."""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


# ----------------------------------------------------------------------
# Portier de format — un seul endroit, pour que les deux endpoints et la
# page s'accordent
# ----------------------------------------------------------------------

def _extension(filename):
    nom = (filename or "").lower()
    point = nom.rfind(".")
    return nom[point:] if point >= 0 else ""


def format_de(filename):
    """`"xlsx"`, `"docx"`, `"ocr"`, ou `None` si le format n'est pas accepté."""
    extension = _extension(filename)
    if extension in EXTENSIONS_CLASSEUR:
        return "xlsx"
    if extension in EXTENSIONS_TEXTE:
        return "docx"
    if extension in EXTENSIONS_OCR:
        return "ocr"
    return None


def est_bureautique(filename):
    """Le fichier se convertit-il ici, plutôt que de partir à l'OCR ?"""
    return format_de(filename) in ("xlsx", "docx")


def refus_de_format(filename):
    """Rend `(code, detail)` si le fichier doit être refusé, `None` sinon.

    Centralisé pour que le dépôt direct et l'upload par morceaux refusent
    exactement les mêmes fichiers — et que l'upload refuse **avant** d'avoir
    reçu vingt mégaoctets.
    """
    if format_de(filename) is not None:
        return None
    extension = _extension(filename)
    if extension in EXTENSIONS_ANCIENNES:
        moderne = ".xlsx" if extension.startswith(".x") else ".docx"
        return FORMAT_ANCIEN, (
            f"« {extension} » est un format binaire d'avant 2007, qui n'est pas lu ici. "
            f"Réenregistrer le fichier en {moderne} depuis le tableur ou le "
            "traitement de texte, puis le redéposer."
        )
    return FORMAT_INCONNU, (
        "Formats acceptés : " + ", ".join(EXTENSIONS_OCR + EXTENSIONS) +
        ". Un fichier .csv s'importe par la page d'import de parc, pas par l'IA."
    )


def vers_texte(content, filename):
    """Convertit un classeur ou un document Word. Rend `(texte, pages, avertissements)`.

    `pages` décrit ce qui a été lu — `{"numero", "intitule"}` — pour que la
    réponse puisse le montrer. `avertissements` porte des codes, jamais des
    phrases : c'est le front qui les met en mots.
    """
    forme = format_de(filename)
    if forme == "xlsx":
        return _classeur_vers_texte(content)
    if forme == "docx":
        return _docx_vers_texte(content)
    code, detail = refus_de_format(filename)
    raise ConversionImpossible(code, detail)


# ----------------------------------------------------------------------
# Rendu commun
# ----------------------------------------------------------------------

_ESPACES = re.compile(r"\s+")


def _texte_cellule(valeur):
    """Valeur d'une cellule, en texte sans ambiguïté. Chaîne vide si absente."""
    if valeur is None:
        return ""
    if isinstance(valeur, bool):
        return "VRAI" if valeur else "FAUX"
    if isinstance(valeur, datetime):
        # Une date saisie sans heure arrive à minuit : l'écrire « 00:00:00 »
        # ferait croire à une heure relevée.
        return valeur.date().isoformat() if valeur.time() == time(0, 0) else valeur.isoformat(sep=" ")
    if isinstance(valeur, (date, time)):
        return valeur.isoformat()
    if isinstance(valeur, timedelta):
        return str(valeur)
    return _ESPACES.sub(" ", str(valeur)).strip()


def _cellule_html(texte, *, balise="td", colspan=1, rowspan=1):
    attributs = ""
    if colspan > 1:
        attributs += f' colspan="{colspan}"'
    if rowspan > 1:
        attributs += f' rowspan="{rowspan}"'
    return f"<{balise}{attributs}>{html_lib.escape(texte)}</{balise}>"


def _assembler(sections):
    """Pages numérotées, dans la forme exacte d'`albert.ocr._assemble`.

    Le marqueur reste reconnu par `splitting.PAGE_MARKER`, qui accepte
    désormais un intitulé entre parenthèses.
    """
    morceaux = []
    pages = []
    for numero, (intitule, corps) in enumerate(sections, start=1):
        if not corps.strip():
            continue
        marqueur = f"--- page {numero} ({intitule}) ---" if intitule else f"--- page {numero} ---"
        morceaux.append(f"{marqueur}\n{corps.strip()}")
        pages.append({"numero": numero, "intitule": intitule})
    return "\n\n".join(morceaux), pages


# ----------------------------------------------------------------------
# Classeurs
# ----------------------------------------------------------------------

def _classeur_vers_texte(content):
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - openpyxl est dans requirements
        raise ConversionImpossible(
            OPENPYXL_ABSENT, "openpyxl n'est pas installé sur ce serveur."
        ) from exc

    classeur = _ouvrir_classeur(openpyxl, content, valeurs=True)
    avertissements = []
    sections = []

    for feuille in list(classeur.worksheets)[:MAX_FEUILLES]:
        corps, tronquee = _feuille_html(feuille)
        if tronquee:
            avertissements.append(f"FEUILLE_TRONQUEE:{feuille.title}")
        if not corps:
            continue
        intitule = f"feuille « {feuille.title} »"
        if getattr(feuille, "sheet_state", "visible") != "visible":
            # Une feuille masquée est souvent celle qui porte les données
            # brutes : on la lit, et on dit qu'elle était masquée.
            intitule += ", masquée"
        sections.append((intitule, corps))

    if len(classeur.worksheets) > MAX_FEUILLES:
        avertissements.append(f"FEUILLES_IGNOREES:{len(classeur.worksheets) - MAX_FEUILLES}")

    texte, pages = _assembler(sections)

    # Rien lu : est-ce un classeur vide, ou un classeur jamais ouvert par un
    # tableur ? Les deux se présentent pareil une fois `data_only` demandé —
    # openpyxl ne rend que les valeurs *mises en cache* par le tableur. On ne
    # recharge que dans ce cas, pour pouvoir le dire au lieu de laisser croire
    # à un document vide.
    if not texte and _porte_des_formules(openpyxl, content):
        avertissements.append(SANS_VALEURS_CALCULEES)

    return texte, pages, avertissements


def _ouvrir_classeur(openpyxl, content, *, valeurs):
    """Charge le classeur. `read_only` est **exclu** : les cellules fusionnées
    n'y sont pas exposées, et c'est précisément ce qu'on vient chercher."""
    try:
        return openpyxl.load_workbook(io.BytesIO(content), data_only=valeurs)
    except Exception as exc:
        raise ConversionImpossible(
            ARCHIVE_ILLISIBLE, f"classeur illisible ({type(exc).__name__})"
        ) from exc


def _porte_des_formules(openpyxl, content):
    """Le classeur contient-il des formules ? Second chargement, sans `data_only`.

    N'est appelé que si la première lecture n'a rien rendu : un classeur
    produit par un script (openpyxl, pandas) n'a jamais été calculé par un
    tableur, donc aucune valeur n'est mise en cache et `data_only=True` ne
    rend que des `None`. Sans ce contrôle, il se présenterait comme un
    classeur vide, ce qui est la pire des réponses : fausse et silencieuse.
    """
    try:
        brut = openpyxl.load_workbook(io.BytesIO(content), data_only=False)
    except Exception:  # pragma: no cover - le premier chargement a déjà réussi
        return False
    examinees = 0
    for feuille in brut.worksheets:
        for ligne in feuille.iter_rows():
            for cellule in ligne:
                if isinstance(cellule.value, str) and cellule.value.startswith("="):
                    return True
                examinees += 1
                if examinees > 4 * MAX_CELLULES_PAR_FEUILLE:
                    return False
    return False


def _etendue_utile(feuille):
    """Rend `(derniere_ligne, derniere_colonne, balayage_borne)`.

    `max_row` et `max_column` comptent la mise en forme : une feuille dont on
    a coloré la colonne Z annonce 26 colonnes vides. Les suivre produirait un
    tableau de cellules vides, c'est-à-dire une invitation à inventer.

    Le balayage lui-même est borné — une feuille dont la mise en forme annonce
    un million de lignes ne doit pas coûter un million de lectures — et
    `balayage_borne` dit qu'il l'a été. **Sans ce drapeau, une feuille coupée
    par le balayage se présenterait comme complète**, ce qui est exactement la
    panne silencieuse que ce dépôt refuse : le contenu manquant ne se
    distinguerait pas d'un contenu absent.
    """
    derniere_ligne = 0
    derniere_colonne = 0
    plafond = min(feuille.max_row or 0, MAX_CELLULES_PAR_FEUILLE)
    for ligne in feuille.iter_rows(max_row=plafond):
        for cellule in ligne:
            if _texte_cellule(cellule.value):
                derniere_ligne = max(derniere_ligne, cellule.row)
                derniere_colonne = max(derniere_colonne, cellule.column)
    return derniere_ligne, derniere_colonne, (feuille.max_row or 0) > plafond


def _fusions(feuille):
    """`({(ligne, colonne): (rowspan, colspan)}, {cellules absorbées})`."""
    ancres = {}
    absorbees = set()
    for plage in getattr(feuille, "merged_cells", None) or []:
        bornes = getattr(plage, "bounds", None)
        if not bornes:
            continue
        col_min, ligne_min, col_max, ligne_max = bornes
        ancres[(ligne_min, col_min)] = (ligne_max - ligne_min + 1, col_max - col_min + 1)
        for ligne in range(ligne_min, ligne_max + 1):
            for colonne in range(col_min, col_max + 1):
                if (ligne, colonne) != (ligne_min, col_min):
                    absorbees.add((ligne, colonne))
    return ancres, absorbees


def _feuille_html(feuille):
    """Rend `(html, tronquee)`. `html` est vide pour une feuille sans valeur."""
    derniere_ligne, derniere_colonne, balayage_borne = _etendue_utile(feuille)
    if not derniere_ligne or not derniere_colonne:
        return "", False

    lignes_max = max(1, MAX_CELLULES_PAR_FEUILLE // derniere_colonne)
    tronquee = balayage_borne or derniere_ligne > lignes_max
    derniere_ligne = min(derniere_ligne, lignes_max)

    ancres, absorbees = _fusions(feuille)
    lignes_html = []
    for ligne in feuille.iter_rows(min_row=1, max_row=derniere_ligne,
                                   min_col=1, max_col=derniere_colonne):
        cellules = []
        for cellule in ligne:
            position = (cellule.row, cellule.column)
            if position in absorbees:
                continue
            rowspan, colspan = ancres.get(position, (1, 1))
            cellules.append((_texte_cellule(cellule.value), colspan, rowspan))
        # Une ligne entièrement vide est omise : elle n'apprend rien et dilue
        # la source. Les lignes vides séparent souvent deux blocs d'un
        # classeur, et le tableau reste lisible sans elles.
        if not any(texte for texte, _, _ in cellules):
            continue
        lignes_html.append("<tr>" + "".join(
            _cellule_html(texte, colspan=colspan, rowspan=rowspan)
            for texte, colspan, rowspan in cellules
        ) + "</tr>")

    if not lignes_html:
        return "", tronquee
    corps = "<table>\n" + "\n".join(lignes_html) + "\n</table>"
    if tronquee:
        corps += f"\n<p>[feuille tronquée : {derniere_ligne} premières lignes]</p>"
    return corps, tronquee


# ----------------------------------------------------------------------
# Documents Word
# ----------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

#: Styles de titre. Le `styleId` reste anglais chez Word, mais d'autres
#: générateurs écrivent « Titre1 » : on accepte les deux.
_STYLE_TITRE = re.compile(r"^(?:heading|titre)\s*(\d)$", re.IGNORECASE)


def _docx_vers_texte(content):
    racine = _corps_docx(content)
    blocs = []          # [(html, fin_de_page)]
    titres_n1 = 0

    for element in racine:
        if element.tag == f"{_W}p":
            html, saut = _paragraphe_html(element)
            if html.startswith("<h2"):
                titres_n1 += 1
            if html:
                blocs.append((html, saut))
            elif saut and blocs:
                blocs[-1] = (blocs[-1][0], True)
        elif element.tag == f"{_W}tbl":
            blocs.append((_table_html(element), False))

    sections = _sections_docx(blocs, titres_n1)
    texte, pages = _assembler(sections)
    return texte, pages, []


def _corps_docx(content):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            document = archive.read("word/document.xml")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ConversionImpossible(
            ARCHIVE_ILLISIBLE, f"document illisible ({type(exc).__name__})"
        ) from exc
    except KeyError as exc:
        raise ConversionImpossible(
            DOCX_SANS_CORPS,
            "l'archive ne contient pas `word/document.xml` : ce n'est pas un .docx "
            "(un .doc renommé, par exemple).",
        ) from exc

    try:
        arbre = ElementTree.fromstring(document)
    except ElementTree.ParseError as exc:
        raise ConversionImpossible(DOCX_SANS_CORPS, f"XML du document invalide ({exc})") from exc

    corps = arbre.find(f"{_W}body")
    if corps is None:
        raise ConversionImpossible(DOCX_SANS_CORPS, "le document n'a pas de corps `w:body`")
    return corps


def _texte_de(element, morceaux, sauts):
    """Texte d'un élément, en profondeur. Note les sauts de page rencontrés.

    Deux subtilités : `w:instrText` porte le *code* d'un champ (une formule de
    renvoi), jamais sa valeur affichée, et n'est donc pas collecté ; et le
    sous-arbre `mc:Fallback` est la version de repli d'un contenu déjà présent
    dans `mc:Choice` — le lire doublerait le texte.
    """
    for enfant in element:
        if enfant.tag == f"{_MC}Fallback":
            continue
        if enfant.tag == f"{_W}t":
            morceaux.append(enfant.text or "")
        elif enfant.tag == f"{_W}tab":
            morceaux.append(" ")
        elif enfant.tag == f"{_W}br":
            if enfant.get(f"{_W}type") == "page":
                sauts.append(True)
            else:
                morceaux.append(" ")
        elif enfant.tag == f"{_W}lastRenderedPageBreak":
            sauts.append(True)
        elif enfant.tag == f"{_W}instrText":
            continue
        else:
            _texte_de(enfant, morceaux, sauts)


def _texte_paragraphe(paragraphe):
    morceaux, sauts = [], []
    _texte_de(paragraphe, morceaux, sauts)
    return _ESPACES.sub(" ", "".join(morceaux)).strip(), bool(sauts)


def _niveau_de_titre(paragraphe):
    proprietes = paragraphe.find(f"{_W}pPr")
    if proprietes is None:
        return None
    style = proprietes.find(f"{_W}pStyle")
    if style is None:
        return None
    correspondance = _STYLE_TITRE.match((style.get(f"{_W}val") or "").strip())
    return int(correspondance.group(1)) if correspondance else None


def _est_liste(paragraphe):
    proprietes = paragraphe.find(f"{_W}pPr")
    return proprietes is not None and proprietes.find(f"{_W}numPr") is not None


def _paragraphe_html(paragraphe):
    """Rend `(html, saut_de_page_apres)`.

    Un saut de page au milieu d'un paragraphe le termine : couper le
    paragraphe en deux casserait une citation en deux, et c'est la citation
    qui prouve la valeur.
    """
    texte, saut = _texte_paragraphe(paragraphe)
    if not texte:
        return "", saut

    niveau = _niveau_de_titre(paragraphe)
    if niveau is not None:
        # Le marqueur de page occupe le niveau 1 de la source ; les titres du
        # document commencent donc à <h2>.
        balise = f"h{min(6, niveau + 1)}"
        return f"<{balise}>{html_lib.escape(texte)}</{balise}>", saut
    if _est_liste(paragraphe):
        return f"<li>{html_lib.escape(texte)}</li>", saut
    return f"<p>{html_lib.escape(texte)}</p>", saut


def _table_html(table):
    """Table Word en HTML, `gridSpan` et `vMerge` restitués.

    `vMerge` demande deux passes : une cellule fusionnée verticalement ne sait
    pas combien de lignes elle couvre, seules les suivantes le disent en se
    déclarant « continue ». On repère donc chaque cellule par sa **position de
    grille** — la somme des `gridSpan` qui la précèdent — avant de compter les
    continuations.
    """
    lignes = []
    for tr in table.findall(f"{_W}tr"):
        entete = _est_ligne_dentete(tr)
        cellules = []
        position = 0
        for tc in tr.findall(f"{_W}tc"):
            colspan, vmerge = _proprietes_cellule(tc)
            morceaux = []
            for paragraphe in tc.findall(f"{_W}p"):
                texte, _ = _texte_paragraphe(paragraphe)
                if texte:
                    morceaux.append(texte)
            cellules.append({"position": position, "colspan": colspan,
                             "vmerge": vmerge, "texte": " ".join(morceaux)})
            position += colspan
        lignes.append({"entete": entete, "cellules": cellules})

    html = []
    for index, ligne in enumerate(lignes):
        cellules_html = []
        for cellule in ligne["cellules"]:
            if cellule["vmerge"] == "continue":
                continue
            rowspan = 1
            if cellule["vmerge"] == "restart":
                rowspan += _continuations(lignes, index + 1, cellule["position"])
            cellules_html.append(_cellule_html(
                cellule["texte"],
                balise="th" if ligne["entete"] else "td",
                colspan=cellule["colspan"], rowspan=rowspan,
            ))
        if cellules_html:
            html.append("<tr>" + "".join(cellules_html) + "</tr>")
    return "<table>\n" + "\n".join(html) + "\n</table>" if html else ""


def _continuations(lignes, depart, position):
    """Lignes suivantes qui prolongent la fusion verticale à cette position."""
    compte = 0
    for ligne in lignes[depart:]:
        prolonge = any(c["position"] == position and c["vmerge"] == "continue"
                       for c in ligne["cellules"])
        if not prolonge:
            break
        compte += 1
    return compte


def _proprietes_cellule(tc):
    """`(colspan, vmerge)` où `vmerge` vaut `None`, `"restart"` ou `"continue"`."""
    proprietes = tc.find(f"{_W}tcPr")
    if proprietes is None:
        return 1, None
    grille = proprietes.find(f"{_W}gridSpan")
    try:
        colspan = max(1, int((grille.get(f"{_W}val") if grille is not None else "1") or 1))
    except (TypeError, ValueError):
        colspan = 1
    fusion = proprietes.find(f"{_W}vMerge")
    if fusion is None:
        return colspan, None
    # `w:vMerge` sans attribut `val` signifie « continue » : c'est la valeur
    # par défaut de la norme, et l'oublier dédoublerait chaque cellule fusionnée.
    return colspan, "restart" if (fusion.get(f"{_W}val") or "continue") == "restart" else "continue"


def _est_ligne_dentete(tr):
    proprietes = tr.find(f"{_W}trPr")
    return proprietes is not None and proprietes.find(f"{_W}tblHeader") is not None


def _sections_docx(blocs, titres_n1):
    """Découpe les blocs en pages. Rend `[(intitule, corps)]`.

    Trois régimes, par ordre de fidélité :

    1. **des sauts de page explicites** — c'est la pagination voulue par
       l'auteur, et elle donne des numéros qui correspondent au document
       ouvert à l'écran ;
    2. **à défaut, les titres de niveau 1**, s'il y en a au moins deux. Un
       rapport multi-bâtiments en porte un par bâtiment, et c'est exactement
       le découpage que `splitting` saura exploiter. Le marqueur dit alors
       « section », pas « page » : un `.docx` n'a pas de pages avant d'être
       rendu, et inventer un numéro de page serait mentir sur l'endroit où
       l'utilisateur doit regarder ;
    3. **sinon une seule page**.
    """
    if any(saut for _, saut in blocs):
        return _decouper(blocs, lambda html, saut, precedent: precedent, intitule=None)
    if titres_n1 >= 2:
        return _decouper(
            blocs,
            lambda html, saut, precedent: html.startswith("<h2"),
            intitule="section",
        )
    corps = "\n".join(html for html, _ in blocs)
    return [(None, corps)] if corps.strip() else []


def _decouper(blocs, commence_une_page, *, intitule):
    """Regroupe les blocs en pages selon un prédicat de rupture."""
    pages = []
    courante = []
    rupture_precedente = False
    for html, saut in blocs:
        if commence_une_page(html, saut, rupture_precedente) and courante:
            pages.append(courante)
            courante = []
        courante.append(html)
        rupture_precedente = saut
    if courante:
        pages.append(courante)

    sections = []
    for bloc in pages:
        corps = "\n".join(bloc)
        titre = None
        if intitule:
            premier = bloc[0]
            if premier.startswith("<h2"):
                titre = f"{intitule} « {_sans_balises(premier)} »"
        sections.append((titre, corps))
    return sections


def _sans_balises(html):
    return html_lib.unescape(re.sub(r"<[^>]+>", "", html)).strip()
