import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory.long_term_memory import (
    initialise_memory,
    save_memory,
    get_memories,
    delete_memory,
    search_memories,
)


class TestLongTermMemory(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test_memory.db"
        self.path_patcher = patch(
            "memory.long_term_memory.DATABASE_PATH",
            self.database_path
        )
        self.path_patcher.start()
        initialise_memory()

    def tearDown(self):
        self.path_patcher.stop()
        self.temp_dir.cleanup()

    def test_save_and_retrieve_memory(self):
        save_memory("My favourite programming language is Python.")
        records = get_memories()
        self.assertEqual(len(records), 1)
        self.assertIn("Python", records[0][1])
        self.assertEqual(records[0][3], "general")

    def test_save_memory_with_category(self):
        save_memory("I prefer concise explanations.", category="preference")
        records = get_memories(category="preference")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0][3], "preference")

    def test_reject_unknown_category(self):
        result = save_memory("Some information", category="unknown")
        self.assertIn("Invalid category", result)
        self.assertEqual(get_memories(), [])

    def test_search_returns_relevant_memory(self):
        save_memory("My favourite programming language is Python.")
        save_memory("I prefer dark mode in my code editor.")
        results = search_memories("Help me with Python programming")
        self.assertEqual(len(results), 1)
        self.assertIn("Python", results[0][1])

    def test_search_matches_common_word_variations(self):
        save_memory(
            "I prefer short explanations.",
            category="preference"
        )
        results = search_memories("Explain this topic briefly")
        self.assertEqual(len(results), 1)
        self.assertIn("short explanations", results[0][1])

    def test_search_can_filter_by_category(self):
        save_memory("I use Python for projects.", category="project")
        save_memory("I prefer Python tutorials.", category="preference")
        results = search_memories("Python", category="project")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][3], "project")

    def test_search_does_not_return_unrelated_memories(self):
        save_memory("I prefer dark mode in my code editor.")
        results = search_memories("Explain Python decorators")
        self.assertEqual(results, [])

    def test_search_empty_query_returns_no_memories(self):
        save_memory("My favourite programming language is Python.")
        self.assertEqual(search_memories(""), [])

    def test_delete_memory(self):
        save_memory("Temporary information")
        memory_id = get_memories()[0][0]
        self.assertTrue(delete_memory(memory_id))
        self.assertEqual(get_memories(), [])

    def test_existing_database_is_migrated_without_losing_data(self):
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("DROP TABLE memories")
            connection.execute("""
                CREATE TABLE memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    information TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute(
                "INSERT INTO memories (information) VALUES (?)",
                ("Old saved memory",)
            )

        # sqlite3's connection context manager commits but does not close.
        connection.close()

        initialise_memory()
        records = get_memories()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0][1], "Old saved memory")
        self.assertEqual(records[0][3], "general")


if __name__ == "__main__":
    unittest.main(verbosity=2)



def test_legacy_memory_database_is_backed_up_to_central_data_path(tmp_path, monkeypatch):
    from memory import long_term_memory

    legacy = tmp_path / "legacy" / "alfred_memory.db"
    destination = tmp_path / "data" / "memory" / "alfred_memory.db"
    legacy.parent.mkdir(parents=True)
    with sqlite3.connect(legacy) as connection:
        connection.execute("""
            CREATE TABLE memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                information TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute(
            "INSERT INTO memories (information) VALUES (?)",
            ("I prefer concise explanations.",),
        )

    monkeypatch.setattr(long_term_memory, "DEFAULT_DATABASE_PATH", destination)
    monkeypatch.setattr(long_term_memory, "DATABASE_PATH", destination)
    monkeypatch.setattr(long_term_memory, "LEGACY_DATABASE_PATH", legacy)

    records = long_term_memory.get_memories()

    assert len(records) == 1
    assert records[0][1] == "I prefer concise explanations."
    assert records[0][3] == "general"
    assert legacy.is_file()  # original database remains as a recovery copy
    assert destination.is_file()
