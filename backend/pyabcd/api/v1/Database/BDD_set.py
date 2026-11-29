import time
import random
import psycopg2.errors
from typing import TYPE_CHECKING
from datetime import date, datetime
from . import BDD_schema_cache as schema_cache
if TYPE_CHECKING:
    from .BDD import database

# Plusieurs paquets d'une même carte (map_add.py) peuvent arriver en parallèle et
# tenter de créer la même table/colonne simultanément. PostgreSQL ne protège pas
# ça nativement (cf. commentaires sur create_table/add_column ci-dessous) : on
# absorbe la course par un court retry côté BDD plutôt que de la laisser remonter
# en 500 jusqu'au frontend.
_DDL_RACE_MAX_ATTEMPTS = 5
_DDL_RACE_BASE_DELAY_S = 0.05


def _sleep_before_retry(attempt: int) -> None:
    delay = _DDL_RACE_BASE_DELAY_S * (2 ** (attempt - 1))
    time.sleep(delay + random.uniform(0, delay))


def _erreur_postgres(exc: BaseException, classe) -> bool:
    """L'erreur PostgreSQL `classe`, telle quelle ou emballée par Django.

    Un `cursor.execute` passé par la connexion Django ne lève jamais l'erreur
    psycopg2 elle-même : `DatabaseErrorWrapper` la remplace par son équivalent
    Django (`UniqueViolation` → `django.db.utils.IntegrityError`,
    `DuplicateColumn` → `ProgrammingError`) et la garde en `__cause__`. Attraper
    la classe psycopg2 seule, c'est ne jamais rien attraper — les reprises de
    course ci-dessous n'ont pas joué pour cette raison jusqu'ici.
    """
    return isinstance(exc, classe) or isinstance(getattr(exc, "__cause__", None), classe)


class BDDSet:
    def __init__(self, table: 'database'):
        self.write_history = False
        # self.write_history = table.table_name.endswith("inputs") or table.table_name.endswith("indicators")
        self.table = table
    def create_table(self, columns: dict):
        """
        columns: dict, ex: {'id': 1, 'name': 'abc', 'active': True}
        Les types SQL sont déduits des valeurs.
        """
        cols = "id SERIAL PRIMARY KEY,"
        for x in columns:
            if not(x=="id") :
                if " " in x:
                    raise Exception("Les noms de colonnes ne peuvent contenir d'espaces")
                if len(x) > 63:
                    raise Exception("Les noms de colonnes ne peuvent pas dépasser 63 caractères")
                if x.lower() != x:
                    raise Exception("Les noms de colonnes doivent être en minuscules")
                val = columns[x]
                if isinstance(val, bool):
                    cols += f"{x} BOOLEAN,"
                elif isinstance(val, int):
                    cols += f"{x} BIGINT,"
                elif isinstance(val, float):
                    cols += f"{x} DOUBLE PRECISION,"
                elif isinstance(val, str):
                    cols += f"{x} TEXT,"
                elif isinstance(val, datetime):
                    cols += f"{x} TIMESTAMP,"
                elif val is None:
                    cols += f"{x} TEXT,"
                else:
                    raise Exception("Type de donnée non supportée : "+str(type(val)))
        try:
            self.table.ensure_schema()
        except Exception as e:
            print(f"Erreur lors de la création de la table {self.table.table_name}: {e}")
            raise

        # IF NOT EXISTS : filet de sécurité si check().exist() a menti (ou race condition) —
        # évite qu'un CREATE TABLE en échec ("relation already exists") laisse la transaction
        # avortée pour les requêtes suivantes sur la même connexion.
        #
        # IF NOT EXISTS ne protège cependant pas contre deux CREATE TABLE concurrents
        # pas encore committés (plusieurs paquets d'une même carte créés en parallèle) :
        # PostgreSQL peut alors lever "duplicate key value violates unique constraint
        # pg_type_typname_nsp_index" — course connue sur le catalogue pg_type, indépendante
        # du IF NOT EXISTS. On retente après un court délai : le gagnant aura committé et
        # le IF NOT EXISTS jouera alors son rôle normalement.
        #
        # Le perdant n'échoue qu'une fois le gagnant terminé : PostgreSQL le fait attendre
        # sur l'index unique du catalogue jusqu'à la fin de la transaction concurrente —
        # qui, sous CurrentUserMiddleware, est toute la requête du gagnant. La reprise
        # trouve donc la table validée dès le premier nouvel essai. L'échec est rattrapé
        # par le SAVEPOINT de `execute` : la transaction de la requête reste utilisable.
        create_sql = f"CREATE TABLE IF NOT EXISTS {self.table.table_scheme}.{self.table.table_name} ({cols[:-1]})"
        for attempt in range(1, _DDL_RACE_MAX_ATTEMPTS + 1):
            try:
                self.table.execute(create_sql)
                break
            except Exception as e:
                if _erreur_postgres(e, psycopg2.errors.UniqueViolation) and attempt < _DDL_RACE_MAX_ATTEMPTS:
                    _sleep_before_retry(attempt)
                    continue
                print(f"Erreur lors de la création de la table {self.table.table_name}: {e}")
                raise
        schema_cache.invalidate(self.table.table_scheme, self.table.table_name)
    def initialize_history(self):
        input_history_table_name = self.table.table_name + "history"
        from .BDD import database
        dbih = database(input_history_table_name)
        dbih.set().remove_all()
    def add_columns(self, column_name: list, column_type: list):
        for i in range(min(len(column_name), len(column_type))):
            self.add_column(column_name[i], column_type[i])
    def add_column(self,column_name:str,column_type:str):
        if " " in column_name :
            raise Exception("Les noms de colonnes ne peuvent contenir d'espaces")
        else :
            if len(column_name)>63 :
                raise Exception("Les noms de colonnes ne peuvent pas dépasser 63 caractères")
            else :
                if column_name.lower() != column_name :
                    raise Exception("Les noms de colonnes doivent être en minuscules")
                else :
                    # Contrairement à create_table, cet ALTER TABLE n'a pas de IF NOT EXISTS :
                    # si deux paquets d'une même carte introduisent la même nouvelle colonne en
                    # parallèle (cf. add_row plus bas), le perdant reçoit "column already exists"
                    # (DuplicateColumn). C'est l'état voulu qui est déjà atteint par le gagnant —
                    # rien à réessayer, juste à ne pas remonter l'erreur. Elle arrive emballée
                    # par Django (ProgrammingError) : cf. `_erreur_postgres`.
                    try:
                        self.table.execute(f"ALTER TABLE {self.table.table_scheme}.{self.table.table_name} ADD COLUMN {column_name} {column_type};")
                    except Exception as e:
                        if not _erreur_postgres(e, psycopg2.errors.DuplicateColumn):
                            raise
                    schema_cache.invalidate(self.table.table_scheme, self.table.table_name)
    def add_row(self,row:dict):
        import logging
        logger = logging.getLogger(__name__)
        # Étape 1 : Vérification/création de la table
        try:
            if not(self.table.check().exist()):
                logger.debug(f"Table {self.table.table_name} n'existe pas, création avec colonnes: {list(row.keys())}")
                self.create_table(row)
        except Exception as e:
            logger.error(f"Erreur lors de la vérification/création de la table: {str(e)} | row={row}")
            raise

        # Étape 2 : Récupération des colonnes
        try:
            columns = self.table.get().get_columns()
            logger.debug(f"Colonnes existantes dans la table {self.table.table_name}: {columns}")
        except Exception as e:
            logger.error(f"Erreur lors de la récupération des colonnes: {str(e)} | table={self.table.table_name}")
            raise

        # Étape 3 : Préparation des colonnes et valeurs
        cols = []
        params = []
        try:
            for x in row:
                logger.debug(f"Traitement colonne: {x}, valeur: {row[x]}, type: {type(row[x])}")
                if " " in x:
                    logger.error(f"Nom de colonne invalide (espace): {x}")
                    raise Exception("Les noms de colonnes ne peuvent contenir d'espaces")
                if len(x) > 63:
                    logger.error(f"Nom de colonne trop long: {x}")
                    raise Exception("Les noms de colonnes ne peuvent pas dépasser 63 caractères")
                if x.lower() != x:
                    logger.error(f"Nom de colonne non minuscule: {x}")
                    raise Exception("Les noms de colonnes doivent être en minuscules")
                cols.append(x)
                try:
                    if isinstance(row[x], str):
                        if x not in columns:
                            logger.debug(f"Ajout colonne {x} de type TEXT")
                            self.add_column(x, "TEXT")
                        else:
                            self._promote_column_if_needed(x, row[x])
                        params.append(row[x])
                    elif isinstance(row[x], bool):
                        if x not in columns:
                            logger.debug(f"Ajout colonne {x} de type BOOLEAN")
                            self.add_column(x, "BOOLEAN")
                        params.append(row[x])
                    elif isinstance(row[x], int):
                        if x not in columns:
                            logger.debug(f"Ajout colonne {x} de type BIGINT")
                            self.add_column(x, "BIGINT")
                        params.append(row[x])
                    elif isinstance(row[x], float):
                        if x not in columns:
                            logger.debug(f"Ajout colonne {x} de type DOUBLE PRECISION")
                            self.add_column(x, "DOUBLE PRECISION")
                        else:
                            self._promote_column_if_needed(x, row[x])
                        params.append(row[x])
                    elif isinstance(row[x], datetime):
                        if x not in columns:
                            logger.debug(f"Ajout colonne {x} de type TIMESTAMP")
                            self.add_column(x, "TIMESTAMP")
                        params.append(row[x])
                    elif row[x] is None:
                        if x not in columns:
                            self.add_column(x, "TEXT")
                        params.append(None)
                    else:
                        logger.error(f"Type de donnée non supportée pour colonne {x}: {type(row[x])}")
                        raise Exception("Type de donnée non supportée : " + str(type(row[x])))
                except Exception as e:
                    logger.error(f"Erreur lors du traitement de la colonne {x}: {str(e)} | valeur={row[x]} | type={type(row[x])}")
                    raise
        except Exception as e:
            logger.error(f"Erreur lors de la préparation des colonnes/valeurs: {str(e)} | row={row} | columns={columns}")
            raise

        # Étape 4 : Exécution de la requête d'insertion
        try:
            placeholders = ','.join(['%s'] * len(cols))
            query = f"INSERT INTO {self.table.table_scheme}.{self.table.table_name} ({','.join(cols)}) VALUES ({placeholders}) RETURNING id;"
            logger.debug(f"Requête d'insertion: {query} | params={params}")
            result = self.table.executeone(query, params)
            inserted_id = result[0] if result else None
            logger.debug(f"Insertion réussie, ID retourné: {inserted_id}")
            
            # Forcer le commit pour que l'insertion soit immédiatement visible
            try:
                from django.db import connection
                if not connection.in_atomic_block:
                    self.table.commit()
                    logger.debug(f"Commit forcé après insertion dans {self.table.table_name}")
                else:
                    logger.debug(f"Dans un bloc atomique, commit automatique Django")
            except Exception as commit_error:
                logger.warning(f"Erreur lors du commit après insertion: {commit_error}")
                
        except Exception as e:
            logger.error(f"Erreur lors de l'exécution de la requête d'insertion: {str(e)} | requête={query} | params={params}")
            raise
        return inserted_id
    def update_multiple_rows(self,rows_ids:list[int],updates:list[dict[str,any]]):
        if self.table.check().exist() :
            cols = self.table.get().get_columns()
            # Séparer les colonnes existantes des colonnes manquantes
            existing_updates = {}
            missing_columns = {}
            
            for key, value in updates[0].items():
                if key in cols:
                    existing_updates[key] = value
                else:
                    missing_columns[key] = value
            # Créer les colonnes manquantes d'abord
            for key, value in missing_columns.items():
                if isinstance(value, str):
                    self.add_column(key, "TEXT")
                elif isinstance(value, bool):
                    self.add_column(key, "BOOLEAN")
                elif isinstance(value, int):
                    self.add_column(key, "BIGINT")
                elif isinstance(value, float):
                    self.add_column(key, "DOUBLE PRECISION")
                elif isinstance(value,datetime) :
                    self.add_column(key,"TIMESTAMP")
                else:
                    self.add_column(key, "TEXT")  # Par défaut
            # Promotion automatique int→float pour les colonnes existantes (basé sur la 1ère ligne)
            for key, value in existing_updates.items():
                self._promote_column_if_needed(key, value)

            # Maintenant toutes les colonnes existent, faire l'UPDATE
            if updates:  # S'il y a quelque chose à mettre à jour
                # On suppose que toutes les updates ont les mêmes clés (hors id)
                update_keys = list(updates[0].keys())
                # Récupérer les types après promotions éventuelles
                col_types = self.table.get().get_column_types()
                values_sql = []
                params = []
                for i in range(len(rows_ids)):
                    cleaned_updates = {}
                    for key in update_keys:
                        cleaned_value = self._clean_value_for_update(key, updates[i][key], sql_type=col_types.get(key, 'TEXT'))
                        cleaned_updates[key] = cleaned_value
                    # Cast chaque valeur en TEXT dans le VALUES pour éviter que PostgreSQL
                    # infère un type numérique à partir de la première ligne du batch
                    values_sql.append(f"({', '.join(['(%s)::TEXT'] * len(update_keys) + ['%s'])})")
                    params.extend([cleaned_updates[k] for k in update_keys] + [rows_ids[i]])
                # Dans le SET, on recast vers le vrai type de la colonne
                set_clause = ", ".join([f"{k} = v.{k}::{col_types.get(k, 'TEXT')}" for k in update_keys])
                cols_sql = ", ".join(update_keys + ['id'])
                sql = f"UPDATE {self.table.table_scheme}.{self.table.table_name} AS t SET {set_clause} FROM (VALUES {', '.join(values_sql)}) AS v ({cols_sql}) WHERE t.id = v.id;"
                self.table.execute(sql, params)

    def upsert_multiple_rows(self, rows_ids: list[int], updates: list[dict[str, any]], column_types: dict[str, str] = None):
        """
        Insère ou met à jour plusieurs lignes (UPSERT).
        Crée la table et les colonnes manquantes si nécessaire.
        column_types: dict {col_name: SQL_type} pour forcer le type à la création.
        """
        if not updates or not rows_ids:
            return

        column_types = column_types or {}
        update_keys = list(updates[0].keys())

        # 1. Créer la table si elle n'existe pas
        if not self.table.check().exist():
            self.table.ensure_schema()
            cols_def = "id BIGINT PRIMARY KEY"
            for key in update_keys:
                sql_type = column_types.get(key, 'TEXT')
                cols_def += f", {key} {sql_type}"
            self.table.execute(
                f"CREATE TABLE IF NOT EXISTS {self.table.table_scheme}.{self.table.table_name} ({cols_def})"
            )
            # Sans cette invalidation, check().exist() continue de répondre False
            # depuis le cache : le prochain upsert sur la MÊME table (même process
            # / même requête HTTP) repasse par cette branche « création » — no-op à
            # cause du IF NOT EXISTS — au lieu d'ajouter ses colonnes manquantes,
            # et son INSERT échoue sur une colonne inexistante. Concrètement, sur
            # un groupe neuf, seul le PREMIER kind calculé écrivait ses colonnes
            # dans {groupe}indicators/{groupe}default ; tous les suivants
            # échouaient. Le contrat du cache impose invalidate() après toute
            # mutation de schéma (cf. BDD_schema_cache.py) — create_table() et
            # add_column() le font déjà, cette branche-ci l'avait oublié.
            schema_cache.invalidate(self.table.table_scheme, self.table.table_name)
        else:
            # 2. Ajouter les colonnes manquantes avec les bons types
            existing_cols = self.table.get().get_columns()
            for key in update_keys:
                if key not in existing_cols:
                    sql_type = column_types.get(key, 'TEXT')
                    self.add_column(key, sql_type)

        # Promotion automatique int→float pour les colonnes existantes (basé sur la 1ère ligne)
        if updates:
            existing_cols = self.table.get().get_columns()
            for key in update_keys:
                if key in existing_cols:
                    self._promote_column_if_needed(key, updates[0].get(key))

        # 3. UPSERT en batch
        col_types = self.table.get().get_column_types()
        values_sql = []
        params = []
        for i in range(len(rows_ids)):
            for key in update_keys:
                params.append(self._clean_value_for_update(key, updates[i][key], sql_type=col_types.get(key, column_types.get(key, 'TEXT'))))
            params.append(rows_ids[i])
            values_sql.append(f"({', '.join(['(%s)::TEXT'] * len(update_keys) + ['%s'])})")

        cols_sql = ", ".join(update_keys + ['id'])
        insert_cols = ", ".join(update_keys + ['id'])
        select_clause = ", ".join(
            [f"v.{k}::{col_types.get(k, 'TEXT')}" for k in update_keys] + ['v.id']
        )
        set_clause = ", ".join([f"{k} = EXCLUDED.{k}" for k in update_keys])

        sql = (
            f"INSERT INTO {self.table.table_scheme}.{self.table.table_name} ({insert_cols}) "
            f"SELECT {select_clause} FROM (VALUES {', '.join(values_sql)}) AS v ({cols_sql}) "
            f"ON CONFLICT (id) DO UPDATE SET {set_clause}"
        )
        self.table.execute(sql, params)

    def widen_columns_to(self, column_types: dict[str, str]):
        """
        Élargit les colonnes EXISTANTES dont le type courant est plus étroit que
        celui demandé. N'ajoute aucune colonne, ne rétrécit jamais un type.

        Complète `upsert_multiple_rows`, qui n'applique `column_types` qu'à la
        CRÉATION d'une colonne : sur une colonne déjà présente, il s'en remet à
        `_promote_column_if_needed`, lequel n'inspecte que `updates[0]`. Une
        valeur incompatible portée par une AUTRE ligne du lot fait donc échouer
        l'INSERT entier (toutes les lignes du lot, pas seulement la fautive).

        Cas réel rencontré (2026-08-26) : un input promu en TEXT côté
        {groupe}inputs (saisie non numérique) alors que la colonne homonyme de
        {groupe}default était restée DOUBLE PRECISION — calculateForce copie
        pourtant les types de l'un vers l'autre. Appeler cette méthode avant
        l'upsert rend cette intention effective sur les colonnes déjà créées.

        Retourne la liste des colonnes effectivement élargies.
        """
        if not column_types:
            return []
        current = self.table.get().get_column_types()
        widened = []
        for column_name, wanted in column_types.items():
            actual = current.get(column_name)
            if actual is None:
                continue  # colonne absente : c'est le rôle de add_column, pas d'ici
            if actual == 'TEXT':
                continue  # déjà le type le plus large
            if wanted.upper().strip() != 'TEXT':
                continue  # seul l'élargissement vers TEXT est traité ici
            self._alter_column(column_name, 'TEXT')
            widened.append(column_name)
        return widened

    # Le nom du type part tel quel dans le DDL, qu'aucun paramètre ne peut
    # porter : seuls ces noms-là sont acceptés par retype_text_columns_to.
    _RETYPABLE = frozenset({
        'BOOLEAN', 'SMALLINT', 'INTEGER', 'INT', 'BIGINT',
        'REAL', 'FLOAT8', 'DOUBLE PRECISION', 'NUMERIC',
        'DATE', 'TIMESTAMP', 'TIMESTAMPTZ',
    })

    def retype_text_columns_to(self, column_types: dict[str, str]):
        """
        Rend leur type déclaré aux colonnes nées TEXT par accident.

        Contrepartie de `widen_columns_to`, qui n'élargit que VERS le TEXT :
        ici on ne touche QU'aux colonnes dont le type courant est TEXT et dont
        le type voulu ne l'est pas. C'est la réparation des tables créées par
        `create_table()` à partir d'un dict de types SQL — des chaînes — au
        lieu d'un dict de valeurs d'exemple : toutes leurs colonnes naissent
        TEXT (cf. backend/KNOWN_ISSUES.md), et la moindre comparaison typée y
        échoue ensuite par « operator does not exist: text = integer ».

        La conversion passe par NULLIF(btrim(col), '') : une chaîne vide, que
        rien n'interdit dans une colonne TEXT, ferait échouer le ::BIGINT et
        avec lui l'ALTER entier.

        Une colonne dont la conversion échoue reste TEXT et son nom est rendu
        à l'appelant plutôt qu'avalé : réparer ce qui peut l'être vaut mieux
        que tout abandonner, mais un échec silencieux ne vaut rien.

        Retourne (converties, echecs), deux listes de noms de colonnes.
        """
        converties, echecs = [], []
        if not column_types:
            return converties, echecs
        current = self.table.get().get_column_types()
        for column_name, wanted in column_types.items():
            if current.get(column_name) != 'TEXT':
                continue
            cible = str(wanted).upper().strip()
            if cible not in self._RETYPABLE:
                continue  # type textuel voulu, ou nom non reconnu : rien à faire ici
            try:
                self.table.execute(
                    f'ALTER TABLE {self.table.table_scheme}.{self.table.table_name} '
                    f'ALTER COLUMN "{column_name}" TYPE {cible} '
                    f'USING NULLIF(btrim("{column_name}"), \'\')::{cible}'
                )
                converties.append(column_name)
            except Exception:
                echecs.append(column_name)
        if converties:
            schema_cache.invalidate(self.table.table_scheme, self.table.table_name)
        return converties, echecs

    def update_row(self,row_id:int,updates:dict):
        olddates = {}
        if self.table.check().exist() :
            cols = self.table.get().get_columns()
            # Séparer les colonnes existantes des colonnes manquantes
            existing_updates = {}
            missing_columns = {}
            
            for key, value in updates.items():
                if key in cols:
                    existing_updates[key] = value
                else:
                    missing_columns[key] = value
            for key in existing_updates :
                olddates[key] = self.table.executeone(f"SELECT {key} FROM {self.table.table_scheme}.{self.table.table_name} WHERE id = %s;", [row_id])[0]
            # Créer les colonnes manquantes d'abord
            for key, value in missing_columns.items():
                if isinstance(value, str):
                    self.add_column(key, "TEXT")
                elif isinstance(value, bool):
                    self.add_column(key, "BOOLEAN")
                elif isinstance(value, int):
                    self.add_column(key, "BIGINT")
                elif isinstance(value, float):
                    self.add_column(key, "DOUBLE PRECISION")
                elif isinstance(value,datetime) :
                    self.add_column(key,"TIMESTAMP")
                else:
                    self.add_column(key, "TEXT")  # Par défaut
            
            # Promotion automatique int→float pour les colonnes existantes
            for key, value in updates.items():
                if key in cols:
                    self._promote_column_if_needed(key, value)

            # Maintenant toutes les colonnes existent, faire l'UPDATE
            if updates:  # S'il y a quelque chose à mettre à jour
                # Nettoyer les valeurs avant l'UPDATE
                cleaned_updates = {}
                for key, value in updates.items():
                    cleaned_value = self._clean_value_for_update(key, value)
                    cleaned_updates[key] = cleaned_value
                set_clause = ", ".join(f"{key} = %s" for key in cleaned_updates.keys())
                values = list(cleaned_updates.values()) + [row_id]
                self.table.execute(
                    f"UPDATE {self.table.table_scheme}.{self.table.table_name} SET {set_clause} WHERE id = %s;",
                    values
                )
            if self.write_history :
                from .BDD import database
                history_table = database(self.table.table_name+"history")
                date = self.table.executeone("SELECT NOW();")[0]
                for x in olddates :
                    history_row1 = {"columnattribute":x,"batid":row_id,"datefin":date,"value":str(olddates[x])}
                    history_row2 = {"columnattribute":x,"batid":row_id,"datedebut":date,"value":str(updates[x])}
                    history_table.history().add_history(history_row1)
                    history_table.history().add_history(history_row2)
        else :
            raise Exception("La table n'existe pas")
    _INT_TYPES     = frozenset({'BIGINT', 'INTEGER', 'SMALLINT'})
    _NUMERIC_TYPES = frozenset({'BIGINT', 'INTEGER', 'SMALLINT', 'DOUBLE PRECISION', 'REAL', 'NUMERIC'})

    @staticmethod
    def _try_parse_float(s: str):
        """
        Retourne le float si la chaîne est convertible, sinon None.
        Gère : espaces/tabulations/sauts de ligne/caractères invisibles Unicode en début et fin,
        et la virgule comme séparateur décimal.
        """
        cleaned = s.strip()
        try:
            return float(cleaned)
        except (ValueError, TypeError):
            pass
        try:
            return float(cleaned.replace(',', '.'))
        except (ValueError, TypeError):
            return None

    def _promote_column_if_needed(self, column_name: str, value) -> bool:
        """
        Adapte le type d'une colonne existante si la valeur à écrire est incompatible :

        - float  sur INT/BIGINT/SMALLINT      → DOUBLE PRECISION (valeurs existantes converties)
        - str non convertible en float
          sur colonne numérique               → TEXT             (valeurs existantes converties)
        - str convertible en float mais pas
          en entier sur INT/BIGINT/SMALLINT   → DOUBLE PRECISION (valeurs existantes converties)

        Retourne True si une conversion a eu lieu.
        """
        col_type = self.table.get().get_column_type(column_name)

        if isinstance(value, float):
            if col_type in self._INT_TYPES:
                self._alter_column(column_name, 'DOUBLE PRECISION')
                return True

        elif isinstance(value, str):
            if col_type not in self._NUMERIC_TYPES:
                return False
            float_val = self._try_parse_float(value)
            if float_val is None:
                # Chaîne non convertible → colonne numérique : passer en TEXT
                self._alter_column(column_name, 'TEXT')
                return True
            if col_type in self._INT_TYPES:
                # Convertible en float : fractionnaire → passer en DOUBLE PRECISION
                try:
                    is_whole = float_val == int(float_val)
                except (ValueError, OverflowError):
                    is_whole = False
                if not is_whole:
                    self._alter_column(column_name, 'DOUBLE PRECISION')
                    return True

        return False

    def _alter_column(self, column_name: str, new_type: str):
        self.table.execute(
            f'ALTER TABLE {self.table.table_scheme}.{self.table.table_name} '
            f'ALTER COLUMN "{column_name}" TYPE {new_type} '
            f'USING "{column_name}"::{new_type}'
        )
        schema_cache.invalidate(self.table.table_scheme, self.table.table_name)

    def _clean_value_for_update(self, column_name, value, sql_type: str = None):
        """
        Nettoie une valeur avant insertion/update pour éviter les erreurs de type.
        Convertit les chaînes vides en None pour les colonnes numériques.
        sql_type: type SQL cible connu ('DOUBLE PRECISION', 'BIGINT', etc.)
        """
        _NUMERIC_TYPES = {
            'double precision', 'float', 'real',
            'bigint', 'integer', 'int', 'smallint',
            'numeric', 'decimal',
        }

        if value is None:
            return None

        if isinstance(value, str) and value.strip() == "":
            # Si on connaît le type SQL cible, l'utiliser
            if sql_type and sql_type.lower().strip() in _NUMERIC_TYPES:
                return None
            # Fallback sur les mots-clés dans le nom de colonne
            if any(keyword in column_name.lower() for keyword in [
                'nombre', 'count', 'surface', 'prix', 'cout', 'age', 'annee',
                'temperature', 'taux', 'ratio', 'pourcentage', 'pourcent',
                'latitude', 'longitude', 'coordonnee', 'distance', 'hauteur',
                'largeur', 'longueur', 'volume', 'masse', 'poids', 'densite',
                'cotation', 'note', 'score', 'valeur', 'niveau',
            ]):
                return None
            return value

        return value
    