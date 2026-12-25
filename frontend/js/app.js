// Connects the page to the server: sending messages, history, status and voice.

import { DevicesPanel, Login } from "./access.js";
import { ActionsPanel, showAsDiscarded } from "./actions.js";
import * as api from "./api.js";
import { Dictation } from "./dictation.js";
import { DocumentsPanel } from "./documents.js";
import { HistoryList } from "./history.js";
import { renderMarkdown } from "./markdown.js";
import { MemoryPanel } from "./memory.js";
import { ReplyTurn, notesLine, userTurn } from "./turns.js";
import { Speaker } from "./voice.js";

const $ = (id) => document.getElementById(id);

const STATUS_EVERY_MS = 20_000;
const SEARCH_AFTER_MS = 200;
const CONTINUE = "Please continue from where you stopped.";
const USUAL_HINT = $("hint").textContent;
const USUAL_PLACEHOLDER = $("message").placeholder;

const page = {
  log: $("log"), scroll: $("log-scroll"), welcome: $("welcome"), alert: $("alert"),
  composer: $("composer"), message: $("message"), send: $("send"), sendIcon: $("send-icon"),
  mic: $("mic"), hint: $("hint"), think: $("think"), speak: $("speak"), autoSend: $("auto-send"),
  search: $("search"), core: document.querySelector(".core"),
};

let conversationId = null;
let writing = null; // An AbortController while JARVIS is answering, otherwise null.
let status = null; // The last answer from /health/ollama.

// --- What JARVIS is doing ---------------------------------------------------------

const STATES = {
  connecting: "Connecting", ready: "Ready", reading: "Reading", thinking: "Reasoning",
  writing: "Writing", speaking: "Speaking", offline: "Offline",
  listening: "Listening", understanding: "Understanding", locked: "Locked",
};

function setState(state, detail = "") {
  document.body.dataset.state = state;
  for (const label of document.querySelectorAll("[data-state-label]")) label.textContent = STATES[state];
  $("state-detail").textContent = detail;
}

/** The core flares with every word that arrives, then settles. */
let settle;
function pulse() {
  page.core.style.setProperty("--energy", 0.6 + Math.random() * 0.4);
  clearTimeout(settle);
  settle = setTimeout(() => page.core.style.setProperty("--energy", 0), 180);
}

function showRestingState() {
  if (writing) return;
  if (dictation.state === "listening") setState("listening");
  else if (dictation.state === "understanding") setState("understanding", "Turning your words into text.");
  else if (speaker.speaking) setState("speaking", "Reading the reply aloud.");
  else if (!status) setState("connecting");
  else if (status.status === "login_needed") setState("locked");
  else if (status.status !== "ok") setState("offline", status.message);
  else setState("ready", status.model_loaded ? "" : "The first reply takes longer while the model loads.");
}

function showModelLoaded() {
  $("stat-loaded").textContent = status.status === "ok" ? (status.model_loaded ? "Yes" : "Not yet") : "–";
}

async function checkStatus() {
  status = await api.getStatus();
  const ready = status.status === "ok";
  $("stat-model").textContent = status.model ?? "–";
  showModelLoaded();
  documents.showSearchModel(status);
  // Without JARVIS there is no way to know whether Ollama runs.
  $("stat-ollama").textContent = status.ollama_version ?? (status.status === "unavailable" ? "Not running" : "–");
  // A message that just failed already shows the same problem.
  page.alert.hidden = ready || status.status === "login_needed" || Boolean(page.log.lastElementChild?.querySelector(".problem"));
  if (!ready) {
    const hint = document.createElement("span");
    hint.textContent = status.hint ?? "";
    page.alert.replaceChildren(status.message, hint);
  }
  showRestingState();
}

// --- Voice ---------------------------------------------------------------------------

const speaker = new Speaker(() => {
  showVoiceControls();
  showRestingState();
});

function showVoiceControls() {
  page.speak.disabled = !speaker.available;
  $("speak-note").textContent = speaker.available
    ? "Uses a voice built into this device."
    : "This browser has no voice that works offline.";
  for (const button of page.log.querySelectorAll("[data-read]")) {
    button.hidden = !speaker.available;
    const reading = speaker.speaking && speaker.source === button.closest(".turn");
    button.textContent = reading ? "Stop reading" : "Read aloud";
  }
}

const dictation = new Dictation({
  state: showDictation,
  level(loudness) {
    if (document.body.dataset.state === "listening") {
      page.core.style.setProperty("--energy", Math.min(1, loudness * 8).toFixed(2));
    }
  },
  text(text) {
    page.message.value = [page.message.value.trimEnd(), text].filter(Boolean).join(" ");
    showSendButton();
    page.message.focus();
    if (page.autoSend.checked) submit();
  },
  problem({ message, hint }) {
    showHint([message, hint].filter(Boolean).join(" "), { problem: true });
  },
});

const MIC_LABELS = {
  off: "Speak", starting: "Cancel", listening: "Finish speaking", understanding: "Cancel",
};
const MIC_HINTS = {
  starting: "Waiting for the microphone. Your browser may ask you for permission.",
  listening: "Listening. Pause, or press the button again, when you have finished. Esc cancels.",
  understanding: "Turning your words into text.",
};

function showDictation(state) {
  if (state === "starting") speaker.stop(); // Otherwise JARVIS would hear itself.
  page.mic.dataset.state = state;
  page.mic.ariaLabel = page.mic.title = MIC_LABELS[state];
  page.core.style.setProperty("--energy", 0);
  showHint(MIC_HINTS[state]);
  showRestingState();
}

function showHint(text = USUAL_HINT, { problem = false } = {}) {
  page.hint.textContent = text;
  page.hint.classList.toggle("problem-hint", problem);
  page.hint.classList.toggle("important", text !== USUAL_HINT); // Small screens show only these.
}

// --- Conversation ------------------------------------------------------------------

const history = new HistoryList($("history"), { onOpen: openConversation, onDelete: removeConversation });

async function refreshHistory() {
  const search = page.search.value.trim();
  try {
    const conversations = await api.listConversations(search);
    if (search !== page.search.value.trim()) return; // You typed on. A newer answer follows.
    history.show(conversations, { currentId: conversationId, searching: Boolean(search) });
    page.search.hidden = !search && conversations.length === 0;
  } catch {
    // The status check already tells the user that the server is unreachable.
  }
}

function setConversation(id) {
  conversationId = id;
  // Keeping the id in the address means a page refresh returns to the same conversation.
  window.history.replaceState(null, "", id ? `#${id}` : location.pathname);
}

function clearLog() {
  speaker.stop();
  page.log.replaceChildren();
  page.welcome.hidden = false;
}

function addTurn(node) {
  page.welcome.hidden = true;
  page.log.append(node);
}

let latestChoice = 0; // A conversation that loads slowly must not replace what you chose after it.

function startNewConversation() {
  if (refuseWhileWriting()) return;
  latestChoice += 1;
  setConversation(null);
  clearLog();
  documents.select([]);
  closePanels();
  refreshHistory();
  page.message.focus();
}

async function openConversation(id) {
  if (refuseWhileWriting()) return;
  closePanels();
  const choice = ++latestChoice;
  try {
    const conversation = await api.getConversation(id);
    if (writing || choice !== latestChoice) return; // You did something else while this was loading.
    clearLog();
    setConversation(id);
    documents.select(conversation.document_ids);
    for (const [index, message] of conversation.messages.entries()) {
      if (index > 0 && index === conversation.context_start) addTurn(notesLine(conversation.notes));
      if (message.role === "user") {
        addTurn(userTurn(message.content));
      } else {
        const reply = ReplyTurn.saved(message);
        replyButtons(reply);
        addTurn(reply.node);
      }
    }
    page.scroll.scrollTop = page.scroll.scrollHeight;
  } catch (error) {
    if (error.code === "conversation_not_found" && choice === latestChoice) setConversation(null);
  }
  refreshHistory();
}

async function removeConversation(id) {
  if (id === conversationId && refuseWhileWriting()) return;
  try {
    await api.deleteConversation(id);
  } catch {
    // Already gone, or the server is down. The refreshed list shows which.
  }
  if (id === conversationId) startNewConversation();
  else refreshHistory();
}

function refuseWhileWriting() {
  if (writing) setState(document.body.dataset.state, "Still answering. Stop the reply first.");
  return Boolean(writing);
}

// --- Documents -----------------------------------------------------------------------

const documents = new DocumentsPanel({
  onChange(chosen) {
    if (chosen.length === 0) page.message.placeholder = USUAL_PLACEHOLDER;
    else page.message.placeholder = `Ask about ${chosen.length === 1 ? chosen[0].name : `${chosen.length} documents`}`;
  },
  onSummarise(name) {
    if (!refuseWhileWriting()) send(`Summarise ${name}`);
  },
});

function openDocuments() {
  closePanels();
  documents.open();
}

function closePanels() {
  for (const panel of document.querySelectorAll("[popover]:popover-open")) panel.hidePopover();
}

// --- Sending a message ---------------------------------------------------------------

/** Follow the reply as it grows, unless the reader has scrolled up. */
function keepingScroll(change) {
  const { scroll } = page;
  const atEnd = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
  change();
  if (atEnd) requestAnimationFrame(() => (scroll.scrollTop = scroll.scrollHeight));
}

async function send(text) {
  if (writing || !text) return;
  const controller = (writing = new AbortController());
  const question = userTurn(text);
  const reply = new ReplyTurn();
  let savedMemory = null;
  let readSome = false; // Notes on a long document are kept, even if you stop.
  addTurn(question);
  addTurn(reply.node);
  speaker.begin(reply.node);
  if (dictation.state !== "off") speaker.stop(); // JARVIS does not talk while you do.
  page.scroll.scrollTop = page.scroll.scrollHeight;
  showSendButton();

  const loading = status?.status === "ok" && !status.model_loaded;
  reply.wait(loading ? "Loading the model" : "Reading your message");
  setState("reading", loading ? "Loading the model into memory. This happens after a break." : "");

  const retry = () => {
    if (writing) return;
    question.remove();
    reply.node.remove();
    send(text);
  };

  try {
    const body = {
      message: text, conversation_id: conversationId, think: page.think.checked, document_ids: documents.selected,
    };
    for await (const { name, data } of api.streamChat(body, controller.signal)) {
      if (name === "start") {
        setConversation(data.conversation_id);
        continue;
      }
      if (name === "memory") {
        savedMemory = data;
        continue;
      }
      if (status && !status.model_loaded) {
        status.model_loaded = true; // It is answering, so it must be in memory by now.
        showModelLoaded();
      }
      if (name === "progress") {
        readSome = true;
        reply.wait(data.text);
        setState("reading", "Reading the whole document once. You can stop and go on later.");
      } else if (name === "drafting") {
        reply.wait(data.text);
        setState("writing", "Nothing happens until you approve it.");
      } else if (name === "thinking") {
        if (document.body.dataset.state !== "thinking") setState("thinking", "Working it out before answering.");
        pulse();
        keepingScroll(() => reply.addReasoning(data.text));
      } else if (name === "token") {
        if (document.body.dataset.state !== "writing") setState("writing");
        pulse();
        keepingScroll(() => reply.addAnswer(data.text));
        if (page.speak.checked) speaker.follow(readableText(reply));
      } else if (name === "done") {
        keepingScroll(() => showFinished(reply, data));
      }
    }
    if (page.speak.checked) speaker.follow(readableText(reply), { finished: true });
  } catch (error) {
    keepingScroll(() => showInterrupted(error, { controller, question, reply, retry, readSome }));
  } finally {
    writing = null;
    if (savedMemory) keepingScroll(() => showSavedMemory(reply, savedMemory));
    showSendButton();
    showRestingState();
    checkStatus();
    refreshHistory();
  }
}

function showFinished(reply, { reply: answer, truncated, stats, sources, actions, replaced_action: replaced }) {
  reply.finish(answer);
  reply.addSources(sources);
  reply.addActions(actions);
  if (replaced) showAsDiscarded(replaced);
  $("stat-first").textContent = `${stats.first_token_seconds.toFixed(1)} s`;
  $("stat-reply").textContent = `${stats.seconds.toFixed(1)} s`;
  if (truncated) {
    reply.addNote("Stopped at the length limit.");
    const button = reply.addButton("Continue", () => {
      if (writing) return;
      button.remove();
      send(CONTINUE);
    });
  }
  replyButtons(reply);
}

function showInterrupted(error, { controller, question, reply, retry, readSome }) {
  speaker.stop();
  if (controller.signal.aborted) {
    reply.finish();
    if (reply.answer) {
      reply.addNote("Stopped. JARVIS remembers what it wrote so far.");
      replyButtons(reply);
    } else {
      question.classList.add("unsent");
      reply.addNote(
        readSome
          ? "Stopped. JARVIS keeps its notes on what it has read so far."
          : "Stopped before the answer began, so this message was not kept.",
      );
      reply.addButton(readSome ? "Go on" : "Ask again", retry);
    }
    return;
  }
  if (error.code === "login_needed") {
    // Give the message back, so that it is still there after you have signed in.
    question.remove();
    reply.node.remove();
    page.message.value ||= question.textContent;
    return;
  }
  question.classList.add("unsent");
  if (error.code === "conversation_not_found") {
    setConversation(null);
    reply.fail({
      message: "This conversation has been deleted.",
      hint: "Try again to continue as a new conversation.",
    }, retry);
  } else if (error.code === "document_not_found") {
    documents.refresh(); // It also disappears from the list of chosen documents.
    reply.fail({ message: "A document you chose has been deleted.", hint: "Try again to ask without it." }, retry);
  } else {
    if (!(error instanceof api.ApiError)) console.error(error);
    const problem = error instanceof api.ApiError ? error : { message: "Something went wrong on this page." };
    reply.fail(problem, retry);
  }
}

function showSavedMemory(reply, memory) {
  const note = reply.addNote(`Saved to memory: ${memory.text}`);
  const undo = reply.addButton("Undo", async () => {
    try {
      await api.deleteMemory(memory.id);
      note.textContent = "Removed from memory.";
      undo.remove();
    } catch (error) {
      note.textContent = error.code === "memory_not_found" ? "Already removed." : error.message;
    }
  });
}

function replyButtons(reply) {
  if (!reply.hasActions) reply.addButton("Copy", () => {}).dataset.copy = reply.answer;
  const read = reply.addButton("Read aloud", () => {
    if (speaker.speaking && speaker.source === reply.node) {
      speaker.stop();
      return;
    }
    dictation.cancel();
    speaker.begin(reply.node);
    speaker.follow(readableText(reply), { finished: true });
  });
  read.dataset.read = "";
  showVoiceControls();
}

/** The reply as it should be spoken: without code blocks and tables. */
function readableText({ answer }) {
  const copy = document.createElement("div");
  copy.append(...renderMarkdown(answer));
  for (const code of copy.querySelectorAll(".code, .table")) code.remove();
  for (const block of copy.querySelectorAll("p, li, h3, h4, br")) block.append("\n");
  return copy.textContent;
}

function showSendButton() {
  const text = page.message.value.trim();
  page.composer.classList.toggle("busy", Boolean(writing));
  page.sendIcon.setAttribute("href", writing ? "#icon-stop" : "#icon-send");
  page.send.ariaLabel = writing ? "Stop" : "Send";
  page.send.disabled = !writing && !text;
}

function submit() {
  const text = page.message.value.trim();
  if (writing || !text) return;
  page.message.value = "";
  send(text);
}

// --- Events -----------------------------------------------------------------------------

page.composer.addEventListener("submit", (event) => {
  event.preventDefault();
  if (writing) writing.abort();
  else submit();
});

page.mic.addEventListener("click", () => dictation.press());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && dictation.state !== "off") dictation.cancel();
});

page.message.addEventListener("input", () => {
  showSendButton();
  if (dictation.state === "off") showHint();
});
page.message.addEventListener("keydown", (event) => {
  // isComposing: Enter also confirms a word in keyboards for Tamil, Hindi, Japanese and others.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
});

$("suggestions").addEventListener("click", (event) => {
  if (event.target.id === "suggest-document") openDocuments();
  else if (event.target.matches("button")) send(event.target.textContent);
});
for (const button of [$("documents-open"), $("attach")]) button.addEventListener("click", openDocuments);

// Without this, a PDF that is dropped on the page would replace the page.
const hasFiles = (event) => event.dataTransfer?.types.includes("Files");
document.addEventListener("dragover", (event) => {
  if (hasFiles(event)) event.preventDefault();
});
document.addEventListener("drop", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  closePanels();
  documents.add([...event.dataTransfer.files]);
});
$("new-chat").addEventListener("click", startNewConversation);

let searchSoon;
page.search.addEventListener("input", () => {
  clearTimeout(searchSoon);
  searchSoon = setTimeout(refreshHistory, SEARCH_AFTER_MS);
});

const memory = new MemoryPanel(({ name }) => showGreeting(name));
$("memory-open").addEventListener("click", () => {
  closePanels();
  memory.open();
});

const actions = new ActionsPanel((ready) => {
  const sends = ready.email || ready.event || ready.row;
  const exceptions = [sends && "approve", ready.computer && "search for on the web"].filter(Boolean).join(" or ");
  $("promise").textContent = `Everything you type or say stays on your computer.${exceptions ? ` Only what you ${exceptions} is sent.` : ""}`;
});
$("actions-open").addEventListener("click", () => {
  closePanels();
  actions.open();
});

const devices = new DevicesPanel();
$("devices-open").addEventListener("click", () => {
  closePanels();
  devices.open();
});

page.log.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const label = button.textContent;
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = "Copied";
  } catch {
    button.textContent = "Could not copy";
  }
  setTimeout(() => (button.textContent = label), 1500);
});

for (const option of [page.think, page.speak, page.autoSend]) {
  option.checked = localStorage.getItem(`jarvis.${option.id}`) === "on";
  option.addEventListener("change", () => localStorage.setItem(`jarvis.${option.id}`, option.checked ? "on" : "off"));
}
page.speak.addEventListener("change", () => {
  if (!page.speak.checked) speaker.stop();
});
window.addEventListener("pagehide", () => {
  speaker.stop();
  dictation.cancel();
});

// --- Signing in ---------------------------------------------------------------------------

const DRAFT = "jarvis.draft";
const login = new Login(() => {
  // Start again as a signed-in device, without losing what you were writing.
  if (page.message.value) sessionStorage.setItem(DRAFT, page.message.value);
  location.reload();
});
api.onLoginNeeded(() => login.show());

// --- Start --------------------------------------------------------------------------------

function showGreeting(name = "") {
  const hour = new Date().getHours();
  const time = hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening";
  $("greeting").textContent = `Good ${time}${name ? `, ${name}` : ""}. What do you need?`;
}

showGreeting();
page.message.value ||= sessionStorage.getItem(DRAFT) ?? "";
sessionStorage.removeItem(DRAFT);
memory.loadPreferences().catch(() => {}); // The status check reports a server that is off.
actions.refresh();
showVoiceControls();
showSendButton();
page.message.focus();
if (location.hash.length > 1) openConversation(location.hash.slice(1));
else refreshHistory();
checkStatus();
setInterval(() => {
  if (!document.hidden && !writing) checkStatus();
}, STATUS_EVERY_MS);
