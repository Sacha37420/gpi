"""
Erreur de réimport Excel enrichie de contexte exploitable par l'utilisateur.

Objectif (demande du 2026-08-04) : quand le réimport (`ExcelParser`/`ExcelReader`/
`ExcelSimplifier`, `calculation_add.py`) échoue, remonter à l'utilisateur assez de détail
(feuille, cellule, formule d'origine telle qu'écrite dans le fichier) pour qu'il puisse
localiser et corriger le problème dans son propre classeur — pas juste un message technique
générique.
"""
from typing import Optional


class ExcelImportError(Exception):
    """
    Lever avec autant de contexte que disponible au point d'échec :
      - message : explication en langage clair de ce qui ne va pas
      - sheet   : nom de la feuille concernée, si connu
      - cell    : référence de cellule (ex. "B12"), si connue
      - formula : texte de la formule telle qu'écrite dans le fichier (AVANT toute
                  transformation interne), si pertinent
      - hint    : suggestion concrète pour corriger le fichier Excel, si on peut en donner une

    `str(exception)` produit un message unique, prêt à être affiché à l'utilisateur final
    (ex. dans une alerte du frontend) sans traitement supplémentaire.
    """

    def __init__(self, message: str, sheet: Optional[str] = None, cell: Optional[str] = None,
                 formula: Optional[str] = None, hint: Optional[str] = None):
        self.message = message
        self.sheet = sheet
        self.cell = cell
        self.formula = formula
        self.hint = hint
        super().__init__(self._format())

    def _format(self) -> str:
        parts = [self.message]
        if self.sheet:
            location = self.sheet if not self.cell else f"{self.sheet}!{self.cell}"
            parts.append(f"(feuille : {location})")
        elif self.cell:
            parts.append(f"(cellule : {self.cell})")
        if self.formula is not None:
            parts.append(f"Formule dans le fichier : {self.formula!r}")
        if self.hint:
            parts.append(f"Suggestion : {self.hint}")
        return " ".join(parts)

    def with_context(self, sheet: Optional[str] = None, cell: Optional[str] = None) -> "ExcelImportError":
        """Retourne une nouvelle erreur avec feuille/cellule ajoutées si elles manquaient
        encore (utilisé pour ré-enrichir une erreur remontée depuis un appel récursif qui
        ne connaissait pas encore le contexte englobant)."""
        return ExcelImportError(
            self.message,
            sheet=self.sheet or sheet,
            cell=self.cell or cell,
            formula=self.formula,
            hint=self.hint,
        )


class ExcelImportErrors(ExcelImportError):
    """Plusieurs erreurs du même import, rendues ensemble.

    **Pourquoi une agrégation.** Un classeur où dix indicateurs manquent de
    formule produisait dix fois de suite le même aller-retour : importer,
    corriger une cellule, réimporter. La lecture s'arrêtait au premier défaut
    parce que chaque contrôle levait aussitôt. Les contrôles *par élément*
    collectent désormais, et rendent le lot d'un coup — c'est aussi ce qui
    donne à l'analyse des erreurs d'import quelque chose à grouper, là où un
    lot d'une seule erreur n'a aucune cause commune à dégager.

    **Pourquoi une sous-classe.** `except ExcelImportError` existe déjà chez
    les appelants ; en hériter garantit qu'aucun ne cesse d'attraper, et que
    `str()` reste un message affichable. Le détail complet est dans `erreurs`,
    que `calculation_add` rend en `error_details`.

    Les défauts **structurels** — feuille absente, références irrésolues après
    cent passes — continuent de lever seuls : il n'y a rien à collecter quand
    la lecture ne peut pas commencer.
    """

    def __init__(self, erreurs):
        self.erreurs = list(erreurs)
        if not self.erreurs:
            raise ValueError("ExcelImportErrors exige au moins une erreur")
        premiere = self.erreurs[0]
        super().__init__(
            premiere.message,
            sheet=premiere.sheet,
            cell=premiere.cell,
            formula=premiere.formula,
            hint=premiere.hint,
        )

    def _format(self) -> str:
        base = super()._format()
        autres = len(getattr(self, "erreurs", [])) - 1
        if autres > 0:
            return f"{base} — et {autres} autre(s) problème(s) dans le même fichier."
        return base
