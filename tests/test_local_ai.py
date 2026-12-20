import json
import unittest
from unittest.mock import MagicMock, patch

from ai_engine import local_ai


class TestALFREDLocalAI(unittest.TestCase):

    def setUp(self):
        local_ai.conversation_history.clear()

    def tearDown(self):
        local_ai.conversation_history.clear()

    def test_reset_conversation_history_clears_previous_turns(self):
        local_ai.conversation_history.extend([
            {"role": "user", "content": "old question"},
            {"role": "assistant", "content": "old answer"},
        ])

        local_ai.reset_conversation_history()

        self.assertEqual(local_ai.conversation_history, [])

    @patch("ai_engine.local_ai.search_memories", return_value=[])
    @patch("ai_engine.local_ai.urllib.request.urlopen")
    def test_returns_content_and_disables_thinking(
        self,
        mock_urlopen,
        mock_search_memories
    ):
        mock_response = MagicMock()
        mock_response.__enter__.return_value.read.return_value = (
            json.dumps({
                "message": {
                    "role": "assistant",
                    "content": "Hello",
                    "thinking": "Internal reasoning is separate."
                }
            }).encode("utf-8")
        )
        mock_urlopen.return_value = mock_response

        answer = local_ai.ask_local_ai("Say hello")

        self.assertEqual(answer, "Hello")

        request = mock_urlopen.call_args.args[0]
        request_body = json.loads(request.data.decode("utf-8"))

        self.assertIs(request_body["think"], False)
        self.assertEqual(len(local_ai.conversation_history), 2)
        self.assertEqual(
            local_ai.conversation_history[-1]["content"],
            "Hello"
        )

    @patch("ai_engine.local_ai.search_memories", return_value=[])
    @patch("ai_engine.local_ai.urllib.request.urlopen")
    def test_empty_content_is_not_saved_to_history(
        self,
        mock_urlopen,
        mock_search_memories
    ):
        mock_response = MagicMock()
        mock_response.__enter__.return_value.read.return_value = (
            json.dumps({
                "message": {
                    "role": "assistant",
                    "content": "",
                    "thinking": "Reasoning exists, but no final answer."
                }
            }).encode("utf-8")
        )
        mock_urlopen.return_value = mock_response

        answer = local_ai.ask_local_ai("Say hello")

        self.assertIn("empty response", answer.lower())
        self.assertEqual(local_ai.conversation_history, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
