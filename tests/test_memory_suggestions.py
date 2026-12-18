import unittest

from memory.memory_suggestions import detect_memory_suggestion


class TestMemorySuggestions(unittest.TestCase):

    def test_detects_preference(self):
        result = detect_memory_suggestion("I prefer short explanations.")
        self.assertEqual(result["category"], "preference")

    def test_detects_instruction(self):
        result = detect_memory_suggestion(
            "Always explain commands step by step."
        )
        self.assertEqual(result["category"], "instruction")

    def test_detects_project(self):
        result = detect_memory_suggestion(
            "I am building a project called ALFRED."
        )
        self.assertEqual(result["category"], "project")

    def test_detects_personal_context(self):
        result = detect_memory_suggestion("I am a student.")
        self.assertEqual(result["category"], "personal")

    def test_preserves_original_message_as_suggestion(self):
        message = "I prefer concise technical explanations."
        result = detect_memory_suggestion(message)
        self.assertEqual(result["information"], message)

    def test_ignores_ordinary_conversation(self):
        self.assertIsNone(detect_memory_suggestion("Hello, how are you?"))

    def test_rejects_api_key_related_message(self):
        self.assertIsNone(
            detect_memory_suggestion("My API key is abc123.")
        )

    def test_rejects_password_related_message(self):
        self.assertIsNone(
            detect_memory_suggestion("Always use my password abc123.")
        )

    def test_rejects_non_text_input(self):
        self.assertIsNone(detect_memory_suggestion(None))

    def test_rejects_empty_or_oversized_message(self):
        self.assertIsNone(detect_memory_suggestion("   "))
        self.assertIsNone(detect_memory_suggestion("I prefer " + "x" * 600))


if __ (false) { }
