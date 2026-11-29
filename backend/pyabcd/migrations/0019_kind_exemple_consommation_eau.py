"""Méthode de calcul **exemple** : « Exemple Consommation d'eau ».

Méthode de démonstration, non issue d'une méthodologie réelle. Le format des
tables et l'écriture des formules sont décrits dans l'en-tête de
`0016_kind_exemple_administrative.py`.

Méthode
=======

1. Valeurs retenues : occupants et consommation vides valent 0 ; un nombre de
   jours d'occupation vide prend la valeur par défaut ``sheet_Data!A2``
   (220 jours, ordre de grandeur d'un bâtiment tertiaire public). Cette valeur
   retenue est écrite dans ``<groupe>default`` : l'utilisateur voit ce qui a
   été supposé à sa place.
2. Ratio = consommation (m³) × 1000 / (occupants × jours), en litres par
   occupant et par jour d'occupation ; -1 si une donnée manque.
3. Cotation 1 → 4 par comparaison aux seuils de la ligne 5 de ``sheet_Data``.
4. La cotation « Gestion de l'eau » gagne un cran (sans descendre sous 1) si
   les eaux de pluie sont récupérées.
"""
import json

from django.db import migrations

KIND_NAME = "Exemple Consommation d'eau"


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


def LIT(valeur):
    """Littéral texte dans une formule : entre guillemets, comme l'écrit l'import Excel."""
    return json.dumps(valeur, ensure_ascii=False)


def formule(arbre):
    return json.dumps(arbre, ensure_ascii=False)


def nombre(valeur):
    return json.dumps(str(valeur))


def aide(indicateur, question, explication):
    return (f"<ul><li>{indicateur}<div class='encadre'><strong>{question}</strong> <br>"
            f"<i>{explication}</i></div></li></ul>")


COT = "COTATION Consommation d'eau"
GESTION = "COTATION Gestion de l'eau"
TITRES = json.dumps(["Eau"])

RATIO = "sheet_Outputs!A2"
COMPLET = EGAL("sheet_hidden!A2", "1")

DONNEES = {
    'inputs': [
        ('sheet_Inputs!A2', 'Id Site', 'str', None, ''),
        ('sheet_Inputs!B2', 'Id Batiment', 'str', None, ''),
        ('sheet_Inputs!C2', 'Id Section', 'str', None, ''),
        ('sheet_Inputs!D2', "Nombre d'occupants", 'float',
         aide(COT, "Combien de personnes occupent le bâtiment ?", "Effectif moyen présent un jour ouvré (agents et usagers)."), ''),
        ('sheet_Inputs!E2', "Consommation d'eau annuelle (m³)", 'float',
         aide(COT, "Quelle est la consommation d'eau sur douze mois ?", "Volume relevé au compteur ou sur les factures, en m³."), ''),
        ('sheet_Inputs!F2', "Nombre de jours d'occupation par an", 'float',
         aide(COT, "Combien de jours par an le bâtiment est-il occupé ?", "Si le champ est vide, 220 jours sont retenus."), ''),
        ('sheet_Inputs!G2', 'Récupération des eaux de pluie', 'Oui/Non',
         aide(GESTION, "Les eaux de pluie sont-elles récupérées ?", "Cuve alimentant l'arrosage ou les sanitaires."), ''),
    ],
    'indicators': [
        ('sheet_Outputs!A2', "Consommation d'eau par occupant (L/occupant/jour)",
         formule(SI(COMPLET,
                    F("/", F("*", "sheet_Validation!E2", "1000"), F("*", "sheet_Validation!D2", "sheet_Validation!F2")),
                    "-1")),
         json.dumps([10, 20, 40]), 'direct', TITRES),
        ('sheet_Outputs!B2', COT,
         formule(SI(COMPLET,
                    SI(F("<=", RATIO, "sheet_Data!B5"), "1",
                       SI(F("<=", RATIO, "sheet_Data!C5"), "2",
                          SI(F("<=", RATIO, "sheet_Data!D5"), "3", "4"))),
                    "-1")),
         json.dumps([1.5, 2.5, 3.5]), 'direct', TITRES),
        ('sheet_Outputs!C2', GESTION,
         formule(SI(EGAL("sheet_Outputs!B2", "-1"), "-1",
                    SI(EGAL("sheet_Inputs!G2", LIT("Oui")), F("MAX", "1", F("-", "sheet_Outputs!B2", "1")), "sheet_Outputs!B2"))),
         json.dumps([1.5, 2.5, 3.5]), 'direct', TITRES),
    ],
    'datas': [
        # --- Constantes ---
        ('sheet_Data!A2', nombre(220)),   # jours d'occupation par défaut
        ('sheet_Data!B5', nombre(10)),    # seuils en L/occupant/jour
        ('sheet_Data!C5', nombre(20)),
        ('sheet_Data!D5', nombre(40)),
        # --- Valeurs retenues (écrites dans <groupe>default) ---
        ('sheet_Validation!D2', formule(SI(EGAL("sheet_Inputs!D2", VIDE), "0", "sheet_Inputs!D2"))),
        ('sheet_Validation!E2', formule(SI(EGAL("sheet_Inputs!E2", VIDE), "0", "sheet_Inputs!E2"))),
        ('sheet_Validation!F2', formule(SI(EGAL("sheet_Inputs!F2", VIDE), "sheet_Data!A2", "sheet_Inputs!F2"))),
        # --- Calcul intermédiaire : 1 si toutes les données utiles sont > 0 ---
        ('sheet_hidden!A2', formule(SI(F("AND",
                                         F(">", "sheet_Validation!D2", "0"),
                                         F(">", "sheet_Validation!E2", "0"),
                                         F(">", "sheet_Validation!F2", "0")), "1", "0"))),
    ],
    'metadatas': [
        ('sheet_Data', 1, 1, "Jours d'occupation par défaut"),
        ('sheet_Data', 2, 4, 'Seuil classe 1'),
        ('sheet_Data', 3, 4, 'Seuil classe 2'),
        ('sheet_Data', 4, 4, 'Seuil classe 3'),
        ('sheet_Data', 1, 5, 'Seuils (L/occupant/jour)'),
        ('sheet_Validation', 4, 1, "Nombre d'occupants"),
        ('sheet_Validation', 5, 1, "Consommation d'eau annuelle (m³)"),
        ('sheet_Validation', 6, 1, "Nombre de jours d'occupation par an"),
        ('sheet_hidden', 1, 1, 'Données suffisantes'),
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
        ("pyabcd", '0018_kind_exemple_confort_ete'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
