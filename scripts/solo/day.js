// One day of a week, as the server's day_view describes it (scripts/solo_week.py): its
// instructions, and the week drawn as bars.
import { h, hidden, note } from "./dom.js";
import { term } from "./terms.js";

const SHORT = { quality: "Hard", test: "Test", endurance: "Easy", strength: "Strength", mobility: "Mobility", walk: "Walk", rest: "Rest", other: "Other", gap: "Empty" };
const heat = (percent) => `var(--${percent <= 61 ? "sage" : percent <= 76 ? "saffron" : "ember"})`;

/** What to do on a day. `tools` adds the buttons that change its Exercises (exercises.js). */
export function instructions(d, tools) {
  const parts = () => d.parts.map((p) => PARTS[p.type](p, tools));
  if (d.look === "gap" && !d.session) return [h("p", null, "Nothing is planned for this day.")];  // a week that was started partway
  if (d.look === "gap") return [h("p", null, d.gap || "This day has a Session in your usual week, but nothing is chosen for it."), h("p", null, "It stays empty until you choose something. Slow Burn never makes a workout up: it only picks from the ", term("bank"), "."), parts()];
  if (d.look === "rest") return d.parts.length ? [h("p", null, "This is a rest day, but it still has these exercises. You can leave them out."), parts()]
    : [h("p", null, "Nothing to do. Rest is part of the plan.")];
  return [
    d.ladder ? h("p", null, "This is a ", term("quality"), " Session: ", term(d.ladder.name), ", ", term("ladder", `step ${d.ladder.step}`), ` of ${d.ladder.of}.`) : null,
    d.look === "endurance" ? h("p", null, "This is an ", term("endurance"), " Session.") : null,
    d.place ? h("p", null, "Place: ", h("b", null, d.place)) : null,
    d.gap ? h("p", null, d.gap) : null,
    parts(),
    d.alternative ? h("p", null, term("alternative"), ` on the day: ${d.alternative}.`) : null,
  ];
}

const PARTS = {
  text: (p) => h("p", null, p.text),
  heading: (p) => h("h3", null, p.text),
  list: (p) => h("ul", null, p.items.map((i) => h("li", null, i))),
  ride: (p) => [
    h("div", { class: "shape", "aria-hidden": "true" }, p.groups.flatMap((g) => Array(g.times).fill(g.steps).flat())
      .map((s) => h("i", { style: { flex: String(s.minutes), height: `${Math.min(100, s.percent / 1.2)}%`, background: heat(s.percent) } }))),
    h("ul", { class: "stepsl" }, p.groups.map((g) => h("li", null, h("b", null, g.name),
      h("ul", null, g.steps.map((s) => h("li", null, `${s.length} ${s.effort} (${s.target})`)))))),
    h("p", null, term("watts", "What do the watts mean?")),
  ],
  exercises: (p, tools) => [
    p.title ? h("h3", null, p.title) : null,
    p.field === "addon" ? h("p", null, `${p.rounds} rounds of this `, term("addon"), ".")
      : p.mobility ? h("p", null, `Do ${p.rounds} `, term("rounds"), ", slowly. ", term("mobility"), " should never hurt.")
        : h("p", null, `Do ${p.rounds} `, term("rounds"), " of these exercises. Pick a weight that leaves you able to do two or three more."),
    h("ol", { class: "exercises" }, p.exercises.map((m) => {
      const [act, ...below] = tools?.exercise(p, m) || [];
      return h("li", null, h("div", { class: "ex" }, h("div", null, h("b", null, m.name), `, ${m.amount}`, h("br"), m.cue), act), below);
    })),
    tools?.block(p),
  ],
};

/** The week as a row of fires: taller means longer. */
export function burn(view, jump) {
  return h("div", { class: "burn" }, view.days.map((d) => {
    const warned = view.warnings.some((w) => w.days.includes(d.day));
    return h("button", {
      type: "button", class: `k-${d.look}`, on: { click: () => jump(d.day) },
      "aria-label": `${d.name}: ${SHORT[d.look]}${d.minutes ? `, ${d.minutes} minutes` : ""}${warned ? ", has a warning" : ""}`,
    }, warned ? h("span", { class: "flag" }, "!") : null,
    h("span", { class: "bar", style: { height: `${d.look === "gap" ? 38 : Math.min(65, (d.minutes / 90) * 60)}%` } }),
    h("span", { class: "lab" }, d.day), h("span", { class: "k" }, SHORT[d.look]), h("span", { class: "m" }, d.minutes ? `${d.minutes} min` : ""));
  }));
}

/** Everything to think about in the week, or nothing. */
export function warningsNote({ warnings: ws }) {
  return ws.length ? note("warn", h("p", null, h("b", null, `${ws.length === 1 ? "One thing" : `${ws.length} things`} to think about`)),
    h("ul", null, ws.map((w) => h("li", null, w.text))),
    ws.some((w) => w.error) ? null : h("p", null, "These are only warnings. You can keep the week as it is.")) : null;
}

/** A day that opens. `body` is what shows inside when it's open, `extra` what always shows. */
export function dayCard(d, { open, toggle, warnings, body, extra }) {
  return h("li", { class: `day k-${d.look}` },
    h("button", { type: "button", class: "dayhead", id: `day-${d.day}`, "aria-expanded": String(open), on: { click: toggle } },
      h("span", { class: "d" }, d.day, h("small", null, d.dateText)),
      h("span", { class: "t" }, d.title, h("span", { class: "s" }, d.summary)),
      h("span", { class: "open" }, open ? "Close" : "Open", hidden(` ${d.name}`))),
    d.reason ? h("p", { class: "why" }, h("b", null, "Why: "), d.reason) : null,
    warnings.map((w) => h("p", { class: "daywarn" }, h("b", null, w.error ? "Can't be saved: " : "Warning: "), w.text)),
    extra,
    open ? h("div", { class: "body" }, body()) : null);
}
