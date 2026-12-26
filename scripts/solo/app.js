// The page: which screen shows, and what happens around a change. Each screen is a module in
// screens/ whose default export builds its elements from the state.
import { button, h, link } from "./dom.js";
import { S, drawn, findRides, keep, open } from "./state.js";
import connect from "./screens/connect.js";
import done from "./screens/done.js";
import last from "./screens/last.js";
import now from "./screens/now.js";
import plan from "./screens/plan.js";
import setup from "./screens/setup.js";
import week from "./screens/week.js";

// `step`: its name in the steps at the top. `ready`: whether it can be opened now.
const SCREENS = {
  setup: { build: setup, ready: () => true },
  connect: { build: connect, ready: () => true },
  now: { build: now, ready: () => Boolean(S.now) },
  last: { build: last, step: "Last week", ready: () => !S.opened.problem && !S.saved && Boolean(S.opened.last) },
  plan: { build: plan, step: "This week", ready: () => !S.opened.problem && !S.saved },
  week: { build: week, step: "Your week", ready: () => Boolean(S.saved) || (!S.opened.problem && drawn()) },
  done: { build: done, step: "Done", ready: () => Boolean(S.saved) || (!S.opened.problem && drawn()) },
};
const main = document.getElementById("main"), toastBar = document.getElementById("toast");
let busy = false;

const canChange = () => Boolean(S.now?.view.days.some((d) => d.open));
/** Where the Check-in starts: Setup without a profile, else its first screen that's ready, or a saved week's last one. */
const checkin = () => (S.saved ? "done" : S.opened.problem ? "setup" : Object.keys(SCREENS).find((s) => SCREENS[s].step && SCREENS[s].ready()));
/** The screen to start on: the current week while something in it can still change. */
const first = () => (canChange() ? "now" : checkin());
const current = () => {
  const name = location.hash.slice(1);
  return Object.hasOwn(SCREENS, name) && SCREENS[name].ready() ? name : first();
};

/** Build the screen again. Focus stays where it was, or goes to the element `focus` finds. */
export function render(focus) {
  keep();
  const at = document.activeElement, id = at?.id, caret = at?.matches?.("textarea, input[type=text]") ? [at.selectionStart, at.selectionEnd] : null;
  // A profile the Check-in can't read may still open in Setup.
  const name = S.opened ? current() : ["#setup", "#connect"].includes(location.hash) ? location.hash.slice(1) : null;
  const apart = ["setup", "connect"].includes(name);  // not about a week
  if (name && name !== "now" && !apart) left = name;
  main.setAttribute("aria-busy", String(busy));
  main.replaceChildren(...[errorNote(), name && SCREENS[name].build()].flat(Infinity).filter(Boolean));
  document.getElementById("weeks").replaceChildren(...(name && S.now && !apart ? weeks(name) : []));
  document.getElementById("steps").replaceChildren(...(name && SCREENS[name].step ? steps(name) : []));
  const el = focus ? document.querySelector(focus) : id && document.getElementById(id);
  if (!el) return;
  el.focus({ preventScroll: !focus });
  if (caret && !focus) el.setSelectionRange(...caret);
}

/** The current week and the Check-in, both always one step away. */
function weeks(name) {
  const tab = (id, text, here, act) => h("button", { type: "button", id, "aria-current": here ? "page" : null, on: { click: act } }, text);
  const next = !S.saved ? "Check-in for next week" : S.saved.week === S.now.view.week ? "Your Check-in" : "Next week's plan";
  return [tab("tab-now", "Current week", name === "now", () => go("now")),
    tab("tab-checkin", next, name !== "now", openCheckin)];
}

let left = null;  // the Check-in's screen when the person went to the current week
export function openCheckin() {
  go(left && SCREENS[left].ready() ? left : checkin());
}

function steps(name) {
  const shown = Object.entries(SCREENS).filter(([, s]) => s.step && (s !== SCREENS.last || S.opened.last));
  const at = shown.findIndex(([n]) => n === name);
  return shown.map(([n, s], i) => h("li", null, h("button", {
    type: "button", class: i < at ? "past" : null, "aria-current": i === at ? "step" : null,
    disabled: i !== at && !s.ready(), on: { click: () => go(n) },
  }, `${i + 1}. ${s.step}`)));
}

function errorNote() {
  if (!S.error) return null;
  const again = ["exists", "changed", "passed"].includes(S.error.code) || !S.opened;
  return h("div", { class: "note bad", id: "error", role: "alert", tabindex: "-1" },
    h("p", null, h("b", null, S.error.message)),
    ["changed", "passed"].includes(S.error.code) ? h("p", null, location.hash === "#now" ? "Nothing was saved. Read the week again, and make your changes once more."
      : "Nothing was saved. Read it again to go on: your answers are kept.") : null,
    again ? link(S.error.code === "exists" ? "Open the saved week" : "Read it again", () => start()) : null,
    S.error.code === "profile" ? link("Open your profile", () => go("setup")) : null);
}

/** Go to a screen, at its top. */
export function go(name) {
  if (location.hash === `#${name}`) show();
  else location.hash = name;
}

function show() {
  toast();
  S.error = null;
  render("#main h1");
  scrollTo(0, 0);
}

/** Do something that asks the server, once at a time. What goes wrong is shown at the top. */
export async function run(act, focus) {
  if (busy) return;
  busy = true;
  S.error = null;
  main.setAttribute("aria-busy", "true");
  try {
    await act();
  } catch (e) {
    S.error = e;
  }
  busy = false;
  render(S.error ? "#error" : typeof focus === "function" ? focus() : focus);
}

/** A line at the bottom of the page, with a way to take the change back. */
export function toast(text, undo) {
  toastBar.replaceChildren(...(text ? [h("span", null, text), undo ? link("Undo", undo) : ""] : []));
}

/** A question that needs a yes. Resolves to whether they said so. */
export function confirm({ heading, body, yes, no }) {
  const dialog = document.getElementById("dialog");
  return new Promise((answer) => {
    dialog.replaceChildren(h("h2", { id: "dialog-title" }, heading), ...body,
      h("div", { class: "nav" }, button(no, () => dialog.close(), { autofocus: true }),
        button(yes, () => dialog.close("yes"), { class: "btn second" })));
    dialog.returnValue = "";
    dialog.addEventListener("close", () => answer(dialog.returnValue === "yes"), { once: true });
    dialog.showModal();
  });
}

/** After reading everything again: last week's rides too. */
export function findAgain() {
  findRides().then(() => render(), (e) => { S.error = e; render(); });
}

async function start() {
  await run(async () => {
    await open();
    history.replaceState(null, "", `#${current()}`);
    findAgain();
  }, "#main h1");
}

addEventListener("hashchange", show);
start();
