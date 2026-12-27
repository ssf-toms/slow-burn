// What the page knows. `S.opened` is what the server said at the start. The rest is what the
// person has said or changed: it's kept for this tab, so a reload doesn't lose it.
import { ask } from "./api.js";
import { openNow } from "./adjust.js";

const KEPT = ["done", "feel", "ftp", "pace", "skip", "level", "away", "ill", "ladders", "start", "days", "drafted", "drawn", "gaps", "notes"];
const STORE = "slow-burn-checkin";
const fresh = () => ({
  opened: null,
  done: {}, feel: "", ftp: "", pace: "", skip: false,       // screen 1
  rides: null, review: { messages: {}, unanswered: [], tested: [] },
  level: null, away: [], ill: false, ladders: "keep", start: {}, choices: null,  // screen 2
  days: null, drafted: null, drawn: "", gaps: [], notes: "", view: null,  // screen 3: the rows now, and as drafted
  open: null, box: null, undo: null,
  saved: null, said: {},                                    // screen 4: the saved week, and what each output said
  now: null,                                                // the current week, and changes to it (adjust.js)
  error: null,
});
export const S = fresh();

export const level = () => S.level || S.choices?.recommended;

/** A request with everything said so far. */
export const request = (more) => ({
  target: S.opened.target.week,
  last: S.opened.last && { week: S.opened.last.week, version: S.opened.last.version },
  answers: { done: S.done, feel: S.feel, ftp: S.ftp, pace: S.pace },
  choices: { level: level(), away: S.away, ill: S.ill, ladders: S.ladders, start: S.start },
  ...(S.days ? { days: S.days } : {}),
  ...(S.rides?.found ? { found: S.rides.found } : {}),
  ...more,
});

/** What the draft depends on: when it changes, the week is planned again. */
export const inputs = () => JSON.stringify([S.done, S.ftp, S.pace, level(), [...S.away].sort(), S.ill, S.ladders, S.start]);
export const drawn = () => Boolean(S.days) && S.drawn === inputs();
export const changedDays = () => (S.days || []).filter((d, i) => JSON.stringify(d) !== JSON.stringify(S.drafted[i])).length;

export function keep() {
  if (!S.opened?.target || S.saved) return;
  try {
    sessionStorage.setItem(STORE, JSON.stringify({
      week: S.opened.target.week, last: S.opened.last?.week, ...Object.fromEntries(KEPT.map((k) => [k, S[k]])),
    }));
  } catch { /* storage is off: a reload starts again */ }
}

function remembered() {
  try {
    const was = JSON.parse(sessionStorage.getItem(STORE));
    return was && was.week === S.opened.target.week && was.last === S.opened.last?.week ? was : null;
  } catch { return null; }
}

export function forget() {
  try { sessionStorage.removeItem(STORE); } catch { /* storage is off */ }
}

/** Read everything again, keeping what the person said about the same weeks. */
export async function open() {
  Object.assign(S, fresh());
  S.opened = await ask("/api/start");
  if (S.opened.problem) return;
  // The current week not opening is no reason to keep the Check-in closed.
  try { S.now = await openNow(); } catch (e) { S.error = e; }
  if (S.opened.target.saved) {
    forget();
    S.saved = await ask("/api/saved", { week: S.opened.target.week });
    return;
  }
  const last = S.opened.last, was = remembered();
  if (last) for (const d of last.days) if (d.answer) S.done[d.day] = d.answer;
  if (was) for (const k of KEPT) if (k in was) S[k] = was[k];
  try {
    await reviewed();
    S.choices = await ask("/api/choices", request());
    if (drawn()) S.view = await ask("/api/week", request());
    else S.days = null;
  } catch (e) {
    if (!was) throw e;
    forget();  // what was remembered doesn't fit the files any more
    await open();
  }
}

/** Ask for last week's rides, and fill in the days nothing was said about yet. */
export async function findRides() {
  if (!S.opened.connected || !S.opened.last || S.saved) return;
  const opened = S.opened;
  S.rides = { looking: true, days: {} };
  let got;
  try { got = await ask("/api/rides", request()); } catch (e) { got = { connected: true, error: e.message, days: {} }; }
  if (S.opened !== opened) return;
  S.rides = got.connected ? got : null;
  if (S.rides && !S.days && !opened.last.reviewed) {
    for (const d of opened.last.days) {
      if (S.rides.days[d.day]?.done && !S.done[d.day] && d.marks.includes("done")) S.done[d.day] = { mark: "done" };
    }
  }
  await reviewed();
  S.choices = await ask("/api/choices", request());
}

let asked = 0;
/** What the answers so far mean. Only the newest question's answer counts. */
export async function reviewed() {
  const mine = ++asked, got = await ask("/api/review", request());
  if (mine === asked) S.review = got;
}

export async function drawWeek() {
  const view = await ask("/api/draft", request());
  const rows = view.days.map((d) => d.row);
  Object.assign(S, { view, days: rows, drafted: rows, drawn: inputs(), gaps: view.gaps, notes: view.notes, open: null, box: null, undo: null });
}

/** Put changed rows in the week. Returns how many warnings that adds. */
export async function changeWeek(rows) {
  const days = S.days.map((d) => rows.find((r) => r.day === d.day) || d);
  const view = await ask("/api/week", request({ days }));
  const before = new Set(S.view.warnings.map((w) => w.text));
  S.undo = { days: S.days, view: S.view };
  Object.assign(S, { days, view, box: null });
  return view.warnings.filter((w) => !before.has(w.text)).length;
}
