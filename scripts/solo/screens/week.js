// Screen 3: the week. A day opens to show what to do, and to swap or move its Session.
import { go, render, run, toast } from "../app.js";
import { ask } from "../api.js";
import { burn, dayCard, instructions } from "../day.js";
import { button, h, hidden, link, listed, note, second, title } from "../dom.js";
import { optionsBox } from "../options.js";
import { S, changeWeek, request } from "../state.js";

export default function week() {
  const view = S.saved || S.view;
  const names = (days) => view.days.filter((d) => days.includes(d.day)).map((d) => d.name);
  const around = S.saved ? [] : view.days.filter((d) => S.away.includes(d.day) && d.look === "rest");
  return [
    title(`Your ${view.levelName} week`),
    h("p", null, `${view.dates}. Taller means longer. Open a day to see what to do${S.saved ? "" : ", or to change it"}.`),
    burn(view, jump),
    around.length ? note("", h("p", null, h("b", null, "Planned around the days you can't train")), h("ul", null, around.map((d) => h("li", null, d.reason)))) : null,
    view.empty.length ? note("", h("p", null, h("b", null, `${listed(names(view.empty))} ${view.empty.length === 1 ? "is" : "are"} empty.`),
      " Slow Burn has nothing that fits there."), S.saved ? null : link(`Choose something for ${names(view.empty)[0]}`, () => openSwap(view.empty[0]))) : null,
    warningsNote(view),
    S.saved || !S.gaps.length ? null : note("", h("p", null, h("b", null, "Not covered this week")), h("ul", null, S.gaps.map((g) => h("li", null, g)))),
    S.saved || !S.notes ? null : h("details", null, h("summary", null, "Your profile's own notes"),
      h("p", { class: "quiet" }, "Slow Burn can't follow these by itself. Check that the week fits them."), h("p", { class: "own-words" }, S.notes)),
    h("ol", { class: "week" }, view.days.map((d) => dayCard(d, {
      open: S.open === d.day, toggle: () => toggle(d.day), body: () => dayBody(d),
      warnings: view.warnings.filter((w) => w.days.includes(d.day)),
    }))),
    h("div", { class: "nav" }, S.saved ? button("Print or send it", () => go("done"))
      : [button("I'm happy with this week", () => go("done")), second("Back to this week's choices", () => go("plan"))]),
  ];
}

function warningsNote({ warnings: ws }) {
  return ws.length ? note("warn", h("p", null, h("b", null, `${ws.length === 1 ? "One thing" : `${ws.length} things`} to think about`)),
    h("ul", null, ws.map((w) => h("li", null, w.text))), h("p", null, "These are only warnings. You can keep the week as it is.")) : null;
}

const boxOpen = (kind, day, exercise) => S.box?.kind === kind && S.box.day === day && S.box.exercise === exercise;

function toggle(day) {
  toast();
  S.open = S.open === day ? null : day;
  S.box = null;
  render(`#day-${day}`);
}

function jump(day) {
  S.open = day;
  S.box = null;
  render();
  const el = document.getElementById(`day-${day}`);
  el.focus({ preventScroll: true });
  el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function dayBody(d) {
  if (S.saved) return instructions(d);
  const empty = d.look === "gap";
  return [
    instructions(d, (part, exercise) => exerciseSwap(d, part, exercise)),
    h("div", { class: "acts" },
      second(empty ? `Choose something for ${d.name}` : `Swap ${d.name}'s Session`, () => openSwap(d.day), { id: `swap-${d.day}`, "aria-expanded": String(boxOpen("swap", d.day)) }),
      empty || d.look === "rest" ? null : second("Move it to another day", () => openMove(d.day), { id: `move-${d.day}`, "aria-expanded": String(boxOpen("move", d.day)) })),
    boxOpen("swap", d.day) ? optionsBox({
      heading: empty ? "What would you like to do?" : `Instead of ${d.title}`, text: "Best fit first.", options: S.box.options,
      choose: (o) => change([o.row], `${d.name} is now: ${o.title}.`, `#day-${d.day}`),
      close: () => closeBox(`#swap-${d.day}`), closeText: empty ? "Leave it empty for now" : `Keep ${d.title}`,
    }) : null,
    boxOpen("move", d.day) ? optionsBox({
      heading: `Move ${d.title} to`, text: "The two days change places, so nothing is lost.", options: S.box.options,
      choose: (o) => { S.open = o.day; change(o.rows, o.said, `#day-${o.day}`); },
      close: () => closeBox(`#move-${d.day}`), closeText: `Keep it on ${d.name}`,
    }) : null,
  ];
}

/** The Swap button of one exercise, and its list when it's open. */
function exerciseSwap(d, part, exercise) {
  const id = `swap-${d.day}-${exercise.id}`, isOpen = boxOpen("exercise", d.day, exercise.id);
  return [
    link(["Swap", hidden(` ${exercise.name}`)], () => openBox("exercise", `#${id}`, d.day, exercise.id), { id, "aria-expanded": String(isOpen) }),
    isOpen ? optionsBox({
      heading: `Instead of ${exercise.name}`,
      text: part.mobility ? "Other gentle exercises you have what you need for:" : `These are also ${exercise.pattern} exercises (${exercise.about}), and you have what they need:`,
      options: S.box.options.filter((o) => o.same), more: S.box.options.filter((o) => !o.same),
      choose: (o) => change([o.row], `${exercise.name} is now: ${o.title}.`, `#day-${d.day}`),
      close: () => closeBox(`#${id}`), closeText: `Keep ${exercise.name}`,
    }) : null,
  ];
}

const openSwap = (day) => openBox("swap", `#swap-${day}`, day);
const openMove = (day) => openBox("move", `#move-${day}`, day);

function openBox(kind, opener, day, exercise) {
  toast();
  if (boxOpen(kind, day, exercise)) { closeBox(opener); return; }
  run(async () => {
    const { options } = await ask(kind === "move" ? "/api/moves" : "/api/swaps", request({ day, ...(exercise ? { exercise } : {}) }));
    S.open = day;
    S.box = { kind, day, exercise, options };
  }, "#box-title");
}

function closeBox(focus) {
  S.box = null;
  render(focus);
}

function change(rows, said, focus) {
  let added = 0;
  run(async () => { added = await changeWeek(rows); }, focus).then(() => {
    if (!S.error) toast(`${said}${added ? ` This gives ${added === 1 ? "a warning" : `${added} warnings`}.` : ""}`, undo);
  });
}

function undo() {
  Object.assign(S, S.undo, { undo: null, box: null });
  toast("Changed back.");
  render(S.open ? `#day-${S.open}` : "#main h1");
}
