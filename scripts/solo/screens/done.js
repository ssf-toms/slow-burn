// Screen 4: save the week, then take it along.
import { go, run } from "../app.js";
import { openNow } from "../adjust.js";
import { ask } from "../api.js";
import { button, h, note, second, title } from "../dom.js";
import { OUTPUTS } from "../outputs.js";
import { S, forget, request } from "../state.js";

export default () => (S.saved ? saved() : ready());

function ready() {
  const { warnings, empty, days } = S.view, broken = warnings.some((w) => w.error);
  const look = [...days.filter((d) => empty.includes(d.day)).map((d) => `${d.name} is still empty. It will be left blank.`), ...warnings.map((w) => w.text)];
  return [
    title("Your week is ready"),
    h("p", null, "Save it, and the next Check-in knows what you planned. After that you can take it with you."),
    look.length ? note("warn", h("p", null, h("b", null, "Worth a last look")), h("ul", null, look.map((t) => h("li", null, t))),
      h("p", null, broken ? "Something in it can't be saved. Go back and swap it for something else." : "You can still save and use the week as it is.")) : null,
    h("p", null, "Once the week has begun, you can still change the days that are left."),
    h("div", { class: "nav" }, broken ? null : button("Save the week", save, { id: "save" }), second("Back to your week", () => go("week"))),
  ];
}

function save() {
  run(async () => {
    const view = await ask("/api/save", request());
    forget();
    S.saved = view;
    S.box = S.open = null;
    S.now = await openNow().catch(() => S.now);  // on a Monday, the week just saved
    S.said.save = ["Saved on this computer.", view.note].filter(Boolean).join(" ");
  }, "#main h1");
}

function saved() {
  const view = S.saved;
  return [
    title(S.said.save ? "Your week is saved" : "Your week is already planned"),
    h("p", null, `${view.dates}, a ${view.levelName} week.`),
    S.said.save ? h("p", { class: "ok", role: "status" }, S.said.save)
      : h("p", null, "The next Check-in is at the end of it."),
    h("p", null, S.now?.view.week === view.week ? "If something comes up, change it under Current week at the top."
      : "When it has begun and something comes up, you can change it here, under Current week."),
    outputs(view, S.said),
    h("div", { class: "nav" }, second("See the week", () => go("week"))),
  ];
}

/** The ways to take a saved week along. `said` keeps what each one answered. */
export function outputs(view, said) {
  return h("ul", { class: "outs" }, OUTPUTS.map((o) => {
    const action = o.action();
    return h("li", null, h("div", null, h("h2", null, o.heading()), h("p", null, o.text())),
      action ? second(action, () => run(async () => { said[o.id] = await o.act(view); }, `#out-${o.id}`), { id: `out-${o.id}` }) : null,
      said[o.id] ? h("p", { class: "ok", role: "status" }, said[o.id]) : null);
  }));
}
