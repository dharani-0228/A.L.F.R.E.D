from ai_engine.ai_router import ask_ai

from memory.long_term_memory import (
    MEMORY_CATEGORIES,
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
    print("Memory: remember: <information>")
    print("Categorized: remember preference: <information>")
    print("Categories: preference, project, personal, instruction, general")
    print("View: memories | memories preference")
    print("Type 'mode' to check the current mode.")
    print("Type 'exit' to shut down.")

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

        # Save either a general memory or a memory with a category.
        if user_message.lower().startswith("remember "):
            command = user_message[9:]
            category, separator, information = command.partition(":")

            if not separator:
                print("ALFRED: Use 'remember category: information'.")
                continue

            category = category.strip().lower()
            information = information.strip()

            if category not in MEMORY_CATEGORIES:
                print("ALFRED: Choose one of these categories:", ", ".join(MEMORY_CATEGORIES))
            elif not information:
                print("ALFRED: Please provide information to remember.")
            else:
                print("ALFRED:", save_memory(information, category=category))

            continue

        if user_message.lower().startswith("remember:"):

            information = user_message[9:].strip()

            if information:
                print("ALFRED:", save_memory(information))
            else:
                print("ALFRED: Please provide information to remember.")

            continue

        # Show all memories or only one category.
        if user_message.lower() == "memories" or user_message.lower().startswith("memories "):

            parts = user_message.lower().split()
            category = parts[1] if len(parts) == 2 else None

            if len(parts) > 2 or (category and category not in MEMORY_CATEGORIES):
                print("ALFRED: Use 'memories' or 'memories category'.")
                continue

            records = get_memories(category=category)

            if not records:
                print("ALFRED: No saved memories found.")
            else:
                print("ALFRED: Your saved memories:")
                for record in records:
                    print(
                        f"ID: {record[0]} | Category: {record[3]} | "
                        f"{record[1]}"
                    )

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
