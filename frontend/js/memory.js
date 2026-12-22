// The Memory window: what JARVIS knows about you in every conversation.

import * as api from "./api.js";
import { element, icon } from "./dom.js";

const $ = (id) => document.getElementById(id);

export class MemoryPanel {
  #dialog = $("memory");
  #name = $("memory-name");
  #lengths = [...document.querySelectorAll('[name="reply-length"]')];
  #facts = $("memory-facts");
  #newFact = $("memory-fact");
  #status = $("memory-status");
  #onPreferences;

  /** onPreferences is called with the preferences when they are loaded and when they change. */
  constructor(onPreferences) {
    this.#onPreferences = onPreferences;
    $("memory-close").addEventListener("click", () => this.#dialog.close());
    for (const input of [this.#name, ...this.#lengths]) input.addEventListener("change", () => this.#savePreferences());
    $("memory-form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.#addFact();
    });
  }

  async open() {
    this.#status.textContent = "";
    this.#dialog.showModal();
    await this.#try(async () => {
      await this.loadPreferences();
      await this.#showFacts();
    });
  }

  async loadPreferences() {
    const preferences = await api.getPreferences();
    this.#name.value = preferences.name;
    for (const input of this.#lengths) input.checked = input.value === preferences.reply_length;
    this.#onPreferences(preferences);
  }

  #savePreferences() {
    return this.#try(async () => {
      const chosen = this.#lengths.find((input) => input.checked);
      this.#onPreferences(await api.savePreferences({ name: this.#name.value, reply_length: chosen.value }));
      this.#status.textContent = "Saved.";
    });
  }

  #addFact() {
    const text = this.#newFact.value.trim();
    if (!text) return;
    this.#try(async () => {
      await api.addMemory(text);
      this.#newFact.value = "";
      await this.#showFacts();
      this.#status.textContent = "Saved.";
    });
  }

  async #showFacts() {
    const facts = await api.listMemories();
    const rows = facts.map((fact) => {
      const remove = element("button", { type: "button", className: "icon-button", ariaLabel: `Forget: ${fact.text}` }, icon("trash"));
      remove.addEventListener("click", () => this.#forget(fact));
      return element("li", {}, element("span", { textContent: fact.text }), remove);
    });
    const empty = element("li", { className: "empty", textContent: "Nothing yet." });
    this.#facts.replaceChildren(...(rows.length ? rows : [empty]));
  }

  #forget(fact) {
    this.#try(async () => {
      await api.deleteMemory(fact.id);
      await this.#showFacts();
      this.#status.textContent = "Forgotten.";
      this.#newFact.focus(); // The button that had the focus is gone.
    });
  }

  async #try(action) {
    try {
      await action();
    } catch (error) {
      this.#status.textContent = [error.message, error.hint].filter(Boolean).join(" ");
    }
  }
}
