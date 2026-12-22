// Draws the conversation: your messages, and JARVIS's replies while they are written.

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

export class ReplyTurn {
  answer = "";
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
    this.#draw();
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
