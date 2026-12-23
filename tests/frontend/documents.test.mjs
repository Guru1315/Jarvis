import assert from "node:assert/strict";
import { test } from "node:test";

import { addDocument } from "../../frontend/js/api.js";
import { listPages } from "../../frontend/js/turns.js";

const source = (document, page) => ({ document, page, text: "" });

test("pages are listed once, by document", () => {
  assert.equal(listPages([source("a.pdf", 2)]), "a.pdf (page 2)");
  assert.equal(listPages([source("a.pdf", 2), source("a.pdf", 2), source("a.pdf", 5)]), "a.pdf (pages 2, 5)");
  assert.equal(listPages([source("a.pdf", 1), source("b.pdf", 3)]), "a.pdf (page 1) and b.pdf (page 3)");
});

test("a file name with any letters can be sent", async (t) => {
  let sent;
  t.mock.method(globalThis, "fetch", async (path, options) => {
    // The browser refuses headers with letters outside Latin-1, and so does this.
    sent = { path, name: new Headers(options.headers).get("x-file-name"), body: options.body };
    return Response.json({ id: 1 }, { status: 201 });
  });
  const file = { name: "விடுப்பு & leave 100%.pdf" };
  assert.deepEqual(await addDocument(file), { id: 1 });
  assert.equal(decodeURIComponent(sent.name), file.name);
  assert.equal(sent.path, "/api/documents");
  assert.equal(sent.body, file);
});
