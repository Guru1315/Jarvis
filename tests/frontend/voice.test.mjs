import assert from "node:assert/strict";
import test from "node:test";

import { PauseDetector, loudness, toWav } from "../../frontend/js/microphone.js";

globalThis.window = {};
const { Speaker, sentences } = await import("../../frontend/js/voice.js");

const BLOCK = 0.064; // Seconds in one piece of sound

/** Play [loudness, seconds] pairs. Returns the second in which speaking was over, or null. */
function listen(...sounds) {
  const pauses = new PauseDetector();
  let now = 0;
  for (const [level, seconds] of sounds) {
    for (const end = now + seconds; now < end; now += BLOCK) {
      if (pauses.finished(level * (0.9 + Math.random() * 0.2), BLOCK)) return now;
    }
  }
  return null;
}

test("a pause after speech ends the recording", () => {
  const end = listen([0.002, 1], [0.1, 3], [0.002, 5]);
  assert.ok(end > 5.8 && end < 6.3, `ended at ${end}`);
});

test("a short pause between words does not", () => {
  assert.equal(listen([0.002, 1], [0.1, 1], [0.002, 1.5], [0.1, 1], [0.002, 1.5]), null);
});

test("silence, a noisy room or a click is not speech", () => {
  assert.equal(listen([0, 11]), null);
  assert.equal(listen([0.03, 11]), null);
  assert.equal(listen([0.002, 1], [0.3, 0.1], [0.002, 10]), null);
});

test("it does not wait for ever when nobody speaks", () => {
  const end = listen([0.002, 60]);
  assert.ok(end > 11.5 && end < 12.5, `ended at ${end}`);
});

test("speech is noticed in a noisy room, and from the first moment", () => {
  assert.ok(listen([0.02, 1], [0.15, 3], [0.02, 5]) < 6.5);
  assert.ok(listen([0.1, 0.5], [0.004, 0.1], [0.1, 2], [0.004, 5]) < 5);
});

test("a fan that starts does not keep the recording going for ever", () => {
  assert.ok(listen([0.002, 1], [0.1, 2], [0.02, 60]) < 30);
});

test("a recording becomes a 16-bit WAV file", () => {
  const view = new DataView(toWav([new Float32Array([0, 1]), new Float32Array([-1, 2])], 16_000));
  const text = (at, length) => String.fromCharCode(...new Uint8Array(view.buffer, at, length));
  assert.equal(text(0, 4) + text(8, 8) + text(36, 4), "RIFFWAVEfmt data");
  assert.equal(view.getUint32(24, true), 16_000);
  assert.equal(view.getUint32(40, true), 8);
  assert.deepEqual([44, 46, 48, 50].map((at) => view.getInt16(at, true)), [0, 32767, -32767, 32767]);
});

test("loudness", () => {
  assert.equal(loudness(new Float32Array([0.5, -0.5])), 0.5);
});

test("text is cut into sentences, but not inside numbers", () => {
  assert.deepEqual(sentences('It costs 3.5 rupees. "Really?" Yes!\n\nFirst item\nSecond\n---'), [
    "It costs 3.5 rupees.", '"Really?"', "Yes!", "First item", "Second",
  ]);
  assert.deepEqual(sentences("வணக்கம். नमस्ते। Hello"), ["வணக்கம்.", "नमस्ते।", "Hello"]);
});

function pretendVoice() {
  const said = [];
  globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  globalThis.navigator ??= { language: "en-IN" };
  window.speechSynthesis = {
    speaking: false,
    getVoices: () => [{ lang: "en-US", localService: false, name: "online" }, { lang: "en-US", localService: true, name: "local" }],
    speak: (utterance) => said.push(utterance),
    cancel: () => {},
  };
  return said;
}

test("a reply is read while it is being written, each sentence once", () => {
  const said = pretendVoice();
  const speaker = new Speaker(() => {});
  speaker.begin("reply");
  for (const text of ["Hel", "Hello.", "Hello. How", "Hello. How are you? I", "Hello. How are you? I am"]) speaker.follow(text);
  assert.deepEqual(said.map((u) => u.text), ["Hello.", "How are you?"]);
  speaker.follow("Hello. How are you? I am fine", { finished: true });
  assert.deepEqual(said.map((u) => u.text), ["Hello.", "How are you?", "I am fine"]);
  assert.ok(said.every((u) => u.voice.name === "local"));
});

test("after stop, the rest of the reply stays silent", () => {
  const said = pretendVoice();
  const speaker = new Speaker(() => {});
  speaker.begin("reply");
  speaker.follow("One. Two");
  speaker.stop();
  speaker.follow("One. Two. Three", { finished: true });
  assert.deepEqual(said.map((u) => u.text), ["One."]);
});
