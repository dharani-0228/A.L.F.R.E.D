import re
import sqlite3
from pathlib import Path


# Store ALFRED's memory inside the project folder.
DATABASE_PATH = Path(__file__).resolve().parent / "alfred_memory.db"

# Common words carry little meaning when matching a question to a memory.
_SEARCH_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could",
    "do", "does", "for", "from", "how", "i", "in", "is", "it", "me",
    "my", "of", "on", "or", "please", "the", "this", "to", "was",
    "what", "when", "where", "which", "who", "why", "with", "would",
    "you", "your", "help", "tell", "about"
}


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

    if not isinstance(information, str) or not information.strip():
        return "Please provide information to save."

    initialise_memory()

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            "INSERT INTO memories (information) VALUES (?)",
            (information.strip(),)
        )

    return "Information saved successfully."


def get_memories():

    initialise_memory()

    with sqlite3.connect(DATABASE_PATH) as connection:
        results = connection.execute(
            "SELECT id, information, created_at FROM memories ORDER BY id"
        ).fetchall()

    return results


def search_memories(query, limit=5):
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

    query_words = {
        word.lower()
        for word in re.findall(r"\b[a-zA-Z0-9_]{3,}\b", query)
        if word.lower() not in _SEARCH_STOP_WORDS
    }

    if not query_words:
        return []

    memories = get_memories()
    ranked_results = []

    for record in memories:
        memory_words = {
            word.lower()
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

    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ?",
            (memory_id,)
        )

    return cursor.rowcount > 0
