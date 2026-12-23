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



def test_concurrent_local_turns_keep_conversation_history_ordered(monkeypatch):
    import threading

    local_ai.reset_conversation_history()
    monkeypatch.setattr(local_ai, "search_memories", lambda *_args, **_kwargs: [])

    first_request_started = threading.Event()
    release_first_request = threading.Event()
    request_payloads = []
    results = {}

    class FakeResponse:
        def __init__(self, answer):
            self.answer = answer

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({
                "message": {"role": "assistant", "content": self.answer}
            }).encode("utf-8")

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        request_payloads.append(payload)
        request_number = len(request_payloads)
        if request_number == 1:
            first_request_started.set()
            assert release_first_request.wait(5)
        return FakeResponse(f"answer-{request_number}")

    monkeypatch.setattr(local_ai.urllib.request, "urlopen", fake_urlopen)

    first = threading.Thread(
        target=lambda: results.setdefault("first", local_ai.ask_local_ai("first question"))
    )
    second = threading.Thread(
        target=lambda: results.setdefault("second", local_ai.ask_local_ai("second question"))
    )

    first.start()
    assert first_request_started.wait(2)
    second.start()
    release_first_request.set()
    first.join(5)
    second.join(5)

    assert not first.is_alive()
    assert not second.is_alive()
    assert results == {"first": "answer-1", "second": "answer-2"}
    second_messages = request_payloads[1]["messages"]
    assert [item["content"] for item in second_messages[1:]] == [
        "first question",
        "answer-1",
        "second question",
    ]
