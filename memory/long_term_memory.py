
import sqlite3
from pathlib import Path


# Store ALFRED's memory inside the project folder.
DATABASE_PATH = Path(__file__).resolve().parent / "alfred_memory.db"


def initialise_memory():

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                information TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_memory(information):

    initialise_memory()

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            "INSERT INTO memories (information) VALUES (?)",
            (information,)
        )

    return "Information saved successfully."


def get_memories():

    initialise_memory()

    with sqlite3.connect(DATABASE_PATH) as connection:
        results = connection.execute(
            "SELECT id, information, created_at FROM memories ORDER BY id"
        ).fetchall()

    return results


def delete_memory(memory_id):

    initialise_memory()

    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ?",
            (memory_id,)
        )

    return cursor.rowcount > 0
