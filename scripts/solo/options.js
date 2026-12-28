// A list to choose from: what could replace a Session or an exercise, or where a Session could go.
import { h, link } from "./dom.js";

const row = (o, choose) => h("li", null, h("button", { type: "button", class: "opt", on: { click: () => choose(o) } },
  h("b", null, o.title), h("span", { class: "s" }, [o.summary, o.note].filter(Boolean).join(". ").replace("..", ".")),
  o.warnings.map((w) => h("span", { class: "w" }, `Would give a warning: ${w}`))));

/** `options` as the server gives them. Those in `more` are behind "Show other kinds", and
 *  `after` is what comes below the list. */
export function optionsBox({ heading, text, options, more = [], after, choose, close, closeText }) {
  return h("div", { class: "box", on: { keydown: (e) => { if (e.key === "Escape") close(); } } },
    h("h3", { tabindex: "-1", id: "box-title" }, heading), h("p", null, text),
    h("ul", { class: "opts" }, options.map((o) => row(o, choose))),
    more.length ? h("details", null, h("summary", null, "Show other kinds of exercise"), h("ul", { class: "opts" }, more.map((o) => row(o, choose)))) : null,
    after,
    link(closeText, close));
}
