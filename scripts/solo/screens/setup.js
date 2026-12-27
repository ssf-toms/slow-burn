// Setup: make or change the Athlete Profile. The rules are the server's (scripts/solo_setup.py):
// each change is sent there, and it says what to ask, what can go on a day and what doesn't fit.
import { confirm, go, render, run } from "../app.js";
import { ask } from "../api.js";
import { button, h, hidden, link, note, pick, second, title } from "../dom.js";
import { S, keep } from "../state.js";
import { term } from "../terms.js";

const DAYS = [["Mon", "Monday"], ["Tue", "Tuesday"], ["Wed", "Wednesday"], ["Thu", "Thursday"], ["Fri", "Friday"], ["Sat", "Saturday"], ["Sun", "Sunday"]];
const LEVELS = [["light", "Light"], ["normal", "Normal"], ["push", "Push"]];
const TIERS = [["", "No"], ["occasional", "Now and then"], ["secondary", "Once or twice a week"], ["primary", "This matters most"]];

// `got` is what the server said at the start, `form` the answers, `view` what they mean.
const fresh = () => ({ got: null, form: null, view: null, starter: null, dirty: false, failed: false, saved: null, first: false, open: false, place: "" });
let F = fresh(), loading = false, asked = 0;

addEventListener("beforeunload", (e) => { if (F.dirty) e.preventDefault(); });

export default function setup() {
  if (!F.got) {
    if (!loading && !F.failed) setTimeout(load);
    return [title("Your profile"), F.failed ? link("Try again", () => { F = fresh(); render(); }) : h("p", null, "Opening…")];
  }
  return F.saved ? saved() : F.form ? form() : starters();
}

/** Read the profile, or put a starter in the form. */
function load(starter) {
  return run(async () => {
    loading = true;
    try {
      const got = await ask("/api/setup", starter ? { starter } : {});
      F = { ...fresh(), got, form: got.form, view: got.view, starter: starter || null, dirty: Boolean(starter), first: !got.exists };
    } catch (e) {
      F.failed = !F.got;
      throw e;
    } finally { loading = false; }
  }, "#main h1");
}

// ── choosing a starter ──
function starters() {
  return [
    title(F.got.exists ? "Start again from a ready-made week" : "Let's get to know you"),
    F.got.exists ? h("p", null, "Your numbers, your notes and the exercises you avoid stay. What you do, where, and your usual weeks are replaced. Nothing changes until you save.")
      : h("p", null, "Slow Burn plans your week around what you like to do, what you have and the days you can train. Start with whatever is closest to you. You can change all of it next."),
    h("ul", { class: "starters" }, F.got.starters.map((s) => h("li", null,
      h("button", { type: "button", class: "opt", id: `starter-${s.id}`, on: { click: () => load(s.id) } }, h("b", null, s.name), h("span", { class: "s" }, s.text))))),
    F.got.exists ? h("div", { class: "nav" }, second("Keep my profile", () => { F = fresh(); render(); }))
      : h("p", { class: "quiet" }, `Your profile is kept on this computer only, in ${F.got.folder}.`),
  ];
}

async function startAgain() {
  const sure = await confirm({
    heading: "Start again from a ready-made week?", yes: "Choose one", no: "Keep what I have",
    body: [h("p", null, "It replaces what you do, where you train and your usual weeks. Your numbers and notes stay. Your profile isn't changed until you save.")],
  });
  if (!sure) return;
  Object.assign(F, { form: null, view: null, dirty: false });
  render("#main h1");
}

// ── the form ──
/** Change an answer, and ask what that means. Only the newest question's answer counts. */
async function change(act) {
  act(F.form);
  F.dirty = true;
  const mine = ++asked;
  render();
  try {
    const got = await ask("/api/setup/check", { form: F.form });
    if (mine !== asked) return;
    Object.assign(F, { form: got.form, view: got.view });
  } catch (e) {
    if (mine !== asked) return;
    S.error = e;
  }
  render();
}

/** Something typed: kept at once, and looked at when the person moves on. */
function typed(act) {
  act(F.form);
  F.dirty = true;
  asked += 1;  // an answer on its way is about older text
}

const errors = (field) => F.view.errors.filter((e) => e.field === field)
  .map((e) => h("p", { class: e.fatal ? "daywarn field bad" : "daywarn field" }, e.text));

function field(name, label, text, props) {
  if (!F.view.shown[name]) return null;
  const said = errors(name);
  return h("div", { class: "question" }, h("label", { class: "block", for: `f-${name}` }, label), h("p", { id: `h-${name}` }, text),
    h("input", { type: "text", id: `f-${name}`, value: F.form[name], "aria-describedby": `h-${name}`, autocomplete: "off", ...props,
      on: { input: (e) => typed((f) => { f[name] = e.target.value; }), change: () => change(() => {}) } }), said);
}

const question = (heading, text, ...kids) => h("fieldset", null, h("legend", null, h("h2", null, heading)), text ? h("p", null, text) : null, kids);
const without = (list, item) => list.filter((x) => x !== item);

function form() {
  const { form: f, view: v } = F, old = F.got.exists;
  const stale = S.error?.code === "profile-changed";
  return [
    title(old ? "Your profile" : "Make it yours"),
    stale ? note("bad", h("p", null, "Open it again to see what's in it now. What you changed here is dropped."), link("Open the profile as it is now", () => { F = fresh(); S.error = null; render(); })) : null,
    h("p", null, old ? "Change what's different. Everything else in your profile stays as it is." : "Go through this once. It doesn't have to be perfect: you can come back whenever something changes."),
    old ? link("Start again from a ready-made week", startAgain) : null,
    activities(f), own(f), places(f), v.exercises.length && v.shown.avoid ? avoid(f, v) : null, days(f, v), you(f, v), weeks(f, v),
    h("h2", null, "Anything else to remember?"),
    h("label", { class: "block", for: "f-notes" }, "Your notes"),
    h("p", { id: "h-notes" }, "Goals, injuries, things you prefer. You see them next to each new plan. Slow Burn can't act on them by itself."),
    h("textarea", { id: "f-notes", rows: "5", "aria-describedby": "h-notes", on: { input: (e) => typed((x) => { x.notes = e.target.value; }), change: () => change(() => {}) } }, f.notes),
    lastLook(v),
    h("div", { class: "nav" }, button("Save my profile", save, { id: "save-profile" }),
      old ? null : second("Choose another start", () => { Object.assign(F, { form: null, view: null, dirty: false }); render("#main h1"); })),
  ];
}

function activities(f) {
  return question("What do you want to do?", "What matters most gets the most days. More than one thing can matter most.",
    F.got.activities.map((a) => h("fieldset", { class: "question" }, h("legend", null, h("b", null, a.name)),
      h("div", { class: "picks" }, TIERS.map(([t, name]) => pick(`tier-${a.id}`, t || "none", (f.tiers[a.id] || "") === t, name,
        () => change((x) => { if (t) x.tiers[a.id] = t; else delete x.tiers[a.id]; })))))),
    errors("tiers"));
}

function own(f) {
  return question("Anything else you do regularly?", "A class, a team sport, a video you follow. Once it's here, you can give it a day in your usual weeks below.",
    f.other.map((o, i) => h("div", { class: "box", role: "group", "aria-label": o.name || "New activity" },
      h("label", { class: "block", for: `other-name-${i}` }, "What is it called?"),
      h("input", { type: "text", id: `other-name-${i}`, value: o.name, maxlength: "80", on: { input: (e) => typed((x) => { x.other[i].name = e.target.value; }), change: () => change(() => {}) } }),
      h("label", { class: "block", for: `other-min-${i}` }, "How many minutes?"),
      h("input", { type: "text", class: "short", inputmode: "numeric", id: `other-min-${i}`, value: o.minutes, on: { input: (e) => typed((x) => { x.other[i].minutes = e.target.value; }), change: () => change(() => {}) } }),
      h("div", { class: "picks" }, [["training", "It's training"], ["recovery", "It helps me recover"]].map(([k, name]) =>
        pick(`other-kind-${i}`, k, o.counts_as === k, name, () => change((x) => { x.other[i].counts_as = k; })))),
      link(["Take it out", hidden(` (${o.name || "new activity"})`)], () => change((x) => { x.other.splice(i, 1); })))),
    errors("other"),
    second("Add an activity", () => {
      F.form.other.push({ id: null, name: "", minutes: "45", counts_as: "training" });
      F.dirty = true;
      asked += 1;
      render(`#other-name-${F.form.other.length - 1}`);
    }));
}

function places(f) {
  const add = () => {
    const name = F.place.trim();
    if (!name) return;
    F.place = "";
    change((x) => { x.places.push({ name, tags: ["bodyweight"] }); });
  };
  return question("Where do you train, and what's there?", "Workouts are only planned where you have what they need. The first place is your usual one.",
    f.places.map((p, i) => h("fieldset", { class: "box" }, h("legend", { class: "vh" }, `Equipment at ${p.name}`),
      h("h3", null, p.name, i ? null : h("span", { class: "tag" }, "Your usual place")),
      h("div", { class: "picks" }, F.got.equipment.map((t) => pick(`equipment-${i}`, t.id, p.tags.includes(t.id), t.name,
        () => change((x) => { const q = x.places[i]; q.tags = q.tags.includes(t.id) ? without(q.tags, t.id) : [...q.tags, t.id]; }), { type: "checkbox" }))),
      h("div", { class: "acts" },
        i ? link("Make this my usual place", () => change((x) => { x.places.unshift(...x.places.splice(i, 1)); })) : null,
        f.places.length > 1 ? link(["Take this place out", hidden(` (${p.name})`)], () => change((x) => { x.places.splice(i, 1); })) : null))),
    errors("places"),
    h("label", { class: "block", for: "new-place" }, "Another place, such as a gym"),
    h("div", { class: "acts" }, h("input", { type: "text", id: "new-place", value: F.place, maxlength: "40",
      on: { input: (e) => { F.place = e.target.value; }, keydown: (e) => { if (e.key === "Enter") add(); } } }), second("Add this place", add)));
}

function avoid(f, v) {
  const n = f.avoid.length;
  return h("div", null, h("h2", null, "Any exercise you can't or don't want to do?"),
    h("p", null, n ? `${n === 1 ? "One exercise" : `${n} exercises`} will never be planned.` : "Leave this if there's none. An exercise you tick is never planned."),
    errors("avoid"),
    h("details", { open: F.open, on: { toggle: (e) => { F.open = e.target.open; } } }, h("summary", { id: "avoid-list" }, "Show the exercises"),
      v.exercises.map((g) => h("fieldset", null, h("legend", null, h("b", null, g.name[0].toUpperCase() + g.name.slice(1)), `: ${g.text}`),
        h("div", { class: "picks" }, g.exercises.map((m) => pick("avoid", m.id, f.avoid.includes(m.id), m.name,
          () => change((x) => { x.avoid = x.avoid.includes(m.id) ? without(x.avoid, m.id) : [...x.avoid, m.id]; }), { type: "checkbox" })))))));
}

const options = (list, chosen) => list.map((o) => h("option", { value: o.value, selected: o.value === chosen }, o.label));

function days(f, v) {
  return question("How many days can you train?", ["In your hardest week, a ", term("level", "Push"), " week. A Normal week has one day fewer, and a Light week two. The rest are ", term("recovery"), "."],
    h("div", { class: "picks" }, ["3", "4", "5", "6"].map((n) => pick("days", n, f.days === n, `${n} days`, () => change((x) => { x.days = n; })))),
    h("h3", { class: "gap-above" }, "Is any day always the same?"),
    h("p", null, "A rest day you never give up, or the evening you're at the gym."),
    h("div", { class: "rows" }, DAYS.map(([d, name]) => h("div", null, h("label", { for: `fixed-${d}` }, name),
      h("select", { id: `fixed-${d}`, on: { change: (e) => { const to = e.target.value; change((x) => { if (to) x.fixed[d] = to; else delete x.fixed[d]; }); } } },
        h("option", { value: "", selected: !f.fixed[d] }, "Nothing fixed"), options(v.fixed, f.fixed[d]))))),
    errors("fixed"));
}

function you(f, v) {
  const s = v.shown, any = ["experience", "easy_run_pace", "threshold_run_pace", "ftp", "lthr", "max_hr", "pairings", "alternatives"].some((k) => s[k]);
  if (!any) return null;
  return h("div", null, h("h2", null, "A little about you"),
    s.experience ? question1("How used are you to hard riding or running?", "Hard days come in small steps. This is where they start.",
      [["new", "It's new to me"], ["some", "I've done some"], ["experienced", "I do it regularly"]].map(([k, name]) => pick("experience", k, f.experience === k, name, () => change((x) => { x.experience = k; })))) : null,
    field("easy_run_pace", "Your easy running pace", "Minutes per km when you can still chat, like 6:00–6:30. A rough guess is fine."),
    field("threshold_run_pace", "Your fast running pace (optional)", "The pace you could race for about an hour, like 4:50. A rough guess is fine."),
    field("ftp", "Your FTP (optional)", "The watts you could hold on a bike for about an hour. A rough guess is fine, and it can stay as it is for as long as you like.", { inputmode: "numeric", class: "short" }),
    field("lthr", "Your threshold heart rate (optional)", "Your heart rate, in beats per minute, when you ride hard but steady. A rough guess is fine.", { inputmode: "numeric", class: "short" }),
    field("max_hr", "Your highest heart rate (optional)", "In beats per minute. A rough guess is fine.", { inputmode: "numeric", class: "short" }),
    s.pairings ? question1("Would you do two short things on one day?", "Tick what you'd put together. Leave them empty to keep to one thing a day.",
      v.pairings.map((p) => pick("pairings", p.value, f.pairings.includes(p.value), p.label, () => change((x) => { x.pairings = x.pairings.includes(p.value) ? without(x.pairings, p.value) : [...x.pairings, p.value]; }), { type: "checkbox" }))) : null,
    s.alternatives ? question1("Would you like a second choice on easy days?", ["Each easy day then names an ", term("alternative"), " in another sport."],
      [["on", "Yes"], ["off", "No"]].map(([k, name]) => pick("alternatives", k, f.alternatives === k, name, () => change((x) => { x.alternatives = k; })))) : null);
}

const question1 = (heading, text, picks) => h("fieldset", { class: "question" }, h("legend", null, h("b", null, heading)), h("p", null, text), h("div", { class: "picks" }, picks));

function weeks(f, v) {
  return h("div", null, h("h2", null, "Your usual weeks"),
    h("p", null, "Each new plan starts from one of these three weeks. Choose what goes on each day. When you change an answer above, the days that no longer match are marked here for you to change."),
    LEVELS.map(([level, name]) => {
      const here = v.problems.filter((p) => p.level === level), whole = here.filter((p) => !p.day);
      return h("section", { class: "usual", "aria-labelledby": `week-${level}` }, h("h3", { id: `week-${level}` }, `${name} week`),
        whole.length ? note("warn", h("ul", null, whole.map((p) => h("li", null, p.text)))) : null,
        h("div", { class: "rows" }, DAYS.map(([d, day]) => {
          const wrong = here.filter((p) => p.day === d), id = `cell-${level}-${d}`;
          return h("div", { class: wrong.length ? "off" : null }, h("label", { for: id }, day, hidden(`, ${name} week`)),
            h("select", { id, "aria-describedby": wrong.length ? `${id}-why` : null, on: { change: (e) => { const to = e.target.value; change((x) => { x.templates[level][d] = to; }); } } },
              grouped(v.days[level][d], f.templates[level][d])),
            wrong.length ? h("p", { class: "daywarn field", id: `${id}-why` }, wrong.map((p) => p.text).join(" ")) : null);
        })));
    }));
}

/** A day's options under their kind of day. One without a kind is what's there now, and doesn't fit. */
function grouped(list, chosen) {
  const groups = [...new Set(list.map((o) => o.group))];
  return groups.map((g) => (g ? h("optgroup", { label: g }, options(list.filter((o) => o.group === g), chosen)) : options(list.filter((o) => !o.group), chosen)));
}

function lastLook(v) {
  const marked = v.problems.length, broken = v.errors.some((e) => e.fatal) || v.problems.some((p) => p.fatal);
  return [
    v.gaps.length ? note("", h("p", null, h("b", null, "What Slow Burn has nothing for yet")), h("ul", null, v.gaps.map((g) => h("li", null, g))),
      h("p", null, "Those days or exercises stay empty in your plans. It's written in your profile's notes.")) : null,
    v.removed ? note("", h("p", null, v.removed)) : null,
    broken ? note("bad", h("p", null, "Something above has to be put right before you can save."))
      : marked ? note("warn", h("p", null, `Your usual weeks have ${marked === 1 ? "one thing" : `${marked} things`} to look at. You can save them as they are.`)) : null,
  ];
}

function save() {
  asked += 1;
  run(async () => {
    const got = await ask("/api/setup/save", { form: F.form, version: F.got.version, ...(F.starter ? { starter: F.starter, replace: F.got.exists } : {}) });
    // A week that was being planned came from the old profile.
    Object.assign(S, { days: null, drafted: null, drawn: "" });
    keep();
    F = { ...fresh(), got, form: got.form, view: got.view, first: F.first, saved: ["Saved on this computer.", got.note].filter(Boolean).join(" ") };
  }, "#main h1");
}

function saved() {
  return [
    title("Your profile is saved"),
    h("p", { class: "ok", role: "status" }, F.saved),
    h("p", null, F.first ? "That's all Slow Burn needs. You can plan your first week now." : "Your next plan uses it. A week you've already saved stays as it is."),
    h("div", { class: "nav" }, button(F.first ? "Plan my first week" : "Go to my week", () => location.replace("/"), { id: "to-week" }),
      second("Change something", () => { F.saved = null; render("#main h1"); })),
    h("h2", null, "Do you use intervals.icu?"),
    h("p", null, term("icu"), " is optional. Slow Burn works without it."),
    link("Connect intervals.icu", () => go("connect")),
  ];
}
