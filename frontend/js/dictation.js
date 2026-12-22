// Speaking instead of typing: from the press of the microphone button to the text.

import * as api from "./api.js";
import { Microphone } from "./microphone.js";

const PROBLEMS = {
  NotAllowedError: {
    message: "The browser may not use the microphone.",
    hint: "Allow it with the icon next to the address, then try again.",
  },
  NotFoundError: { message: "No microphone was found.", hint: "Connect one, then try again." },
  NotReadableError: { message: "The microphone cannot be used.", hint: "Close other programs that may be using it." },
  NotSupportedError: {
    message: "The browser does not offer a microphone on this page.",
    hint: "Open JARVIS at http://localhost:8000 in a recent version of Edge, Chrome or Firefox.",
  },
};

export class Dictation {
  /** "off", "starting", "listening" or "understanding" */
  state = "off";
  #microphone = null;
  #current = null; // An AbortController while something is going on.
  #tell;

  /** tell has the functions state(state), level(loudness), text(text) and problem({message, hint}). */
  constructor(tell) {
    this.#tell = tell;
  }

  /** What the microphone button does. */
  press() {
    if (this.state === "off") this.#start();
    else if (this.state === "listening") this.#finish();
    else this.cancel();
  }

  cancel() {
    if (this.state === "off") return;
    this.#current.abort();
    this.#microphone.stop();
    this.#change("off");
  }

  async #start() {
    const current = (this.#current = new AbortController());
    const microphone = (this.#microphone = new Microphone());
    this.#change("starting");
    // The model loads while you speak. This also finds out at once if it is missing.
    api.prepareSpeech(current.signal).catch((error) => this.#fail(current, error));
    try {
      await microphone.start({ onLevel: this.#tell.level, onEnd: () => this.#finish() });
      // You may have cancelled while the browser was still asking for permission.
      if (current.signal.aborted) microphone.stop();
      else this.#change("listening");
    } catch (error) {
      this.#fail(current, error);
    }
  }

  async #finish() {
    if (this.state !== "listening") return;
    const current = this.#current;
    this.#change("understanding");
    try {
      const text = await api.transcribe(this.#microphone.stop(), current.signal);
      if (current.signal.aborted) return;
      this.#change("off");
      if (text) this.#tell.text(text);
      else this.#tell.problem({ message: "I did not hear any words.", hint: "Check which microphone is chosen, and speak a little louder." });
    } catch (error) {
      this.#fail(current, error);
    }
  }

  #fail(current, error) {
    if (current.signal.aborted) return;
    this.cancel();
    if (!(error instanceof api.ApiError) && !PROBLEMS[error.name]) console.error(error);
    this.#tell.problem(PROBLEMS[error.name] ?? { message: error.message, hint: error.hint });
  }

  #change(state) {
    this.state = state;
    this.#tell.state(state);
  }
}
