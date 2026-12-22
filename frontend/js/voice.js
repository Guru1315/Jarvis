// Reads replies aloud with a voice that is built into this computer.
//
// Browsers can also offer online voices, which send the text to another company.
// JARVIS is private, so only local voices are used.

export class Speaker {
  /** The reply that is being read, so that the page can mark it. */
  source = null;
  #synth = window.speechSynthesis;
  #onChange;
  #spoken = 0; // How many sentences of this reply were already handed over.
  #silenced = true;

  /** onChange is called when speaking starts or stops, and when the voices have loaded. */
  constructor(onChange) {
    this.#onChange = onChange;
    this.#synth?.addEventListener?.("voiceschanged", () => onChange());
  }

  get available() {
    return this.#localVoices().length > 0;
  }

  get speaking() {
    return Boolean(this.#synth?.speaking);
  }

  /** Get ready to read a new reply. */
  begin(source) {
    this.stop();
    this.source = source;
    this.#spoken = 0;
    this.#silenced = !this.available;
  }

  /** Read the reply so far. Call this again as it grows: only new sentences are spoken. */
  follow(text, { finished = false } = {}) {
    if (this.#silenced) return;
    const ready = sentences(text);
    if (!finished) ready.pop(); // The last sentence may still go on.
    for (const sentence of ready.slice(this.#spoken)) this.#say(sentence);
    this.#spoken = Math.max(this.#spoken, ready.length);
  }

  /** Be quiet, also about the rest of this reply. */
  stop() {
    this.#silenced = true;
    this.#synth?.cancel();
    this.#onChange();
  }

  #say(sentence) {
    const utterance = new SpeechSynthesisUtterance(sentence);
    utterance.voice = this.#bestVoice(sentence);
    utterance.lang = utterance.voice.lang;
    utterance.onstart = utterance.onend = utterance.onerror = () => this.#onChange();
    this.#synth.speak(utterance);
  }

  #localVoices() {
    return this.#synth?.getVoices().filter((voice) => voice.localService) ?? [];
  }

  #bestVoice(text) {
    const voices = this.#localVoices();
    const wanted = languageOf(text);
    return (
      voices.find((voice) => voice.lang === navigator.language && voice.lang.startsWith(wanted)) ??
      voices.find((voice) => voice.lang.startsWith(wanted)) ??
      voices.find((voice) => voice.default) ??
      voices[0]
    );
  }
}

/** Long texts are cut off by some browsers, so they are spoken one sentence at a time. */
export function sentences(text) {
  return text
    .split(/\n+|(?<=[.!?।]["'”’)\]]*)\s+/)
    .map((sentence) => sentence.trim())
    .filter((sentence) => /[\p{L}\p{N}]/u.test(sentence));
}

function languageOf(text) {
  if (/\p{Script=Tamil}/u.test(text)) return "ta";
  if (/\p{Script=Devanagari}/u.test(text)) return "hi";
  return "en";
}
