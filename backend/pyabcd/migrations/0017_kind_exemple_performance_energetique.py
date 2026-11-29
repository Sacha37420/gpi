"""Méthode de calcul **exemple** : « Exemple Performance énergétique ».

Méthode de démonstration, non issue d'une méthodologie réelle. Le format des
tables et l'écriture des formules sont décrits dans l'en-tête de
`0016_kind_exemple_administrative.py`.

Méthode
=======

1. Valeurs retenues (``sheet_Validation``) : une consommation vide vaut 0, un
   facteur d'émission du réseau de chaleur vide prend la valeur par défaut de
   ``sheet_Data!E3``.
2. Consommation d'énergie primaire = Σ consommation × coefficient (ligne 2 de
   ``sheet_Data``) ; émissions = Σ consommation × facteur d'émission (ligne 3).
3. Rapportées à la surface de plancher, elles donnent deux indicateurs
   numériques, puis deux cotations 1 → 4 par comparaison aux seuils des
   lignes 5 et 6 de ``sheet_Data``. Sans surface ou sans aucune consommation,
   la méthode rend -1 (non évaluable).

Les coefficients et seuils sont **indicatifs** (ordre de grandeur DPE) : ils
illustrent la mécanique, ils ne valent pas référence réglementaire.
"""
import json

from django.db import migrations

KIND_NAME = 'Exemple Performance énergétique'


# ---------------------------------------------------------------------------
# Écriture des formules (cf. 0016)
# ---------------------------------------------------------------------------
def F(fonction, *arguments):
    return {"function": fonction, "arguments": list(arguments)}


def SI(condition, alors, sinon):
    return F("IF", condition, alors, sinon)


def EGAL(a, b):
    return F("=", a, b)


VIDE = '""'


def formule(arbre):
    return json.dumps(arbre, ensure_ascii=False)


def nombre(valeur):
    return json.dumps(str(valeur))


def aide(indicateur, question, explication):
    return (f"<ul><li>{indicateur}<div class='encadre'><strong>{question}</strong> <br>"
            f"<i>{explication}</i></div></li></ul>")


def classe(valeur, seuil1, seuil2, seuil3):
    """1 si valeur <= seuil1, 2 si <= seuil2, 3 si <= seuil3, 4 sinon."""
    return SI(F("<=", valeur, seuil1), "1",
              SI(F("<=", valeur, seuil2), "2",
                 SI(F("<=", valeur, seuil3), "3", "4")))


EP = "COTATION Consommation d'énergie primaire"
GES = "COTATION Émissions de gaz à effet de serre"

# Énergies : colonne de saisie, nom, colonne dans sheet_Data
ENERGIES = [
    ('E', "Consommation annuelle d'électricité (kWh)", 'B'),
    ('F', "Consommation annuelle de gaz naturel (kWh PCI)", 'C'),
    ('G', "Consommation annuelle de fioul (kWh PCI)", 'D'),
    ('H', "Consommation annuelle du réseau de chaleur (kWh)", 'E'),
]
FACTEUR_RESEAU = "Facteur d'émission du réseau de chaleur (kgCO2e/kWh)"


def _ep_total():
    return F("+", *[F("*", f"sheet_Validation!{c}2", f"sheet_Data!{d}2") for c, _n, d in ENERGIES])


def _ges_total():
    termes = [F("*", f"sheet_Validation!{c}2", f"sheet_Data!{d}3") for c, _n, d in ENERGIES[:-1]]
    termes.append(F("*", "sheet_Validation!H2", "sheet_Validation!I2"))  # réseau : facteur saisi
    return F("+", *termes)


EVALUABLE = F("AND", EGAL("sheet_hidden!C2", "1"), EGAL("sheet_hidden!D2", "1"))

DONNEES = {
    'inputs': [
        ('sheet_Inputs!A2', 'Id Site', 'str', None, ''),
        ('sheet_Inputs!B2', 'Id Batiment', 'str', None, ''),
        ('sheet_Inputs!C2', 'Id Section', 'str', None, ''),
        ('sheet_Inputs!D2', 'Surface (SDP en m²)', 'float',
         aide(EP, "Quelle est la surface de plancher ?",
              "Surface de plancher (SDP) en m². Sans surface, les indicateurs ne sont pas évaluables."), ''),
    ] + [
        (f'sheet_Inputs!{c}2', nom, 'float',
         aide(EP, f"{nom} ?", "Consommation en énergie finale sur douze mois, relevée sur les factures. "
                              "Laisser vide (= 0) si le bâtiment n'utilise pas cette énergie."), '')
        for c, nom, _d in ENERGIES
    ] + [
        ('sheet_Inputs!I2', FACTEUR_RESEAU, 'float',
         aide(GES, "Quel est le contenu CO2 du réseau de chaleur ?",
              "Valeur publiée pour le réseau qui dessert le bâtiment. Si le champ est vide, "
              "une valeur moyenne par défaut est retenue."), ''),
    ],
    'indicators': [
        ('sheet_Indicators!A2', "Consommation d'énergie primaire (kWhEP/m².an)",
         formule(SI(EVALUABLE, F("/", "sheet_hidden!A2", "sheet_Validation!D2"), "-1")),
         json.dumps([110, 180, 250]), 'direct', json.dumps(["Énergie", "Consommation"])),
        ('sheet_Indicators!B2', EP,
         formule(SI(EVALUABLE, classe("sheet_Indicators!A2", "sheet_Data!B5", "sheet_Data!C5", "sheet_Data!D5"), "-1")),
         json.dumps([1.5, 2.5, 3.5]), 'direct', json.dumps(["Énergie", "Consommation"])),
        ('sheet_Indicators!C2', "Émissions de gaz à effet de serre (kgCO2e/m².an)",
         formule(SI(EVALUABLE, F("/", "sheet_hidden!B2", "sheet_Validation!D2"), "-1")),
         json.dumps([11, 30, 50]), 'direct', json.dumps(["Énergie", "Carbone"])),
        ('sheet_Indicators!D2', GES,
         formule(SI(EVALUABLE, classe("sheet_Indicators!C2", "sheet_Data!B6", "sheet_Data!C6", "sheet_Data!D6"), "-1")),
         json.dumps([1.5, 2.5, 3.5]), 'direct', json.dumps(["Énergie", "Carbone"])),
    ],
    'datas': [
        # --- Constantes : coefficients d'énergie primaire (ligne 2) ---
        ('sheet_Data!B2', nombre(1.9)),    # électricité
        ('sheet_Data!C2', nombre(1)),      # gaz naturel
        ('sheet_Data!D2', nombre(1)),      # fioul
        ('sheet_Data!E2', nombre(1)),      # réseau de chaleur
        # --- Facteurs d'émission en kgCO2e/kWh (ligne 3) ---
        ('sheet_Data!B3', nombre(0.079)),
        ('sheet_Data!C3', nombre(0.227)),
        ('sheet_Data!D3', nombre(0.324)),
        ('sheet_Data!E3', nombre(0.15)),   # défaut du réseau de chaleur
        # --- Seuils des cotations (lignes 5 et 6) ---
        ('sheet_Data!B5', nombre(110)),
        ('sheet_Data!C5', nombre(180)),
        ('sheet_Data!D5', nombre(250)),
        ('sheet_Data!B6', nombre(11)),
        ('sheet_Data!C6', nombre(30)),
        ('sheet_Data!D6', nombre(50)),
        # --- Valeurs retenues (écrites dans <groupe>default) ---
        ('sheet_Validation!D2', formule(SI(EGAL("sheet_Inputs!D2", VIDE), "0", "sheet_Inputs!D2"))),
    ] + [
        (f'sheet_Validation!{c}2', formule(SI(EGAL(f"sheet_Inputs!{c}2", VIDE), "0", f"sheet_Inputs!{c}2")))
        for c, _n, _d in ENERGIES
    ] + [
        ('sheet_Validation!I2', formule(SI(EGAL("sheet_Inputs!I2", VIDE), "sheet_Data!E3", "sheet_Inputs!I2"))),
        # --- Calculs intermédiaires ---
        ('sheet_hidden!A2', formule(_ep_total())),
        ('sheet_hidden!B2', formule(_ges_total())),
        ('sheet_hidden!C2', formule(SI(F(">", "sheet_Validation!D2", "0"), "1", "0"))),
        ('sheet_hidden!D2', formule(SI(F(">", "sheet_hidden!A2", "0"), "1", "0"))),
    ],
    'metadatas': [
        ('sheet_Data', 2, 1, 'Électricité'),
        ('sheet_Data', 3, 1, 'Gaz naturel'),
        ('sheet_Data', 4, 1, 'Fioul'),
        ('sheet_Data', 5, 1, 'Réseau de chaleur'),
        ('sheet_Data', 1, 2, "Coefficient d'énergie primaire"),
        ('sheet_Data', 1, 3, "Facteur d'émission (kgCO2e/kWh)"),
        ('sheet_Data', 2, 4, 'Seuil classe 1'),
        ('sheet_Data', 3, 4, 'Seuil classe 2'),
        ('sheet_Data', 4, 4, 'Seuil classe 3'),
        ('sheet_Data', 1, 5, 'Seuils énergie primaire (kWhEP/m².an)'),
        ('sheet_Data', 1, 6, 'Seuils émissions (kgCO2e/m².an)'),
        ('sheet_Validation', 4, 1, 'Surface (SDP en m²)'),
    ] + [
        ('sheet_Validation', ord(c) - 64, 1, nom) for c, nom, _d in ENERGIES
    ] + [
        ('sheet_Validation', 9, 1, FACTEUR_RESEAU),
        ('sheet_hidden', 1, 1, "Consommation totale d'énergie primaire (kWhEP/an)"),
        ('sheet_hidden', 2, 1, 'Émissions totales (kgCO2e/an)'),
        ('sheet_hidden', 3, 1, 'Surface renseignée'),
        ('sheet_hidden', 4, 1, 'Consommations renseignées'),
    ],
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
        ("pyabcd", '0016_kind_exemple_administrative'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
