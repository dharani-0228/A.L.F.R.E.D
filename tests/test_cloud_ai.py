import json
import sqlite3
from unittest.mock import MagicMock

from ai_engine import cloud_ai


def test_usage_tracker_records_allowed_request(monkeypatch, tmp_path):
    database = tmp_path / "usage.db"
    monkeypatch.setattr(cloud_ai, "USAGE_DATABASE", database)

    allowed, message = cloud_ai.check_and_record_usage()

    assert allowed is True
    assert message == "Usage allowed."
    with sqlite3.connect(database) as connection:
        count = connection.execute("SELECT COUNT(*) FROM groq_requests").fetchone()[0]
    assert count == 1


def test_legacy_usage_database_is_backed_up_to_central_data_path(
    monkeypatch, tmp_path
):
    legacy = tmp_path / "legacy" / "groq_usage.db"
    destination = tmp_path / "data" / "memory" / "groq_usage.db"
    legacy.parent.mkdir(parents=True)
    old_timestamp = cloud_ai.time.time() - 5
    with sqlite3.connect(legacy) as connection:
        connection.execute("""
            CREATE TABLE groq_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO groq_requests (timestamp) VALUES (?)",
            (old_timestamp,),
        )

    monkeypatch.setattr(cloud_ai, "DEFAULT_USAGE_DATABASE", destination)
    monkeypatch.setattr(cloud_ai, "USAGE_DATABASE", destination)
    monkeypatch.setattr(cloud_ai, "LEGACY_USAGE_DATABASE", legacy)

    allowed, message = cloud_ai.check_and_record_usage()

    assert allowed is True
    assert message == "Usage allowed."
    assert legacy.is_file()
    with sqlite3.connect(destination) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM groq_requests"
        ).fetchone()[0] == 2


def test_usage_tracker_blocks_request_limit(monkeypatch, tmp_path):
    database = tmp_path / "usage.db"
    monkeypatch.setattr(cloud_ai, "USAGE_DATABASE", database)
    now = cloud_ai.time.time()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE groq_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp REAL NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO groq_requests (timestamp) VALUES (?)",
            [(now - 10,) for _ in range(cloud_ai.MAX_REQUESTS_PER_MINUTE)],
        )

    allowed, message = cloud_ai.check_and_record_usage()

    assert allowed is False
    assert "Per-minute" in message


def test_cloud_request_returns_validated_response(monkeypatch):
    monkeypatch.setattr(cloud_ai, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(cloud_ai, "GROQ_BASE_URL", "https://example.test/v1")
    monkeypatch.setattr(cloud_ai, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(cloud_ai, "GROQ_WEB_SEARCH_ENABLED", True)
    monkeypatch.setattr(cloud_ai, "check_and_record_usage", lambda: (True, "allowed"))

    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({
        "choices": [{"message": {"content": "  ALFRED is online.  "}}]
    }).encode("utf-8")
    urlopen = MagicMock(return_value=response)
    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", urlopen)

    answer = cloud_ai.ask_cloud_ai("Introduce yourself")

    assert answer == "ALFRED is online."
    request = urlopen.call_args.args[0]
    assert request.full_url == "https://example.test/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer test-key"
    payload = json.loads(request.data.decode("utf-8"))
    assert payload["tools"] == [{"type": "browser_search"}]


def test_cloud_request_rejects_empty_message(monkeypatch):
    urlopen = MagicMock()
    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", urlopen)

    assert cloud_ai.ask_cloud_ai("  ") == "Groq request failed: message is empty."
    urlopen.assert_not_called()


def test_cloud_request_rejects_empty_response(monkeypatch):
    monkeypatch.setattr(cloud_ai, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(cloud_ai, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(cloud_ai, "check_and_record_usage", lambda: (True, "allowed"))

    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({
        "choices": [{"message": {"content": ""}}]
    }).encode("utf-8")
    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", MagicMock(return_value=response))

    assert cloud_ai.ask_cloud_ai("Hello") == (
        "Groq request failed: the response did not contain usable text."
    )



def test_cloud_request_can_disable_browser_search(monkeypatch):
    monkeypatch.setattr(cloud_ai, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(cloud_ai, "GROQ_BASE_URL", "https://example.test/v1")
    monkeypatch.setattr(cloud_ai, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(cloud_ai, "GROQ_WEB_SEARCH_ENABLED", False)
    monkeypatch.setattr(cloud_ai, "check_and_record_usage", lambda: (True, "allowed"))

    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({
        "choices": [{"message": {"content": "Cloud answer."}}]
    }).encode("utf-8")
    urlopen = MagicMock(return_value=response)
    monkeypatch.setattr(cloud_ai.urllib.request, "urlopen", urlopen)

    assert cloud_ai.ask_cloud_ai("Hello") == "Cloud answer."
    payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
    assert "tools" not in payload
