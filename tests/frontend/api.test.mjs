import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, listConversations, readEvents, streamChat } from "../../frontend/js/api.js";

async function collect(events) {
  const found = [];
  for await (const event of events) found.push(event);
  return found;
}

const sse = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
const START = sse("start", { conversation_id: "1" });
const TOKEN = sse("token", { text: "வணக்கம் 😊" });
const DONE = sse("done", { reply: "வணக்கம் 😊" });

/** Replace fetch with prepared answers: [status, body text]. Bodies arrive in tiny pieces. */
function pretendServer(t, ...answers) {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (path, options) => {
    calls.push(JSON.parse(options.body));
    const [status, body] = answers.shift();
    const bytes = new TextEncoder().encode(body);
    const stream = new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += 5) controller.enqueue(bytes.slice(i, i + 5));
        controller.close();
      },
    });
    return new Response(stream, { status });
  });
  return calls;
}

test("events are read however the text is cut up", async () => {
  const text = START + ": keep-alive comment\n\n" + TOKEN + DONE;
  for (const size of [1, 7, 1000]) {
    async function* pieces() {
      for (let i = 0; i < text.length; i += size) yield text.slice(i, i + size);
    }
    const events = await collect(readEvents(pieces()));
    assert.deepEqual(events.map((event) => event.name), ["start", "token", "done"]);
    assert.equal(events[1].data.text, "வணக்கம் 😊");
  }
});

test("letters split between network packets survive", async (t) => {
  const calls = pretendServer(t, [200, START + TOKEN + DONE]);
  const events = await collect(streamChat({ message: "Hi" }));
  assert.equal(events[1].data.text, "வணக்கம் 😊");
  assert.deepEqual(calls, [{ message: "Hi" }]);
});

test("an error event is reported with its hint", async (t) => {
  pretendServer(t, [200, START + sse("error", { code: "ollama_failed", message: "Broke", hint: "Again" })]);
  await assert.rejects(collect(streamChat({})), (error) => error instanceof ApiError && error.code === "ollama_failed" && error.hint === "Again");
});

test("an HTTP error is reported with its hint", async (t) => {
  pretendServer(t, [503, JSON.stringify({ error: { code: "ollama_unavailable", message: "Down", hint: "Start it" } })]);
  await assert.rejects(collect(streamChat({})), { code: "ollama_unavailable", hint: "Start it" });
});

test("a reply that ends without 'done' is a lost connection", async (t) => {
  pretendServer(t, [200, START + TOKEN]);
  await assert.rejects(collect(streamChat({})), { code: "connection_lost" });
});

test("a server that is off is explained", async (t) => {
  t.mock.method(globalThis, "fetch", async () => { throw new TypeError("Failed to fetch"); });
  await assert.rejects(collect(streamChat({})), { code: "server_offline" });
});

test("a busy conversation is tried again", async (t) => {
  const busy = [409, JSON.stringify({ error: { code: "conversation_busy", message: "Busy" } })];
  const calls = pretendServer(t, busy, busy, [200, START + DONE]);
  assert.equal((await collect(streamChat({}))).length, 2);
  assert.equal(calls.length, 3);
});

test("a search may contain any character", async (t) => {
  const paths = [];
  t.mock.method(globalThis, "fetch", async (path) => {
    paths.push(path);
    return new Response("[]");
  });
  await listConversations();
  await listConversations("50% off & tea");
  assert.equal(paths[0], "/api/conversations");
  assert.equal(new URL(paths[1], "http://jarvis").searchParams.get("search"), "50% off & tea");
});
