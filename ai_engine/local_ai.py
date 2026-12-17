
import json
import urllib.request
import urllib.error

from core.personality import ALFRED_PERSONALITY
from memory.long_term_memory import get_memories


MODEL = "nemotron-3-nano:4b"
OLLAMA_URL = "http://localhost:11434/api/chat"

conversation_history = []


def ask_local_ai(message):

    conversation_history.append({
        "role": "user",
        "content": message
    })

    # Retrieve saved long-term memories.
    saved_memories = get_memories()

    memory_context = ""

    if saved_memories:
        memory_context = "\n\nUSER'S SAVED MEMORIES:\n"

        for record in saved_memories[-20:]:
            memory_context += f"- {record[1]}\n"

    # Combine personality and saved memories.
    system_prompt = ALFRED_PERSONALITY + memory_context

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ] + conversation_history[-20:]

    data = {
        "model": MODEL,
        "messages": messages,
        "stream": False
    }

    request_data = json.dumps(data).encode("utf-8")

    request = urllib.request.Request(
        OLLAMA_URL,
        data=request_data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))

        answer = result["message"]["content"]

        conversation_history.append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except urllib.error.URLError as error:
        conversation_history.pop()
        return f"Connection error: {error}"

    except Exception as error:
        conversation_history.pop()
        return f"Error: {error}"
