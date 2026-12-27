import re

from ai_engine.local_ai import ask_local_ai
from ai_engine.cloud_ai import ask_cloud_ai


# These patterns identify requests that may contain the user's sensitive data.
# Keep this list focused: words such as "private" or "memory" can also describe
# ordinary programming concepts and should not automatically force local mode.
PRIVATE_PATTERNS = (
    r"\b(?:password|passcode|api key|api token|access token|secret key|credential)\b",
    r"\b(?:credit card|debit card|account number|aadhaar|pan card)\b",
    r"\b(?:private|personal)\s+(?:information|data|details|records|messages|files|conversation)\b",
    r"\b(?:my|our)\s+(?:email(?:s)?|phone(?: number)?|mobile(?: number)?|address|bank account|bank statement|medical records?|health records?|finances?)\b",
    r"\b(?:read|summari[sz]e|review|search|reply to)\s+(?:my|our)\s+emails?\b",
    r"\b(?:remember|forget)\s*:",
    r"\b(?:my|our)\s+(?:(?:saved|project|work|college|personal)\s+)?(?:memories|notes|documents|files|photos|pictures|downloads)\b",
    r"\bmy\s+(?:medical|health|banking|financial)\s+(?:information|records|details|data|account)\b",
)

# Requests needing internet access or fresh information belong on cloud AI,
# where Groq's built-in browser_search tool is available.
WEB_SEARCH_PATTERNS = (
    r"\b(?:search|browse) (?:the )?(?:web|internet)\b",
    r"\b(?:look up|find)\b.{0,50}\b(?:online|on the web|internet|website|sources?)\b",
    r"\b(?:latest|current|today|tonight|this week|this month|recent|breaking|up[- ]to[- ]date|live)\b",
    r"\b(?:weather|news|stock price|exchange rate|flight status|traffic|sports score|election results)\b",
)

# These patterns identify requests that commonly need deeper reasoning.
# They are checked only after the privacy patterns.
COMPLEX_PATTERNS = (
    r"\b(?:debug|debugging|troubleshoot|refactor|optimi[sz]e|analy[sz]e|analysis|compare|evaluate|architecture|algorithm)\b",
    r"\b(?:write|create|implement|build|generate)\b.{0,60}\b(?:code|function|class|script|program|application|app|api)\b",
    r"\b(?:explain|describe|walk me through)\b.{0,100}\b(?:in detail|how .{1,50} works|architecture|algorithm|private methods|memory management)\b",
    r"\bdesign\s+(?:a|an)\s+(?:system|architecture|algorithm|application|app)\b",
)


def _matches_any(patterns, message):
    """Return True when any case-insensitive pattern matches the message."""
    return any(re.search(pattern, message, re.IGNORECASE) for pattern in patterns)


def classify_task(message):
    """
    Choose a model for AUTO mode.

    Sensitive-data indicators take priority. Complex tasks use cloud AI.
    Unmatched tasks stay local. This is a practical heuristic, not a
    guarantee that every sensitive message will be detected.
    """
    if not isinstance(message, str) or not message.strip():
        return "local"

    # Privacy always takes priority over task complexity.
    if _matches_any(PRIVATE_PATTERNS, message):
        return "local"

    if _matches_any(WEB_SEARCH_PATTERNS, message):
        return "cloud"

    if _matches_any(COMPLEX_PATTERNS, message):
        return "cloud"

    # Keep ordinary conversation and simple tasks on the local model.
    return "local"


def ask_ai(message, model="auto", on_chunk=None, on_route=None):
    """Route a request without allowing explicit Cloud mode to bypass privacy rules."""
    if not isinstance(message, str) or not message.strip():
        return "ALFRED: Please provide a valid message."

    requested_model = model.casefold() if isinstance(model, str) else ""
    if requested_model not in ("auto", "local", "cloud"):
        return "Unknown AI model requested."

    # Privacy rules apply even when the person explicitly selected Cloud.
    # A model preference must never override the sensitive-data safeguard.
    if _matches_any(PRIVATE_PATTERNS, message):
        selected_model = "local"
    elif requested_model == "auto":
        selected_model = classify_task(message)
    else:
        selected_model = requested_model

    if selected_model == "local":
        if on_route:
            on_route("local")
        return ask_local_ai(message, on_chunk=on_chunk) if on_chunk else ask_local_ai(message)

    cloud_response = ask_cloud_ai(message)

    error_messages = (
        "Groq API key is missing",
        "Groq model is not on ALFRED's approved model list",
        "Groq local safety limit reached",
        "Groq free-tier limit reached",
        "Groq connection unavailable",
        "Groq HTTP error",
        "Groq request failed"
    )

    if isinstance(cloud_response, str) and cloud_response.startswith(error_messages):

        print("\nGROQ DIAGNOSTIC:", cloud_response)

        print(
            "\nALFRED: Cloud unavailable or limit reached."
            "\nSwitching to local NVIDIA Nemotron..."
        )

        if on_route:
            on_route("local")
        return ask_local_ai(message, on_chunk=on_chunk) if on_chunk else ask_local_ai(message)

    if on_route:
        on_route("cloud")
    return cloud_response
