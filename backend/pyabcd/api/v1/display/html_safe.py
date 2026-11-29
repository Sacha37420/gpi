"""
Contrôle du HTML d'un élément de template.

**Pourquoi ce contrôle existe.** Le contenu d'un élément `html` est injecté par
`this.sanitizer.bypassSecurityTrustHtml(content)` : Angular ne le nettoie pas,
c'est le sens de l'appel. Tant que seul un administrateur rédigeait ce HTML, le
risque se confondait avec son privilège — un administrateur qui veut nuire a
bien d'autres moyens. La situation change dès qu'un **agent** rédige ce
contenu : sa sortie dépend d'un énoncé, et un énoncé se fabrique. Un nom de
colonne venu d'un import Excel, repris dans un contenu généré, suffirait.

**Pourquoi une liste blanche et non une liste noire.** Une liste noire doit
prévoir chaque forme d'attaque ; une liste blanche n'a qu'à décrire ce dont une
fiche a besoin. Le template par défaut n'emploie que des `div`, des titres, de
l'emphase et des attributs `style` : la liste ci-dessous est déjà bien plus
large que l'usage réel.

**Ce qui est exclu, et pourquoi.** `<script>` est l'évidence, mais ce n'est pas
le cas dangereux : un `<script>` posé par `innerHTML` ne s'exécute pas. Ce qui
s'exécute, c'est `<img src=x onerror=...>` — d'où le refus de tout attribut
d'événement. Sont exclus de même `<iframe>`, `<object>`, `<embed>` et
`<svg>` (qui peut porter du script), `<style>` et `<link>` (qui s'appliquent à
toute la page et peuvent émettre une requête réseau par `@import`), et
`<form>` avec ses champs (qui peut poster ailleurs ce que la page affiche).

**Ce que ce module ne fait pas.** Il ne réécrit rien et ne nettoie rien : il
constate et refuse. Un contenu nettoyé en silence serait pire qu'un contenu
refusé, parce que l'auteur ne saurait pas ce qu'il a perdu.
"""

from html.parser import HTMLParser

#: Balises acceptées dans un contenu de template.
BALISES_AUTORISEES = frozenset({
    # structure
    "div", "span", "p", "br", "hr", "section", "article", "header", "footer",
    "h1", "h2", "h3", "h4", "h5", "h6",
    # texte
    "em", "strong", "b", "i", "u", "s", "small", "sub", "sup", "mark",
    "code", "pre", "blockquote", "q", "cite", "abbr", "time",
    # listes
    "ul", "ol", "li", "dl", "dt", "dd",
    # tableaux
    "table", "caption", "colgroup", "col", "thead", "tbody", "tfoot",
    "tr", "td", "th",
    # divers
    "img", "a", "details", "summary", "figure", "figcaption",
})

#: Attributs acceptés, en plus des préfixes `data-` et `aria-`.
ATTRIBUTS_AUTORISES = frozenset({
    "style", "class", "id", "title", "lang", "dir", "role",
    "alt", "src", "srcset", "loading", "width", "height",
    "href", "target", "rel", "download",
    "colspan", "rowspan", "headers", "scope", "span",
    "align", "valign", "border", "cellpadding", "cellspacing",
    "open", "datetime", "start", "reversed", "value", "type",
})

#: Préfixes d'attributs acceptés en bloc : ils ne portent aucun comportement.
PREFIXES_AUTORISES = ("data-", "aria-")

#: Schémas d'URL refusés dans `href`, `src` et apparentés. `data:` est refusé
#: en bloc plutôt qu'au cas par cas : `data:image/svg+xml` est une image pour
#: le navigateur mais un document pour qui l'ouvre dans un onglet.
SCHEMAS_REFUSES = ("javascript:", "vbscript:", "data:", "blob:", "file:")

#: Attributs dont la valeur est une URL.
ATTRIBUTS_URL = frozenset({"href", "src", "srcset", "download"})


def _normaliser_url(valeur):
    """Rend la valeur telle que le navigateur la lira pour trouver le schéma.

    Les navigateurs retirent espaces et caractères de contrôle avant d'analyser
    le schéma d'une URL : `java\\tscript:alert(1)` est donc exécutable. On
    applique le même retrait avant de comparer, sinon le contrôle se contourne
    avec une tabulation.
    """
    return "".join(c for c in valeur if not c.isspace() and ord(c) >= 0x20).lower()


class _Inspecteur(HTMLParser):
    """Parcourt le HTML et collecte ce qui n'est pas autorisé.

    On emploie le parseur de la bibliothèque standard plutôt qu'une expression
    régulière : il découpe correctement balises, attributs et valeurs citées,
    et il déséchappe les entités des valeurs d'attribut — si bien que
    `&#106;avascript:` arrive ici sous sa forme réelle.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problemes = []

    def handle_starttag(self, tag, attrs):
        if tag not in BALISES_AUTORISEES:
            self.problemes.append(f"balise « <{tag}> » non autorisée")
            # On inspecte quand même ses attributs : si la balise est refusée,
            # autant dire du même coup qu'elle portait un gestionnaire.

        for nom, valeur in attrs:
            nom = (nom or "").lower()
            valeur = valeur or ""

            if nom.startswith("on"):
                self.problemes.append(
                    f"attribut d'événement « {nom} » sur <{tag}> : "
                    "c'est la seule forme de HTML qui s'exécute réellement "
                    "lorsqu'elle est posée par innerHTML"
                )
                continue

            if nom.startswith(PREFIXES_AUTORISES):
                continue

            if nom not in ATTRIBUTS_AUTORISES:
                self.problemes.append(f"attribut « {nom} » non autorisé sur <{tag}>")
                continue

            normalisee = _normaliser_url(valeur)

            if nom in ATTRIBUTS_URL:
                for schema in SCHEMAS_REFUSES:
                    if normalisee.startswith(schema):
                        self.problemes.append(
                            f"« {nom} » de <{tag}> commence par « {schema} »"
                        )
                        break

            # Un `style` ne s'exécute plus dans les navigateurs actuels, mais
            # une URL de schéma refusé y reste une requête sortante.
            if nom == "style":
                for schema in SCHEMAS_REFUSES:
                    if schema in normalisee:
                        self.problemes.append(
                            f"« style » de <{tag}> contient « {schema} »"
                        )
                        break

    def error(self, message):  # pragma: no cover - API héritée, jamais appelée
        self.problemes.append(f"HTML illisible : {message}")


def verifier_html(contenu, chemin):
    """Renvoie la liste des refus que porte `contenu`, préfixés de `chemin`.

    Liste vide = acceptable. Ce sont des **erreurs** et non des
    avertissements : un gestionnaire d'événement dans un template n'est jamais
    une maladresse de mise en forme.
    """
    if not isinstance(contenu, str):
        return []

    inspecteur = _Inspecteur()
    try:
        inspecteur.feed(contenu)
        inspecteur.close()
    except Exception as erreur:  # noqa: BLE001 - un HTML quelconque ne doit rien casser
        return [f"{chemin} : HTML impossible à analyser ({erreur})"]

    return [f"{chemin} : {probleme}" for probleme in inspecteur.problemes]
