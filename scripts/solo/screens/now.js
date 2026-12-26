// The current week: what's left of it, and changing that (an Adjustment). Earlier days are only
// there to read. The Check-in for next week is one button away.
import { changeNow, changed, discardNow, fromDay, giveReason, optionsFor, saveNow, undoNow } from "../adjust.js";
import { confirm, findAgain, openCheckin, render, run, toast } from "../app.js";
import { burn, dayCard, instructions } from "../day.js";
import { button, h, link, listed, note, pick, second, title } from "../dom.js";
import { optionsBox } from "../options.js";
import { S } from "../state.js";
import { term } from "../terms.js";
import { outputs } from "./done.js";

export default function now() {
  const { view } = S.now, left = view.days.filter((d) => d.open), earlier = view.days.filter((d) => !d.open);
  const empty = view.days.filter((d) => view.empty.includes(d.day)).map((d) => d.name);
  return [
    title(`Your ${view.levelName} week now`),
    checkinNote(view),
    h("p", null, `${view.dates}. `, left.length ? "Something came up? Open a day to move, swap or skip its Session."
      : "There's nothing left to change in this week."),
    S.now.note && !changed() ? h("p", { class: "ok", role: "status", id: "saved", tabindex: "-1" }, S.now.note) : null,
    changed() ? note("", h("p", null, h("b", null, "Your changes aren't saved yet.")), link("Go to Save", () => document.getElementById("discard").parentElement.firstElementChild.focus())) : null,
    burn(view, jump),
    view.lighter ? note("", h("p", null, h("b", null, "A lighter week. "), view.lighter)) : null,
    empty.length ? note("", h("p", null, h("b", null, `${listed(empty)} ${empty.length === 1 ? "is" : "are"} empty.`))) : null,
    view.warnings.length ? note("warn", h("p", null, h("b", null, `${view.warnings.length === 1 ? "One thing" : `${view.warnings.length} things`} to think about`)),
      h("ul", null, view.warnings.map((w) => h("li", null, w.text))),
      view.warnings.some((w) => w.error) ? null : h("p", null, "These are only warnings. You can keep the week as it is.")) : null,
    earlier.length ? h("details", { open: S.now.earlier, on: { toggle: (e) => { S.now.earlier = e.target.open; } } },
      h("summary", { id: "earlier" }, `Earlier days, to read (${earlier.length})`), h("ol", { class: "week" }, earlier.map(card))) : null,
    left.length ? h("ol", { class: "week" }, left.map(card)) : null,
    changed() ? changes(view) : left.length ? [h("h2", null, "Take the week with you"), outputs({ ...view, from: fromDay() }, S.now.said)] : null,
  ];
}

/** On the week's last day the Check-in comes first. Before that, the button at the top is enough. */
function checkinNote(view) {
  if (S.saved || !view.days[6].today) return null;
  return note("", h("p", null, h("b", null, "It's time for your weekly Check-in."), " Look back at this week, and get a plan for the next one."),
    button("Start the Check-in", openCheckin, { id: "to-checkin" }));
}

function card(d) {
  return dayCard({ ...d, name: d.today ? `${d.name}, today` : d.name, dateText: d.today ? "Today" : d.dateText }, {
    open: S.now.open === d.day, toggle: () => toggle(d.day), body: () => (d.open ? [instructions(d), actions(d)] : instructions(d)),
    warnings: S.now.view.warnings.filter((w) => w.days.includes(d.day)), extra: d.askIll ? illQuestion(d) : null,
  });
}

/** A day that became rest: being ill changes what the first day back should be. */
function illQuestion(d) {
  const say = (ill) => run(() => changeNow([], ill ? [...S.now.ill, d.day] : S.now.ill.filter((x) => x !== d.day)));
  const ill = S.now.ill.includes(d.day);
  return h("fieldset", { class: "ask" }, h("legend", null, h("b", null, `Were you ill on ${d.name}?`), " Then the first day back should be an easy one."),
    h("div", { class: "picks" }, pick(`ill-${d.day}`, "no", !ill, "No", () => say(false)), pick(`ill-${d.day}`, "yes", ill, "Yes", () => say(true))));
}

const boxOpen = (kind, day) => S.now.box?.kind === kind && S.now.box.day === day;

function actions(d) {
  const nothing = !d.row.workouts.length, focus = `#day-${d.day}`;
  const opener = (kind, text) => second(text, () => openBox(kind, d.day), { id: `${kind}-${d.day}`, "aria-expanded": String(boxOpen(kind, d.day)) });
  return [
    h("div", { class: "acts" },
      nothing ? null : opener("moves", "Move it to another day"),
      opener("swaps", nothing ? `Choose something for ${d.name}` : "Swap it"),
      d.swapTo ? second(`Do the Alternative: ${d.swapTo.title}`, () => change([d.swapTo.row], `${d.name} is now: ${d.swapTo.title}.`, focus), { id: `alt-${d.day}` }) : null,
      d.rest ? second("Make it a rest day", () => change([d.rest], `${d.name} is now a rest day.`, focus), { id: `rest-${d.day}` }) : null),
    d.swapTo ? h("p", { class: "quiet" }, "An ", term("alternative"), " is about as much effort, so nothing else has to move.") : null,
    boxOpen("moves", d.day) ? optionsBox({
      heading: `Move ${d.title} to`, text: "The two days change places, so nothing is lost.", options: S.now.box.options,
      choose: (o) => { S.now.open = o.day; change(o.rows, o.said, `#day-${o.day}`); },
      close: () => closeBox("moves", d.day), closeText: `Keep it on ${d.name}`,
    }) : null,
    boxOpen("swaps", d.day) ? optionsBox({
      heading: nothing ? "What would you like to do?" : `Instead of ${d.title}`, text: "Best fit first.", options: S.now.box.options,
      choose: (o) => change([o.row], `${d.name} is now: ${o.title}.`, focus),
      close: () => closeBox("swaps", d.day), closeText: `Keep ${d.title}`,
    }) : null,
  ];
}

/** What would be saved, and why. */
function changes(view) {
  const broken = view.warnings.some((w) => w.error);
  return h("section", { "aria-labelledby": "changes" },
    h("h2", { id: "changes" }, "Save your changes"),
    h("ul", { class: "changes" }, view.changes.map((c) => h("li", null, h("b", null, c.text),
      h("label", { for: `why-${c.day}` }, "Why? You can leave it empty."),
      h("input", { type: "text", id: `why-${c.day}`, value: S.now.reasons[c.day] || "", maxlength: 300, autocomplete: "off", on: { input: (e) => giveReason(c.day, e.target.value) } })))),
    S.days ? h("p", null, "You've already planned some of next week. It builds on this one, so it'll be planned again.") : null,
    broken ? h("p", null, "Something in the week can't be saved. The warnings above say what.") : null,
    h("div", { class: "nav" }, broken ? null : button("Save the changes", save, { id: "save" }), second("Undo them all", discard, { id: "discard" })));
}

function save() {
  toast();
  run(saveNow, "#saved").then(() => { if (!S.error) findAgain(); });
}

async function discard() {
  const sure = await confirm({ heading: "Undo all your changes?", body: [h("p", null, "The week goes back to how it was last saved.")], yes: "Undo them all", no: "Keep my changes" });
  if (sure) { toast(); run(discardNow, "#main h1"); }
}

function toggle(day) {
  toast();
  S.now.open = S.now.open === day ? null : day;
  S.now.box = null;
  render(`#day-${day}`);
}

function jump(day) {
  S.now.open = day;
  S.now.box = null;
  if (!S.now.view.days.find((d) => d.day === day).open) S.now.earlier = true;
  render();
  const el = document.getElementById(`day-${day}`);
  el.focus({ preventScroll: true });
  el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function openBox(kind, day) {
  toast();
  if (boxOpen(kind, day)) { closeBox(kind, day); return; }
  run(async () => { S.now.box = { kind, day, options: await optionsFor(kind, day) }; }, "#box-title");
}

function closeBox(kind, day) {
  S.now.box = null;
  render(`#${kind}-${day}`);
}

function change(rows, said, focus) {
  let added = 0;
  run(async () => { added = await changeNow(rows); }, focus).then(() => {
    if (!S.error) toast(`${said}${added ? ` This gives ${added === 1 ? "a warning" : `${added} warnings`}.` : ""}`, undo);
  });
}

function undo() {
  undoNow();
  toast("Changed back.");
  render(S.now.open ? `#day-${S.now.open}` : "#main h1");
}
