
import os
from pathlib import Path

from dotenv import load_dotenv

# Find the main ALFRED project folder.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Load settings from ALFRED's .env file.
ENV_FILE = PROJECT_ROOT / ".env"
load_dotenv(ENV_FILE)

# Groq cloud AI settings.
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

GROQ_BASE_URL = os.getenv(
    "GROQ_BASE_URL",
    "https://api.groq.com/openai/v1"
)

GROQ_MODEL = os.getenv(
    "GROQ_MODEL",
    "openai/gpt-oss-120b"
)

# Groq's built-in browser search is supported by ALFRED's approved GPT-OSS model.
# Keep it available by default; the model decides when browsing is useful.
GROQ_WEB_SEARCH_ENABLED = os.getenv(
    "GROQ_WEB_SEARCH_ENABLED", "true"
).strip().casefold() in {"1", "true", "yes", "on"}


def groq_config_status():

    if not GROQ_API_KEY:
        return "Groq API key is missing."

    if not GROQ_BASE_URL:
        return "Groq API URL is missing."

    if not GROQ_MODEL:
        return "Groq model is not configured."

    return "Groq configuration loaded successfully."
