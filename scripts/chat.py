"""Talk to JARVIS in the terminal. Start the server first: python -m backend

python scripts/chat.py
"""

import getpass
import json
import os
import sys

import httpx2

SERVER = os.environ.get("JARVIS_SERVER", "http://127.0.0.1:8000")
HELP = "Commands: /think turns reasoning on or off, /new starts again, /quit leaves."
GREY, RESET = "\033[90m", "\033[0m"


def ask(
    client: httpx2.Client, message: str, conversation_id: str | None, think: bool
) -> str | None:
    """Print the reply as it arrives and return the conversation id."""
    body = {"message": message, "conversation_id": conversation_id, "think": think}
    with client.stream("POST", "/api/chat/stream", json=body) as response:
        if response.is_error:
            response.read()
            error = response.json()["error"]
            if error["code"] == "login_needed" and sign_in(client):
                return ask(client, message, conversation_id, think)
            show_error(error)
            return conversation_id
        event = ""
        answering = False
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
                if event == "start":
                    conversation_id = data["conversation_id"]
                elif event == "memory":
                    print(f"{GREY}(saved to memory: {data['text']}){RESET}")
                elif event == "thinking":
                    print(f"{GREY}{data['text']}{RESET}", end="", flush=True)
                elif event == "token":
                    if not answering:
                        print("\nJARVIS: " if think else "JARVIS: ", end="")
                        answering = True
                    print(data["text"], end="", flush=True)
                elif event == "done":
                    stats = data["stats"]
                    cut = ", stopped at the length limit" if data["truncated"] else ""
                    print(f"\n{GREY}({stats['seconds']} s{cut}){RESET}\n")
                elif event == "error":
                    show_error(data)
    return conversation_id


def sign_in(client: httpx2.Client) -> bool:
    """The client keeps the key until you leave."""
    print("\nJARVIS is locked. You will not see the password while you type.")
    while password := getpass.getpass("Password (empty to cancel): "):
        response = client.post("/api/login", json={"password": password})
        if response.is_success:
            print()
            return True
        show_error(response.json()["error"])
    return False


def show_error(error: dict) -> None:
    print(f"\nProblem: {error['message']}")
    if error.get("hint"):
        print(f"Hint: {error['hint']}")
    print()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Lets Windows terminals print emoji.
    os.system("")  # Turns on colours in older Windows terminals.
    conversation_id: str | None = None
    think = False
    print(f"JARVIS is listening. {HELP}\n")
    # The server applies its own time limit, so the client can wait as long as needed.
    with httpx2.Client(base_url=SERVER, timeout=None, trust_env=False) as client:
        while True:
            try:
                message = input("You: ").strip()
                if not message:
                    continue
                if message == "/quit":
                    break
                if message == "/new":
                    conversation_id = None
                    print("Started a new conversation.\n")
                elif message == "/think":
                    think = not think
                    state = "on: slower, better for hard questions" if think else "off"
                    print(f"Reasoning is {state}.\n")
                elif message.startswith("/"):
                    print(f"{HELP}\n")
                else:
                    conversation_id = ask(client, message, conversation_id, think)
            except httpx2.ConnectError:
                print(f"\nCannot reach JARVIS at {SERVER}. Start it with: python -m backend\n")
            except httpx2.TransportError:
                print("\nThe connection to JARVIS was lost. Is the server still running?\n")
            except (EOFError, KeyboardInterrupt):
                print()
                break


if __name__ == "__main__":
    main()
