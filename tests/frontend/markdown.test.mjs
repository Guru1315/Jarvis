import assert from "node:assert/strict";
import test from "node:test";

import { parseInline, parseMarkdown } from "../../frontend/js/markdown.js";

const types = (text) => parseMarkdown(text).map((block) => block.type);
const plain = (inline) => inline.map((part) => part.text ?? plain(part.inline)).join("");

test("paragraphs keep single line breaks", () => {
  const blocks = parseMarkdown("One\ntwo\n\nThree");
  assert.deepEqual(blocks.map((block) => plain(block.inline)), ["One\ntwo", "Three"]);
});

test("inline styles", () => {
  assert.deepEqual(parseInline("a **b** *c* `d`"), [
    { type: "text", text: "a " },
    { type: "strong", inline: [{ type: "text", text: "b" }] },
    { type: "text", text: " " },
    { type: "em", inline: [{ type: "text", text: "c" }] },
    { type: "text", text: " " },
    { type: "code", text: "d" },
  ]);
});

test("stars and underscores in sums, code and names stay as they are", () => {
  for (const text of ["2 * 3 * 4", "5*6*7", "snake_case_name", "**unfinished", "a ** b"]) {
    assert.deepEqual(parseInline(text), [{ type: "text", text }]);
  }
  assert.deepEqual(parseInline("`**kwargs`"), [{ type: "code", text: "**kwargs" }]);
});

test("only web addresses become links", () => {
  assert.equal(parseInline("[site](https://example.com)")[0].url, "https://example.com");
  for (const url of ["javascript:alert(1)", "data:text/html,x", "file:///C:/secret"]) {
    assert.deepEqual(parseInline(`[click](${url})`).map((part) => part.type), ["text"]);
  }
});

test("HTML is ordinary text", () => {
  const text = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
  assert.deepEqual(parseMarkdown(text), [{ type: "paragraph", inline: [{ type: "text", text }] }]);
});

test("code blocks, also while they are still being written", () => {
  const code = { type: "code", language: "python", text: "def f():\n    return 1  # **not bold**" };
  const text = "```python\ndef f():\n    return 1  # **not bold**";
  assert.deepEqual(parseMarkdown(text), [code]);
  assert.deepEqual(parseMarkdown(`${text}\n\`\`\`\nDone`)[0], code);
  assert.deepEqual(types(`Here:\n${text}\n\`\`\`\nDone`), ["paragraph", "code", "paragraph"]);
});

test("numbered list with blank lines and nested bullets is one list", () => {
  const [list, ...rest] = parseMarkdown("1. **Plan**:\n   - a\n   - b\n\n2. Do\n\n3. Check\n\nEnd");
  assert.equal(list.ordered, true);
  assert.equal(list.items.length, 3);
  assert.deepEqual(list.items[0].map((block) => block.type), ["paragraph", "list"]);
  assert.equal(list.items[0][1].items.length, 2);
  assert.deepEqual(rest.map((block) => block.type), ["paragraph"]);
});

test("a list keeps its numbers when something interrupts it", () => {
  const blocks = parseMarkdown("1. One\n\n```\ncode\n```\n\n2. Two");
  assert.deepEqual(blocks.map((block) => block.type), ["list", "code", "list"]);
  assert.equal(blocks[2].start, 2);
});

test("headings, rules, quotes and tables", () => {
  assert.deepEqual(types("# Title\n\n---\n> quoted\n\n| a | b |\n|---|:-:|\n| 1 | 2 |"), ["heading", "rule", "quote", "table"]);
  const [table] = parseMarkdown("| a | b |\n|---|---|\n| **1** | 2 |");
  assert.equal(plain(table.rows[0][0]), "1");
  assert.deepEqual(types("this | that"), ["paragraph"]);
});

test("any half-written reply can be shown", () => {
  const text = "## Hi\n1. **a** `b`\n   - c\n\n| x | y |\n|--|--|\n| 1 | 2 |\n```js\nlet a;\n```\n> q\n[l](https://e.com) *z*";
  for (let length = 0; length <= text.length; length++) parseMarkdown(text.slice(0, length));
});

test("a long line of odd characters does not freeze the page", () => {
  const started = performance.now();
  for (const piece of ["*", "`", "**a", "|", "[", "- ", "> ", "* *"]) parseMarkdown(piece.repeat(3000));
  assert.ok(performance.now() - started < 1500);
});
