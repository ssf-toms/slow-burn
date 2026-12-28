// The current week, and the changes to it that aren't saved yet: `S.now`, or null when the week
// has no plan. Unsaved changes are kept for this tab, so a reload doesn't lose them.
import { ask } from "./api.js";
import { S, keep, open } from "./state.js";

const STORE = "slow-burn-adjustment";
let from = null;  // the first day changed since this page opened, for sending the week again

const request = (more) => ({ week: S.now.view.week, version: S.now.view.version, days: S.now.days, ill: S.now.ill, ...more });
export const changed = () => S.now.view.changes.length > 0;

function forget() {
  try { sessionStorage.removeItem(STORE); } catch { /* storage is off */ }
}

function keepChanges() {
  const { view, days, ill, reasons } = S.now;
  try { sessionStorage.setItem(STORE, JSON.stringify({ week: view.week, version: view.version, days, ill, reasons })); } catch { /* storage is off */ }
}

/** The current week as the server has it, with the changes this tab still had. */
export async function openNow() {
  const view = await ask("/api/adjust/open");
  if (!view.week) return null;
  const now = { view, days: view.days.map((d) => d.row), ill: [], reasons: {}, open: null, box: null, undo: null, earlier: false, said: {}, note: null };
  try {
    const was = JSON.parse(sessionStorage.getItem(STORE));
    if (was?.week === view.week && was.version === view.version) {
      const again = await ask("/api/adjust/week", { week: was.week, version: was.version, days: was.days, ill: was.ill });
      Object.assign(now, { view: again, days: was.days, ill: was.ill, reasons: was.reasons });
    } else forget();
  } catch { forget(); }  // it doesn't fit any more, such as after midnight
  return now;
}

/** Put changed rows in the week. Returns how many warnings that adds. */
export async function changeNow(rows, ill = S.now.ill) {
  const now = S.now, days = now.days.map((d) => rows.find((r) => r.day === d.day) || d);
  const view = await ask("/api/adjust/week", request({ days, ill }));
  const before = new Set(now.view.warnings.map((w) => w.text));
  now.undo = { days: now.days, view: now.view, ill: now.ill };
  Object.assign(now, { days, view, ill, box: null, note: null, said: {} });
  keepChanges();
  return view.warnings.filter((w) => !before.has(w.text)).length;
}

export function undoNow() {
  Object.assign(S.now, S.now.undo, { undo: null, box: null });
  keepChanges();
}

export function giveReason(day, text) {
  S.now.reasons[day] = text;
  keepChanges();
}

export async function discardNow() {
  forget();
  S.now = await openNow();
}

/** The options for a day, such as "swaps" or "moves". `more` is what else the request says. */
export const optionsFor = async (kind, day, more) => (await ask(`/api/adjust/${kind}`, request({ day, ...more }))).options;

export const fromDay = () => from;

/** Save, and read everything again: the Check-in looks back at this week. */
export async function saveNow() {
  const days = S.now.view.changes.flatMap((c) => c.days);
  const got = await ask("/api/adjust/save", request({ reasons: S.now.reasons }));
  forget();
  if (!from || got.from < from) from = got.from;
  for (const day of days) delete S.done[day];  // it's another Session now
  if (S.days) Object.assign(S, { days: null, drawn: "" });  // next week's draft builds on this one
  keep();
  await open();
  S.now.note = ["Your changes are saved on this computer.", got.note].filter(Boolean).join(" ");
}
