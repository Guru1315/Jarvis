// Drafts that wait for your approval, and the Actions window.
// Only a click on the button of a draft carries it out. The Enter key never does.

import * as api from "./api.js";
import { element, icon } from "./dom.js";

const $ = (id) => document.getElementById(id);

const LOOK_AGAIN_MS = 2000; // While something is on its way in another window.

export const KINDS = {
  email: {
    name: "Email", button: "Send email", sending: "Sending", done: "Sent",
    example: "Send an email to asha@example.com that I will be ten minutes late",
    whereToLook: "Look in your Sent folder first.",
    fields: [
      { name: "to", label: "To", inputMode: "email" },
      { name: "subject", label: "Subject" },
      { name: "text", label: "Text", long: true },
    ],
  },
  event: {
    name: "Calendar event", button: "Add to calendar", sending: "Adding", done: "Added",
    example: "Put a dentist appointment in my calendar next Tuesday at 3 pm",
    whereToLook: "Look in your calendar first.",
    fields: [
      { name: "title", label: "Title" },
      { name: "date", label: "Date", type: "date" },
      { name: "time", label: "Starts at", type: "time" },
      { name: "minutes", label: "Minutes", type: "number", min: 1, max: 1440 },
    ],
  },
  row: {
    name: "Row for your sheet", button: "Add to sheet", sending: "Adding", done: "Added",
    example: "Add 250 rupees for groceries to my sheet",
    whereToLook: "Look in your sheet first.",
    fields: [
      { name: "date", label: "Date", type: "date" },
      { name: "text", label: "What" },
      { name: "amount", label: "Amount", inputMode: "decimal" },
    ],
  },
  computer: {
    name: "Your computer", button: "Do it", sending: "Starting", done: "Started",
    example: "Open YouTube",
    whereToLook: "Look at your computer first.",
    fields: [],
  },
};

// The commands that need your button, because JARVIS is gone afterwards.
export const POWER = {
  sleep: { button: "Put to sleep", advice: "To use JARVIS again, wake your computer there." },
  restart: { button: "Restart", advice: "Windows asks about unsaved work. JARVIS is back after you sign in there." },
  "shut down": { button: "Shut down", advice: "Windows asks about unsaved work. To use JARVIS again, switch your computer on there." },
};

const dayOf = (date) => new Date(`${date}T12:00`);
const inWords = (date, part) => date.toLocaleDateString("en", { [part]: "long" });

/** The day in words, because "05/01" is easy to misread: "Tuesday 29 December 2026, 15:00 to 15:30". */
export function describeWhen({ date, time, minutes }) {
  if (!date || Number.isNaN(dayOf(date).getTime())) return "";
  const at = dayOf(date);
  const day = `${inWords(at, "weekday")} ${at.getDate()} ${inWords(at, "month")} ${at.getFullYear()}`;
  if (!time) return day;
  const start = new Date(`${date}T${time}`);
  const end = new Date(start.getTime() + Number(minutes) * 60_000);
  if (!(Number(minutes) > 0)) return `${day}, ${time}`;
  const clock = `${String(end.getHours()).padStart(2, "0")}:${String(end.getMinutes()).padStart(2, "0")}`;
  const sameDay = end.toDateString() === start.toDateString();
  return `${day}, ${time} to ${clock}${sameDay ? "" : " the next day"}`;
}

/** One line for the list of what you approved. */
export function describeAction({ kind, fields }) {
  if (kind === "email") return `${fields.subject}, to ${fields.to}`;
  if (kind === "event") return `${fields.title}, ${describeWhen(fields)}`;
  if (kind === "computer") return POWER[fields.command]?.button ?? "";
  return [fields.text, fields.amount].filter(Boolean).join(", ");
}

const cards = new Map(); // The drafts on the page, by their number.

/** A changed draft has replaced this one. */
export function showAsDiscarded(id) {
  cards.get(id)?.show({ status: "discarded", problem: "" });
}

export class ActionCard {
  #action;
  #kind;
  #inputs = new Map();
  #status = element("span", { className: "action-status" });
  #when = element("p", { className: "action-when" });
  #problem = element("p", { className: "action-problem", role: "alert" });
  #body = element("div", { className: "action-fields" });
  #approve = element("button", { type: "button", className: "primary" });
  #discard = element("button", { type: "button", className: "text-button", textContent: "Discard" });
  #saving = Promise.resolve();

  constructor(action) {
    this.#action = action;
    this.#kind = { ...KINDS[action.kind], ...POWER[action.fields.command] };
    for (const field of this.#kind.fields) this.#body.append(this.#input(field));
    this.#approve.addEventListener("click", () => this.#send());
    this.#discard.addEventListener("click", () => this.#throwAway());
    this.node = element(
      "section", { className: "action", ariaLabel: this.#kind.name },
      element("header", {}, icon(action.kind), element("h3", { textContent: this.#kind.name }), this.#status),
      this.#body, this.#when, this.#problem,
      element("div", { className: "action-buttons" }, this.#approve, this.#discard),
    );
    cards.set(action.id, this);
    this.show(action);
    if (action.status === "sending") this.#lookAgain();
  }

  /** Show what became of the draft. */
  show(changes) {
    Object.assign(this.#action, changes);
    const { status, problem } = this.#action;
    const kind = this.#kind;
    this.node.dataset.status = status;
    this.#status.textContent = {
      waiting: "Waiting for you", sending: kind.sending, done: kind.done, failed: "Not done",
      unknown: "Not clear", discarded: "Discarded",
    }[status];
    const editable = ["waiting", "failed", "unknown"].includes(status);
    for (const input of this.#inputs.values()) input.readOnly = !editable;
    this.#approve.hidden = !(editable || status === "sending");
    this.#approve.disabled = status === "sending";
    this.#approve.textContent = {
      waiting: kind.button, failed: "Try again", unknown: `${kind.button} again`, sending: kind.sending,
    }[status] ?? "";
    // One that may have been sent cannot be taken back.
    this.#discard.hidden = !["waiting", "failed"].includes(status);
    const advice = status === "unknown" ? `It may have worked. ${kind.whereToLook}` : "";
    this.#say([problem, advice].filter(Boolean).join(" "));
    this.#showWhen();
  }

  get #fields() {
    const written = Object.fromEntries([...this.#inputs].map(([name, input]) => [name, input.value]));
    return { ...this.#action.fields, ...written };
  }

  #input({ name, label, long, ...properties }) {
    const input = element(long ? "textarea" : "input", {
      className: "field", autocomplete: "off", value: this.#action.fields[name] ?? "", ...(long ? {} : { type: "text" }), ...properties,
    });
    this.#inputs.set(name, input);
    input.addEventListener("input", () => this.#showWhen());
    // "Make it shorter" should start from what you see, so your changes are saved at once.
    input.addEventListener("change", () => {
      this.#saving = api.editAction(this.#action.id, this.#fields).catch(() => {});
    });
    return element("label", { className: `action-field for-${name}` }, element("span", { textContent: label }), input);
  }

  #showWhen() {
    this.#when.textContent = this.#inputs.has("date") ? describeWhen(this.#fields) : (this.#kind.advice ?? "");
    this.#when.hidden = !this.#when.textContent;
  }

  async #send() {
    const again = this.#action.status === "unknown";
    const before = this.#action.status;
    const fields = this.#fields;
    this.show({ status: "sending", problem: "" });
    await this.#saving; // Otherwise a late change could arrive after it was sent.
    try {
      this.#update(await api.approveAction(this.#action.id, fields, again));
    } catch (error) {
      await this.#explain(error, before);
    }
  }

  async #throwAway() {
    try {
      this.#update(await api.discardAction(this.#action.id));
    } catch (error) {
      await this.#explain(error, this.#action.status);
    }
  }

  #update(action) {
    for (const [name, input] of this.#inputs) input.value = action.fields[name] ?? "";
    this.show(action);
  }

  async #explain(error, before) {
    if (error.code === "action_not_waiting" || error.code === "action_unclear") {
      await this.#refresh(); // You used it in another window.
    } else if (error.code === "server_offline" && before !== "waiting") {
      this.show({ status: before, problem: error.message });
    } else {
      this.show({ status: before });
      this.#say([error.message, error.hint].filter(Boolean).join(" "));
    }
  }

  async #refresh() {
    try {
      const { recent } = await api.listActions();
      const found = recent.find(({ id }) => id === this.#action.id);
      if (found) this.#update(found);
      else this.show({ status: "discarded", problem: "" });
    } catch (error) {
      this.#say(error.message);
    }
  }

  #lookAgain() {
    setTimeout(async () => {
      await this.#refresh();
      if (this.#action.status === "sending" && this.node.isConnected) this.#lookAgain();
    }, LOOK_AGAIN_MS);
  }

  #say(text) {
    this.#problem.textContent = text;
    this.#problem.hidden = !text;
  }
}

/** The Actions window: what is set up, and what you approved. */
export class ActionsPanel {
  #dialog = $("actions");
  #onReady;

  /** onReady is told whether JARVIS can send anything. */
  constructor(onReady) {
    this.#onReady = onReady;
    $("actions-close").addEventListener("click", () => this.#dialog.close());
  }

  async open() {
    if (!this.#dialog.open) this.#dialog.showModal();
    await this.refresh();
  }

  async refresh() {
    try {
      const { ready, recent } = await api.listActions();
      this.#onReady(Object.entries(ready).some(([kind, isReady]) => isReady && kind !== "computer"));
      $("actions-kinds").replaceChildren(...Object.keys(KINDS).map((kind) => this.#kind(kind, ready[kind])));
      const none = element("li", { className: "empty", textContent: "Nothing yet." });
      $("actions-recent").replaceChildren(...(recent.length ? recent.map((action) => this.#row(action)) : [none]));
      $("actions-status").textContent = "";
    } catch (error) {
      $("actions-status").textContent = error.message;
    }
  }

  #kind(kind, ready) {
    const { name, example } = KINDS[kind];
    const section = kind === "computer" ? "Control your computer" : "Let JARVIS act for you";
    const hint = ready ? `“${example}”` : `Not set up. The README explains how, under “${section}”.`;
    return element(
      "li", { className: ready ? "ready" : "" },
      icon(kind),
      element("span", {}, element("span", { className: "title", textContent: name }), element("span", { className: "meta", textContent: hint })),
    );
  }

  #row(action) {
    const at = new Date(action.changed_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    const { done, sending } = KINDS[action.kind];
    const result = { done, sending, failed: "Not done", unknown: "Not clear" }[action.status];
    return element(
      "li", { title: action.problem },
      icon(action.kind),
      element("span", {}, element("span", { className: "title", textContent: describeAction(action) }), element("span", { className: "meta", textContent: `${result}, ${at}` })),
    );
  }
}
