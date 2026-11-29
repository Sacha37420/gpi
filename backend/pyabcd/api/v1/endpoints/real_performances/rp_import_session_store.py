"""
Helper partagé pour la table rp_import_sessions.
Toutes les opérations CRUD sur cette table passent par ce module.
"""
import json
import datetime
from ...Database.BDD import database

SESSION_TABLE = 'rp_import_sessions'


def session_create(session_id: str, user_email: str, group_id: int,
                   temp_table: str, entities: list, data_columns: dict,
                   total_readings: int, filename: str = ''):
    db = database(SESSION_TABLE)
    db.add_row({
        'session_id':        session_id,
        'user_email':        user_email,
        'group_id':          int(group_id),
        'created_at':        datetime.datetime.now().isoformat(timespec='seconds'),
        'temp_table':        temp_table,
        'entities_json':     json.dumps(entities, ensure_ascii=False),
        'data_columns_json': json.dumps(data_columns, ensure_ascii=False),
        'total_readings':    int(total_readings),
        'filename':          filename,
    })


def session_delete(session_id: str):
    try:
        db = database(SESSION_TABLE)
        if db.exist():
            db.delete_rows_where([['session_id', '=', session_id]])
    except Exception:
        pass


def session_list(user_email: str, group_id: int) -> list:
    try:
        db = database(SESSION_TABLE)
        if not db.exist():
            return []
        rows = db.get_rows_where([
            ['user_email', '=', user_email],
            ['group_id',   '=', int(group_id)],
        ])
        result = []
        for row in rows:
            result.append({
                'session_id':    row.get('session_id'),
                'created_at':    row.get('created_at'),
                'total_readings': row.get('total_readings', 0),
                'entities':      json.loads(row.get('entities_json') or '[]'),
                'data_columns':  json.loads(row.get('data_columns_json') or '{}'),
                'filename':      row.get('filename', ''),
            })
        return result
    except Exception:
        return []
