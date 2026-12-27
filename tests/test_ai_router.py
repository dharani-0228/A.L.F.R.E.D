import unittest
from unittest.mock import patch

from ai_engine.ai_router import classify_task, ask_ai


class TestALFREDRouter(unittest.TestCase):

    def test_simple_task_uses_local(self):
        self.assertEqual(classify_task("Hello ALFRED"), "local")

    def test_password_request_uses_local(self):
        self.assertEqual(classify_task("What is my password?"), "local")

    def test_personal_data_overrides_complexity(self):
        self.assertEqual(
            classify_task("Analyze my bank statement and explain the errors"),
            "local"
        )

    def test_complex_debugging_uses_cloud(self):
        self.assertEqual(
            classify_task("Debug this Python error and explain how to fix it"),
            "cloud"
        )

    def test_code_generation_uses_cloud(self):
        self.assertEqual(
            classify_task("Write a Python function to sort these records"),
            "cloud"
        )

    def test_comparison_uses_cloud(self):
        self.assertEqual(
            classify_task("Compare Python and Java for backend development"),
            "cloud"
        )

    def test_technical_word_alone_does_not_force_local(self):
        # "Private" is a programming concept here, not personal information.
        self.assertEqual(
            classify_task("Explain private methods in Python"),
            "cloud"
        )

    def test_saved_user_memories_and_files_stay_local(self):
        self.assertEqual(
            classify_task("Review my saved memories and summarize the important points"),
            "local"
        )
        self.assertEqual(
            classify_task("Analyze my project documents and compare the requirements"),
            "local"
        )

    def test_memory_word_alone_does_not_force_local(self):
        # This is a programming question, not a request about saved user memory.
        self.assertEqual(
            classify_task("Explain how memory management works in Python"),
            "cloud"
        )

    def test_email_composition_is_not_assumed_sensitive(self):
        self.assertEqual(
            classify_task("Write a polite email to my professor asking for an extension"),
            "local"
        )

    @patch("ai_engine.ai_router.ask_local_ai")
    def test_local_routing(self, mock_local):
        mock_local.return_value = "Local response"

        response = ask_ai("Hello ALFRED")

        mock_local.assert_called_once()
        self.assertEqual(response, "Local response")

    @patch("ai_engine.ai_router.ask_cloud_ai")
    def test_cloud_routing(self, mock_cloud):
        mock_cloud.return_value = "Cloud response"

        response = ask_ai("Debug this Python error")

        mock_cloud.assert_called_once()
        self.assertEqual(response, "Cloud response")

    @patch("ai_engine.ai_router.ask_local_ai")
    @patch("ai_engine.ai_router.ask_cloud_ai")
    def test_cloud_failure_fallback(self, mock_cloud, mock_local):
        mock_cloud.return_value = "Groq connection unavailable."
        mock_local.return_value = "Local fallback response"

        response = ask_ai("Debug this Python error")

        mock_cloud.assert_called_once()
        mock_local.assert_called_once()
        self.assertEqual(response, "Local fallback response")

    def test_invalid_mode_is_rejected(self):
        self.assertEqual(
            ask_ai("Hello ALFRED", model="unknown"),
            "Unknown AI model requested."
        )

    @patch("ai_engine.ai_router.ask_local_ai")
    @patch("ai_engine.ai_router.ask_cloud_ai")
    def test_sensitive_request_stays_local_even_when_cloud_is_selected(
        self, mock_cloud, mock_local
    ):
        mock_local.return_value = "Local privacy-safe response"
        routes = []

        response = ask_ai(
            "Summarize my emails with the latest updates",
            model="cloud",
            on_route=routes.append,
        )

        mock_cloud.assert_not_called()
        mock_local.assert_called_once()
        self.assertEqual(response, "Local privacy-safe response")
        self.assertEqual(routes, ["local"])


if __name__ == "__main__":
    unittest.main(verbosity=2)



def test_explicit_web_search_uses_cloud():
    assert classify_task("Search the web for the latest NVIDIA announcements") == "cloud"


def test_current_information_uses_cloud():
    assert classify_task("What is the current weather in Coimbatore?") == "cloud"


def test_private_request_stays_local_even_when_it_mentions_latest():
    assert classify_task("Summarize my emails with the latest updates") == "local"
