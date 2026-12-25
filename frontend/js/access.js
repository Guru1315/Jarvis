// Signing in, and the window with the devices that are signed in.

import * as api from "./api.js";
import { element, icon } from "./dom.js";

const $ = (id) => document.getElementById(id);

/** Covers the page until you have signed in. */
export class Login {
  #dialog = $("login");
  #password = $("login-password");
  #button = $("login-button");
  #status = $("login-status");

  /** onSuccess is called when this device may use JARVIS. */
  constructor(onSuccess) {
    // There is nothing behind it that would work, so Escape does not close it.
    this.#dialog.addEventListener("cancel", (event) => event.preventDefault());
    $("login-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!this.#password.value || this.#button.disabled) return;
      this.#button.disabled = true;
      this.#say("Checking. This takes a second on purpose.");
      try {
        await api.signIn(this.#password.value);
        onSuccess();
      } catch (error) {
        this.#say([error.message, error.hint].filter(Boolean).join(" "), { problem: true });
        this.#button.disabled = false;
        this.#password.select();
      }
    });
  }

  show() {
    if (this.#dialog.open) return;
    for (const other of document.querySelectorAll("dialog[open]")) other.close();
    this.#dialog.showModal();
    this.#password.focus();
  }

  #say(text, { problem = false } = {}) {
    this.#status.textContent = text;
    this.#status.classList.toggle("problem-text", problem);
  }
}

/** "Now", "Today", "Yesterday" or a date. JARVIS only notes the hour. */
export function describeUse({ current, last_used_at: at }, now = new Date()) {
  if (current) return "This device";
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days <= 0) return "Used today";
  if (days === 1) return "Used yesterday";
  return `Used ${days} days ago`;
}

export class DevicesPanel {
  #dialog = $("devices");
  #list = $("devices-list");
  #status = $("devices-status");

  constructor() {
    $("devices-close").addEventListener("click", () => this.#dialog.close());
  }

  async open() {
    this.#status.textContent = "";
    this.#dialog.showModal();
    await this.#refresh();
  }

  async #refresh() {
    try {
      const { password_set: passwordSet, devices } = await api.listDevices();
      $("devices-note").textContent = passwordSet
        ? "Sign out a device that you lost or no longer use. A device that is not used for 30 days is signed out by itself."
        : "Only the computer that JARVIS runs on can use it, and it needs no password. The README explains how to add your phone, under “Use JARVIS on your phone”.";
      this.#list.hidden = !passwordSet;
      this.#list.replaceChildren(...devices.map((device) => this.#row(device)));
    } catch (error) {
      this.#status.textContent = error.message;
    }
  }

  #row(device) {
    const signOut = element("button", { type: "button", className: "text-button", textContent: "Sign out", ariaLabel: `Sign out ${device.name}` });
    signOut.addEventListener("click", () => this.#signOut(device));
    return element(
      "li", {},
      icon("device"),
      element(
        "span", {},
        element("span", { className: "title", textContent: device.name }),
        element("span", { className: "meta", textContent: describeUse(device) }),
      ),
      signOut,
    );
  }

  async #signOut(device) {
    try {
      await api.signOut(device.id);
      this.#status.textContent = `Signed out: ${device.name}.`;
    } catch (error) {
      this.#status.textContent = error.message;
    }
    await this.#refresh(); // If it was this device, JARVIS now asks for the password.
  }
}
