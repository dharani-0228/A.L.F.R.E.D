
from ai_engine.local_ai import ask_local_ai
from ai_engine.cloud_ai import ask_cloud_ai


def ask_ai(message, model="local"):

    # 1. Use local NVIDIA Nemotron.
    if model == "local":
        return ask_local_ai(message)

    # 2. Use Groq cloud AI.
    elif model == "cloud":

        cloud_response = ask_cloud_ai(message)

        # Detect cloud errors.
        error_messages = (
            "Groq API key is missing",
            "Groq model is not on ALFRED's approved model list",
            "Groq local safety limit reached",
            "Groq free-tier limit reached",
            "Groq connection unavailable",
            "Groq HTTP error",
            "Groq request failed"
        )

        # 3. Automatically fall back to local AI.
        if cloud_response.startswith(error_messages):

            # Display the actual cloud error.
            print("\nGROQ DIAGNOSTIC:", cloud_response)

            print(
                "\nALFRED: Cloud unavailable or limit reached."
                "\nSwitching to local NVIDIA Nemotron..."
            )

            return ask_local_ai(message)

        # 4. Return successful cloud response.
        return cloud_response

    # 5. Handle invalid model selection.
    else:
        return "Unknown AI model requested."
