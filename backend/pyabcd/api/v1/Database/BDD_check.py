from typing import TYPE_CHECKING
from . import BDD_schema_cache as schema_cache
if TYPE_CHECKING:
    from .BDD import database

class BDDCheck:
    def __init__(self, table: 'database'):
        self.table = table
    def exist(self) -> bool:
        cached = schema_cache.get_exists(self.table.table_scheme, self.table.table_name)
        if cached is not None:
            return cached
        try:
            exists = self.table.executeone("""
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_name = %s AND table_schema = %s
                    )
                """, [self.table.table_name, self.table.table_scheme])[0]
        except Exception as e:
            print(f"Erreur lors de la vérification d'existence de {self.table.table_name}: {e}")
            return False
        schema_cache.set_exists(self.table.table_scheme, self.table.table_name, exists)
        return exists