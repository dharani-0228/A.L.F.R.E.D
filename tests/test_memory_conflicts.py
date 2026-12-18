import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory.long_term_memory import (
    initialise_memory,
    save_memory,
    get_memories,
    replace_memory,
    get_memory_history,
)
from memory.memory_conflicts import find_memory_conflicts


class TestMemoryConflicts(unittest.TestCase):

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

    def test_detects_opposite_preference_in_same_category(self):
        save_memory("I prefer short explanations.", category="preference")
        conflicts = find_memory_conflicts(
            "I prefer detailed explanations.",
            "preference"
        )
        self.assertEqual(len(conflicts), 1)
        self.assertIn("short explanations", conflicts[0][1])

    def test_does_not_flag_same_preference(self):
        save_memory("I prefer short explanations.", category="preference")
        self.assertEqual(
            find_memory_conflicts("I prefer concise explanations.", "preference"),
            []
        )

    def test_does_not_compare_different_categories(self):
        save_memory("I prefer short explanations.", category="preference")
        self.assertEqual(
            find_memory_conflicts("I prefer detailed explanations.", "instruction"),
            []
        )

    def test_detects_opposite_like_dislike(self):
        save_memory("I like Python.", category="preference")
        conflicts = find_memory_conflicts("I dislike Python.", "preference")
        self.assertEqual(len(conflicts), 1)

    def test_replacement_archives_old_memory(self):
        save_memory("I prefer short explanations.", category="preference")
        old_id = get_memories()[0][0]

        self.assertTrue(replace_memory(old_id, "I prefer detailed explanations."))

        current = get_memories()
        history = get_memory_history()
        self.assertEqual(current[0][0], old_id)
        self.assertEqual(current[0][1], "I prefer detailed explanations.")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0][0], old_id)
        self.assertEqual(history[0][1], "I prefer short explanations.")

    def test_invalid_replacement_does_not_change_memory(self):
        save_memory("I prefer short explanations.", category="preference")
        old_id = get_memories()[0][0]
        self.assertFalse(replace_memory(old_id, " "))
        self.assertIn("short explanations", get_memories()[0][1])
        self.assertEqual(get_memory_history(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
