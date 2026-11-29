"""Méthode de calcul **exemple** : « Exemple Confort d'été ».

Méthode de démonstration, non issue d'une méthodologie réelle. Le format des
tables et l'écriture des formules sont décrits dans l'en-tête de
`0016_kind_exemple_administrative.py`.

Méthode
=======

Cinq caractéristiques du bâti reçoivent chacune une cotation de 1 (favorable)
à 4 (défavorable) :

* taux de vitrage et inertie : lus dans une **table de correspondance** de
  ``sheet_Data`` par ``VLOOKUP`` (plages de cellules constantes, comme
  l'exige le compilateur SQL) ;
* protections solaires, ventilation nocturne, toiture : un simple ``IF``.

Une réponse absente est cotée comme le cas le plus défavorable : on protège
donc chaque ``VLOOKUP`` par un ``IF`` sur la saisie vide (un ``VLOOKUP`` sans
correspondance échoue). La cotation finale est la moyenne des cinq, arrondie
à l'entier le plus proche par ``INT(moyenne + 0,5)``.
"""
import json

from django.db import migrations

KIND_NAME = "Exemple Confort d'été"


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


def texte(valeur):
    return json.dumps(json.dumps(valeur, ensure_ascii=False), ensure_ascii=False)


def aide(indicateur, question, explication):
    return (f"<ul><li>COTATION Confort d'été<ul><li>{indicateur}<div class='encadre'>"
            f"<strong>{question}</strong> <br><i>{explication}</i></div></li></ul></li></ul>")


VITRAGES = [("0 à 15%", 1), ("15 à 33%", 2), ("33 à 66%", 3), ("66 à 100%", 4)]
INERTIES = [("Lourde", 1), ("Moyenne", 2), ("Légère", 4)]

TITRES_DETAIL = json.dumps(["Confort d'été", "Sensibilité du bâti"])
SEUILS = json.dumps([1.5, 2.5, 3.5])

DONNEES = {
    'inputs': [
        ('sheet_Inputs!A2', 'Id Site', 'str', None, ''),
        ('sheet_Inputs!B2', 'Id Batiment', 'str', None, ''),
        ('sheet_Inputs!C2', 'Id Section', 'str', None, ''),
        ('sheet_Inputs!D2', 'Taux de vitrage des façades exposées', '/'.join(v for v, _ in VITRAGES),
         aide("COTATION Vitrage", "Quelle part des façades sud et ouest est vitrée ?",
              "Rapport surface vitrée / surface de façade. Si le champ est vide, le cas le plus défavorable est retenu."), ''),
        ('sheet_Inputs!E2', 'Protections solaires extérieures', 'Oui/Non',
         aide("COTATION Protections solaires", "Les baies exposées ont-elles une protection extérieure ?",
              "Volets, brise-soleil orientables, stores extérieurs, casquettes."), ''),
        ('sheet_Inputs!F2', 'Inertie thermique', '/'.join(v for v, _ in INERTIES),
         aide("COTATION Inertie", "Quelle est l'inertie du bâtiment ?",
              "Lourde : murs et planchers maçonnés non isolés par l'intérieur. Légère : ossature, cloisons sèches, faux plafonds."), ''),
        ('sheet_Inputs!G2', 'Ventilation nocturne possible', 'Oui/Non',
         aide("COTATION Ventilation nocturne", "Peut-on ventiler le bâtiment la nuit ?",
              "Ouvrants sécurisés ou ventilation mécanique pilotable la nuit."), ''),
        ('sheet_Inputs!H2', 'Couleur de la toiture', 'Claire/Foncée',
         aide("COTATION Toiture", "La toiture est-elle de couleur claire ?",
              "Une toiture claire ou végétalisée réfléchit le rayonnement solaire."), ''),
    ],
    'indicators': [
        ('sheet_Outputs!A2', 'COTATION Vitrage',
         formule(SI(EGAL("sheet_Inputs!D2", VIDE), "4", F("VLOOKUP", "sheet_Inputs!D2", f"sheet_Data!A2:B{1 + len(VITRAGES)}", "2"))),
         SEUILS, 'direct', TITRES_DETAIL),
        ('sheet_Outputs!B2', 'COTATION Protections solaires',
         formule(SI(EGAL("sheet_Inputs!E2", LIT("Oui")), "1", "4")),
         SEUILS, 'direct', TITRES_DETAIL),
        ('sheet_Outputs!C2', 'COTATION Inertie',
         formule(SI(EGAL("sheet_Inputs!F2", VIDE), "4", F("VLOOKUP", "sheet_Inputs!F2", f"sheet_Data!A8:B{7 + len(INERTIES)}", "2"))),
         SEUILS, 'direct', TITRES_DETAIL),
        ('sheet_Outputs!D2', 'COTATION Ventilation nocturne',
         formule(SI(EGAL("sheet_Inputs!G2", LIT("Oui")), "1", "3")),
         SEUILS, 'direct', TITRES_DETAIL),
        ('sheet_Outputs!E2', 'COTATION Toiture',
         formule(SI(EGAL("sheet_Inputs!H2", LIT("Claire")), "1", "3")),
         SEUILS, 'direct', TITRES_DETAIL),
        ('sheet_Outputs!F2', "COTATION Confort d'été",
         formule(F("MIN", "4", F("MAX", "1", F("INT", F("+", F("/", F("SUM", "sheet_Outputs!A2:E2"), "5"), "0.5"))))),
         SEUILS, 'direct', json.dumps(["Confort d'été"])),
    ],
    'datas': (
        # Table « taux de vitrage -> cotation » : sheet_Data!A2:B5
        [(f'sheet_Data!A{i}', texte(v)) for i, (v, _c) in enumerate(VITRAGES, start=2)]
        + [(f'sheet_Data!B{i}', nombre(c)) for i, (_v, c) in enumerate(VITRAGES, start=2)]
        # Table « inertie -> cotation » : sheet_Data!A8:B10
        + [(f'sheet_Data!A{i}', texte(v)) for i, (v, _c) in enumerate(INERTIES, start=8)]
        + [(f'sheet_Data!B{i}', nombre(c)) for i, (_v, c) in enumerate(INERTIES, start=8)]
    ),
    'metadatas': [
        ('sheet_Data', 1, 1, 'Taux de vitrage'),
        ('sheet_Data', 2, 1, 'Cotation vitrage'),
        ('sheet_Data', 1, 7, 'Inertie'),
        ('sheet_Data', 2, 7, 'Cotation inertie'),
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
        ("pyabcd", '0017_kind_exemple_performance_energetique'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
