// The Documents window, and the documents that this conversation is about.

import * as api from "./api.js";
import { askToDelete, element, icon } from "./dom.js";

const $ = (id) => document.getElementById(id);

const LOOK_AGAIN_MS = 2000; // While JARVIS prepares a new document.

export class DocumentsPanel {
  #dialog = $("documents");
  #list = $("documents-list");
  #file = $("documents-file");
  #note = $("documents-note");
  #status = $("documents-status");
  #chips = $("chips");
  #documents = [];
  #selected = new Set();
  #askingAbout = null; // The document whose "Delete?" question is open.
  #lookAgain;
  #onChange;
  #onSummarise;

  /** onChange is called when other documents are chosen, onSummarise with the name of one. */
  constructor({ onChange, onSummarise }) {
    this.#onChange = onChange;
    this.#onSummarise = onSummarise;
    $("documents-close").addEventListener("click", () => this.#dialog.close());
    this.#dialog.addEventListener("close", () => clearTimeout(this.#lookAgain));
    this.#file.addEventListener("change", async () => {
      const files = [...this.#file.files];
      this.#file.value = ""; // So that the same file can be chosen again.
      await this.add(files);
    });
  }

  /** The numbers of the documents that JARVIS should answer from. */
  get selected() {
    return this.#documents.filter(({ id }) => this.#selected.has(id)).map(({ id }) => id);
  }

  /** Choose other documents, for example those of a conversation that was just opened. */
  async select(ids) {
    this.#selected = new Set(ids);
    if (ids.some((id) => !this.#documents.some((item) => item.id === id))) await this.refresh();
    else this.#draw();
  }

  async open() {
    this.#say("");
    if (!this.#dialog.open) this.#dialog.showModal();
    await this.refresh();
  }

  async refresh() {
    clearTimeout(this.#lookAgain);
    try {
      this.#documents = await api.listDocuments();
    } catch (error) {
      this.#say(sentence(error), true);
      return;
    }
    this.#draw();
    if (this.#dialog.open && this.#documents.some(isPreparing)) {
      this.#lookAgain = setTimeout(() => this.refresh(), LOOK_AGAIN_MS);
    }
  }

  async add(files) {
    if (!files.length) return;
    if (!this.#dialog.open) this.#dialog.showModal();
    const problems = [];
    for (const file of files) {
      this.#say(`Reading ${file.name}`);
      try {
        const added = await api.addDocument(file);
        this.#selected.add(added.id);
      } catch (error) {
        problems.push(`${file.name}: ${sentence(error)}`);
      }
      await this.refresh();
    }
    this.#say(problems.join("\n") || "Added. You can ask about it now.", problems.length > 0);
  }

  /** Tell whether the search by meaning works. */
  showSearchModel({ search_model: name, search_model_installed: installed, status }) {
    this.#note.hidden = status !== "ok" || installed;
    this.#note.textContent =
      `JARVIS can only find the exact words of your question. To also find other words with the same meaning, run: ollama pull ${name}`;
  }

  #draw() {
    const known = new Set(this.#documents.map(({ id }) => id));
    this.#selected = this.#selected.intersection(known);
    const focused = document.activeElement?.closest?.("#documents-list [data-key]")?.dataset.key;

    const rows = this.#documents.map((item) => (item.id === this.#askingAbout ? this.#question(item) : this.#row(item)));
    const empty = element("li", { className: "empty", textContent: "Nothing yet. Add a PDF to ask questions about it." });
    this.#list.replaceChildren(...(rows.length ? rows : [empty]));
    // The list is drawn again while you may be using it.
    if (focused) this.#list.querySelector(`[data-key="${focused}"]`)?.focus();

    const chosen = this.#documents.filter(({ id }) => this.#selected.has(id));
    this.#chips.hidden = chosen.length === 0;
    this.#chips.replaceChildren(...chosen.map((item) => this.#chip(item)));
    this.#onChange(chosen);
  }

  #row(item) {
    const tick = element("input", { type: "checkbox", checked: this.#selected.has(item.id) });
    tick.dataset.key = `tick-${item.id}`;
    tick.addEventListener("change", () => {
      if (tick.checked) this.#selected.add(item.id);
      else this.#selected.delete(item.id);
      this.#draw();
    });
    const label = element(
      "label", { className: "pick", title: item.name },
      tick,
      element("span", {}, element("span", { className: "title", textContent: item.name }), element("span", { className: "meta", textContent: details(item) })),
    );

    const summarise = element("button", { type: "button", className: "text-button", textContent: "Summarise", ariaLabel: `Summarise ${item.name}` });
    summarise.dataset.key = `summarise-${item.id}`;
    summarise.addEventListener("click", () => {
      this.#dialog.close();
      this.#selected = new Set([item.id]);
      this.#draw();
      this.#onSummarise(item.name);
    });

    const remove = element("button", { type: "button", className: "icon-button", ariaLabel: `Delete ${item.name}` }, icon("trash"));
    remove.dataset.key = `delete-${item.id}`;
    remove.addEventListener("click", () => {
      this.#askingAbout = item.id;
      this.#draw();
      this.#list.querySelector(".confirm .keep").focus();
    });
    return element("li", {}, label, summarise, remove);
  }

  #question(item) {
    const row = askToDelete(`Delete ${item.name}?`, {
      onDelete: async () => {
        this.#askingAbout = null;
        try {
          await api.deleteDocument(item.id);
          this.#say("Deleted. Replies that used it stay in their conversations.");
        } catch (error) {
          this.#say(sentence(error), true);
        }
        await this.refresh();
      },
      onKeep: () => {
        this.#askingAbout = null;
        this.#draw();
      },
    });
    row.querySelector(".keep").dataset.key = `keep-${item.id}`;
    row.querySelector(".danger").dataset.key = `danger-${item.id}`;
    return element("li", {}, row);
  }

  #chip(item) {
    const remove = element("button", { type: "button", ariaLabel: `Stop using ${item.name}`, title: "Stop using it" }, icon("close"));
    remove.addEventListener("click", () => {
      this.#selected.delete(item.id);
      this.#draw();
      $("message").focus(); // The button that had the focus is gone.
    });
    return element("li", { title: item.name }, icon("document"), element("span", { textContent: item.name }), remove);
  }

  #say(text, isProblem = false) {
    this.#status.textContent = text;
    this.#status.classList.toggle("problem-text", isProblem);
  }
}

const isPreparing = (item) => item.searchable < item.passages;

function details(item) {
  const pages = item.pages === 1 ? "1 page" : `${item.pages} pages`;
  if (!isPreparing(item)) return pages;
  return `${pages}, preparing: ${Math.floor((100 * item.searchable) / item.passages)} %`;
}

const sentence = (error) => [error.message, error.hint].filter(Boolean).join(" ");
