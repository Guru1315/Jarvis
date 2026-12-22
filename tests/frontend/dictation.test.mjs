import assert from "node:assert/strict";
import test from "node:test";

import { Dictation } from "../../frontend/js/dictation.js";

/** A pretend browser with a microphone and a server. Returns what the test can steer and see. */
function pretend({ permission = Promise.resolve(), answer = () => Response.json({ text: "Hello" }), prepare = () => new Response(null, { status: 204 }) } = {}) {
  const seen = { tracks: [], states: [], texts: [], problems: [], recorder: null };
  const getUserMedia = async () => {
    await permission;
    const track = { on: true, stop() { this.on = false; } };
    seen.tracks.push(track);
    return { getTracks: () => [track] };
  };
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { mediaDevices: { getUserMedia } } });
  globalThis.AudioContext = class {
    audioWorklet = { addModule: async () => {} };
    createMediaStreamSource = () => ({ connect() {} });
    close() {}
  };
  globalThis.AudioWorkletNode = class {
    port = {};
    constructor() { seen.recorder = this.port; }
  };
  globalThis.fetch = async (url, { signal }) => {
    signal.throwIfAborted();
    return url.endsWith("/prepare") ? prepare() : answer();
  };
  seen.dictation = new Dictation({
    state: (state) => seen.states.push(state),
    level: () => {},
    text: (text) => seen.texts.push(text),
    problem: (problem) => seen.problems.push(problem),
  });
  seen.microphoneOn = () => seen.tracks.some((track) => track.on);
  return seen;
}

const soon = () => new Promise((resolve) => setTimeout(resolve, 5));

test("press, speak, press: the text arrives and the microphone is off", async () => {
  const page = pretend();
  page.dictation.press();
  await soon();
  assert.equal(page.dictation.state, "listening");
  assert.ok(page.microphoneOn());
  page.recorder.onmessage({ data: new Float32Array(1024).fill(0.1) });
  page.dictation.press();
  assert.ok(!page.microphoneOn(), "off at once, before the server answers");
  await soon();
  assert.deepEqual(page.texts, ["Hello"]);
  assert.deepEqual(page.states, ["starting", "listening", "understanding", "off"]);
});

test("cancelling while the browser asks for permission leaves the microphone off", async () => {
  let allow;
  const page = pretend({ permission: new Promise((resolve) => (allow = resolve)) });
  page.dictation.press();
  page.dictation.cancel();
  allow();
  await soon();
  assert.equal(page.tracks.length, 1);
  assert.ok(!page.microphoneOn());
  assert.deepEqual(page.states, ["starting", "off"]);
});

test("a cancelled recording never reaches the message box", async () => {
  let reply;
  const page = pretend({ answer: () => new Promise((resolve) => (reply = resolve)) });
  page.dictation.press();
  await soon();
  page.dictation.press();
  await soon();
  page.dictation.cancel();
  reply(Response.json({ text: "Too late" }));
  await soon();
  assert.deepEqual(page.texts, []);
  assert.equal(page.dictation.state, "off");
});

test("a missing speech model is explained, and the microphone goes off", async () => {
  const error = { code: "speech_not_installed", message: "Not installed.", hint: "Install it." };
  const page = pretend({ prepare: () => Response.json({ error }, { status: 503 }) });
  page.dictation.press();
  await soon();
  assert.deepEqual(page.problems, [{ message: "Not installed.", hint: "Install it." }]);
  assert.ok(!page.microphoneOn());
  assert.equal(page.dictation.state, "off");
});

test("a refused permission and silence are explained", async () => {
  const refused = pretend({ permission: Promise.reject(new DOMException("", "NotAllowedError")) });
  refused.dictation.press();
  await soon();
  assert.match(refused.problems[0].message, /may not use the microphone/);

  const silent = pretend({ answer: () => Response.json({ text: "" }) });
  silent.dictation.press();
  await soon();
  silent.dictation.press();
  await soon();
  assert.match(silent.problems[0].message, /did not hear/);
  assert.deepEqual(silent.texts, []);
});
