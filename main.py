from ai_engine.ai_router import ask_ai

from memory.long_term_memory import (
    save_memory,
    get_memories,
    delete_memory
)


def main():

    current_mode = "auto"

    print("=" * 45)
    print("          ALFRED AI SYSTEM")
    print("=" * 45)

    print("ALFRED is online.")
    print("Local AI: NVIDIA Nemotron")
    print("Cloud AI: Groq")
    print(f"AI mode: {current_mode.upper()}")
    print("Commands: mode local | mode cloud | mode auto")
    print("Type 'mode' to check the current mode.")
    print("Type 'exit' to shut down.")
    print("Type 'memories' to view saved information.")

    while True:

        print()
        user_message = input("YOU: ").strip()

        if user_message.lower() == "exit":
            print("ALFRED: Goodbye!")
            break

        if not user_message:
            continue

        # Change or display the AI mode.
        if user_message.lower() == "mode":
            print(f"ALFRED: Current AI mode is {current_mode.upper()}.")
            continue

        if user_message.lower().startswith("mode "):
            requested_mode = user_message.lower().split()

            if len(requested_mode) != 2 or requested_mode[1] not in ("local", "cloud", "auto"):
                print("ALFRED: Use 'mode local', 'mode cloud', or 'mode auto'.")
                continue

            current_mode = requested_mode[1]

            if current_mode == "local":
                print("ALFRED: Local mode activated. NVIDIA Nemotron will handle your requests.")
            elif current_mode == "cloud":
                print("ALFRED: Cloud mode activated. Groq will handle your requests.")
                print("ALFRED: Avoid sending passwords, API keys, or other sensitive information in cloud mode.")
            else:
                print("ALFRED: Automatic mode activated. I will select the AI for each request.")

            continue

        if user_message.lower().startswith("remember:"):

            information = user_message[9:].strip()

            if information:
                print("ALFRED:", save_memory(information))
            else:
                print("ALFRED: Please provide information to remember.")

            continue

        if user_message.lower() == "memories":

            records = get_memories()

            if not records:
                print("ALFRED: Your memory is currently empty.")
            else:
                print("ALFRED: Your saved memories:")

                for record in records:
                    print(f"ID: {record[0]} | {record[1]}")

            continue

        if user_message.lower().startswith("forget:"):

            memory_id = user_message[7:].strip()

            try:
                deleted = delete_memory(int(memory_id))

                if deleted:
                    print("ALFRED: Memory deleted successfully.")
                else:
                    print("ALFRED: Memory ID not found.")

            except ValueError:
                print("ALFRED: Please provide a valid memory ID.")

            continue

        print("\nALFRED: Thinking...")

        response = ask_ai(user_message, model=current_mode)

        print("\nALFRED:", response)


if __name__ == "__main__":
    main()
