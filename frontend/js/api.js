// All contact with the JARVIS server goes through this file.

const BUSY_RETRIES = 12;
const BUSY_WAIT_MS = 250;
const STATUS_TIMEOUT_MS = 25_000;

export class ApiError extends Error {
  constructor({ code, message, hint = null }) {
    super(message);
    this.code = code;
    this.hint = hint;
  }
}

const LOCAL = ["127.0.0.1", "localhost", "[::1]"];
const isLocal = () => LOCAL.includes(globalThis.location?.hostname ?? "localhost");

const serverOffline = () =>
  new ApiError({
    code: "server_offline",
    message: "The JARVIS server is not answering.",
    hint: isLocal()
      ? "Start it with the JARVIS icon, or with: .venv\\Scripts\\python -m backend"
      : "Is your computer on and awake, with JARVIS running? Is Tailscale connected on this device?",
  });

let loginNeeded = () => {};

/** The function is called whenever JARVIS wants to know the password. */
export function onLoginNeeded(callback) {
  loginNeeded = callback;
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (options.signal?.aborted && error.name === "AbortError") throw error;
    throw serverOffline();
  }
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  if (body?.error?.code === "login_needed") loginNeeded();
  throw new ApiError(
    body?.error ?? { code: `http_${response.status}`, message: "JARVIS sent an unexpected answer." },
  );
}

const withJson = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export async function signIn(password) {
  await request("/api/login", withJson("POST", { password }));
}

export async function listDevices() {
  return (await request("/api/devices")).json();
}

export async function signOut(id) {
  await request(`/api/devices/${id}`, { method: "DELETE" });
}

/** The latest conversations, or those that contain every word of the search. */
export async function listConversations(search = "") {
  const query = search ? `?${new URLSearchParams({ search })}` : "";
  return (await request(`/api/conversations${query}`)).json();
}

export async function getConversation(id) {
  return (await request(`/api/conversations/${encodeURIComponent(id)}`)).json();
}

export async function deleteConversation(id) {
  await request(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function listMemories() {
  return (await request("/api/memories")).json();
}

export async function addMemory(text) {
  return (await request("/api/memories", withJson("POST", { text }))).json();
}

export async function deleteMemory(id) {
  await request(`/api/memories/${id}`, { method: "DELETE" });
}

export async function listDocuments() {
  return (await request("/api/documents")).json();
}

/** Add a PDF. The server keeps its text and not the file. */
export async function addDocument(file) {
  // A header can only hold simple letters, so the name is encoded.
  const headers = { "Content-Type": "application/pdf", "X-File-Name": encodeURIComponent(file.name) };
  return (await request("/api/documents", { method: "POST", headers, body: file })).json();
}

export async function deleteDocument(id) {
  await request(`/api/documents/${id}`, { method: "DELETE" });
}

/** Which actions are set up, and what you approved. */
export async function listActions() {
  return (await request("/api/actions")).json();
}

/** Carry out a draft with exactly these fields. "again" repeats one that may have been sent. */
export async function approveAction(id, fields, again = false) {
  return (await request(`/api/actions/${id}/approve`, withJson("POST", { fields, again }))).json();
}

export async function editAction(id, fields) {
  return (await request(`/api/actions/${id}`, withJson("PUT", { fields }))).json();
}

export async function discardAction(id) {
  return (await request(`/api/actions/${id}/discard`, { method: "POST" })).json();
}

export async function getPreferences() {
  return (await request("/api/preferences")).json();
}

export async function savePreferences(preferences) {
  return (await request("/api/preferences", withJson("PUT", preferences))).json();
}

/** Load the speech model, so that it is ready when you have finished speaking. */
export async function prepareSpeech(signal) {
  await request("/api/speech/prepare", { method: "POST", signal });
}

/** Turn a WAV recording into text. */
export async function transcribe(recording, signal) {
  const options = { method: "POST", headers: { "Content-Type": "audio/wav" }, body: recording, signal };
  return (await (await request("/api/speech", options)).json()).text;
}

/** The state of Ollama and the model. "Not ready" is a normal answer here, not an error. */
export async function getStatus() {
  try {
    const response = await fetch("/health/ollama", { signal: AbortSignal.timeout(STATUS_TIMEOUT_MS) });
    const body = await response.json();
    if (!body.error) return body;
    if (body.error.code === "login_needed") loginNeeded();
    return { status: body.error.code, ...body.error };
  } catch {
    const { message, hint } = serverOffline();
    return { status: "server_offline", message, hint };
  }
}

/** Send a message and yield {name, data} for each piece of the reply as it arrives. */
export async function* streamChat(body, signal) {
  const response = await openStream(body, signal);
  let finished = false;
  for await (const event of readEvents(readText(response.body))) {
    if (event.name === "error") throw new ApiError(event.data);
    finished ||= event.name === "done";
    yield event;
  }
  if (!finished) {
    throw new ApiError({
      code: "connection_lost",
      message: "The connection to JARVIS broke during the reply.",
      hint: "Check that the server is still running, then try again.",
    });
  }
}

async function openStream(body, signal) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await request("/api/chat/stream", { ...withJson("POST", body), signal });
    } catch (error) {
      // Just after Stop, the server needs a moment to wind down the old reply.
      if (error.code !== "conversation_busy" || attempt > BUSY_RETRIES) throw error;
      await new Promise((resolve) => setTimeout(resolve, BUSY_WAIT_MS));
      signal?.throwIfAborted();
    }
  }
}

async function* readText(stream) {
  const reader = stream.getReader();
  const decoder = new TextDecoder(); // Handles letters that are split across two chunks.
  try {
    for (;;) {
      let result;
      try {
        result = await reader.read();
      } catch (error) {
        if (error.name === "AbortError") throw error;
        return; // The connection dropped. streamChat notices the missing "done".
      }
      if (result.done) return;
      yield decoder.decode(result.value, { stream: true });
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

/** Split Server-Sent Events text into {name, data}. One event ends at each blank line. */
export async function* readEvents(chunks) {
  let buffer = "";
  for await (const chunk of chunks) {
    buffer += chunk;
    let end;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let name = "message";
      const data = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) yield { name, data: JSON.parse(data.join("\n")) };
    }
  }
}
