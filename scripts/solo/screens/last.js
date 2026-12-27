// Screen 1: how last week went.
import { go, render, run } from "../app.js";
import { button, h, hidden, link, listed, note, pick, title } from "../dom.js";
import { S, reviewed } from "../state.js";
import { term } from "../terms.js";

const MARKS = { done: "Done", partly: "Partly", missed: "Missed", swapped: "Swapped" };
const CUTS = [[0, "None"], [1, "One"], [2, "Two"], [3, "Three or more"]];
const EFFORTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
const WHAT = { effort: " (effort)", sport: " (what you did instead)", mark: "" };

/** Keep an answer, and ask what it means. */
function answer(day, change) {
  S.done[day] = { ...S.done[day], ...change };
  render();
  reviewed().then(() => render(), (e) => { S.error = e; render(); });
}

export default function last() {
  const week = S.opened.last;
  if (week.reviewed) {
    return [
      title("Last week is done"),
      h("p", null, `You've already looked back at ${week.dates}, so there's nothing to fill in.`),
      h("div", { class: "nav" }, button("Continue to this week", () => go("plan"))),
    ];
  }
  const missing = S.review.unanswered;
  return [
    title(week.weeksWithout ? "How did your last planned week go?" : "How did last week go?"),
    h("p", null, `${week.dates}. This is your weekly Check-in: look back at last week, then get a plan for the next one.`),
    h("p", null, "Each day had one ", term("session"), ". Tap what happened. Missing one is normal and needs no catching up."),
    week.over ? null : note("", h("p", null, h("b", null, "This week isn't over yet."), " It's best to do your Check-in on Sunday or Monday: what you leave out now can't be filled in on this page later.")),
    ridesNote(),
    h("ol", { class: "log" }, week.days.map(dayRow)),
    numbers(),
    h("h2", null, h("label", { for: "feel" }, "How did it feel overall?")),
    h("p", null, "Anything worth remembering: tired legs, bad sleep, a great ride. You can leave it empty."),
    h("textarea", { id: "feel", rows: 3, maxlength: 4000, on: { input: (e) => { S.feel = e.target.value; } } }, S.feel),
    S.skip && missing.length ? h("div", { class: "note warn", id: "skip", tabindex: "-1" },
      h("p", null, h("b", null, `Still to answer: ${listed(missing.map((m) => name(m.day) + WHAT[m.what]))}.`),
        " You can go on without them. Hard Sessions you leave out stay at the same step."),
      link(`Go to ${name(missing[0].day)}`, () => focusDay(missing[0]))) : null,
    h("div", { class: "nav" }, button(S.skip && missing.length ? "Continue without them" : "Continue to this week", next)),
  ];
}

const name = (day) => S.opened.last.days.find((d) => d.day === day).name;

function next() {
  let ready = false;
  run(async () => {
    const warned = S.skip;
    await reviewed();
    ready = warned || !S.review.unanswered.length;
    S.skip = true;
  }, () => "#skip").then(() => { if (ready && !S.error) go("plan"); });
}

function focusDay({ day, what }) {
  const el = document.getElementById({ mark: `mark-${day}-done`, effort: `effort-${day}-1`, sport: `sport-${day}` }[what]);
  el.focus({ preventScroll: true });
  el.closest("li").scrollIntoView({ block: "center" });
}

function ridesNote() {
  if (!S.opened.connected || !S.rides) return null;
  if (S.rides.looking) return h("p", { class: "quiet", role: "status" }, "Looking for your rides on intervals.icu…");
  if (S.rides.error) {
    return note("warn", h("p", null, h("b", null, "Your rides couldn't be filled in."), " Say yourself what you did, and carry on as usual."),
      h("p", { class: "quiet" }, S.rides.error));
  }
  return h("p", { class: "quiet" }, "Rides are filled in from ", term("icu"), ". Change them if they're wrong.");
}

function dayRow(d) {
  const a = S.done[d.day] || {}, ride = S.rides?.days[d.day]?.text;
  const about = [d.summary, ride, d.toCome ? "Still to come" : ""].filter(Boolean).join(". ");
  const heading = [h("b", null, d.ladder ? term(d.ladder.name, d.title) : d.title), about ? [h("br"), h("span", { class: "quiet" }, about)] : null];
  return h("li", { class: `k-${d.look}` },
    h("div", { class: "d" }, d.name.slice(0, 3), hidden(d.name.slice(3)), h("i")),
    d.marks.length ? h("div", null,
      h("fieldset", null, h("legend", null, heading),
        h("div", { class: "picks" }, d.marks.map((m) => pick(`mark-${d.day}`, m, a.mark === m, MARKS[m], () => answer(d.day, { mark: m }))))),
      a.mark === "swapped" ? swappedFor(d, a) : null,
      d.quality && a.mark === "done" ? effort(d, a) : null,
      d.quality && (a.mark === "partly" || (a.mark === "done" && a.effort)) ? cut(d, a) : null,
      h("p", { role: "status" }, S.review.messages[d.day] || "")) : h("div", null, heading));
}

function swappedFor(d, a) {
  return [
    h("label", { class: "block", for: `sport-${d.day}` }, "What did you do instead?"),
    h("select", { id: `sport-${d.day}`, on: { change: (e) => answer(d.day, { sport: e.target.value || null }) } },
      [["", "Choose one"], ...d.swapTo].map(([value, text]) => h("option", { value, selected: (a.sport || "") === value }, text))),
    h("p", { class: "quiet" }, "Something else, like a walk? Choose Missed, and mention it at the end."),
  ];
}

function effort(d, a) {
  return h("fieldset", null,
    h("legend", null, h("b", null, "How hard did it feel?"), " ", h("span", { class: "quiet" }, "1 is very easy, 10 is all you had. It decides what comes next.")),
    h("div", { class: "effort" }, EFFORTS.map((n) => pick(`effort-${d.day}`, n, a.effort === n, n, () => answer(d.day, { effort: n })))),
    h("div", { class: "ends quiet", "aria-hidden": "true" }, h("span", null, "Very easy"), h("span", null, "All you had")));
}

function cut(d, a) {
  const chosen = a.cut ?? (a.mark === "done" ? 0 : null);
  return h("fieldset", null,
    h("legend", null, h("b", null, "How many of the hard blocks did you cut short?")),
    h("div", { class: "picks" }, CUTS.map(([n, text]) => pick(`cut-${d.day}`, n, chosen === n, text, () => answer(d.day, { cut: n })))));
}

/** Only after a test the person chose to do. */
function numbers() {
  const field = (key, label, hint) => [
    h("label", { class: "block", for: key }, label),
    h("input", { type: "text", id: key, value: S[key], placeholder: hint, autocomplete: "off",
      on: { input: (e) => { S[key] = e.target.value; }, change: () => run(reviewed) } }),
  ];
  if (!S.review.tested.length) return null;
  return [
    h("h2", null, "Did you get a new number?"),
    h("p", null, "If the test gave you one, put it here and your profile is updated. Leaving it empty is fine."),
    S.review.tested.includes("ride") ? field("ftp", "New FTP, in watts", "230") : null,
    S.review.tested.includes("run") ? field("pace", "New threshold pace, in minutes per km", "4:50") : null,
  ];
}
