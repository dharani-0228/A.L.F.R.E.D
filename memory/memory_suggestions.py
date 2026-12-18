import re


# These checks are deliberately conservative. A message that looks sensitive
# is ignored instead of being proposed for long-term storage.
_SENSITIVE_PATTERNS = (
    r"\bpassword\b",
    r"\bpassphrase\b",
    r"\bapi[_ -]?key\b",
    r"\baccess[_ -]?token\b",
    r"\brefresh[_ -]?token\b",
    r"\bsecret\b",
    r"\bprivate[_ -]?key\b",
    r"\bcredentials?\b",
    r"\b(?:cvv|cvc|pin)\b",
    r"\b(?:aadhaar|pan)\b",
    r"\b(?:bank account|credit card|debit card)\b",
    r"\b\d{10}\b",
)

# A suggestion is created only when the message contains a clear signal.
_CATEGORY_PATTERNS = (
    ("preference", (
        r"\bi prefer\b",
        r"\bi like\b",
        r"\bi dislike\b",
        r"\bi don't like\b",
        r"\bmy preference is\b",
        r"\bmy preferred\b",
    )),
    ("instruction", (
        r"\balways\b",
        r"\bnever\b",
        r"\bfrom now on\b",
        r"\bwhen helping me\b",
        r"\bplease remember to\b",
    )),
    ("project", (
        r"\bi am building\b",
        r"\bi'm building\b",
        r"\bmy project\b",
        r"\bi am working on\b",
        r"\bi'm working on\b",
    )),
    ("personal", (
        r"\bi am a student\b",
        r"\bi'm a student\b",
        r"\bi study\b",
        r"\bi work as\b",
        r"\bmy role is\b",
    )),
)

_MAX_SUGGESTION_LENGTH = 500


def detect_memory_suggestion(message):
    """
    Return a proposed memory, or None when the message is not suitable.

    This function never writes to the database. The caller must obtain the
    user's approval and call save_memory separately.
    """
    if not isinstance(message, str):
        return None

    information = message.strip()

    if not information or len(information) > _MAX_SUGGESTION_LENGTH:
        return None

    lowered = information.lower()

    if any(re.search(pattern, lowered) for pattern in _SENSITIVE_PATTERNS):
        return None

    for category, patterns in _CATEGORY_PATTERNS:
        if any(re.search(pattern, lowered) for pattern in patterns):
            return {
                "information": information,
                "category": category,
            }

    return None
