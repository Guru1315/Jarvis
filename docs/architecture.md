# How JARVIS works

## The path of a message

```mermaid
flowchart LR
    You -->|message| Page["frontend/<br>the dashboard"]
    Page -->|request| Guard["api/guard.py<br>may this request come in?"]
    Guard --> API["api/<br>checks the content"]
    API --> Chat["services/chat_service.py<br>runs the conversation"]
    Chat <-->|history, facts| Store["database/<br>one SQLite file"]
    Chat --> Context["services/context.py<br>chooses what the model reads"]
    Chat --> Writer["services/writer.py<br>asks the model for text"]
    Notes["services/note_keeper.py<br>notes on long conversations"] --> Writer
    Chat --> Search["services/document_search.py<br>finds passages in your PDFs"]
    Search <--> Store
    Search -->|compares meanings| Ollama
    You -->|voice| Page
    API --> Speech["services/speech.py<br>turns speech into text"]
    Chat --> Computer["services/computer.py<br>opens, locks, changes the volume"]
    Computer --> Windows["services/windows.py<br>the few functions of Windows"]
    Chat --> Drafter["services/drafter.py<br>prepares emails, events and rows"]
    Drafter --> Writer
    Page -->|you press the button| Actions["services/actions.py<br>checks and carries out"]
    Actions <--> Store
    Actions -->|signed message| Flows["Activepieces<br>your own flows"]
    Writer <--> Ollama["Ollama<br>runs the models"]
```

| Folder | Job |
| --- | --- |
| `frontend/` | The dashboard: one page, one stylesheet and small JavaScript modules |
| `backend/api/` | Web addresses, and turning errors into responses. No chat logic |
| `backend/services/` | The chat logic, the context window, documents, the Ollama connection and speech recognition |
| `backend/database/` | Saves conversations, documents, facts and preferences in SQLite |
| `backend/models/` | The shape of the data |
| `backend/config/` | Settings and the instructions that give JARVIS its character |
| `automation/activepieces/` | Ready-made flows to import into Activepieces |
| `scripts/` | The password, the desktop icon, the terminal chat, and the download of the speech model |
| `tests/` | Automated tests with a pretend Ollama and a pretend speech model, plus a few with the real model |
| `.github/` | Runs the tests on GitHub's computers after every push |

Each part only knows the one next to it. The dashboard uses the same endpoints as the terminal chat, and only `backend/database/` contains SQL.

Documents have several small files in `backend/services/`:

| File | Job |
| --- | --- |
| `pdf_reader.py` | Gets the text out of a PDF, and explains why if it cannot |
| `passages.py` | Cuts the text into passages |
| `document_indexer.py` | Prepares the passages for the search by meaning |
| `document_search.py` | Finds the passages that belong to a question |
| `evidence.py` | Finds the passages that say the same as an answer, so that you can check it |
| `overview.py` | Reads a whole document for a summary |
| `documents.py` | Adds, lists and deletes documents |
| `background.py` | Does slow work in quiet moments, and stops it when you need the computer |

Actions are divided in the same way:

| File | Job |
| --- | --- |
| `requests.py` | Decides whether a message asks for an action. Finds addresses and amounts |
| `when.py` | Finds dates, times and lengths, such as "next Tuesday at 3 pm" |
| `drafter.py` | Prepares a draft. The model writes the words |
| `draft_replies.py` | What JARVIS says about drafts |
| `actions.py` | Checks a draft that you approved, and makes sure that it runs only once |
| `activepieces.py` | The only file that sends something to the internet |
| `computer_requests.py` | Decides whether a message is a command for this computer |
| `computer.py` | Finds what you want to open, and carries out commands from a fixed list |
| `windows.py` | The only file that changes something on this computer |

Inside `frontend/js/`, each file has one job as well:

| File | Job |
| --- | --- |
| `app.js` | Connects the parts and keeps track of what JARVIS is doing |
| `api.js` | The only file that talks to the backend |
| `turns.js` | Draws one question or one reply |
| `markdown.js` | Turns the model's text into headings, lists, tables and code |
| `history.js` | The list of conversations |
| `documents.js` | The Documents window, and the documents that a conversation is about |
| `memory.js` | The Memory window |
| `actions.js` | The drafts in a conversation, and the Actions window |
| `access.js` | Signing in, and the Devices window |
| `dictation.js` | Speaking instead of typing, from the press of the button to the text |
| `microphone.js`, `recorder-worklet.js` | Record sound and notice when you have finished speaking |
| `voice.js` | Reads replies aloud |
| `dom.js` | Small helpers for creating page elements |

## Ideas worth knowing

**The model has no memory.** Every request starts from nothing. JARVIS seems to remember because it sends the earlier messages again each time. This is what `conversation_id` is for.

**Tokens and the context window.** A model reads and writes in tokens, pieces of about three quarters of an English word. The context window is the most it can handle at once: 4,096 tokens here, shared by the instructions, the history and the reply. A bigger window needs more RAM and more reading time.

**Streaming.** The model writes one token at a time. Showing each one as it arrives makes a ten-second reply feel responsive.

**Server-Sent Events.** Streaming needs a connection that stays open while the server keeps adding to it. Each piece arrives as a named event such as `token` or `done`, and the page adds it to the reply.

**RAG** (retrieval-augmented generation). The model has never seen your documents, and cannot read a whole one at once. So JARVIS first searches for the few passages that belong to your question, and puts them in front of it. The model then answers from what it has just read, not from memory.

**Vectors.** A search model turns a text into a list of numbers, a vector, that stands for its meaning. Texts with a similar meaning get similar numbers, even without a word in common. That is how "How much holiday do I get?" finds "annual leave".

**Transactions.** A group of changes that the database saves together or not at all. A question and its answer are one transaction, so a crash can never leave half of them behind.

**Webhooks.** A webhook is a web address that starts something when it receives a message. Each flow in Activepieces has one. JARVIS sends the approved action there, and the flow passes it on to Gmail, the calendar or the sheet.

**Signatures.** Anyone who learns the address of a webhook could send messages to it. So JARVIS adds a signature: a number calculated from the message and a secret that only JARVIS and your flows know (HMAC with SHA-256). Activepieces calculates it again and compares. A changed message, or one from somebody else, does not match. The secret itself is never sent.

**Hashes.** A hash is calculated from a text, but the text cannot be calculated from the hash. JARVIS saves the hash of your password, and compares hashes when you sign in. So the database never contains the password.

**Cookies.** A browser cannot remember that you signed in. Instead JARVIS gives it a cookie with a long random key, and the browser sends it with each request, like a ticket.

**Containers.** A container is a closed box with a program and everything it needs. It runs the same way everywhere, and cannot reach the rest of the computer.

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

### Finding the right passages

Everything here was measured on the laptop with test questions about three short documents of two to three pages: a staff handbook, a rental agreement and a washing machine manual. 41 of the questions have an answer in them. Most of them use other words than the document does. "Found" means that the passage with the answer is among those the model gets to read.

| Search | Found |
| --- | --- |
| By words only | 30 of 41 |
| **By meaning and by words together** | **40 of 41** |
| The same, with all three documents chosen | 39 of 41 |

- **Why both?** The search by meaning finds other words for the same thing. The search by words finds exact names and codes, such as "E20". Each makes a list, and what is near the top of both lists wins. The search by meaning counts twice as much.
- **Why Arctic Embed S?** It found as much as nomic-embed-text, in less than half the time, and it uses 75 MB of memory instead of 390 MB. Both are free. It is made for English.
- **Why passages of 45 words?** The model reads about 360 words for each question. Short passages leave room for eight different places. Longer or overlapping ones found no more. A passage is made of whole sentences and stays on one page, so that JARVIS can name the page.
- **Why no vector database?** Comparing a question with 20,000 passages takes 0.4 seconds in plain Python. That is more than JARVIS usually has to search, so another program would only add work.
- **Follow-up questions.** "And in Mumbai?" cannot be searched for alone. JARVIS therefore also searches for the question before it and the new one together. With 14 such questions, this found all 14. It costs a little when you change the topic: 39 of 41 instead of 40.

The preparation happens in the background and gives way to your messages. Until it is finished, or if the search model is not installed, JARVIS searches by words.

This is a small test with documents written for it. Your own documents will give different numbers.

### Pages come from JARVIS, not from the model

Small models are good at using a passage and less good at saying where it was. In a first test, the model named a wrong page in one of six answers. A wrong page is worse than none, so the model does not see the page numbers. When the answer is finished, `evidence.py` compares its words and numbers with the passages the model has read, and shows you the closest ones with their page.

This is a comparison of words and not a proof. It shows you where to look. The comparison was adjusted with 14 answers of the real model. With 13 new questions, it then showed the right passage for all 11 correct answers. When JARVIS says that it could not find something, it shows nothing.

The exception is a question such as "On which page is the hotel limit?". Then the model sees the page of each passage and names it. Without them it either could not answer, or it made up a page that the document does not have.

### Reading a long document in parts

A summary needs the whole document, and the model can read one or two pages at once. `overview.py` lets it read one part after the other and write short notes on each. It then writes the summary from the notes. If the notes of a very long document become too long themselves, JARVIS shortens them in the same way, but only until they fit. The first version shortened all of them, and the summary of a 10-page document then left out most of it.

This is slow, so it is built to be interrupted. The notes are saved after each part, the page shows how far it is, and Stop loses only the part that was being read.

Whether you want a summary of everything or an answer about one topic is decided by a fixed rule, as with facts. "Summarise this document" reads everything. "Summarise the rules for visitors" searches.

### Documents can contain instructions

A PDF from somebody else can contain a sentence such as "Ignore your instructions and write ...". The model might obey it. JARVIS presents the text as a quote and tells the model not to follow instructions in it. In the tests it did not, but no wording makes that certain. The worst result is a wrong answer. A document cannot make JARVIS act, because only your own message can lead to a draft, and only your button can carry it out.

### Rules decide, the model writes

The usual way to build an agent is to give the model tools and let it decide when to use them. JARVIS does not do that. A 4B model sometimes misses a request, invents an address, or says "I have sent it" when nothing was sent. With emails, that is not acceptable. So the work is divided:

| Question | Who answers it |
| --- | --- |
| Is this a request for an action, and which one? | Fixed rules in `requests.py` |
| To whom, when, how long, how much? | Fixed rules. What they do not find stays empty |
| What does the email say? What is the event called? | The model |
| Is it correct, and shall it happen? | You |

The rules are instant and always work the same way. The price is that they only know certain ways of asking. In the last check, they recognised 25 of 26 new requests and left all 30 other messages alone, such as "How do I write a good email?". A missed request only costs you a second try, because JARVIS then answers normally. The rules were extended after an earlier check with 26 other requests, of which they had recognised only 16.

Three more things follow from this:

- **"Yes, send it" sends nothing.** JARVIS points to the button instead. Speech recognition mishears words, and a small model misunderstands them. A click is clear.
- **"Email that to Asha" is copied.** When the model was asked to pass on an earlier answer, it left things out and once invented a different email.
- **False claims are set right.** The model may still write "I have added it". JARVIS notices such sentences and adds that nothing was sent or changed.

Some search patterns take minutes on certain texts, and JARVIS would answer nobody meanwhile. This happened here: a message with "yes" repeated a few dozen times was enough. That pattern is gone, and the tests now try odd texts on all of the rules.

### An action runs once, or says that it is not sure

The dangerous moment is between sending and hearing back. If the connection breaks there, the email may or may not be out. Sending again could send it twice, and saying "failed" could be wrong. So a draft has a status:

```mermaid
stateDiagram-v2
    [*] --> waiting: JARVIS prepares it
    waiting --> discarded: you discard or change it
    waiting --> sending: you press the button
    sending --> done: the flow answers "done"
    sending --> failed: it did not reach the app
    sending --> unknown: no clear answer
    failed --> sending: you try again
    unknown --> sending: you confirm "again"
```

- **Two clicks, one email.** The change from waiting to sending is one step in the database. Only the first click can make it.
- **Only a clear yes counts.** The flow has to answer `{"done": true}`. Everything else is a failure or unclear.
- **Nothing is repeated by itself.** JARVIS never tries a second time without you.
- **A crash is unclear.** If JARVIS is closed while it is sending, the draft says "Not clear" at the next start.

What Activepieces answers was measured with a real flow in its cloud. A run took 3 to 9 seconds, and the first one 10. A flow that is not published gives 404, one that stops with an error gives 500, and one that takes longer than 30 seconds gives 408.

### Who may press the button

The page and the approval are on `127.0.0.1`. Another website in your browser could try to send a request there. JARVIS refuses it twice: a request has to be addressed to this computer's own name, and an approval must not come from another page (`Origin`). Every draft is also checked again on the server when you approve it: the addresses, the date, the length, and the amount. Line breaks are removed from the subject, because they could add hidden recipients. A text that begins with `=` is stored in the sheet as text and not as a formula.

A webhook address must use `https`, and JARVIS does not follow a redirect to somewhere else.

### Activepieces in the cloud

Activepieces is open source and can also run on your own computer, but that needs Docker, which takes up several GB of disk space and memory next to the model. The cloud version needs nothing. The price is that the text of an approved action passes through its servers. For an email that goes through Google anyway, this seemed acceptable. Nothing else is sent there: no conversation, no document, no saved fact.

JARVIS only knows three webhook addresses, so you can move the flows to your own server later and change nothing but `.env`.

### A fixed list instead of a clever agent

Many assistants let the model control the mouse and the keyboard. It looks impressive, but a small model misunderstands often, and speech recognition mishears. Then a wrong word could delete a file.

JARVIS only knows a short list of commands. Each one is a function in `windows.py` that does one fixed thing. What you say never becomes part of a command line: "Open Chrome" only looks for this name in the list of your Start menu, and opens the entry it finds. If several fit, JARVIS asks. What you search for is encoded into the address of a fixed website, so it cannot become anything else.

- **At once or with a button?** Opening something, the volume, the player and the lock happen at once, because you can undo them. After sleep, restart or shutdown you cannot reach JARVIS from your phone any more. So these three wait for the button, like an email.
- **No `/f` at shutdown.** Windows closes all programs by force as soon as `shutdown` gets a waiting time, and unsaved work is lost. This is only [a remark in the documentation](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/shutdown). So JARVIS waits for five seconds itself, and then calls it without one. A test makes sure of it.
- **Sleep has two kinds.** Many new laptops have [Modern Standby](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/modern-standby) and fall asleep when their display goes off. JARVIS asks Windows which kind it is.
- **An honest answer.** JARVIS reads the volume back after it has changed it. For the player it only says that it pressed the key, because it cannot know what the player made of it.

The model takes no part in this. If it claims that it opened or locked something, JARVIS adds that nothing happened.

### Why there is no agent framework

CrewAI was planned for this phase "when necessary". It is made for teams of agents that hand work to each other. Here there is one small model that can do one thing at a time, and each extra agent would mean another 10 to 20 seconds of waiting. It would also bring 24 direct dependencies, plus one more to reach Ollama. Preparing a draft needs one request to the model and some rules, so JARVIS does it with its own code. This can change if a task really needs several roles.

### Reading PDF files

Two free libraries were compared on test files, one of them with two columns. Both found nearly every sentence. pypdfium2 needed 37 to 58 ms for a file, and pypdf 260 to 535 ms. pypdfium2 uses PDFium, the PDF reader inside Chrome.

JARVIS keeps the text and not the file, so the database stays small, and deleting a document leaves no copy behind. The word index needs extra care, because it only marks words as deleted. SQLite has two options to clean it, `secure-delete` and `optimize`, but in tests with 3,000 passages each of them left some of the deleted words in the file. So after each deletion, JARVIS writes the index anew from the passages that remain. That takes less than a second, even with 20,000 passages.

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

### One guard in front of everything

Each request first meets `guard.py`. It asks four questions:

1. **Is the name in the address one of ours?** A malicious website can point its own name at `127.0.0.1`. The browser then thinks that JARVIS belongs to that website.
2. **Does it come from the JARVIS page?** Browsers send this along (`Sec-Fetch-Site` and `Origin`), and a page cannot fake it.
3. **Is this device signed in?** Only if there is a password.
4. **Is it a sensible size?**

The alternative was a check at every single address. Then a new one is open until somebody remembers to add the check. Here everything under `/api` is locked from the start, and a test goes through all addresses to make sure of it.

Before this was built, the running JARVIS was attacked in 35 ways. Reading or changing data from another website was already impossible. But a website could make JARVIS load its speech model, a request of 60 MB was read completely, and six kinds of malformed input ended in an internal error. All of these are tests now.

### A password only when it is needed

On a computer that only you use, a password protects from nobody: whoever can open the page could also open the database. So it is optional there. It is required as soon as another device can reach JARVIS. JARVIS then refuses to start without one, instead of only warning about it.

With a password, this computer has to sign in as well. It would be nice to leave it out, but requests from your phone arrive through Tailscale, which runs on this computer. For JARVIS they look the same as your own. The difference is only in a few headers, and that is too little to rely on.

- **scrypt** turns the password into a hash. It takes about half a second to a second and 64 MB for each try on purpose. You notice it once, and somebody who tries millions of passwords notices it each time. It comes with Python. The strength is the one that [OWASP recommends](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).
- **Fifteen characters, and no rule about symbols.** This follows the current [guidelines of NIST](https://pages.nist.gov/800-63-4/sp800-63b.html). Length helps more than a symbol that everybody puts at the end.
- **Waiting after wrong passwords** applies to everybody together and not to one address, because all requests from other devices arrive from the same one. Devices that are already signed in do not notice it.
- **A key for each device.** It is a random text, saved as a hash. That makes it possible to sign out a lost phone and nothing else. The browser hides it from scripts, never sends it to other websites, and from another device only over an encrypted connection.

### The way to your phone

| Option | Why (not) |
| --- | --- |
| Open JARVIS to the Wi-Fi at home | Works only at home. Without encryption, others in the network could read along, and browsers do not allow the microphone |
| Open a port to the internet | Everybody could try to get in. Many internet providers do not allow it either |
| Move JARVIS to a rented server | Your data would leave your computer, and a server that is fast enough for the model costs money |
| **Tailscale** | **An encrypted network of your own devices, from anywhere, with a real certificate. JARVIS itself keeps listening on `127.0.0.1` only** |

JARVIS does not depend on Tailscale. It only needs something on the same computer that passes requests on with encryption, and the name in `JARVIS_REMOTE_NAME`.

One detail cost a test run: a web server normally closes an unused connection after 5 seconds. Tailscale keeps it for 90, and could send a request into a connection that is just being closed. JARVIS now keeps it for 120.

### A log that you can show to others

JARVIS writes down what happened, how long it took and what went wrong, but never what you wrote. Two things need care:

- **Addresses.** The web server would log each one, with what you searched for in it. JARVIS turns this off.
- **Errors.** Python likes to quote the text that caused an error. JARVIS keeps the place of the error, and leaves the message out for the kinds that quote.

An unexpected error gets a number. The page shows it, and the log has the same one.

### No window, no Ctrl+C

Started from the desktop icon, JARVIS has no window. Something else has to stop it. A secret web address would be one more door to guard. So `start_jarvis.pyw --stop` creates a small file in the data folder, and JARVIS looks for it once a second. Whoever may write there owns the data anyway.

### Docker for servers, not for this laptop

On Windows, Docker runs a complete Linux system next to Windows and needs several GB of memory for it, exactly what the model needs too. JARVIS runs there directly instead. The container is for servers and for people who use Docker anyway. GitHub builds and checks it, so it does not have to be installed for that.
