"""Décalage des numéros de ligne d'une formule Excel générée.

Extrait des trois copies identiques de ``_adjust_row_number`` qui vivaient dans
``Indicators/indicators_writter.py``, ``datas/datas_calculated_writter.py`` et
``datas/datas_default_writter.py``.

La version d'origine appliquait un ``re.sub`` sur **tout** le texte de la
formule, sans distinguer une référence de cellule d'un nom de fonction ou du
contenu d'une chaîne. Elle décalait donc aussi :

* la queue d'un nom de fonction contenant un chiffre : ``ATAN2`` devenait
  ``ATAN3``, ``LOG10`` devenait ``LOG11`` — la formule cassait à l'ouverture ;
* un littéral entre guillemets : ``IF(A1="CO2",...)`` devenait ``"CO3"`` — pire,
  la formule restait *valide* mais comparait à la mauvaise chaîne, sans le
  moindre avertissement, et seule la première ligne (offset 0) restait juste.

Cette version protège les chaînes littérales et n'accepte une référence que si
elle a une vraie frontière : pas au milieu d'un identifiant (sinon on est dans
``ATAN2``), et pas suivie d'une parenthèse ouvrante (sinon c'est un appel de
fonction). Une ligne figée par ``$`` (référence absolue) n'est jamais décalée,
exactement comme avant.
"""
import re

# Référence de cellule : feuille optionnelle « Nom! », puis colonne et ligne,
# chacune éventuellement figée par « $ ». La frontière DROITE est portée par le
# lookahead : une lettre, un chiffre ou une « ( » juste après disqualifient le
# match (queue d'identifiant ou appel de fonction). La frontière GAUCHE est
# vérifiée par l'appelant (le caractère précédent ne doit pas appartenir à un
# identifiant), ce que ``re`` ne peut pas exprimer proprement en largeur variable
# tout en autorisant le préfixe de feuille.
_CELL_REF_RE = re.compile(
    r'((?:[A-Za-z_][A-Za-z0-9_]*!)?)'  # feuille optionnelle
    r'(\$?)([A-Z]+)(\$?)(\d+)'
    r'(?![A-Za-z0-9(])'
)

# Caractères qui, juste avant une référence potentielle, signalent qu'on est en
# réalité au milieu d'un identifiant plus long (ex. le « 2 » de « ATAN2 ») ou
# dans la partie cellule d'une référence de feuille déjà consommée.
_IDENT_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_$.!"
)


def adjust_row_number(formula: str, target_row: int) -> str:
    """Réécrit une formule de la ligne 2 vers ``target_row``.

    Décale de ``target_row - 2`` le numéro de ligne des références *relatives*
    (ligne non figée par ``$``). Laisse intactes les références à ligne absolue,
    les chaînes entre guillemets et les noms de fonction.
    """
    offset = target_row - 2
    if offset == 0 or not formula:
        return formula

    out = []
    i = 0
    n = len(formula)
    while i < n:
        ch = formula[i]

        if ch == '"':
            # Chaîne littérale Excel : recopiée telle quelle. À l'intérieur,
            # « "" » est un guillemet échappé et ne termine pas la chaîne.
            j = i + 1
            while j < n:
                if formula[j] == '"':
                    if j + 1 < n and formula[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append(formula[i:j])
            i = j
            continue

        prev = formula[i - 1] if i > 0 else ''
        if prev not in _IDENT_CHARS:
            m = _CELL_REF_RE.match(formula, i)
            if m:
                sheet_part, col_dollar, col, row_dollar, row = m.groups()
                if row_dollar == '$':
                    out.append(m.group(0))
                else:
                    out.append(
                        f"{sheet_part}{col_dollar}{col}{row_dollar}{int(row) + offset}"
                    )
                i = m.end()
                continue

        out.append(ch)
        i += 1

    return ''.join(out)
