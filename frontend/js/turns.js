// Draws the conversation: your messages, and JARVIS's replies while they are written.

import { ActionCard } from "./actions.js";
import { element } from "./dom.js";
import { renderMarkdown } from "./markdown.js";

export function userTurn(text) {
  return element("article", { className: "turn user", ariaLabel: "You" }, element("p", { textContent: text }));
}

/** Marks the point before which the model no longer sees the messages themselves. */
export function notesLine(notes) {
  if (!notes) {
    return element("p", { className: "notes-line", textContent: "This conversation got long, so JARVIS no longer reads the messages above." });
  }
  const summary = element("summary", { textContent: "This conversation got long, so JARVIS reads its notes instead of the messages above" });
  return element("details", { className: "notes-line" }, summary, element("div", { className: "text" }, ...renderMarkdown(notes)));
}

/** For example: "handbook.pdf (pages 2, 3) and lease.pdf (page 1)". */
export function listPages(sources) {
  const pages = new Map();
  for (const { document: name, page } of sources) pages.set(name, (pages.get(name) ?? new Set()).add(page));
  const parts = [...pages].map(([name, set]) => `${name} (${set.size === 1 ? "page" : "pages"} ${[...set].join(", ")})`);
  return new Intl.ListFormat("en").format(parts);
}

export class ReplyTurn {
  answer = "";
  hasActions = false;
  #reasoning = "";
  #startedAt = performance.now();
  #label = element("span", { textContent: "Reading your message" });
  #seconds = element("span", { className: "seconds" });
  #waiting = element("div", { className: "waiting" }, element("span", { className: "scan" }), this.#label, this.#seconds);
  #body = element("div", { className: "text" });
  #footer = element("footer");
  #reasoningBox = null;
  #clock = null;
  #redrawPlanned = false;

  constructor() {
    this.node = element("article", { className: "turn assistant", ariaLabel: "JARVIS" });
  }

  /** Show a saved reply. */
  static saved(message) {
    const turn = new ReplyTurn();
    turn.answer = message.content;
    turn.node.append(turn.#body);
    turn.#draw();
    turn.addSources(message.sources);
    turn.addActions(message.actions);
    if (message.stopped) turn.addNote("Stopped early.");
    return turn;
  }

  /** Show that JARVIS is working, with a clock, because the first word can take a while. */
  wait(label) {
    this.#label.textContent = label;
    this.node.append(this.#waiting);
    this.#clock ??= setInterval(() => this.#tick(), 250);
    this.#tick();
  }

  addReasoning(text) {
    if (!this.#reasoningBox) {
      this.#label.textContent = "Reasoning it through";
      const box = element("div");
      this.#reasoningBox = element("details", { className: "reasoning", open: true }, element("summary", { textContent: "Reasoning" }), box);
      this.node.prepend(this.#reasoningBox);
    }
    this.#reasoning += text;
    const box = this.#reasoningBox.lastChild;
    box.textContent = this.#reasoning.trimStart();
    box.scrollTop = box.scrollHeight;
  }

  addAnswer(text) {
    if (!this.answer) {
      this.#stopClock();
      this.node.classList.add("writing");
      this.node.append(this.#body);
      if (this.#reasoningBox) this.#reasoningBox.open = false;
    }
    this.answer += text;
    // Several words can arrive between two screen updates. Draw them together.
    if (!this.#redrawPlanned) {
      this.#redrawPlanned = true;
      requestAnimationFrame(() => {
        this.#redrawPlanned = false;
        this.#draw();
      });
    }
  }

  finish(finalAnswer = this.answer) {
    this.#stopClock();
    this.node.classList.remove("writing");
    this.answer = finalAnswer;
    // The sentence above a draft arrives in one piece, without any words before it.
    if (this.answer && !this.#body.isConnected) this.node.append(this.#body);
    this.#draw();
  }

  /** Show where to check this reply in your documents. */
  addSources(sources) {
    if (!sources.length) return;
    const quotes = sources.map(({ document: name, page, text }) =>
      element("figure", {}, element("blockquote", { textContent: text }), element("figcaption", { textContent: `${name}, page ${page}` })),
    );
    const box = element("details", { className: "sources" }, element("summary", { textContent: `Check it in ${listPages(sources)}` }), ...quotes);
    if (this.#footer.isConnected) this.#footer.before(box);
    else this.node.append(box);
  }

  /** Show the drafts that wait for your approval. */
  addActions(actions) {
    this.hasActions = actions.length > 0;
    for (const action of actions) this.node.append(new ActionCard(action).node);
  }

  addNote(text) {
    const note = element("span", { textContent: text });
    this.#showFooter().append(note);
    return note;
  }

  addButton(text, onClick) {
    const button = element("button", { type: "button", className: "text-button", textContent: text });
    button.addEventListener("click", onClick);
    this.#showFooter().append(button);
    return button;
  }

  fail({ message, hint }, onRetry) {
    this.finish();
    const retry = element("button", { type: "button", className: "text-button", textContent: "Try again" });
    retry.addEventListener("click", onRetry);
    this.node.append(
      element(
        "div", { className: "problem" },
        element("p", { textContent: message }),
        hint ? element("p", { className: "hint-text", textContent: hint }) : null,
        retry,
      ),
    );
  }

  #draw() {
    this.#body.replaceChildren(...renderMarkdown(this.answer));
  }

  #showFooter() {
    if (!this.#footer.isConnected) this.node.append(this.#footer);
    return this.#footer;
  }

  #tick() {
    this.#seconds.textContent = `${Math.floor((performance.now() - this.#startedAt) / 1000)} s`;
  }

  #stopClock() {
    clearInterval(this.#clock);
    this.#waiting.remove();
  }
}
