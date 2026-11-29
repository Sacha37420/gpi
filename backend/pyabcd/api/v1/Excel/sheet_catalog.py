"""Lire une feuille de catalogue, sur toutes ses colonnes.

**Un catalogue est coupé en deux dans le modèle, et c'est un piège.** À
l'import, une cellule atteinte par une référence de formule atterrit dans
`datas` ; une cellule littérale d'une feuille qui contient au moins une `data`
atterrit dans `metadatas`. Pour la table des fiches de conseil, cela découpe la
même feuille en deux :

- colonnes 21 et 22 — le numéro et le bloc assemblé — dans `datas`, parce que
  le `RECHERCHEV` les cite ;
- colonnes 1 à 20 — les rubriques métier — dans `metadatas`, parce que plus
  aucune formule ne les cite.

C'est la raison précise pour laquelle « les vingt rubriques sont mortes » :
elles étaient en base, lisibles, et aucun chemin de lecture ne les joignait aux
deux autres. Lire un catalogue complet, c'est lire les deux tables.

Ce module est partagé par le constructeur d'arbre (nœuds `range`) et par
l'inventaire des conseils. Deux lectures séparées auraient fini par rendre deux
catalogues différents de la même feuille.
"""

from ..Database.BDD import database
from . import excel_ref

#: Plafond d'un catalogue. `data_adapt` fait 85 lignes sur 22 colonnes, soit
#: 1 870 cellules : la plus grosse table des treize méthodes reste très en
#: dessous.
MAX_CELLS = 6000

#: Au-delà, on cesse de chercher des colonnes : une feuille qui en déclare
#: davantage n'est pas un catalogue.
MAX_COLS = 200


def _litteral_de_datas(row):
    """La valeur d'une cellule de `datas`, si c'est un littéral.

    Rend `(valeur, est_une_formule)`. Une cellule qui porte une formule existe
    bien, mais sa valeur n'est pas lisible ici sans évaluer : on le dit plutôt
    que de rendre un vide qui passerait pour une cellule absente.
    """
    valeur = excel_ref.parse_ast(row.get("calculation"))
    if isinstance(valeur, bool):
        return None, True
    if isinstance(valeur, (str, int, float)):
        return str(valeur), False
    return None, True


class LecteurDeFeuille:
    """Les cellules d'une feuille, les deux tables unies, lues une fois."""

    def __init__(self, kind_id: int, tables: dict):
        self.kind_id = kind_id
        self.tables = tables
        self._metadata = {}
        self._datas_par_feuille = None

    def _metadata_de(self, feuille: str) -> dict:
        if feuille in self._metadata:
            return self._metadata[feuille]
        rows = database("metadatas").get_rows_where([
            ["kind_id", "=", self.kind_id],
            ["sheet", "=", feuille],
        ])
        table = {}
        for r in rows:
            try:
                table[(int(r["col"]), int(r["row"]))] = r.get("value")
            except (TypeError, ValueError):
                continue
        self._metadata[feuille] = table
        return table

    def _datas_de(self, feuille: str) -> dict:
        if self._datas_par_feuille is None:
            self._datas_par_feuille = {}
            for nom, row in (self.tables.get("datas") or {}).items():
                f, col, ligne = excel_ref.decomposer(nom)
                if not f or not col or not ligne:
                    continue
                self._datas_par_feuille.setdefault(f, {})[(col, ligne)] = row
        return self._datas_par_feuille.get(feuille, {})

    def cellule(self, feuille: str, col: int, ligne: int):
        """`(valeur, est_une_formule)` pour une cellule de la feuille."""
        row = self._datas_de(feuille).get((col, ligne))
        if row is not None:
            return _litteral_de_datas(row)
        valeur = self._metadata_de(feuille).get((col, ligne))
        return (None, False) if valeur is None else (str(valeur), False)

    def colonnes(self, feuille: str) -> list:
        """Toutes les colonnes présentes pour cette feuille, les deux tables unies."""
        cols = {col for (col, _l) in self._metadata_de(feuille)}
        cols |= {col for (col, _l) in self._datas_de(feuille)}
        return sorted(c for c in cols if c and c <= MAX_COLS)

    def lignes(self, feuille: str) -> list:
        lignes = {ligne for (_c, ligne) in self._metadata_de(feuille)}
        lignes |= {ligne for (_c, ligne) in self._datas_de(feuille)}
        return sorted(lignes)


def lire(lecteur: LecteurDeFeuille, feuille: str,
         row_min: int = None, row_max: int = None,
         max_cells: int = MAX_CELLS) -> dict:
    """Le catalogue d'une feuille : en-têtes, lignes, toutes colonnes.

    `row_min` / `row_max` bornent les lignes servies ; omis, toute la feuille.
    La ligne 1 est toujours servie **à part**, en `headers` : c'est elle qui
    porte les noms de rubrique, et elle tombe hors de la plage citée par les
    formules.
    """
    cols = lecteur.colonnes(feuille)
    if not cols:
        return {
            "sheet": feuille, "cols": [], "col_letters": [], "headers": [],
            "rows": [], "n_rows": 0, "n_cols": 0,
            "row_min": row_min or 0, "row_max": row_max or 0,
            "truncated": False, "contient_formules": False,
        }

    toutes = lecteur.lignes(feuille)
    debut = row_min if row_min is not None else (min(toutes) if toutes else 1)
    fin = row_max if row_max is not None else (max(toutes) if toutes else 1)
    debut, fin = min(debut, fin), max(debut, fin)

    tronque = False
    if (fin - debut + 1) * len(cols) > max_cells:
        tronque = True
        fin = debut + max(1, max_cells // len(cols)) - 1

    headers = [lecteur.cellule(feuille, col, 1)[0] for col in cols]

    lignes = []
    contient_formules = False
    for ligne in range(debut, fin + 1):
        cellules = []
        vide = True
        for col in cols:
            valeur, est_formule = lecteur.cellule(feuille, col, ligne)
            contient_formules = contient_formules or est_formule
            if valeur is not None:
                vide = False
            cellules.append(valeur)
        if vide and ligne != 1:
            continue
        lignes.append({"row": ligne, "cells": cellules})

    return {
        "sheet": feuille,
        "cols": cols,
        "col_letters": [excel_ref.num_to_col(c) for c in cols],
        "headers": headers,
        "rows": lignes,
        "n_rows": len(lignes),
        "n_cols": len(cols),
        "row_min": debut,
        "row_max": fin,
        "truncated": tronque,
        "contient_formules": contient_formules,
    }


def fiches_par_numero(catalogue: dict, col_numero: int, col_bloc: int) -> dict:
    """`{numero: {numero, bloc, rubriques, row}}` pour une table de fiches.

    `col_numero` et `col_bloc` sont des numéros de colonne Excel (21 et 22 pour
    `data_adapt!U:V`), déduits de la plage que la formule cite — jamais
    devinés.

    Les rubriques sont rendues **avec leur libellé d'en-tête**, et c'est ce qui
    ressuscite vingt colonnes que personne ne pouvait lire. Un avertissement
    accompagne cette résurrection : les libellés et les valeurs sont connus
    pour être décalés d'une colonne dans le classeur en place. Le décalage se
    verra enfin, parce qu'il sera lu depuis les colonnes sources et non depuis
    un bloc littéral qui ne les cite pas.
    """
    cols = catalogue["cols"]
    index = {c: i for i, c in enumerate(cols)}
    i_numero = index.get(col_numero)
    i_bloc = index.get(col_bloc)
    headers = catalogue["headers"]

    fiches = {}
    for ligne in catalogue["rows"]:
        if ligne["row"] == 1:
            continue
        cellules = ligne["cells"]
        numero = cellules[i_numero] if i_numero is not None else None
        if numero is None or str(numero).strip() == "":
            continue
        numero = str(numero).strip()
        rubriques = []
        for i, col in enumerate(cols):
            if col in (col_numero, col_bloc):
                continue
            valeur = cellules[i]
            libelle = headers[i] if i < len(headers) else None
            if valeur is None and libelle is None:
                continue
            rubriques.append({
                "col": col,
                "col_letter": excel_ref.num_to_col(col),
                "libelle": libelle,
                "valeur": valeur,
            })
        fiches[numero] = {
            "numero": numero,
            "row": ligne["row"],
            "bloc": cellules[i_bloc] if i_bloc is not None else None,
            "rubriques": rubriques,
            "rubriques_remplies": sum(1 for r in rubriques if r["valeur"]),
            "rubriques_total": len(rubriques),
        }
    return fiches
