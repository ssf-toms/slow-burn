// Screen 2: the days that are out, and how hard the week should be.
import { go, render, run } from "../app.js";
import { ask } from "../api.js";
import { button, h, listed, note, pick, second, title } from "../dom.js";
import { S, changedDays, drawWeek, drawn, level, request } from "../state.js";
import { term } from "../terms.js";

const DAYS = [["Mon", "Monday"], ["Tue", "Tuesday"], ["Wed", "Wednesday"], ["Thu", "Thursday"], ["Fri", "Friday"], ["Sat", "Saturday"], ["Sun", "Sunday"]];

function choose(change) {
  Object.assign(S, change);
  render();
}

/** Being ill changes what's recommended, so ask again. */
function recommend(change) {
  Object.assign(S, change);
  render();
  ask("/api/choices", request()).then((got) => { S.choices = got; render(); }, (e) => { S.error = e; render(); });
}

export default function plan() {
  const c = S.choices, first = !S.opened.last;
  const out = DAYS.filter(([d]) => S.away.includes(d)).map(([, name]) => name);
  const redo = S.days && !drawn() ? changedDays() : 0;
  return [
    title("What does this week look like?"),
    h("p", null, `${S.opened.target.dates}.`),
    first ? h("p", null, "This is your first week with Slow Burn. Answer two questions and you get a plan you can still change.") : null,
    c.weeksWithout ? away(c) : null,
    c.changed.length ? note("", h("p", null, h("b", null, "Your profile changed")), h("ul", null, c.changed.map((t) => h("li", null, t)))) : null,
    c.unclear.map(startAt),
    h("fieldset", null, h("legend", null, h("h2", null, "Any days you can't train?")),
      h("p", null, "Tap the days that are out: work, travel, family. Your plan is built around them."),
      h("div", { class: "days7" }, DAYS.map(([d, name], i) => {
        const isOut = S.away.includes(d);
        return pick("away", d, isOut, [d, h("small", null, isOut ? "Out" : dayNumber(i))],
          () => choose({ away: isOut ? S.away.filter((x) => x !== d) : [...S.away, d] }), { type: "checkbox", "aria-label": `${name}, can't train` });
      }))),
    h("p", { role: "status" }, out.length ? `Not available: ${listed(out)}.` : "You can train any day."),
    h("fieldset", null, h("legend", null, h("h2", null, "Are you just back from being ill?")),
      h("p", null, "If you are, your first training day is an easy one."),
      h("div", { class: "picks" }, pick("ill", "no", !S.ill, "No", () => recommend({ ill: false })), pick("ill", "yes", S.ill, "Yes", () => recommend({ ill: true })))),
    h("fieldset", null, h("legend", null, h("h2", null, "How hard should the week be?")),
      h("p", null, "This is your ", term("level"), ". The easier days in it are called ", term("recovery"), "."),
      note(c.loadWarning ? "warn" : "", h("p", null, h("b", null, `We suggest a ${name(c.recommended)} week.`), ` ${c.why}`),
        c.loadWarning ? h("p", null, "This is a ", term("load"), ". The choice is yours.") : null),
      h("div", { class: "levels" }, c.levels.map((l) => h("label", { class: "level" },
        h("input", { type: "radio", name: "level", id: `level-${l.id}`, value: l.id, checked: level() === l.id, on: { change: () => choose({ level: l.id }) } }),
        h("span", null, h("b", null, l.name), l.id === c.recommended ? h("span", { class: "tag" }, "Recommended") : null, h("br"), l.text))))),
    h("p", { role: "status" }, level() !== c.recommended ? `${name(level())} it is. We'll note that you chose it over the suggested ${name(c.recommended)} week.` : ""),
    redo ? note("warn", h("p", null, h("b", null, "You've changed something, so your week will be planned again."),
      ` That replaces the changes you made to ${redo === 1 ? "one day" : `${redo} days`}.`)) : null,
    h("div", { class: "nav" }, button(drawn() ? "Back to your week" : "Plan my week", next),
      first ? null : second("Back to last week", () => go("last"))),
  ];
}

const name = (id) => S.choices.levels.find((l) => l.id === id).name;

function dayNumber(i) {
  const [y, m, d] = S.opened.target.start.split("-").map(Number);
  return String(new Date(y, m - 1, d + i).getDate());
}

/** It has been a while since the last plan. */
function away(c) {
  const n = c.weeksWithout;
  return h("div", null,
    h("h2", null, "Welcome back"),
    h("p", null, `Your last plan was for ${c.lastDates}, so ${n === 1 ? "one week" : `${n} weeks`} went by without one.`),
    c.ladders ? h("fieldset", null, h("legend", null, h("b", null, "Where should the hard Sessions pick up?"), " They come in small ", term("ladder", "steps"), "."),
      h("div", { class: "picks" },
        pick("ladders", "keep", S.ladders === "keep", "Where I left off", () => choose({ ladders: "keep" })),
        pick("ladders", "drop", S.ladders === "drop", "One step easier", () => choose({ ladders: "drop" })))) : null);
}

/** The saved weeks don't say which step this sport is on. */
function startAt(sport) {
  return h("fieldset", null, h("legend", null, h("h2", null, `Where should your hard ${sport}s start?`)),
    h("p", null, `You've had hard ${sport}s before, but your saved weeks don't say which `, term("ladder"), " you're on now. If you're not sure, choose the easier one."),
    h("div", { class: "picks" }, [["new", "Step 1, the easiest"], ["some", "Step 2"], ["experienced", "Step 3"]].map(([k, text]) =>
      pick(`start-${sport}`, k, S.start[sport] === k, text, () => choose({ start: { ...S.start, [sport]: k } })))));
}

function next() {
  if (drawn()) { go("week"); return; }
  run(drawWeek).then(() => { if (!S.error) go("week"); });
}
