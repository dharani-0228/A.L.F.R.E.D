import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from core.storage import data_directory, migrate_sqlite_database


# Runtime memory lives in the central data folder. The legacy file is copied
# with SQLite's backup API on first use and is intentionally left untouched.
DEFAULT_DATABASE_PATH = data_directory() / "memory" / "alfred_memory.db"
DATABASE_PATH = DEFAULT_DATABASE_PATH
LEGACY_DATABASE_PATH = Path(__file__).resolve().parent / "alfred_memory.db"


@contextmanager
def _database_connection():
    """Migrate legacy memory safely, then close every SQLite connection."""
    if DATABASE_PATH == DEFAULT_DATABASE_PATH:
        migrate_sqlite_database(LEGACY_DATABASE_PATH, DATABASE_PATH)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    try:
        connection.execute("PRAGMA busy_timeout = 10000")
        with connection:
            yield connection
    finally:
        connection.close()

MEMORY_CATEGORIES = ("general", "preference", "project", "personal", "instruction")

# Common words carry little meaning when matching a question to a memory.
_SEARCH_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could",
    "do", "does", "for", "from", "how", "i", "in", "is", "it", "me",
    "my", "of", "on", "or", "please", "the", "this", "to", "was",
    "what", "when", "where", "which", "who", "why", "with", "would",
    "you", "your", "help", "tell", "about"
}

# Small, explicit synonym groups help match differently worded requests.
# This is still keyword search, not semantic or AI-based understanding.
_SEARCH_WORD_NORMALISATIONS = {
    "brief": "concise",
    "briefly": "concise",
    "concise": "concise",
    "concisely": "concise",
    "short": "concise",
    "explain": "explain",
    "explains": "explain",
    "explained": "explain",
    "explaining": "explain",
    "explanation": "explain",
    "explanations": "explain",
}


def _normalise_search_word(word):
    """Map a small set of common word variations to a shared search term."""
    word = word.lower()
    return _SEARCH_WORD_NORMALISATIONS.get(word, word)


def initialise_memory():

    with _database_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                information TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                category TEXT NOT NULL DEFAULT 'general'
            )
        """)

        # Upgrade older databases without deleting existing memories.
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(memories)")
        }

        if "category" not in columns:
            connection.execute(
                "ALTER TABLE memories ADD COLUMN category TEXT NOT NULL DEFAULT 'general'"
            )

        # Keep replaced versions so a user can review what changed.
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memory_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_id INTEGER NOT NULL,
                information TEXT NOT NULL,
                category TEXT NOT NULL,
                replaced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_memory(information, category="general"):

    if not isinstance(information, str) or not information.strip():
        return "Please provide information to save."

    if not isinstance(category, str):
        return "Invalid memory category."

    category = category.strip().lower()

    if category not in MEMORY_CATEGORIES:
        allowed = ", ".join(MEMORY_CATEGORIES)
        return f"Invalid category. Choose: {allowed}."

    initialise_memory()

    with _database_connection() as connection:
        connection.execute(
            "INSERT INTO memories (information, category) VALUES (?, ?)",
            (information.strip(), category)
        )

    return f"Information saved successfully under '{category}'."


def get_memories(category=None):

    initialise_memory()

    with _database_connection() as connection:
        if category is None:
            results = connection.execute(
                "SELECT id, information, created_at, category FROM memories ORDER BY id"
            ).fetchall()
        else:
            category = str(category).strip().lower()
            if category not in MEMORY_CATEGORIES:
                return []
            results = connection.execute(
                "SELECT id, information, created_at, category FROM memories WHERE category = ? ORDER BY id",
                (category,)
            ).fetchall()

    return results


def search_memories(query, limit=5, category=None):
    """
    Return saved memories that share meaningful words with the query.
    This is a lightweight local search, not semantic/AI-based search.
    """
    if not isinstance(query, str) or not query.strip():
        return []

    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 5

    if limit < 1:
        return []

    memories = get_memories(category=category)
    if category is not None and not memories:
        return []

    query_words = {
        _normalise_search_word(word)
        for word in re.findall(r"\b[a-zA-Z0-9_]{3,}\b", query)
        if word.lower() not in _SEARCH_STOP_WORDS
    }

    if not query_words:
        return []

    ranked_results = []

    for record in memories:
        memory_words = {
            _normalise_search_word(word)
            for word in re.findall(r"\b[a-zA-Z0-9_]{3,}\b", record[1])
            if word.lower() not in _SEARCH_STOP_WORDS
        }

        matched_words = query_words.intersection(memory_words)

        if matched_words:
            ranked_results.append((len(matched_words), record))

    ranked_results.sort(
        key=lambda item: (item[0], item[1][0]),
        reverse=True
    )

    return [record for _, record in ranked_results[:limit]]


def delete_memory(memory_id):

    initialise_memory()

    with _database_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ?",
            (memory_id,)
        )

    return cursor.rowcount > 0


def replace_memory(memory_id, new_information):
    """Archive the old text, then replace it without deleting its memory ID."""
    if not isinstance(new_information, str) or not new_information.strip():
        return False

    initialise_memory()

    with _database_connection() as connection:
        old_record = connection.execute(
            "SELECT information, category FROM memories WHERE id = ?",
            (memory_id,)
        ).fetchone()

        if old_record is None:
            return False

        connection.execute(
            """INSERT INTO memory_history (memory_id, information, category)
               VALUES (?, ?, ?)""",
            (memory_id, old_record[0], old_record[1])
        )
        connection.execute(
            "UPDATE memories SET information = ? WHERE id = ?",
            (new_information.strip(), memory_id)
        )

    return True


def get_memory_history():
    """Return archived memory versions, newest first."""
    initialise_memory()

    with _database_connection() as connection:
        return connection.execute(
            """SELECT memory_id, information, category, replaced_at
               FROM memory_history ORDER BY id DESC"""
        ).fetchall()
