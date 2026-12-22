# How JARVIS works

## The path of a message

```mermaid
flowchart LR
    You -->|message| API["api/<br>checks the request"]
    API --> Chat["services/chat_service.py<br>runs the conversation"]
    Chat <-->|history| Store["database/<br>remembers turns"]
    Chat --> Client["services/ollama_client.py<br>talks to Ollama"]
    Client <--> Ollama["Ollama<br>runs qwen3:4b"]
```

| Folder | Job |
| --- | --- |
| `backend/api/` | Web addresses, and turning errors into responses. No chat logic |
| `backend/services/` | The chat logic, the context window and the Ollama connection |
| `backend/database/` | Where conversations are stored |
| `backend/models/` | The shape of the data |
| `backend/config/` | Settings and the instructions that give JARVIS its character |
| `scripts/` | The terminal chat |
| `tests/` | Automated tests with a pretend Ollama, plus a few with the real model |

Each part only knows the one next to it. Phase 3 can replace the store with SQLite without touching the chat logic, and Phase 2 can add a web page without changing the backend.

## Ideas worth knowing

**The model has no memory.** Every request starts from nothing. JARVIS seems to remember because it sends the earlier messages again each time. This is what `conversation_id` is for.

**Tokens and the context window.** A model reads and writes in tokens, pieces of about three quarters of an English word. The context window is the most it can handle at once: 4,096 tokens here, shared by the instructions, the history and the reply. A bigger window needs more RAM and more reading time.

**Streaming.** The model writes one token at a time. Showing each one as it arrives makes a ten-second reply feel responsive.

**Async.** While one request waits for the model, the server can still answer others, such as health checks.

## Decisions

### Quick replies from a model that always reasons

The `qwen3:4b` download is a thinking-only version: Ollama reports `"thinking": {"values": [true]}` for it. Asking for `"think": false` does not stop the reasoning. It only removes the label, so the reasoning ends up inside the answer.

These were tried with the real model:

| Approach | Result |
| --- | --- |
| `think: false` | Reasoning leaks into the answer |
| `/no_think` in the message | Reasoning leaks into the answer |
| An empty thinking block | Reasoning leaks into the answer |
| `think: true` | Clean, but the reasoning alone can take a minute or more on a CPU |
| Forcing a JSON reply | Direct answers, but the text would have to be unpacked while streaming |
| A short finished thought, then `think: true` | Mostly direct, but long requests such as "write a 400-word story" restarted the reasoning and never got an answer |
| **The same, in the exact layout the model was trained on** | **Direct answers in all 18 tries, starting in about two seconds** |

So for a normal message, JARVIS sends the model a one-line thought that is already finished (`QUICK_REPLY_THOUGHT`), and the model continues with its answer. The layout matters more than the wording: the thought needs a line break on each side and a blank line after it.

Eighteen tries are not proof that it never happens, so there is a guard. If the model starts reasoning again anyway, JARVIS stops it after 24 tokens, hands that back as finished and asks again, up to three times.

With `"think": true` it reasons for real, up to `JARVIS_THINK_TOKENS`. If it reaches that limit, JARVIS passes the reasoning back as finished in the same way and asks for the answer.

`ollama_client.py` asks Ollama what each model supports. A model whose reasoning can be switched off, or that has none, is simply asked in the normal way.

### Trimming long conversations rarely, but by a lot

Ollama re-reads a prompt only from the first point where it changed. In a growing conversation that is just the newest messages. Dropping one old message every time would change the beginning on every request, and force a full re-read that can take a minute. JARVIS drops down to half the available space instead, so the next several replies stay fast. The full conversation is still stored.

### Checking for problems before the reply starts

A streamed reply has already sent "200 OK" before its first word. JARVIS looks the model up first, which takes about 20 ms, so "Ollama is not running" and "model not installed" are still proper HTTP errors.

### Saving a turn only when it is complete

A question and its answer are saved together. If Ollama fails or you leave part-way, nothing is saved and the conversation carries on as if that message was never sent. Leaving also stops the model, so it does not keep using the CPU.

### Conversations in memory for now

Phase 3 is about memory and brings SQLite. Until then a small class with four methods does the job, and SQLite can replace it behind the same methods.

### Safe by default

JARVIS listens only on `127.0.0.1` and refuses requests addressed to any other host name, which stops a malicious website from reaching it through your browser. Messages are never written to the log.
