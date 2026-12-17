
from ai_engine.ai_router import ask_ai

from memory.long_term_memory import (
    save_memory,
    get_memories,
    delete_memory
)


def main():

    print("=" * 45)
    print("          ALFRED AI SYSTEM")
    print("=" * 45)

    print("ALFRED is online.")
    print("Local AI: NVIDIA Nemotron")
    print("Cloud AI: Groq")
    print("AI routing: Automatic")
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

        response = ask_ai(user_message)

        print("\nALFRED:", response)


if __name__ == "__main__":
    main()
