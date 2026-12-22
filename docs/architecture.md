# How JARVIS works

## The path of a message

```mermaid
flowchart LR
    You -->|message| Page["frontend/<br>the dashboard"]
    Page -->|request| API["api/<br>checks the request"]
    API --> Chat["services/chat_service.py<br>runs the conversation"]
    Chat <-->|history, facts| Store["database/<br>one SQLite file"]
    Chat --> Context["services/context.py<br>chooses what the model reads"]
    Chat --> Writer["services/writer.py<br>asks the model for text"]
    Notes["services/note_keeper.py<br>notes on long conversations"] --> Writer
    You -->|voice| Page
    API --> Speech["services/speech.py<br>turns speech into text"]
    Writer <--> Ollama["Ollama<br>runs qwen3:4b"]
```

| Folder | Job |
| --- | --- |
| `frontend/` | The dashboard: one page, one stylesheet and small JavaScript modules |
| `backend/api/` | Web addresses, and turning errors into responses. No chat logic |
| `backend/services/` | The chat logic, the context window, the Ollama connection and speech recognition |
| `backend/database/` | Saves conversations, facts and preferences in SQLite |
| `backend/models/` | The shape of the data |
| `backend/config/` | Settings and the instructions that give JARVIS its character |
| `scripts/` | The terminal chat, and the download of the speech model |
| `tests/` | Automated tests with a pretend Ollama and a pretend speech model, plus a few with the real model |

Each part only knows the one next to it. The dashboard uses the same endpoints as the terminal chat, and only `backend/database/` contains SQL.

Inside `frontend/js/`, each file has one job as well:

| File | Job |
| --- | --- |
| `app.js` | Connects the parts and keeps track of what JARVIS is doing |
| `api.js` | The only file that talks to the backend |
| `turns.js` | Draws one question or one reply |
| `markdown.js` | Turns the model's text into headings, lists, tables and code |
| `history.js` | The list of conversations |
| `memory.js` | The Memory window |
| `dictation.js` | Speaking instead of typing, from the press of the button to the text |
| `microphone.js`, `recorder-worklet.js` | Record sound and notice when you have finished speaking |
| `voice.js` | Reads replies aloud |
| `dom.js` | Two small helpers for creating page elements |

## Ideas worth knowing

**The model has no memory.** Every request starts from nothing. JARVIS seems to remember because it sends the earlier messages again each time. This is what `conversation_id` is for.

**Tokens and the context window.** A model reads and writes in tokens, pieces of about three quarters of an English word. The context window is the most it can handle at once: 4,096 tokens here, shared by the instructions, the history and the reply. A bigger window needs more RAM and more reading time.

**Streaming.** The model writes one token at a time. Showing each one as it arrives makes a ten-second reply feel responsive.

**Server-Sent Events.** Streaming needs a connection that stays open while the server keeps adding to it. Each piece arrives as a named event such as `token` or `done`, and the page adds it to the reply.

**Transactions.** A group of changes that the database saves together or not at all. A question and its answer are one transaction, so a crash can never leave half of them behind.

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

### Notes instead of forgetting

A long conversation does not fit in the context window. Phase 1 simply left out the oldest messages, so JARVIS forgot how the conversation began. Now `note_keeper.py` asks the model to write short notes, and sends those in place of the oldest messages.

Three things make this work on a slow computer:

- **It happens in the background.** Writing notes and reading the shortened conversation takes one to two minutes. JARVIS starts after a reply, when the history is three quarters full, so the space is ready before it is needed. A new message always goes first and stops the notes at once. JARVIS tries again after the next reply.
- **It drops a lot, rarely.** Ollama re-reads a prompt only from the first point where it changed. Dropping one old message every time would change the beginning on every request and force a full re-read. JARVIS drops down to half the available space instead, so the next several replies stay fast.
- **It asks at the end of the same conversation.** The model has just read those messages and still has them in its cache, so it can start writing within seconds.

If the notes do not get finished in time, the oldest messages are left out without notes, as in Phase 1. Notes are written by a small model and can contain mistakes. That is why the dashboard shows them, and why the full messages are always kept.

### Checking for problems before the reply starts

A streamed reply has already sent "200 OK" before its first word. JARVIS looks the model up first, which takes about 20 ms, so "Ollama is not running" and "model not installed" are still proper HTTP errors.

### What is saved when a reply does not finish

A question and its answer are always saved together, so the history never holds a question without an answer.

| What happened | What is saved |
| --- | --- |
| You stopped it part-way | The question and the text so far, marked `stopped`. You read it, so the next question may be about it |
| You stopped it before the answer began | Nothing. The page marks the message and offers to ask again |
| You stopped the server part-way | The same as if you had pressed Stop |
| Ollama failed | Nothing. The page offers to try again |

Stopping, or closing the page, also stops the model, so it does not keep using the CPU.

### SQLite, used directly

One person uses JARVIS on one computer, so a database server would only add work. SQLite is a single file and comes with Python. The queries are few and short, so they are written in plain SQL instead of adding a library to generate them.

- **Safe against crashes.** SQLite finishes or undoes every transaction, even after a power cut. Its default journal is used. The alternative, WAL, saves in 1 ms instead of 8 ms, but keeps recent data in a second file that is easily forgotten in a backup.
- **Saved without waiting its turn.** Saving takes a few milliseconds, so it runs directly on the server's event loop. It also has to work at the moment you press Stop, when a request is being cancelled and can no longer wait for anything.
- **Deleted means deleted.** Normally a database only marks deleted text as free space, and it stays readable in the file. JARVIS turns on `secure_delete`, which overwrites it with zeros.
- **Able to change.** `database.py` has a numbered list of scripts, and the file remembers which it has seen. An update to JARVIS can add a table without losing anything. A file from a newer version is refused instead of being damaged.

### You decide what is remembered

JARVIS saves a fact only when you ask. The model could be told to pick out facts by itself, but on this computer that would cost many seconds for every message, and a small model would save wrong things. "Remember that ..." is therefore recognised by a fixed rule in `services/memory.py`: it is instant, it always works the same way, and the reply shows what was saved with an **Undo** button. Only the first sentence is saved, because the next one is often a request. In "Remember that I like tea. Suggest a snack.", the second sentence would otherwise become an instruction in every conversation.

Facts are part of the instructions in every conversation, so they use up some of the context window. They may take at most a quarter of it.

### Instructions that say what JARVIS can do

The first instructions only listed what JARVIS cannot do, such as reading files. The model took that too far and refused to write a Python function, because it "cannot generate code files". The instructions now say first what it is good at, and then what it cannot do. Small models take instructions literally, so test any change to `prompts.py` with ordinary requests as well as impossible ones.

### A dashboard without a framework

The page is plain HTML, CSS and JavaScript, served by FastAPI itself. One command starts everything, there is nothing to build, and the browser loads nothing from the internet, so the dashboard also works offline.

### The model's text is never treated as HTML

A model can write anything, including HTML that would run as code. `markdown.js` therefore creates each element itself and inserts the model's words as plain text. As a second lock, `security_headers.py` tells the browser to run only scripts that come from JARVIS and to contact no other server.

### Speech recognition on this computer

By default, a browser may send your voice to a cloud service to turn it into text. JARVIS is private, so it has to happen on this computer. These were the options:

| Option | Result |
| --- | --- |
| The browser's offline recognition | On the test laptop, Chrome and Edge offer it only in a quality meant for short commands, not for whole sentences |
| Ollama | Needs a model of at least 4.6 GB, next to the one for chatting. Too much for 16 GB of RAM |
| faster-whisper | Not tested. It brings about 90 MB of packages, against 21 MB for sherpa-onnx |
| sherpa-onnx with Moonshine Base | Very fast, but unreliable in noise |
| **sherpa-onnx with Parakeet TDT 0.6B v2** | **The fewest mistakes** |

sherpa-onnx is one package that can run many speech models. The last two rows were measured on the laptop with the same recordings: ten recordings of two computer voices, each played clean, with noise, very quietly, and with the voice made lower and higher. The noise in the tests was a steady hiss.

| | Moonshine Base | Parakeet |
| --- | --- | --- |
| Wrong words, clean | 0% | 0% |
| Wrong words, mild noise | 1.6% | 0% |
| Wrong words, strong noise | 9.8% | 2.5% |
| Wrong words, all six conditions | 29 of 732 | 4 of 732 |
| Time for a sentence | 0.3 s | 1.0 s |
| Memory while loaded | 360 MB | 950 MB |
| Download | 111 MB | 482 MB |

Parakeet costs more time and memory, but a misheard word costs more: you have to notice it and correct it. Two things keep the price low:

- **The model loads while you speak.** The page asks for it as soon as you press the button.
- **It does not stay.** After five minutes without speech, JARVIS removes it from memory.

This is a small test with computer voices. Real voices, accents and rooms will give different numbers.

**Two processor cores are enough.** With four, a sentence was no faster. While the chat model was writing at the same time, it took up to 11 seconds, probably because the two programs kept waiting for each other. With two, it took about 2 seconds.

**Long recordings are read in pieces.** The model needs more memory the more it hears at once: 1.2 GB for 30 seconds, but 2.7 GB for 100. JARVIS cuts a long recording into pieces of at most 20 seconds, at the quietest moment, so that no word is split.

### When you have finished speaking

`microphone.js` measures how loud the sound is, about 16 times a second, and compares it with how loud the room is. After some speech, two quiet seconds end the recording. A click or a cough does not count as speech, and if nobody speaks at all, the microphone switches off after 12 seconds.

The recording exists only in memory: first in the page, then for a moment in the server. Neither the recording nor the text is written to the log.

### Voices that stay on this computer

Some browsers offer voices that send the text to a cloud service. `voice.js` only uses voices that the browser marks as local. It reads each sentence as soon as the model has finished writing it, so you do not wait for the whole reply.

### Safe by default

JARVIS listens only on `127.0.0.1` and refuses requests addressed to any other host name, which stops a malicious website from reaching it through your browser. Messages are never written to the log.
