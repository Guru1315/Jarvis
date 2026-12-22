// Reads replies aloud with a voice that is built into this computer.
//
// Browsers can also offer online voices, which send the text to another company.
// JARVIS is private, so only local voices are used. The microphone stays off for the
// same reason: the browser's speech recognition may send audio to a cloud service.

export class Speaker {
  #synth = window.speechSynthesis;
  #onChange;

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

  say(text) {
    this.stop();
    if (!this.available) return;
    // Long texts are cut off by some browsers, so speak one sentence at a time.
    const sentences = text.match(/[^.!?।\n]+[.!?।]*/g)?.map((part) => part.trim()).filter(Boolean) ?? [];
    for (const sentence of sentences) {
      const utterance = new SpeechSynthesisUtterance(sentence);
      utterance.voice = this.#bestVoice(sentence);
      utterance.lang = utterance.voice.lang;
      utterance.onstart = utterance.onend = utterance.onerror = () => this.#onChange();
      this.#synth.speak(utterance);
    }
  }

  stop() {
    this.#synth?.cancel();
    this.#onChange();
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

function languageOf(text) {
  if (/\p{Script=Tamil}/u.test(text)) return "ta";
  if (/\p{Script=Devanagari}/u.test(text)) return "hi";
  return "en";
}
