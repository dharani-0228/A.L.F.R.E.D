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

    def test_search_returns_relevant_memory(self):
        save_memory("My favourite programming language is Python.")
        save_memory("I prefer dark mode in my code editor.")
        results = search_memories("Help me with Python programming")
        self.assertEqual(len(results), 1)
        self.assertIn("Python", results[0][1])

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
