from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Union, Optional

class SourceType(Enum):
    DATA = "data"
    INPUT = "input"
    INDICATOR = "indicator"

class ElementStatus(Enum):
    CALCULATED = "calculated"
    FIXED = "fixed"
    UNKNOWN = "unknown"

@dataclass
class ExcelElement:
    """
    Type de données de base pour les éléments du module excel_writter.
    """
    excel_simple_name: str
    src: SourceType
    calculation: Union[str, Dict[str, Any], None] = None
    status: ElementStatus = ElementStatus.UNKNOWN
    name: Optional[str] = None
    help: Optional[str] = None
    type_: Optional[str] = None
    kind_id: Optional[int] = None
    is_default: bool = field(init=False)

    def __post_init__(self):
        """Détermine automatiquement si l'élément est une donnée par défaut."""
        if not self.excel_simple_name:
            self.is_default = False
        else:
            default_patterns = ["default", "Default", "DEFAULT", "validation", "Validation", "VALIDATION"]
            self.is_default = any(pattern in self.excel_simple_name for pattern in default_patterns)

    def __hash__(self):
        """Identité = (kind_id, excel_simple_name) : excel_simple_name seul n'est pas unique
        entre kinds différents (chaque kind vient d'un classeur Excel d'origine distinct qui
        réutilise les mêmes adresses de cellule pour des champs différents), ce qui provoquait
        des collisions silencieuses dans les dicts/sets clés par ExcelElement dès qu'un export
        mélangeait plusieurs kinds (cf. EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md §2.7)."""
        return hash((self.kind_id, self.excel_simple_name))

    def __eq__(self, other):
        """Compare les éléments sur (kind_id, excel_simple_name) — voir __hash__."""
        if not isinstance(other, ExcelElement):
            return False
        return self.kind_id == other.kind_id and self.excel_simple_name == other.excel_simple_name