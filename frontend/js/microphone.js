// Records from the microphone. The recording stays in the page until it goes to JARVIS.

const SAMPLE_RATE = 16_000; // All that speech needs. The browser converts to it.
const LONGEST_SECONDS = 115; // The server accepts two minutes.

export class Microphone {
  #stream = null;
  #context = null;
  #blocks = [];

  /** Start recording. onLevel gets the loudness, onEnd is called when you have finished speaking. */
  async start({ onLevel, onEnd }) {
    if (!navigator.mediaDevices) throw new DOMException("No secure page", "NotSupportedError");
    this.#blocks = [];
    // Echo cancellation keeps JARVIS from hearing its own voice.
    const audio = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    this.#stream = await navigator.mediaDevices.getUserMedia({ audio });
    this.#context = new AudioContext({ sampleRate: SAMPLE_RATE });
    await this.#context.audioWorklet.addModule("/js/recorder-worklet.js");
    if (!this.#context) return; // Cancelled in the meantime.

    const recorder = new AudioWorkletNode(this.#context, "recorder", { numberOfOutputs: 0 });
    const pauses = new PauseDetector();
    let seconds = 0;
    recorder.port.onmessage = ({ data }) => {
      if (!this.#context) return;
      this.#blocks.push(data);
      const duration = data.length / SAMPLE_RATE;
      const level = loudness(data);
      seconds += duration;
      onLevel(level);
      if (pauses.finished(level, duration) || seconds > LONGEST_SECONDS) onEnd();
    };
    this.#context.createMediaStreamSource(this.#stream).connect(recorder);
  }

  /** Stop recording and return what was recorded as a WAV file. */
  stop() {
    // Switching the tracks off is what makes the browser's recording sign disappear.
    for (const track of this.#stream?.getTracks() ?? []) track.stop();
    this.#context?.close();
    this.#stream = this.#context = null;
    const recording = toWav(this.#blocks, SAMPLE_RATE);
    this.#blocks = [];
    return recording;
  }
}

/** Notices when you have finished speaking: some speech and then a pause, or no speech at all. */
export class PauseDetector {
  #background = null; // How loud the room is.
  #speech = 0;
  #pause = 0;

  constructor({ pauseSeconds = 2, speechSeconds = 0.3, nobodySeconds = 12 } = {}) {
    this.pauseSeconds = pauseSeconds;
    this.nobodySeconds = nobodySeconds;
    this.speechSeconds = speechSeconds;
  }

  /** Tell it about the next piece of sound. Returns true once you have finished. */
  finished(level, seconds) {
    this.#background ??= level;
    // Follow a quieter room at once, but a louder one slowly: it could be your voice.
    const change = level < this.#background ? 1 : 0.05 * seconds;
    this.#background += (level - this.#background) * change;

    if (level > Math.max(0.01, this.#background * 3)) {
      this.#speech += seconds;
      this.#pause = 0;
    } else {
      this.#pause += seconds;
      // A click or a cough is not speech.
      if (this.#speech < this.speechSeconds && this.#pause > 1) this.#speech = 0;
    }
    return this.#pause >= (this.#speech >= this.speechSeconds ? this.pauseSeconds : this.nobodySeconds);
  }
}

export function loudness(samples) {
  let sum = 0;
  for (const sample of samples) sum += sample * sample;
  return Math.sqrt(sum / samples.length);
}

/** A 16-bit WAV file with one channel. */
export function toWav(blocks, sampleRate) {
  const count = blocks.reduce((total, block) => total + block.length, 0);
  const view = new DataView(new ArrayBuffer(44 + count * 2));
  const text = (at, value) => [...value].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + count * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true); // Length of this section
  view.setUint16(20, 1, true); // Not compressed
  view.setUint16(22, 1, true); // One channel
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // Bytes a second
  view.setUint16(32, 2, true); // Bytes a sample
  view.setUint16(34, 16, true); // Bits a sample
  text(36, "data");
  view.setUint32(40, count * 2, true);
  let at = 44;
  for (const block of blocks) {
    for (const sample of block) {
      view.setInt16(at, Math.max(-1, Math.min(1, sample)) * 32767, true);
      at += 2;
    }
  }
  return view.buffer;
}
