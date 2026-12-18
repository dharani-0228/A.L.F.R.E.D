import re

from memory.long_term_memory import get_memories


# Only explicit, common opposites are considered. This conservative list
# intentionally avoids guessing about arbitrary facts.
_OPPOSITE_GROUPS = (
    ({"short", "brief", "concise"}, {"long", "detailed", "thorough", "comprehensive"}),
    ({"formal", "professional"}, {"casual", "informal"}),
    ({"dark"}, {"light"}),
    ({"local"}, {"cloud"}),
    ({"simple"}, {"advanced", "complex"}),
    ({"morning"}, {"evening", "night"}),
)

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "i", "in", "is", "it", "me", "my", "of", "on", "or", "the", "to",
    "with", "prefer", "like", "dislike", "dont", "don't", "want", "would",
    "please", "always", "never", "use", "using", "rather", "than",
}

_NEGATIVE_MARKERS = {"dislike", "avoid", "hate", "dont", "don't", "never"}
_POSITIVE_MARKERS = {"like", "prefer", "want", "always"}


def _words(text):
    return {
        word.lower()
        for word in re.findall(r"[a-zA-Z']{3,}", text)
        if word.lower() not in (_STOP_WORDS - _NEGATIVE_MARKERS - _POSITIVE_MARKERS)
    }


def _has_opposite_terms(old_words, new_words):
    for first_side, second_side in _OPPOSITE_GROUPS:
        if (
            (old_words.intersection(first_side) and new_words.intersection(second_side))
            or (old_words.intersection(second_side) and new_words.intersection(first_side))
        ):
            return True
    return False


def find_memory_conflicts(information, category):
    """
    Return possible same-category conflicts for user review.
    This uses conservative word rules; it cannot understand every contradiction.
    """
    if not isinstance(information, str) or not information.strip():
        return []
    if not isinstance(category, str):
        return []

    category = category.strip().lower()
    new_words = _words(information)
    conflicts = []

    for record in get_memories(category=category):
        old_words = _words(record[1])
        shared_topic = old_words.intersection(new_words)
        if not shared_topic:
            continue

        opposite_terms = _has_opposite_terms(old_words, new_words)
        old_polarity = bool(old_words.intersection(_NEGATIVE_MARKERS))
        new_polarity = bool(new_words.intersection(_NEGATIVE_MARKERS))
        polarity_changed = (
            old_polarity != new_polarity
            and bool(old_words.intersection(_POSITIVE_MARKERS)
                     or new_words.intersection(_POSITIVE_MARKERS))
        )

        if opposite_terms or polarity_changed:
            conflicts.append(record)

    return conflicts
