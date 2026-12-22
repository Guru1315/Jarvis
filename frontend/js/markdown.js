// Turns the Markdown that models write into page elements.
//
// parseMarkdown() makes a plain description of the text, which is easy to test.
// renderMarkdown() turns that description into real elements. It handles the parts of
// Markdown that models actually use, and shows anything else as ordinary text.

import { element } from "./dom.js";

const FENCE = /^\s*```\s*([\w+#.-]*)/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*)$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?/;
const ITEM = /^(\s*)([-*+•]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

export function parseMarkdown(text) {
  return parseBlocks(text.replace(/\r\n?/g, "\n").replace(/\t/g, "    ").split("\n"));
}

function startsBlock(lines, index) {
  const line = lines[index];
  return FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) ||
    ITEM.test(line) || startsTable(lines, index);
}

function startsTable(lines, index) {
  const divider = lines[index + 1];
  return lines[index].includes("|") && divider?.includes("|") && TABLE_DIVIDER.test(divider);
}

function parseBlocks(lines) {
  const blocks = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    let match;
    if (!line.trim()) {
      index++;
    } else if ((match = line.match(FENCE))) {
      const code = [];
      const indent = line.search(/\S/);
      // A missing end mark is normal while the reply is still being written.
      for (index++; index < lines.length && !/^\s*```\s*$/.test(lines[index]); index++) {
        code.push(removeIndent(lines[index], indent));
      }
      index++;
      blocks.push({ type: "code", language: match[1], text: code.join("\n") });
    } else if ((match = line.match(HEADING))) {
      blocks.push({ type: "heading", level: match[1].length, inline: parseInline(match[2].replace(/\s+#+\s*$/, "")) });
      index++;
    } else if (RULE.test(line)) {
      blocks.push({ type: "rule" });
      index++;
    } else if (QUOTE.test(line)) {
      const quoted = [];
      for (; index < lines.length && QUOTE.test(lines[index]); index++) quoted.push(lines[index].replace(QUOTE, ""));
      blocks.push({ type: "quote", blocks: parseBlocks(quoted) });
    } else if (startsTable(lines, index)) {
      const head = parseRow(lines[index]);
      const rows = [];
      for (index += 2; index < lines.length && lines[index].includes("|"); index++) rows.push(parseRow(lines[index]));
      blocks.push({ type: "table", head, rows });
    } else if (ITEM.test(line)) {
      const list = parseList(lines, index);
      blocks.push(list.block);
      index = list.next;
    } else {
      const paragraph = [line.trim()];
      for (index++; index < lines.length && lines[index].trim() && !startsBlock(lines, index); index++) {
        paragraph.push(lines[index].trim());
      }
      blocks.push({ type: "paragraph", inline: parseInline(paragraph.join("\n")) });
    }
  }
  return blocks;
}

function parseList(lines, index) {
  const [, space, marker] = lines[index].match(ITEM);
  const indent = space.length;
  const ordered = /\d/.test(marker);
  const items = [];
  while (index < lines.length) {
    const match = lines[index].match(ITEM);
    if (!match || match[1].length > indent + 1 || /\d/.test(match[2]) !== ordered || RULE.test(lines[index])) break;
    // Everything indented below an item belongs to it, including lists inside lists.
    const body = [match[3]];
    for (index++; index < lines.length; index++) {
      const line = lines[index];
      if (!line.trim()) {
        const next = lines.slice(index).find((later) => later.trim());
        if (next === undefined || next.search(/\S/) <= indent) break;
        body.push("");
      } else if (line.search(/\S/) > indent) {
        body.push(removeIndent(line, indent + 2));
      } else {
        break;
      }
    }
    items.push(parseBlocks(body));
    // Models often leave blank lines between items. The list continues after them.
    let ahead = index;
    while (ahead < lines.length && !lines[ahead].trim()) ahead++;
    if (ahead < lines.length && lines[ahead].match(ITEM)?.[1].length === indent) index = ahead;
  }
  return { block: { type: "list", ordered, start: ordered ? parseInt(marker, 10) : 1, items }, next: index };
}

const removeIndent = (line, count) => line.slice(Math.min(count, Math.max(line.search(/\S/), 0)));

const parseRow = (line) =>
  line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => parseInline(cell.trim()));

const INLINE = new RegExp(
  [
    /(`+)(.+?)\1(?!`)/, //                              `code`
    /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/, //        [text](https://...)
    /\*\*(?=\S)(.+?)(?<=\S)\*\*/, //                    **bold**
    /(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=\S)\*(?![\w*])/, // *italic*
  ].map((part) => part.source).join("|"),
  "s",
);

export function parseInline(text) {
  const parts = [];
  while (text) {
    const match = text.match(INLINE);
    if (!match) {
      parts.push({ type: "text", text });
      break;
    }
    if (match.index) parts.push({ type: "text", text: text.slice(0, match.index) });
    const [whole, , code, label, url, bold, italic] = match;
    if (code !== undefined) parts.push({ type: "code", text: code });
    else if (url !== undefined) parts.push({ type: "link", url, inline: [{ type: "text", text: label }] });
    else if (bold !== undefined) parts.push({ type: "strong", inline: parseInline(bold) });
    else parts.push({ type: "em", inline: parseInline(italic) });
    text = text.slice(match.index + whole.length);
  }
  return parts;
}

export function renderMarkdown(text) {
  return parseMarkdown(text).map(renderBlock);
}

function renderBlock(block) {
  switch (block.type) {
    case "code": return renderCode(block);
    // The page already has an h1 and h2s, so headings in a reply start at h3.
    case "heading": return element(block.level <= 2 ? "h3" : "h4", {}, ...renderInline(block.inline));
    case "rule": return element("hr");
    case "quote": return element("blockquote", {}, ...block.blocks.map(renderBlock));
    case "table": return renderTable(block);
    case "list": {
      const items = block.items.map((item) => element("li", {}, ...renderItem(item)));
      return element(block.ordered ? "ol" : "ul", block.ordered ? { start: block.start } : {}, ...items);
    }
    default: return element("p", {}, ...renderInline(block.inline));
  }
}

/** A short list item holds its text directly, without a paragraph around it. */
function renderItem([first, ...rest]) {
  if (first?.type !== "paragraph") return [first, ...rest].filter(Boolean).map(renderBlock);
  return [...renderInline(first.inline), ...rest.map(renderBlock)];
}

function renderInline(parts) {
  return parts.flatMap((part) => {
    switch (part.type) {
      case "code": return element("code", { textContent: part.text });
      case "strong": return element("strong", {}, ...renderInline(part.inline));
      case "em": return element("em", {}, ...renderInline(part.inline));
      case "link":
        return element("a", { href: part.url, target: "_blank", rel: "noopener noreferrer" }, ...renderInline(part.inline));
      default:
        return part.text.split("\n").flatMap((line, index) => (index ? [element("br"), line] : [line]));
    }
  });
}

function renderCode({ language, text }) {
  const copy = element("button", { type: "button", className: "text-button", textContent: "Copy" });
  copy.dataset.copy = text;
  return element(
    "div", { className: "code" },
    element("header", {}, element("span", { textContent: language || "code" }), copy),
    element("pre", {}, element("code", { textContent: text })),
  );
}

function renderTable({ head, rows }) {
  const cells = (tag, row) => element("tr", {}, ...row.map((cell) => element(tag, {}, ...renderInline(cell))));
  return element(
    "div", { className: "table" },
    element("table", {}, element("thead", {}, cells("th", head)), element("tbody", {}, ...rows.map((row) => cells("td", row)))),
  );
}
