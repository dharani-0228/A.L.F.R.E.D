"""Resolve named websites or explicit domains for browser opening."""
import re
from urllib.parse import quote_plus

SITES = {
    "amazon": "https://www.amazon.in/",
    "amazon india": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/",
    "google maps": "https://maps.google.com/",
    "google drive": "https://drive.google.com/",
    "microsoft": "https://www.microsoft.com/",
    "stackoverflow": "https://stackoverflow.com/",
    "youtube": "https://www.youtube.com/",
    "google": "https://www.google.com/",
    "gmail": "https://mail.google.com/",
    "github": "https://github.com/",
    "chatgpt": "https://chatgpt.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "instagram": "https://www.instagram.com/",
    "linkedin": "https://www.linkedin.com/",
    "netflix": "https://www.netflix.com/",
    "reddit": "https://www.reddit.com/",
}

def resolve_website(name):
    """Return a known website URL or an explicit domain, otherwise None."""
    name = name.strip().lower()
    for suffix in (" in the browser", " in browser", " in web"):
        if name.endswith(suffix):
            name = name[:-len(suffix)].strip()
            break
    if name in SITES:
        return SITES[name]
    # Accept domain names only, not arbitrary URL schemes or commands.
    if len(name) <= 253 and re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name
    ):
        return "https://" + name + "/"
    return None


def website_search_url(name):
    """Search for an unfamiliar website without guessing its domain."""
    name = name.strip()
    for suffix in (" in the browser", " in browser", " in web"):
        if name.casefold().endswith(suffix):
            name = name[:-len(suffix)].strip()
            break
    if not name or len(name) > 200:
        return None
    return "https://www.google.com/search?q=" + quote_plus(name + " official website")
