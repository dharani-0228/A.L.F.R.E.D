
from ai_engine.local_ai import ask_local_ai
from ai_engine.cloud_ai import ask_cloud_ai


PRIVATE_KEYWORDS = (
    "my password",
    "my api key",
    "my secret",
    "my personal information",
    "my private information",
    "my saved memories",
    "remember:",
    "forget:",
    "my email",
    "my phone number",
    "my address",
    "my account"
)

COMPLEX_KEYWORDS = (
    "debug",
    "debugging",
    "error",
    "exception",
    "architecture",
    "algorithm",
    "analyze",
    "analysis",
    "compare",
    "complex",
    "optimize",
    "refactor",
    "explain in detail",
    "write code",
    "program",
    "design a system",
    "technical"
)


def classify_task(message):

    text = message.lower()

    # Keep private tasks on the local computer.
    if any(keyword in text for keyword in PRIVATE_KEYWORDS):
        return "local"

    # Send potentially complex tasks to cloud AI.
    if any(keyword in text for keyword in COMPLEX_KEYWORDS):
        return "cloud"

    # Default to local AI.
    return "local"


def ask_ai(message, model="auto"):

    if not isinstance(message, str) or not message.strip():
        return "ALFRED: Please provide a valid message."

    if model == "auto":
        selected_model = classify_task(message)

    elif model in ("local", "cloud"):
        selected_model = model

    else:
        return "Unknown AI model requested."

    print(f"\nALFRED AI ROUTER: Selected {selected_model.upper()} AI")

    if selected_model == "local":
        return ask_local_ai(message)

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

        return ask_local_ai(message)

    return cloud_response
