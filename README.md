# JARVIS

[![Tests](https://github.com/Guru1315/Jarvis/actions/workflows/tests.yml/badge.svg)](https://github.com/Guru1315/Jarvis/actions/workflows/tests.yml)

A personal AI assistant that runs on your own computer. Your conversations are never sent to a cloud service. The only thing that can leave your computer is an email, a calendar event or a row for a sheet that you approved yourself.

**Status:** All seven phases are complete. You can type or speak to JARVIS on a dashboard in your browser, on your computer or on your phone, and it can read its replies aloud. It answers questions about your PDF documents and summarises them. It saves your conversations and remembers the facts you ask it to. It prepares emails, calendar events and rows for a sheet, and carries them out when you press the button. On Windows, it also opens programs, changes the volume or locks the computer when you say so, for example from your phone.

![The JARVIS dashboard: history on the left, an answer from a PDF with the page to check in the middle, and the status panel on the right](docs/dashboard.png)

| Part | What it does |
| --- | --- |
| [FastAPI](https://fastapi.tiangolo.com/) | The web server that receives messages and sends back replies |
| [Ollama](https://docs.ollama.com/) | Runs the AI model on your computer |
| [Qwen3 4B](https://ollama.com/library/qwen3) | The first model: small enough for a laptop without a graphics card |
| [Arctic Embed S](https://ollama.com/library/snowflake-arctic-embed) and [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | Find the right passages in your documents, and read PDF files |
| [Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) and [sherpa-onnx](https://k2-fsa.github.io/sherpa/onnx/) | Turn your voice into text on your computer |
| [SQLite](https://www.sqlite.org/) | Saves everything in one file on your computer. It comes with Python |
| [Activepieces](https://www.activepieces.com/) | Optional: sends the emails and adds the events and rows that you approved |
| HTML, CSS and JavaScript | The dashboard. No framework and no build step |

## Set up

JARVIS is built and used on Windows. The automatic tests also pass on macOS and Linux, but nobody has used it there with the real model yet.

You need [Python 3.12](https://www.python.org/downloads/), [Git](https://git-scm.com/) and [Ollama](https://ollama.com/download), and about 4 GB of free RAM. Speaking to JARVIS needs 1 GB more while you use it. The commands below are for Windows PowerShell.

1. Download the model (2.5 GB, once), and the small one that searches in your documents (67 MB):

   ```powershell
   ollama pull qwen3:4b
   ```

   ```powershell
   ollama pull snowflake-arctic-embed:s
   ```

2. Get the code:

   ```powershell
   git clone https://github.com/Guru1315/Jarvis.git
   cd Jarvis
   ```

3. Create a private Python environment and install the packages:

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.lock
   ```

   On macOS or Linux, use `python3.12 -m venv .venv`, and `.venv/bin/python` wherever this guide says `.venv\Scripts\python`.

4. Download the speech model (482 MB, once), so that you can speak to JARVIS. Skip this if you only want to type:

   ```powershell
   .venv\Scripts\python scripts\get_speech_model.py
   ```

**To update JARVIS later**, stop it, and run these two commands in its folder. Your conversations and settings stay:

```powershell
git pull
```

```powershell
.venv\Scripts\python -m pip install -r requirements.lock
```

There is also a [Docker version](docs/docker.md) for a server or for people who use Docker anyway. On a normal computer you do not need it.

Settings are optional. To change any, copy `.env.example` to `.env` and edit it. Git ignores `.env`, so it stays private.

## Use

Start JARVIS and leave this window open:

```powershell
.venv\Scripts\python -m backend
```

Then open <http://127.0.0.1:8000> in your browser. To stop JARVIS, press Ctrl+C in its window.

### Start it like an app

On Windows, JARVIS can also have an icon on your desktop and a window of its own, without a terminal:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

Add `-StartWithWindows` to start JARVIS each time you sign in to Windows. While it waits, it needs about 45 MB of memory and almost no processor time. The AI model is only loaded when you ask something.

Closing the window does not stop JARVIS. To stop it:

```powershell
.venv\Scripts\pythonw scripts\start_jarvis.pyw --stop
```

`-Remove` instead of `-StartWithWindows` deletes the icons again. JARVIS and your data stay.

### Set a password

Without a password, everybody who can use this computer can open JARVIS, and no other device can. To set one:

```powershell
.venv\Scripts\python scripts\set_password.py
```

You can choose it yourself, or let JARVIS invent one that is easy to type on a phone. From then on, each device has to sign in once. It stays signed in, unless you do not use it for 30 days. **Devices** in the sidebar shows them all, and signs out the ones you lost.

Forgot the password? Set a new one with the same command. That also signs out every device.

### Use JARVIS on your phone

Your phone can reach JARVIS on your computer from anywhere, as long as the computer is on, awake and online. Everything stays on the computer. The phone only shows the page.

For the way between them, this guide uses [Tailscale](https://tailscale.com/), which connects your own devices in a private, encrypted network. It is [free for personal use](https://tailscale.com/pricing). JARVIS never becomes visible on the internet.

1. [Set a password](#set-a-password) first. JARVIS refuses other devices without one.
2. Install Tailscale [on your computer](https://tailscale.com/download/windows) and on your phone ([Android](https://tailscale.com/docs/install/android), [iPhone](https://tailscale.com/docs/install/ios)), and sign in to the same account on both.
3. On your computer, let Tailscale pass requests on to JARVIS:

   ```powershell
   tailscale serve --bg 8000
   ```

   The first time, it shows a link where you allow encrypted (HTTPS) addresses. After that, it shows the address of your computer, for example `https://laptop.tail1234.ts.net`. It keeps working after a restart.
4. Write this address into `.env`, and restart JARVIS:

   ```ini
   JARVIS_REMOTE_NAME=laptop.tail1234.ts.net
   ```

5. Open the address on your phone and sign in. In the browser's menu, choose **Add to Home screen** or **Install app**. JARVIS then opens like any other app, and the microphone works too.

What to know:

- The names of computers with an encrypted address are [listed publicly](https://tailscale.com/kb/1153/enabling-https), as for every website. If the name of your computer says too much about you, change it in Tailscale first.
- Use `tailscale serve`, and never `tailscale funnel`: that one opens JARVIS to the whole internet.
- Did you lose your phone? Sign it out under **Devices**, and remove it in Tailscale too.
- To stop it: `tailscale serve reset`, and remove the line from `.env`.

### The dashboard

| Control | What it does |
| --- | --- |
| **Enter** | Sends your message. Shift + Enter starts a new line |
| **Paperclip**, **Documents** | Adds PDF files, and chooses the ones JARVIS should answer from. See [Ask about your documents](#ask-about-your-documents) |
| **Microphone** | Turns what you say into text. See [Speak to JARVIS](#speak-to-jarvis) |
| **Stop** (the square button) | Ends the reply. What was already written is kept |
| **Reason first** | JARVIS works the problem out before it answers. Better for hard questions, but about a minute slower |
| **Continue** | Appears when a reply reached the length limit |
| **History** | Opens an earlier conversation, or searches in all of them. The bin button deletes one, after asking you |
| **Memory** | What JARVIS should call you, how long its replies should be, and facts to remember |
| **Actions** | Which actions are set up, and what you approved. See [Let JARVIS act for you](#let-jarvis-act-for-you) and [Control your computer](#control-your-computer) |
| **Devices** | Which devices are signed in. See [Set a password](#set-a-password) |
| **Read replies aloud** | Speaks each reply while it is being written, with a voice that is installed on your computer. **Read aloud** below a reply reads only that one |
| **Send what I say at once** | Sends your spoken message without waiting for you to check it |

The ring on the right shows what JARVIS is doing: blue when it is ready or writing, green while it listens to you, amber while it reasons, red when something is not running. On a small screen, both side panels open from the top bar.

### Ask about your documents

1. Press the paperclip and choose **Add PDF files**, or drop a PDF anywhere on the page.
2. The document now appears above the message box. Type a question about it.
3. Below the answer, open **Check it in** to see the sentences in your document that say the same, with their page. Pages are counted from the start of the file, so the cover is page 1. There is nothing to open when JARVIS did not find an answer, or for a summary of the whole document.

The conversation keeps using the document until you remove it with the small cross. You can choose several documents at once. While JARVIS answers from a document, it does not use its general knowledge, so remove the document to talk about something else.

**Summaries:** press **Summarise** next to a document, or write "Summarise this document". JARVIS can only read one or two pages at once. It reads a longer document part by part, shows the page it has reached, and writes the summary from its notes. You can stop at any time: JARVIS keeps the notes and goes on from there. The next summary of the same document is written from the notes, without reading it again.

What to know:

- JARVIS keeps the text of the document in its database, not the file. Nothing is uploaded.
- It reads the text only, not pictures or handwriting. A scan is a photo of each page, so it needs text recognition (OCR) by another program first.
- The limits are 50 MB and 500 pages for each file. You can change them in `.env`.
- You can ask at once. For the first seconds or minutes, JARVIS finds passages by their words only, while it prepares the search by meaning.
- Deleting a document removes its text, its quotes and JARVIS's notes on it. Replies that used it stay in their conversations until you delete those.

### Speak to JARVIS

1. Press the microphone button. The first time, your browser asks whether JARVIS may use the microphone.
2. Speak in English. JARVIS stops listening when you pause for two seconds. You can also press the button again to finish, or Esc to cancel.
3. Your words appear in the message box. Correct them if needed, and press Enter.

For a conversation without the keyboard, turn on **Read replies aloud** and **Send what I say at once**. You then only press the microphone button before each message.

Your voice never leaves your computer. The recording is turned into text by JARVIS itself, and is not saved. The microphone is only on while the button is filled with green.

The speech model takes up 660 MB on your disk, in the folder `models/speech`. It is loaded when you press the microphone button, and leaves the memory five minutes after you last used it.

### Let JARVIS act for you

JARVIS can send an email, add a calendar event and add a row to a sheet. It only ever prepares these. **Nothing leaves your computer until you press the button on the draft.**

![A draft of an email in the conversation, with the buttons Send email and Discard](docs/actions.png)

Say what you want in your own words:

- "Send an email to asha@example.com that I will be ten minutes late"
- "Put a dentist appointment in my calendar next Tuesday at 3 pm"
- "Add 250 rupees for groceries to my sheet"

The draft appears in the conversation. Change it by typing into it, or by telling JARVIS: "Make it shorter", "Move it to 4 pm", "It was 95 rupees". Then press the button, or **Discard**. Typing or saying "Yes, send it" does not send anything, so a misheard word cannot either.

More things that work:

- "Email that to asha@example.com" copies JARVIS's last answer word for word.
- "Remember that Asha's email is asha@example.com" lets you write "Email Asha that ..." from then on. JARVIS never guesses an address. If it does not know one, the field stays empty.
- **Actions** in the sidebar shows what is set up, and what you approved.

A finished draft shows one of three results:

| Result | Meaning |
| --- | --- |
| **Sent**, **Added** | Activepieces confirmed it |
| **Not done** | It did not work. The draft says why, and you can try again |
| **Not clear** | The connection broke, or there was no answer in time. It may have worked, so look in your mailbox, calendar or sheet before you repeat it |

#### Set it up

JARVIS hands an approved action to [Activepieces](https://www.activepieces.com/), an open-source automation service that can talk to Gmail, Google Calendar, Google Sheets and many other apps. JARVIS itself never sees the password of your Google account. This is optional: without it, JARVIS works as before.

An approved action passes through Activepieces' servers, which keep a record of each run for up to 30 days. Your conversations, documents and saved facts stay on your computer. The free plan includes 1,000 runs a month, and each approved action is one run.

**Allow only what JARVIS needs.** When you connect a Google account, Activepieces first asks for much more: reading and changing all your emails, or all your files in Google Drive. In the window where you connect it, open **Permissions** and remove everything but these, before you press **Connect**:

| Connection | Enough | What to know |
| --- | --- | --- |
| Gmail | `gmail.send`, `email` | Nobody can read your mailbox through this connection |
| Google Calendar | `calendar.events`, `email` | Activepieces cannot list your calendars then. Click **f** next to **Calendar** and write `primary`, which means your main one |
| Google Sheets | `spreadsheets`, `email` | Activepieces cannot list your files then. Click **f** next to **Spreadsheet** and write the long ID from the address of your sheet |

If you want to be even more careful, use a second, free Google account for JARVIS. Share your usual calendar ("Make changes to events") and one spreadsheet (as an editor) with it. Emails then come from the new address. Enter your usual one under **Reply To**, so that answers reach you.

You need a free account at [cloud.activepieces.com](https://cloud.activepieces.com/). Set up only the actions you want.

1. **Make a secret.** JARVIS signs every message with it, so that nobody else can use your flows. This saves it in `.env` and copies it, without showing it. Run it again to copy the same one later:

   ```powershell
   .venv\Scripts\python scripts\make_secret.py
   ```

2. **Import the flows.** Each action has a ready-made flow in [automation/activepieces/workflows](automation/activepieces/workflows). In Activepieces, choose **Import > Import Flow** and one of these files. Then open the flow:

   - In the first step, paste your secret into the field **Secret**.
   - In the second step, connect your Google account under **Connection**. For the calendar and the sheet, also choose which one.
   - Leave everything else as it is. Above all, keep "retry on failure" turned off, or an email could be sent twice.

   | File | What it does |
   | --- | --- |
   | `send_email.json` | Sends the email through Gmail |
   | `add_calendar_event.json` | Adds the event to Google Calendar |
   | `add_sheet_row.json` | Adds the date, the text and the amount to the first three columns of a Google Sheet |

   Every flow has three steps: it checks the signature of the message, does its one job, and answers `{"done": true}`. Without this answer, JARVIS could not know that it worked.

3. **Publish** each flow, and copy the address of its webhook.

   All three actions can also live in one flow, with one secret. Every message has a `kind`: `email`, `event` or `row`. Put a **Router** behind the first step, with a branch for each kind that ends with its own **Return Response**. Then all three addresses below are the same.

4. **Tell JARVIS.** Add the addresses to `.env`, next to your secret:

   ```ini
   JARVIS_EMAIL_WEBHOOK=https://cloud.activepieces.com/api/v1/webhooks/...
   JARVIS_CALENDAR_WEBHOOK=https://cloud.activepieces.com/api/v1/webhooks/...
   JARVIS_SHEET_WEBHOOK=https://cloud.activepieces.com/api/v1/webhooks/...
   ```

5. **Restart JARVIS** and try it with an email to yourself.

### Control your computer

On Windows, JARVIS can carry out commands for the computer that it runs on. You can type them or say them, there or on your phone. It is off until you add this line to `.env` and restart JARVIS:

```ini
JARVIS_CONTROL_COMPUTER=true
```

| Say, for example | What happens |
| --- | --- |
| "Open YouTube", "Open the calculator", "Open my Downloads folder" | JARVIS opens a well-known website, a program from your Start menu, or one of your own folders |
| "Search for flights to Delhi", "Search YouTube for Tamil songs", "Find coffee shops on Google Maps" | Your browser opens with the results. JARVIS can search Google, YouTube, Wikipedia, Google Maps and GitHub |
| "Open a new tab in Chrome and search for tea", "Open YouTube in Edge" | The same, in the browser that you name: Chrome, Edge or Firefox |
| "Louder", "Mute", "Set the volume to 50" | The volume changes |
| "Pause the music", "Next song" | JARVIS presses the key that many keyboards have for this. The player in use reacts to it |
| "Lock my laptop" | The computer is locked |
| "Put my laptop to sleep", "Restart my laptop", "Shut down my laptop" | A button appears, and it happens only when you press it. Afterwards JARVIS does not answer until you wake the computer or switch it on there |

Several commands in one message work too: "Open YouTube and set the volume to 40".

- **The whole message has to be the command.** "How do I lock my laptop?" is a question, and gets an answer. You can still talk normally: "Hey bro, can you open YouTube pls" works just as well.
- **The list is fixed.** JARVIS cannot close programs, click, type, delete anything or run a command that you name. So a word that it misheard does no lasting harm.
- **You see the results, but JARVIS does not.** It only opens the page. The words you search for go to that website, just as if you had typed them there.
- **It is quick.** Fixed rules recognise the command, so it takes about 0.1 seconds and also works while Ollama is off. Only the first "Open ..." takes some seconds longer, because JARVIS then reads the list of your programs.
- **Unsaved work is safe.** Windows asks about it before it shuts down. If nobody is there to answer, the computer stays on.

### What JARVIS remembers

- **Conversations** are saved after every reply. You can continue one weeks later.
- **Facts** are used in every conversation. Start a message with "Remember that", for example "Remember that I am vegetarian", or add facts under **Memory**. JARVIS saves the first sentence and shows you what it saved, with an **Undo** button. JARVIS never saves a fact by itself. Everything else you say stays in its own conversation.
- **Long conversations:** the model can only read a limited amount at once. When a conversation gets too long, JARVIS writes short notes on it and reads those instead of the oldest messages. This happens in the background after a reply and keeps the processor busy for one to two minutes. A line in the conversation shows where the notes take over, and you can open it to read them. The messages themselves are always kept.

Everything is in one file, `data/jarvis.db`. To make a backup, stop JARVIS and copy that file. To erase everything, stop JARVIS and delete it. Git ignores the `data` folder, so it is never uploaded, and only your own Windows account may open it.

### Other ways in

For a chat in the terminal, open a second window in the same folder:

```powershell
.venv\Scripts\python scripts\chat.py
```

Type `/think` to turn reasoning on or off, `/new` to start again and `/quit` to leave.

You can also try every endpoint in your browser at <http://127.0.0.1:8000/docs>.

### Endpoints

| Request | Purpose |
| --- | --- |
| `GET /health` | Is JARVIS running? This works without signing in |
| `POST /api/login` | Sign in: `{"password": "..."}`. The answer contains a key as a cookie, to send with every other request |
| `GET /api/devices` | List the devices that are signed in |
| `DELETE /api/devices/{id}` | Sign out a device |
| `GET /health/ollama` | Is Ollama running, and is the model installed? Returns 200 if ready and 503 if not |
| `POST /api/chat` | Send a message and get the whole reply at once |
| `POST /api/chat/stream` | Send a message and get the reply word by word |
| `POST /api/speech` | Turn a recording into text. Send a 16-bit WAV file with one channel, at most two minutes long |
| `POST /api/speech/prepare` | Load the speech model, so that the next recording is faster |
| `GET /api/conversations` | List your conversations, the latest first. Add `?search=words` to search |
| `GET /api/conversations/{id}` | Read a conversation |
| `DELETE /api/conversations/{id}` | Delete a conversation |
| `GET /api/documents` | List your documents, the newest first |
| `POST /api/documents` | Add a PDF: the file as the body, and its name in the header `X-File-Name` |
| `DELETE /api/documents/{id}` | Delete a document |
| `GET /api/memories` | List the facts JARVIS remembers |
| `POST /api/memories` | Add a fact: `{"text": "I am vegetarian"}` |
| `DELETE /api/memories/{id}` | Forget a fact |
| `GET /api/actions` | Which actions are set up, and what you approved |
| `PUT /api/actions/{id}` | Save changes to a draft: `{"fields": {"subject": "Hello"}}` |
| `POST /api/actions/{id}/approve` | Carry out a draft. Only the button on the page uses this |
| `POST /api/actions/{id}/discard` | Throw a draft away |
| `GET /api/preferences`, `PUT /api/preferences` | Read or change your name and the reply length |

A chat request looks like this. Only `message` is required:

```json
{
  "message": "What is my name?",
  "conversation_id": "the id from an earlier reply",
  "think": false,
  "document_ids": [1]
}
```

Leave out `conversation_id` to start a new conversation. Every reply includes the id to send next time. The conversation remembers its documents: leave out `document_ids` to keep them, or send `[]` to stop using them.

The streaming endpoint sends [Server-Sent Events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events): `start`, then `memory` (only if a fact was saved), `progress` (only while JARVIS reads a long document), `drafting` (only while it prepares an action), `thinking` (only with `"think": true`), many `token` events, and `done`. If something breaks part-way, the last event is `error`. If you close the connection part-way, the model stops and the unfinished reply is saved with `"stopped": true`.

## How fast is it?

JARVIS works without a graphics card, so replies take seconds rather than being instant. On the laptop it was built on (Intel i7-13620H, 16 GB RAM), measured with `qwen3:4b`:

- Short replies start in about 2 to 4 seconds.
- The model writes about 6 tokens a second, roughly 4 words.
- The first message after a break takes several seconds longer, while the model loads.
- When you return to a long conversation, the first reply starts late, because the model has to read it again. For a very long one that takes up to a minute.
- A spoken sentence becomes text in one to two seconds. The first time after a break takes a little longer, while the speech model loads.
- An answer from a document starts later than a normal reply, because the model first reads the passages. On battery power that took about 20 seconds, and the whole answer about 35.
- Reading a dense 10-page document for its first summary took 8 minutes with the laptop plugged in, and about 13 on battery power. A second summary of it took less than a minute.
- The draft of an event or a row appears after about 3 to 6 seconds, and an email after 10 to 25. When you press the button, Activepieces needs 3 to 4 seconds, and about 10 the first time.
- On battery power, laptops slow down and JARVIS does too.

Turn on **Reason first** for hard questions. That added about a minute in testing.

## Fix problems

The dashboard shows what went wrong, what to do about it and a **Try again** button. In the API, every error has the same shape, with a hint where there is something you can do:

```json
{"error": {"code": "ollama_unavailable", "message": "...", "hint": "Start the Ollama app, or run: ollama serve"}}
```

| Code | Meaning | What to do |
| --- | --- | --- |
| `ollama_unavailable` | Ollama is not running | Start the Ollama app |
| `model_not_installed` | The model is missing | `ollama pull qwen3:4b` |
| `ollama_timeout` | No answer in time | Close heavy programs, or raise `JARVIS_TIMEOUT_SECONDS` |
| `ollama_failed` | Ollama stopped part-way | Try again, and check that Ollama is still running |
| `conversation_not_found` | Unknown conversation | It was deleted. Start a new conversation |
| `conversation_busy` | It is still answering you | Wait for the reply to finish |
| `message_too_long` | The message does not fit | Shorten it or send it in parts |
| `memory_full` | There is no room for another fact | Remove one under **Memory** |
| `memory_too_long` | A fact has more than 300 characters | Shorten it, or split it into separate facts |
| `storage_failed` | The database cannot be used | Check for a full disk, or another program that has `data/jarvis.db` open |
| `invalid_document` | Not a PDF, damaged, locked with a password, or a scan without text | The message says which. Save a copy without the password, or add the text with an OCR program |
| `document_too_large` | More than 50 MB or 500 pages | Split it, or raise `JARVIS_MAX_DOCUMENT_MB` or `JARVIS_MAX_DOCUMENT_PAGES` |
| `document_not_found` | Unknown document | It was deleted. Choose another one |
| `speech_not_installed` | The speech model is missing | `.venv\Scripts\python scripts\get_speech_model.py` |
| `speech_failed` | The speech model does not work | Delete `models/speech` and install it again with the same command |
| `invalid_recording`, `recording_too_large` | Not a usable recording | Send a 16-bit WAV file with one channel, at most two minutes long |
| `action_not_ready` | This action is not set up | See [Let JARVIS act for you](#let-jarvis-act-for-you) |
| `invalid_action` | Something in the draft is missing or impossible | The message says what. Correct it in the draft |
| `action_unclear` | It may have worked already | Look in your mailbox, calendar or sheet, then repeat it only if needed |
| `action_not_waiting` | The draft was already sent or discarded | Ask for a new one |
| `action_not_found` | Unknown draft | Its conversation was deleted |
| `draft_too_long` | The email is too long for the model to rewrite | Change it by hand in the draft |
| `foreign_page` | Another website tried to use JARVIS | Nothing happened. Use the JARVIS page |
| `login_needed` | This device is not signed in | Enter your password |
| `wrong_password` | Not the password | Try again, or [set a new one](#set-a-password) |
| `too_many_attempts` | Several wrong passwords in a row | Wait as long as the message says |
| `password_needed` | Another device wants to use JARVIS, but there is no password | [Set a password](#set-a-password) |
| `device_not_found` | This device is not signed in any more | Nothing |
| `unknown_address` | JARVIS does not know the name in the address bar | Write it into `.env` as `JARVIS_REMOTE_NAME`, if it is yours |
| `request_too_large` | More than 1 MB, without being a file | Send less at once |
| `internal_error` | A mistake in JARVIS | Look for the number from the message in the log, see below |
| `invalid_input` | The request is malformed | See <http://127.0.0.1:8000/docs> |

**The log** is in `data/logs/jarvis.log`. It says what happened and when, and it leaves out what you wrote, said or searched for. So you can show it to somebody who helps you.

If your phone cannot reach JARVIS, check these:

- The computer is on and awake, and JARVIS is running there. Windows sends laptops to sleep after a while: see **Settings > System > Power & battery**. To keep it awake while it is plugged in, run `powercfg /change standby-timeout-ac 0`, and leave the lid open.
- Tailscale is connected on both devices, with the same account.
- `tailscale serve status` on the computer shows `http://127.0.0.1:8000`.
- The name in `JARVIS_REMOTE_NAME` is the one in the address bar of your phone.

If an action shows **Not done**, open the flow in Activepieces and look at its latest run. The usual reasons are:

- The flow is not published.
- The secret in the flow is not the same as in `.env`. Activepieces then refuses every message.
- The connection to Google has expired. Connect the account again.

If JARVIS does not start after you changed `.env`, read the last lines in its window. Each webhook address must start with `https://`, and the secret needs at least 32 characters.

If the Documents window says that JARVIS can only find the exact words of your question, the small search model is missing. Run `ollama pull snowflake-arctic-embed:s`. JARVIS notices it within about a minute.

If installing the packages ends with "No matching distribution found", the internet connection was probably interrupted. Run the same command again. It keeps the packages that it already downloaded.

If JARVIS does not hear you, check these:

- Your browser may use the microphone on this page. The icon next to the address shows and changes this.
- Windows allows it as well: **Settings > Privacy & security > Microphone**.
- The right microphone is chosen in the browser's settings.
- The address is `http://127.0.0.1:8000` or `http://localhost:8000`. Browsers block the microphone on other addresses without encryption.

If port 8000 is already taken, set `JARVIS_PORT` in `.env`, and use the same number for `tailscale serve`. For the terminal chat, set `JARVIS_SERVER` to the new address.

## Test

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
.venv\Scripts\python -m pytest
```

This takes about a minute and needs neither Ollama nor the speech model. The tests use their own temporary database, never yours. To test the real model:

```powershell
.venv\Scripts\python -m pytest -m live
```

To test the dashboard's JavaScript, you need [Node.js](https://nodejs.org/). JARVIS itself does not use it:

```powershell
node --test "tests/frontend/*.test.mjs"
```

After every push, GitHub runs these tests on Windows, Linux and macOS, builds and checks the Docker version, and looks for known security problems in the packages that JARVIS uses.

## Security

[SECURITY.md](SECURITY.md) explains what JARVIS protects you from, what it does not, and how to report a problem.

## Limits for now

- The database is not encrypted. Anyone who can open files in your Windows account can read it, with or without the password of JARVIS. If the laptop itself could be stolen, turn on [device encryption](https://support.microsoft.com/en-us/windows/device-encryption-in-windows-cf7e2b6f-3e70-4882-9532-18633605b7df) in Windows.
- JARVIS is made for one person. Everybody who knows the password sees everything, and can control the computer if you have turned that on.
- Lock, sleep, restart and shutdown were tested with a pretend Windows only, so that no work was interrupted. Commands while the computer is locked were not tested.
- Access through Tailscale was tested with one Android phone and Chrome. An iPhone and speaking on a phone were not tested yet.
- A 4B model makes mistakes. Check anything important.
- It cannot browse the web or open files other than the PDFs you add.
- It can send emails and add events and rows. It cannot read your mailbox, calendar or sheet, attach files, repeat an event, add an all-day event, or do something later by itself.
- Read a draft before you approve it. The model writes the words, and it sometimes adds a detail you did not mention or drops one when it shortens a text. Addresses, dates, times and amounts are found by fixed rules, not by the model.
- "Next Friday" means the Friday of next week, and "Friday" said on a Friday means the one in seven days. The full date is written out in the draft.
- JARVIS recognises requests in English that say what to do, such as "Send an email to", "Add to my calendar" or "Remind me on Friday at 10 to". If no draft appears, put it that way.
- Answers from documents can be wrong too. In a test with 33 questions about three short documents, JARVIS answered 24 of the 27 that had an answer correctly, and said for the other 6 that it could not find one. One mistake: it did not count a puppy as the "small dog" that a rental agreement allowed. Open **Check it in** when it matters.
- Summaries of long documents are written from short notes. They leave out details and sometimes connect the wrong ones, so do not rely on their numbers.
- For each question, JARVIS reads the few passages that fit best and not the whole document. It can miss something, above all when a question is about many places at once, such as "How often is the word safety used?". The search model is made for English.
- JARVIS understands spoken English only, and can mishear names and numbers. It was tested with computer voices, with and without noise, but not yet with many real people and accents. Check the text before you send something important.
- Reading aloud needs a browser that can use a voice installed on your computer. It was tested in Edge and Chrome on Windows, with English voices. If there is no such voice, the switch is turned off.

## Roadmap

1. **Chat backend** (done)
2. **Web interface** (done): dark, responsive dashboard with chat and history
3. **Memory** (done): conversations, facts and preferences saved in SQLite
4. **Voice** (done): speak to JARVIS and listen to it, on your own computer
5. **Documents** (done): questions about your PDFs, and summaries
6. **Automation** (done): emails, calendar events and sheet rows through Activepieces, each with your approval
7. **Security and deployment** (done): a password, your phone, a desktop icon, a log, Docker, and automatic tests
8. **Control of the computer** (done): programs, volume, player and lock by voice, on Windows

## Credits

The search model is [Arctic Embed S](https://huggingface.co/Snowflake/snowflake-arctic-embed-s) by Snowflake, licensed under Apache 2.0. Ollama downloads it.

The speech model is [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) by NVIDIA, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) project converted it to a smaller format. It is downloaded from there and is not part of this repository.

## Licence

[MIT](LICENSE): you may use, change and share JARVIS, also in your own projects, as long as you keep the licence text. The models have their own licences, see above.

[docs/architecture.md](docs/architecture.md) explains how the code is organised and why.

## This project is still in progress
