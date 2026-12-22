// The list of conversations in the sidebar.

import { element, icon } from "./dom.js";

const MOST_SHOWN = 200; // The server sends at most this many.

export class HistoryList {
  #list;
  #onOpen;
  #onDelete;
  #conversations = [];
  #currentId = null;
  #searching = false;
  #askingAbout = null; // The conversation whose "Delete?" question is open.

  constructor(list, { onOpen, onDelete }) {
    this.#list = list;
    this.#onOpen = onOpen;
    this.#onDelete = onDelete;
  }

  show(conversations, { currentId, searching }) {
    this.#conversations = conversations;
    this.#currentId = currentId;
    this.#searching = searching;
    this.#draw();
  }

  #draw() {
    const rows = this.#conversations.map((item) =>
      item.id === this.#askingAbout ? this.#question(item) : this.#row(item),
    );
    const hint = this.#hint();
    if (hint) rows.push(element("li", { className: "empty", textContent: hint }));
    this.#list.replaceChildren(...rows);
  }

  #hint() {
    const count = this.#conversations.length;
    if (count === 0) return this.#searching ? "No conversation contains these words." : "Your conversations will appear here.";
    if (count >= MOST_SHOWN) return `Only the latest ${MOST_SHOWN} are shown. Search to find others.`;
    return null;
  }

  #row(item) {
    const open = element(
      "button", { type: "button", className: "open", title: item.title },
      element("span", { className: "title", textContent: item.title }),
      element("time", { dateTime: item.updated_at, textContent: formatTime(new Date(item.updated_at)) }),
    );
    open.addEventListener("click", () => this.#onOpen(item.id));

    const remove = element("button", { type: "button", className: "icon-button delete", ariaLabel: `Delete ${item.title}` }, icon("trash"));
    remove.addEventListener("click", () => {
      this.#askingAbout = item.id;
      this.#draw();
      this.#list.querySelector(".confirm .keep").focus();
    });

    const row = element("li", {}, open, remove);
    if (item.id === this.#currentId) row.ariaCurrent = "true";
    return row;
  }

  #question(item) {
    const close = () => {
      this.#askingAbout = null;
      this.#draw();
    };
    const remove = element("button", { type: "button", className: "danger", textContent: "Delete" });
    remove.addEventListener("click", () => {
      close();
      this.#onDelete(item.id);
    });
    const keep = element("button", { type: "button", className: "keep", textContent: "Keep" });
    keep.addEventListener("click", close);
    return element("li", {}, element("div", { className: "confirm" }, element("span", { textContent: "Delete for good?" }), remove, keep));
  }
}

function formatTime(date) {
  const today = date.toDateString() === new Date().toDateString();
  return today
    ? date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString([], { day: "numeric", month: "short" });
}
