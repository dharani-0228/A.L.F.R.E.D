
import unittest
from unittest.mock import patch

from ai_engine.ai_router import classify_task, ask_ai


class TestALFREDRouter(unittest.TestCase):

    def test_simple_task_uses_local(self):
        self.assertEqual(classify_task("Hello ALFRED"), "local")

    def test_private_task_uses_local(self):
        self.assertEqual(classify_task("What is my password?"), "local")

    def test_complex_task_uses_cloud(self):
        self.assertEqual(classify_task("Debug this Python error"), "cloud")

    def test_private_task_overrides_complexity(self):
        self.assertEqual(
            classify_task("Debug my password problem"),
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
