// A tiny helper for building page elements.
// Text is always added as text, never as HTML, so nothing JARVIS writes can run as code.

export function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

/** The question that replaces a row before something is deleted for good. */
export function askToDelete(text, { onDelete, onKeep }) {
  const remove = element("button", { type: "button", className: "danger", textContent: "Delete" });
  remove.addEventListener("click", onDelete);
  const keep = element("button", { type: "button", className: "keep", textContent: "Keep" });
  keep.addEventListener("click", onKeep);
  return element("div", { className: "confirm" }, element("span", { textContent: text }), remove, keep);
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}
