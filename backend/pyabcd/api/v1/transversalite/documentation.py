"""La documentation des noms réservés, tirée du catalogue — jamais tenue à la main.

Module **pur**. Deux sorties, une source :

- `description()` : ce que rend `v1/transversalitecatalogueget`, et donc ce
  qu'affichent le panneau « Noms réservés » de la page d'import des méthodes
  et les pages d'aide des deux modules. Aucun nom n'est recopié en TypeScript
  (risque R14) ;
- `fiche_markdown()` : la fiche `.doc/documentation_utilisateur/inputs_transversaux/README.md`,
  régénérée par `scripts/generer_fiche_noms_reserves.py`. Un test échoue si la
  fiche enregistrée n'est plus celle que le catalogue produit.
"""

from . import agregation as ag
from . import catalogue as cat

#: Comment chaque règle se lit, à l'échelle du site.
LIBELLE_REGLE = {
    ag.SOMME: "somme des bâtiments",
    ag.MAXIMUM: "le plus élevé des bâtiments",
    ag.MINIMUM: "le plus bas des bâtiments",
    ag.MOYENNE: "recalculée sur les mesures élémentaires (jamais la moyenne des moyennes)",
    ag.RATIO_DE_SOMMES: "ratio des sommes (pas de colonne de site)",
    ag.PIRE_CAS_TEXTUEL: "« Oui » dès qu'un bâtiment l'est",
    ag.IDENTIQUE: "identique sur tout le site, sinon vide",
    ag.MIN_TEXTE: "la plus ancienne",
    ag.MAX_TEXTE: "la plus récente",
    None: "posée par la projection",
}

#: Les trois pièges que toute documentation des noms réservés doit dire.
PIEGES = (
    ("Vide ne veut pas dire zéro",
     "Un bâtiment sans calcul laisse ces champs vides, et une somme Excel lit un champ vide comme "
     "0 : sans précaution, il paraîtrait parfait. Testez la colonne de couverture indiquée avant "
     "d'utiliser une valeur, par exemple SI(« BT Bâtiments calculés » > 0 ; … ; \"\")."),
    ("Une somme sur les sections compte le bâtiment plusieurs fois",
     "Une ligne du parc est une section : un bâtiment de trois sections porte sa valeur trois "
     "fois. Pour compter chaque bâtiment une fois, filtrez sur « BT Ligne porteuse du bâtiment "
     "(oui/non) » = Oui, ou sur la ligne porteuse du site pour les colonnes « du site »."),
    ("Un résultat périmé reste affiché mais ne compte pas",
     "Si l'étude a changé depuis son calcul, ses valeurs restent visibles avec « BT Résultat "
     "périmé (oui/non) » = Oui, mais « BT Bâtiments calculés » vaut 0 : une formule qui teste la "
     "couverture l'écarte d'elle-même."),
)


def _entree(entree, par_cle):
    couverture = par_cle.get(entree.couverture) if entree.couverture else None
    return {
        'nom': entree.nom,
        'colonne': entree.colonne,
        'unite': entree.unite,
        'type': entree.type_input,
        'echelle': entree.echelle,
        'echelle_libelle': cat.LIBELLE_ECHELLE[entree.echelle],
        'regle': entree.regle,
        'regle_libelle': LIBELLE_REGLE.get(entree.regle, entree.regle),
        'couverture': couverture.nom if couverture else None,
        'aide': entree.aide,
    }


def description(catalogue=None):
    """Le catalogue, rangé par module, prêt à afficher."""
    entrees = catalogue if catalogue is not None else cat.CATALOGUE
    par_cle = cat.par_cle(entrees)
    return {
        'prefixes': list(cat.PREFIXES_RESERVES),
        'pieges': [{'titre': titre, 'texte': texte} for titre, texte in PIEGES],
        'sources': [
            {
                'source': source,
                'libelle': libelle,
                'entrees': [_entree(e, par_cle) for e in cat.par_source(source, entrees)],
            }
            for source, libelle in cat.LIBELLE_SOURCE.items()
        ],
    }


def _cellule(texte):
    return (texte or '').replace('|', '\\|')


def fiche_markdown(catalogue=None):
    """La fiche `inputs_transversaux/README.md`."""
    doc = description(catalogue)
    lignes = [
        "# Noms réservés : réutiliser le Bilan thermique et les Performances réelles",
        "",
        "Fiche **générée depuis le catalogue** (`backend/pyabcd/api/v1/transversalite/catalogue.py`) "
        "par `backend/pyabcd/scripts/generer_fiche_noms_reserves.py`. Ne pas la modifier à la main.",
        "",
        "Ces noms désignent des valeurs **produites** par les modules Bilan thermique et Performances "
        "réelles, et recopiées automatiquement dans le parc. Dans une méthode de calcul Excel :",
        "",
        "- on peut les **lire** : déclarez-les comme données d'entrée, avec leur nom exact (unité "
        "comprise) — le type et l'aide sont imposés par le catalogue ;",
        "- on ne peut **jamais** les produire, ni comme indicateur ni comme valeur par défaut : "
        "l'import du classeur le refuse ;",
        f"- tout nom commençant par {' ou '.join(f'« {p} »' for p in doc['prefixes'])} doit être "
        "l'un de ceux-ci : sinon c'est une faute de frappe, et l'import la refuse avec les noms les "
        "plus proches ;",
        "- ils ne se saisissent pas : formulaires, imports de parc et enrichissements les refusent ou "
        "les ignorent.",
        "",
        "Une valeur « du bâtiment » est recopiée à l'identique sur chacune de ses sections ; une "
        "valeur « du site » est l'agrégat de ses bâtiments, recopié sur chacune de ses lignes.",
        "",
        "## Trois pièges",
        "",
    ]
    for piege in doc['pieges']:
        lignes += [f"**{piege['titre']}.** {piege['texte']}", ""]
    for source in doc['sources']:
        lignes += [
            f"## {source['libelle']} — {len(source['entrees'])} noms",
            "",
            "| Nom | Unité | Type | Échelle | Au site | À tester avant usage |",
            "|-----|-------|------|---------|---------|----------------------|",
        ]
        for e in source['entrees']:
            au_site = e['regle_libelle'] if e['echelle'] == cat.ECHELLE_SITE else "—"
            lignes.append(
                f"| {_cellule(e['nom'])} | {_cellule(e['unite']) or '—'} | {e['type']} "
                f"| {e['echelle_libelle']} | {_cellule(au_site)} | {_cellule(e['couverture']) or '—'} |"
            )
        lignes.append("")
    return "\n".join(lignes)
