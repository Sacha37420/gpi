import uuid
from ..Database.BDD import database

TABLE = "temp_files"
SCHEME = "pyabcd"


def _ensure_table():
    db = database(TABLE)
    if not db.exist():
        db.execute(f"""
            CREATE TABLE IF NOT EXISTS {SCHEME}.{TABLE} (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                content BYTEA NOT NULL,
                content_type TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)


def save(filename: str, content: bytes, content_type: str) -> str:
    _ensure_table()
    file_id = str(uuid.uuid4())
    db = database(TABLE)
    db.execute(
        f"INSERT INTO {SCHEME}.{TABLE} (id, filename, content, content_type) VALUES (%s, %s, %s, %s)",
        [file_id, filename, content, content_type]
    )
    return file_id


def read(file_id: str) -> dict:
    db = database(TABLE)
    row = db.executeone(
        f"SELECT filename, content, content_type FROM {SCHEME}.{TABLE} WHERE id = %s",
        [file_id]
    )
    if not row:
        raise ValueError(f"Fichier temporaire introuvable: {file_id}")
    return {"filename": row[0], "content": bytes(row[1]), "content_type": row[2]}


def delete(file_id: str):
    db = database(TABLE)
    db.execute(
        f"DELETE FROM {SCHEME}.{TABLE} WHERE id = %s",
        [file_id]
    )
