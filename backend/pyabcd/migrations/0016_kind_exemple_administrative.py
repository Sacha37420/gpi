"""Méthode de calcul **exemple** : « Evaluation Administrative ».

Les méthodes de calcul réelles ne sont pas publiées dans ce dépôt. Les
migrations `0016` à `0019` amorcent à leur place quatre méthodes *exemples*,
volontairement simples, qui montrent comment une méthode s'écrit pour être
calculée par les deux moteurs de l'application — le compilateur SQL
(`api/v1/Excel/sql_compiler`) et le moteur Python (`ExcelCalculator`).

Celle-ci porte le nom « Evaluation Administrative », que
`api/v1/documents/fields.py` (`KIND_ADMIN_NAMES`) reconnaît comme méthode
administrative : c'est elle qui fournit les champs identifiants d'un bâtiment.

Comment une méthode est rangée en base
======================================

Un « kind » (`pyabcd.kind`) possède quatre tables filles, toutes liées par
`kind_id`. Chaque cellule y est désignée par son nom Excel simplifié,
``<feuille>!<colonne><ligne>`` (``sheet_Inputs!D2``) :

``inputs``      les champs saisis, un par colonne de ``sheet_Inputs`` (ligne 2).
                ``name`` devient, après `simplify()`, le nom de la colonne dans
                la table ``<groupe>inputs`` : deux méthodes qui déclarent le
                même ``name`` partagent la même saisie. ``type`` vaut ``str``,
                ``float`` ou une liste fermée (valeurs séparées par ``\\`` ou
                par ``/``). ``help`` est du HTML affiché dans le formulaire.
``datas``       toutes les autres cellules : constantes et calculs
                intermédiaires. Une cellule d'une feuille ``sheet_Defaults`` /
                ``sheet_Validation`` dont l'adresse correspond à un input
                (même colonne, même ligne) est **écrite** dans la table
                ``<groupe>default`` : c'est la « valeur retenue » de cet input.
``indicators``  les résultats, écrits dans ``<groupe>indicators`` sous
                ``simplify(name)``. ``seuils`` (liste JSON de 3 bornes), ``sens``
                (``direct`` : 1 = vert … 4 = rouge, ``indirect`` : l'inverse) et
                ``titres`` (liste JSON, hiérarchie d'affichage) sont optionnels.
``metadatas``   les libellés : la valeur de la cellule située **au-dessus**
                d'une donnée (ligne 1) sert de nom lisible à cette donnée
                (`formula_tree_builder.resolve_data_name`). ``col`` est numérique
                (A = 1).

Comment une formule s'écrit
===========================

``calculation`` est un texte JSON. Une formule est un arbre
``{"function": NOM, "arguments": [...]}`` ; chaque argument est soit un autre
arbre, soit une **chaîne** : référence de cellule (``"sheet_Inputs!D2"``),
plage (``"sheet_hidden!D2:H2"``, admise par SUM / VLOOKUP) ou littéral
(``"4"``, ``"Oui"``). Les nombres s'écrivent eux aussi en chaîne.

Fonctions communes aux deux moteurs : ``+`` ``-`` ``*`` ``/`` ``SUM`` ``NEG``
``MIN`` ``MAX`` ``INT`` ``ABS`` ``POWER`` ``=`` ``<`` ``<=`` ``>`` ``>=`` ``AND``
``IF`` ``&`` ``VLOOKUP``.

Conventions à respecter :

* une saisie vide vaut la chaîne vide ; on la teste par ``=`` contre le
  littéral ``'""'`` (deux guillemets), comme l'écrit l'import Excel ;
* une cellule constante est un JSON de chaîne : ``'"0.05"'`` pour un nombre,
  ``'"\\"Site inconnu\\""'`` (doublement encodé) pour un texte ;
* ``IF`` n'évalue que la branche retenue : on protège toujours une division
  ou un VLOOKUP par un ``IF`` sur la donnée manquante ;
* une cotation vaut 1 (bon) à 4 (mauvais) ; ``-1`` signale « non évaluable ».

Les helpers ``F``/``SI``/... ci-dessous ne font que construire ces arbres ; le
texte stocké en base est exactement celui que produirait l'import du classeur.

Méthode
=======

Cinq champs descriptifs (nom, usage, commune, année, surface) sont comptés
comme renseignés ou non. La cotation de complétude vaut
``4 - 3 × (renseignés / 5)`` : 1 si tout est rempli, 4 si rien ne l'est.
Les valeurs retenues remplacent une saisie vide par « … inconnu(e) » ou -1.

Idempotente : rejouée, elle réutilise le kind du même nom et remplace ses
lignes filles. Marche arrière : le kind et ses lignes filles sont supprimés ;
les données de bâtiments (tables ``bat<groupe>…``) ne sont pas touchées.
"""
import json

from django.db import migrations

KIND_NAME = 'Evaluation Administrative'


# ---------------------------------------------------------------------------
# Écriture des formules
# ---------------------------------------------------------------------------
def F(fonction, *arguments):
    return {"function": fonction, "arguments": list(arguments)}


def SI(condition, alors, sinon):
    return F("IF", condition, alors, sinon)


def EGAL(a, b):
    return F("=", a, b)


VIDE = '""'  # littéral « chaîne vide », tel que l'écrit l'import Excel


def formule(arbre):
    return json.dumps(arbre, ensure_ascii=False)


def nombre(valeur):
    return json.dumps(str(valeur))


def texte(valeur):
    return json.dumps(json.dumps(valeur, ensure_ascii=False), ensure_ascii=False)


def aide(question, explication):
    return (f"<ul><li>COTATION Complétude des données administratives"
            f"<div class='encadre'><strong>{question}</strong> <br>"
            f"<i>{explication}</i></div></li></ul>")


USAGES = '\\'.join([
    "Bureau", "Enseignement premier degré", "Enseignement second degré",
    "Crèche", "Salle de sport", "Salle polyvalente", "Bibliothèque",
    "Logement collectif", "Restauration", "Locaux techniques", "Autre",
])

# colonne, nom de l'input, type, aide, valeur retenue si vide, comptée dans la complétude
CHAMPS = [
    ('A', 'Id Site', 'str', aide("Identifiant du site", "Identifiant unique du site dans le patrimoine."), texte("Site inconnu"), False),
    ('B', 'Id Batiment', 'str', aide("Identifiant du bâtiment", "Identifiant unique du bâtiment sur le site."), texte("Bâtiment inconnu"), False),
    ('C', 'Id Section', 'str', aide("Identifiant de la section", "Portion de bâtiment évaluée séparément ; laisser vide sinon."), texte("Section inconnue"), False),
    ('D', 'Nom établissement', 'str', aide("Quel est le nom d'usage du bâtiment ?", "Nom affiché sur la carte et dans les fiches."), texte("Nom inconnu"), True),
    ('E', 'Usage', USAGES, aide("Quel est l'usage principal ?", "Usage occupant la plus grande surface."), texte("Usage inconnu"), True),
    ('F', 'Commune', 'str', aide("Dans quelle commune se trouve le bâtiment ?", "Nom ou code INSEE de la commune."), texte("Commune inconnue"), True),
    ('G', 'Année de construction', 'float', aide("Quelle est l'année de construction ?", "Année sur quatre chiffres ; une estimation à la décennie suffit."), nombre(-1), True),
    ('H', 'Surface (SDP en m²)', 'float', aide("Quelle est la surface de plancher ?", "Surface de plancher (SDP) en m²."), nombre(-1), True),
]

COMPTES = [c for c, *_, compte in CHAMPS if compte]

DONNEES = {
    'inputs': [
        (f'sheet_Inputs!{c}2', nom, typ, hlp, '') for c, nom, typ, hlp, _d, _c in CHAMPS
    ],
    'indicators': [
        ('sheet_indicators!A2', 'COTATION Complétude des données administratives',
         formule(F("-", "4", F("*", "3", F("/", F("SUM", f"sheet_hidden!{COMPTES[0]}2:{COMPTES[-1]}2"), str(len(COMPTES)))))),
         json.dumps([1.5, 2.5, 3.5]), 'direct', json.dumps(["Administratif"])),
        ('sheet_indicators!B2', 'Taux de complétude administrative (%)',
         formule(F("*", "100", F("/", F("SUM", f"sheet_hidden!{COMPTES[0]}2:{COMPTES[-1]}2"), str(len(COMPTES))))),
         json.dumps([25, 50, 75]), 'indirect', json.dumps(["Administratif"])),
    ],
    'datas': (
        # Valeurs par défaut (constantes)
        [(f'sheet_data!{c}2', defaut) for c, _n, _t, _h, defaut, _c in CHAMPS]
        # Valeurs retenues : la saisie, ou la valeur par défaut si elle est vide
        + [(f'sheet_Defaults!{c}2',
            formule(SI(EGAL(f"sheet_Inputs!{c}2", VIDE), f"sheet_data!{c}2", f"sheet_Inputs!{c}2")))
           for c, *_ in CHAMPS]
        # Indicateurs de saisie : 1 si renseigné, 0 sinon
        + [(f'sheet_hidden!{c}2', formule(SI(EGAL(f"sheet_Inputs!{c}2", VIDE), "0", "1")))
           for c in COMPTES]
    ),
    'metadatas': (
        [('sheet_data', i, 1, nom) for i, (_c, nom, *_r) in enumerate(CHAMPS, start=1)]
        + [('sheet_Defaults', i, 1, nom) for i, (_c, nom, *_r) in enumerate(CHAMPS, start=1)]
        + [('sheet_hidden', i, 1, f"{nom} renseigné")
           for i, (_c, nom, *_r, compte) in enumerate(CHAMPS, start=1) if compte]
    ),
}

COLONNES = {
    'inputs': ('excel_simple_name', 'name', 'type', 'help', 'possible_values'),
    'indicators': ('excel_simple_name', 'name', 'calculation', 'seuils', 'sens', 'titres'),
    'datas': ('excel_simple_name', 'calculation'),
    'metadatas': ('sheet', 'col', 'row', 'value'),
}

ORDRE = ('inputs', 'indicators', 'datas', 'metadatas')


# ---------------------------------------------------------------------------
# Amorçage (identique pour toutes les méthodes)
# ---------------------------------------------------------------------------
def _kind_id(cursor):
    """Identifiant du kind, créé si besoin — par le NOM, seule clé stable d'un
    environnement à l'autre."""
    cursor.execute("SELECT id FROM pyabcd.kind WHERE name = %s", [KIND_NAME])
    ligne = cursor.fetchone()
    if ligne:
        return ligne[0]
    cursor.execute("INSERT INTO pyabcd.kind (name) VALUES (%s) RETURNING id", [KIND_NAME])
    return cursor.fetchone()[0]


def seed(apps, schema_editor):
    # `pyabcd.*` et `RETURNING` sont propres à PostgreSQL : sur tout autre
    # moteur on ne fait rien plutôt que d'échouer (même garde que 0001).
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        kind_id = _kind_id(cursor)
        for table in ORDRE:
            # Remplacement et non ajout : sans ce DELETE, rejouer doublerait
            # les lignes — rien ne les dédoublonnerait, faute de contrainte.
            cursor.execute(f"DELETE FROM pyabcd.{table} WHERE kind_id = %s", [kind_id])
            lignes = DONNEES[table]
            if not lignes:
                continue
            colonnes = COLONNES[table]
            trous = ", ".join(["%s"] * (len(colonnes) + 1))
            cursor.executemany(
                f"INSERT INTO pyabcd.{table} (kind_id, {', '.join(colonnes)}) "
                f"VALUES ({trous})",
                [(kind_id, *ligne) for ligne in lignes],
            )


def unseed(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT id FROM pyabcd.kind WHERE name = %s", [KIND_NAME])
        ligne = cursor.fetchone()
        if not ligne:
            return
        kind_id = ligne[0]
        for table in ORDRE:
            cursor.execute(f"DELETE FROM pyabcd.{table} WHERE kind_id = %s", [kind_id])
        cursor.execute("DELETE FROM pyabcd.kind WHERE id = %s", [kind_id])


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", '0015_thermal_protections_saisies'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
