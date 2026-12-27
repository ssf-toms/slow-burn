// Building the page. Everything shown goes in as text, never as HTML: names, notes and reasons
// come from files, and intervals.icu.

/** An element. `props`: `on` holds event handlers, `style` CSS properties, the rest are attributes
 *  (null and false leave one out). `kids` are elements, strings, or lists of them. */
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (name === "on") for (const [event, act] of Object.entries(value)) el.addEventListener(event, act);
    else if (name === "style") for (const [key, v] of Object.entries(value)) el.style.setProperty(key, v);
    else if (value !== null && value !== undefined && value !== false) el.setAttribute(name, value === true ? "" : value);
  }
  add(el, kids);
  return el;
}

function add(el, kids) {
  for (const kid of kids) {
    if (Array.isArray(kid)) add(el, kid);
    else if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  }
}

/** "a, b and c". */
export const listed = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`);

export const button = (text, act, props) => h("button", { type: "button", class: "btn", ...props, on: { click: act } }, text);
export const second = (text, act, props) => button(text, act, { class: "btn second", ...props });
export const link = (text, act, props) => button(text, act, { class: "link", ...props });
export const hidden = (text) => h("span", { class: "vh" }, text);
export const note = (kind, ...kids) => h("div", { class: `note ${kind}` }, ...kids);
export const title = (text) => h("h1", { tabindex: "-1" }, text);

/** One choice that looks like a button. `props` can make it a checkbox. */
export function pick(name, value, chosen, label, act, props) {
  return h("label", { class: "pick" },
    h("input", { type: "radio", name, id: `${name}-${value}`, value, checked: chosen, ...props, on: { change: act } }),
    h("span", null, label));
}
