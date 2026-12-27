import json
import sqlite3
import time
import urllib.request
import urllib.error

from contextlib import closing
from datetime import datetime
from pathlib import Path

from ai_engine.cloud_config import (
    GROQ_API_KEY,
    GROQ_BASE_URL,
    GROQ_MODEL,
    GROQ_WEB_SEARCH_ENABLED,
)

from core.personality import personality_with_current_time
from core.storage import data_directory, migrate_sqlite_database


MAX_REQUESTS_PER_MINUTE = 8
MAX_REQUESTS_PER_DAY = 80

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_USAGE_DATABASE = data_directory() / "memory" / "groq_usage.db"
USAGE_DATABASE = DEFAULT_USAGE_DATABASE
LEGACY_USAGE_DATABASE = PROJECT_ROOT / "memory" / "groq_usage.db"


def check_and_record_usage():
    """Atomically enforce local Groq request limits and close the DB connection."""
    if USAGE_DATABASE == DEFAULT_USAGE_DATABASE:
        migrate_sqlite_database(LEGACY_USAGE_DATABASE, USAGE_DATABASE)
    USAGE_DATABASE.parent.mkdir(parents=True, exist_ok=True)

    now = time.time()
    local_day_start = datetime.now().astimezone().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()

    with closing(sqlite3.connect(USAGE_DATABASE, timeout=10)) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS groq_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL
            )
        """)

        with connection:
            connection.execute("BEGIN IMMEDIATE")

            connection.execute(
                "DELETE FROM groq_requests WHERE timestamp < ?",
                (now - 172800,)
            )

            minute_count = connection.execute(
                "SELECT COUNT(*) FROM groq_requests WHERE timestamp > ?",
                (now - 60,)
            ).fetchone()[0]

            day_count = connection.execute(
                "SELECT COUNT(*) FROM groq_requests WHERE timestamp >= ?",
                (local_day_start,)
            ).fetchone()[0]

            if minute_count >= MAX_REQUESTS_PER_MINUTE:
                return False, "Per-minute safety limit reached."

            if day_count >= MAX_REQUESTS_PER_DAY:
                return False, "Daily safety limit reached."

            connection.execute(
                "INSERT INTO groq_requests (timestamp) VALUES (?)",
                (now,)
            )

    return True, "Usage allowed."


def ask_cloud_ai(message):
    """Send one approved request to Groq, optionally allowing browser search."""
    if not isinstance(message, str) or not message.strip():
        return "Groq request failed: message is empty."

    if not GROQ_API_KEY:
        return "Groq API key is missing."

    if GROQ_MODEL != "openai/gpt-oss-120b":
        return "Groq model is not on ALFRED's approved model list."

    allowed, reason = check_and_record_usage()

    if not allowed:
        return f"Groq local safety limit reached: {reason}"

    data = {
        "model": GROQ_MODEL,
        "messages": [
            {
                "role": "system",
                "content": personality_with_current_time()
            },
            {
                "role": "user",
                "content": message
            }
        ],
        "temperature": 0.6,
        "max_tokens": 1024
    }

    if GROQ_WEB_SEARCH_ENABLED:
        # Groq executes this built-in tool on its servers. It is available to
        # GPT-OSS 120B, and the model decides whether the request needs a search.
        data["tools"] = [{"type": "browser_search"}]

    request_data = json.dumps(data).encode("utf-8")

    request = urllib.request.Request(
        f"{GROQ_BASE_URL.rstrip('/')}/chat/completions",
        data=request_data,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "ALFRED-Personal-Assistant/1.0"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        answer = result["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            return "Groq request failed: the response did not contain usable text."
        return answer.strip()

    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")

        print("\n========== GROQ ERROR DETAILS ==========")
        print("HTTP STATUS:", error.code)
        print("CONTENT TYPE:", error.headers.get("Content-Type"))
        print("SERVER:", error.headers.get("Server"))
        print("RAW RESPONSE:", repr(error_body[:1500]))
        print("========================================")

        return f"Groq HTTP error: {error.code}"

    except urllib.error.URLError as error:
        print("GROQ CONNECTION ERROR:", error.reason)
        return "Groq connection unavailable."

    except Exception as error:
        print("GROQ INTERNAL ERROR:", type(error).__name__)
        return "Groq request failed."
