import json
import urllib.request
import urllib.error
import threading

from ai_engine.ollama_service import start_ollama_after_connection_error
from core.personality import personality_with_current_time
from memory.long_term_memory import search_memories


MODEL = "nemotron-3-nano:4b"
OLLAMA_URL = "http://localhost:11434/api/chat"

conversation_history = []
_conversation_lock = threading.RLock()


def reset_conversation_history():
    """Clear the current local chat context when the user starts a new chat."""
    with _conversation_lock:
        conversation_history.clear()


def _ask_local_ai_serialized(message, on_chunk=None):

    # Build the next conversation without saving it until a valid answer
    # has been received. This prevents failed/empty turns from polluting
    # future prompts.
    next_history = conversation_history[-19:] + [{
        "role": "user",
        "content": message
    }]

    try:
        # Retrieve only memories that appear relevant to this request.
        # Memory search stays local and does not make an extra AI/API call.
        relevant_memories = search_memories(message, limit=5)

        memory_context = ""

        if relevant_memories:
            memory_context = "\n\nRELEVANT USER MEMORIES:\n"

            for record in relevant_memories:
                memory_context += f"- {record[1]}\n"

        # Combine personality and relevant saved memories.
        system_prompt = personality_with_current_time() + memory_context

        messages = [
            {
                "role": "system",
                "content": system_prompt
            }
        ] + next_history

        data = {
            "model": MODEL,
            "messages": messages,
            "stream": on_chunk is not None,
            "keep_alive": "30m",
            # Ollama supports this top-level parameter for thinking models.
            # We want the final answer in message.content, not a thinking trace.
            "think": False
        }

        request_data = json.dumps(data).encode("utf-8")

        request = urllib.request.Request(
            OLLAMA_URL,
            data=request_data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        # Start Ollama only if the local server is not already running.
        try:
            response = urllib.request.urlopen(request, timeout=120)
        except urllib.error.URLError as error:
            if not start_ollama_after_connection_error(error):
                raise
            response = urllib.request.urlopen(request, timeout=120)

        with response as response_body:
            if on_chunk is None:
                result = json.loads(response_body.read().decode("utf-8"))
            else:
                response = response_body
                parts = []
                completed = False
                for line in response:
                    if not line.strip():
                        continue
                    event = json.loads(line.decode("utf-8"))
                    if event.get("error"):
                        raise ValueError("Ollama streaming error")
                    piece = event.get("message", {}).get("content", "")
                    if piece:
                        parts.append(piece)
                        on_chunk(piece)
                    if event.get("done"):
                        completed = True
                        break
                if not completed:
                    raise ValueError("Incomplete Ollama response")
                result = {"message": {"content": "".join(parts)}}

        assistant_message = result.get("message", {})
        answer = assistant_message.get("content", "")

        if not isinstance(answer, str) or not answer.strip():
            # Do not expose or use the separate reasoning/thinking field
            # as a user-facing answer.
            print(
                "NEMOTRON DIAGNOSTIC: Ollama returned an empty "
                "message.content field."
            )
            return (
                "Nemotron returned an empty response. "
                "Please try again."
            )

        # Save only completed, non-empty exchanges.
        conversation_history.extend([
            next_history[-1],
            {
                "role": "assistant",
                "content": answer
            }
        ])

        # Keep the in-memory conversation bounded.
        del conversation_history[:-20]

        return answer

    except urllib.error.URLError as error:
        return f"Connection error: {error}"

    except (KeyError, TypeError, ValueError) as error:
        print("NEMOTRON RESPONSE ERROR:", type(error).__name__)
        return "Nemotron returned an invalid response."

    except Exception as error:
        print("NEMOTRON ERROR:", type(error).__name__)
        return f"Error: {error}"



def ask_local_ai(message, on_chunk=None):
    """Run one local turn at a time so shared conversation history stays ordered.

    Ollama serves one local conversation for this ALFRED instance. Serialising
    requests prevents two callers from building prompts from the same stale
    history and then appending their replies in the wrong order.
    """
    with _conversation_lock:
        return _ask_local_ai_serialized(message, on_chunk=on_chunk)
