# JARVIS

A personal AI assistant that runs entirely on your own computer. Your conversations are never sent to a cloud service.

**Status:** Phase 1 of 7 is complete. JARVIS has a working chat backend with memory within each conversation, health checks, clear error messages and automated tests. The web interface comes next.

| Part | What it does |
| --- | --- |
| [FastAPI](https://fastapi.tiangolo.com/) | The web server that receives messages and sends back replies |
| [Ollama](https://docs.ollama.com/) | Runs the AI model on your computer |
| [Qwen3 4B](https://ollama.com/library/qwen3) | The first model: small enough for a laptop without a graphics card |

## Set up

JARVIS is built and tested on Windows. It should also run on macOS and Linux, but that is untested.

You need [Python 3.12](https://www.python.org/downloads/), [Git](https://git-scm.com/) and [Ollama](https://ollama.com/download), and about 4 GB of free RAM. The commands below are for Windows PowerShell.

1. Download the model (2.5 GB, once):

   ```powershell
   ollama pull qwen3:4b
   ```

2. Get the code:

   ```powershell
   git clone https://github.com/Guru1315/Jarvis.git
   cd Jarvis
   ```

3. Create a private Python environment and install the packages:

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-dev.txt
   ```

   On macOS or Linux, use `python3.12 -m venv .venv`, and `.venv/bin/python` wherever this guide says `.venv\Scripts\python`.

Settings are optional. To change any, copy `.env.example` to `.env` and edit it. Git ignores `.env`, so it stays private.

## Use

Start the server and leave this window open:

```powershell
.venv\Scripts\python -m backend
```

In a second window, from the same folder, start chatting:

```powershell
.venv\Scripts\python scripts\chat.py
```

Type `/think` to turn reasoning on or off, `/new` to start again and `/quit` to leave. Press Ctrl+C in the first window to stop the server.

You can also try every endpoint in your browser at <http://127.0.0.1:8000/docs>.

### Endpoints

| Request | Purpose |
| --- | --- |
| `GET /health` | Is JARVIS running? |
| `GET /health/ollama` | Is Ollama running, and is the model installed? Returns 200 if ready and 503 if not |
| `POST /api/chat` | Send a message and get the whole reply at once |
| `POST /api/chat/stream` | Send a message and get the reply word by word |
| `GET /api/conversations/{id}` | Read a conversation |
| `DELETE /api/conversations/{id}` | Delete a conversation |

A chat request looks like this. Only `message` is required:

```json
{
  "message": "What is my name?",
  "conversation_id": "the id from an earlier reply",
  "think": false
}
```

Leave out `conversation_id` to start a new conversation. Every reply includes the id to send next time.

The streaming endpoint sends [Server-Sent Events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events): `start`, then `thinking` (only with `"think": true`), many `token` events, and `done`. If something breaks part-way, the last event is `error`.

## How fast is it?

JARVIS works without a graphics card, so replies take seconds rather than being instant. On the laptop it was built on (Intel i7-13620H, 16 GB RAM), measured with `qwen3:4b`:

- Short replies start in about 2 to 4 seconds.
- The model writes about 6 tokens a second, roughly 4 words.
- The first message after a break takes several seconds longer, while the model loads.
- In a very long conversation, an occasional reply starts late because the model has to re-read the history.

Set `"think": true` for hard questions. The model then reasons first, which added about a minute in testing.

## Fix problems

Every error has the same shape, with a hint where there is something you can do:

```json
{"error": {"code": "ollama_unavailable", "message": "...", "hint": "Start the Ollama app, or run: ollama serve"}}
```

| Code | Meaning | What to do |
| --- | --- | --- |
| `ollama_unavailable` | Ollama is not running | Start the Ollama app |
| `model_not_installed` | The model is missing | `ollama pull qwen3:4b` |
| `ollama_timeout` | No answer in time | Close heavy programs, or raise `JARVIS_TIMEOUT_SECONDS` |
| `ollama_failed` | Ollama stopped part-way | Try again, and check that Ollama is still running |
| `conversation_not_found` | Unknown conversation | JARVIS was restarted. Start a new conversation |
| `conversation_busy` | It is still answering you | Wait for the reply to finish |
| `message_too_long` | The message does not fit | Shorten it or send it in parts |
| `invalid_input` | The request is malformed | See <http://127.0.0.1:8000/docs> |

If port 8000 is already taken, set `JARVIS_PORT` in `.env`. For the terminal chat, set `JARVIS_SERVER` to the new address.

## Test

```powershell
.venv\Scripts\python -m pytest
```

This takes a few seconds and does not need Ollama. To also test the real model:

```powershell
.venv\Scripts\python -m pytest -m live
```

## Limits in Phase 1

- Conversations are kept in memory, so **they are gone when the server stops**. Phase 3 saves them to disk.
- There is no login. JARVIS only listens on your own computer, and should stay that way until Phase 7.
- A 4B model makes mistakes. Check anything important.
- It cannot browse the web, open files or perform actions yet.

## Roadmap

1. **Chat backend** (done)
2. Web interface: dark, responsive dashboard with chat and history
3. Memory: conversations and preferences saved in SQLite
4. Voice: speak to JARVIS and hear it answer
5. Documents: ask questions about your PDFs
6. Automation: Activepieces workflows and agents, with your approval before any outside action
7. Security and deployment

[docs/architecture.md](docs/architecture.md) explains how the code is organised and why.
