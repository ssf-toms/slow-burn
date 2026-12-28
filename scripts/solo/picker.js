// "Choose something else": a drop-down for the kind of day, then one for the Workout. Nothing in the
// week changes until the button is pressed.
import { button, h } from "./dom.js";

const choice = (text, value, chosen) => h("option", { value, selected: chosen }, text);

/** `picker` holds the server's `kinds` (kind_options in scripts/solo_week.py), and what's chosen in
 *  the drop-downs: `kind` and `n`, the option's number in it. It's kept, so drawing the page again
 *  doesn't lose the choice. */
export function pickerBox({ picker, day, choose }) {
  const kind = () => picker.kinds.find((k) => k.id === picker.kind);
  const workouts = h("div"), about = h("div", { "aria-live": "polite" });
  const use = button(`Use this for ${day}`, () => choose(kind().options[picker.n]), { id: "pick-use" });

  function drawWorkouts() {
    const { options } = kind() || { options: [] };
    const groups = [...new Set(options.map((o) => o.group))];
    const list = (group) => options.map((o, n) => (o.group === group ? choice(o.label, n, n === picker.n) : null));
    workouts.replaceChildren(...(options.length < 2 ? [] : [
      h("label", { class: "block", for: "pick-workout" }, "Which Workout?"),
      h("select", { id: "pick-workout", on: { change: (e) => { picker.n = Number(e.target.value); drawAbout(); } } },
        groups.map((g) => (g ? h("optgroup", { label: g }, list(g)) : list(g))))]));
  }

  function drawAbout() {
    const o = kind()?.options[picker.n];
    use.hidden = !o || o.now;
    about.replaceChildren(...(o ? [
      h("p", null, h("b", null, o.title), h("br"), o.summary),
      o.about ? h("p", null, o.about) : "",
      o.note ? h("p", null, o.note) : "",
      ...o.now ? [h("p", null, h("b", null, `${day} has this now.`))]
        : o.warnings.map((w) => h("p", { class: "advice" }, h("b", null, "Would give a warning: "), w)),
    ] : []));
  }

  const kinds = h("select", { id: "pick-kind", on: { change: (e) => {
    picker.kind = e.target.value;
    picker.n = kind()?.start ?? 0;
    drawWorkouts();
    drawAbout();
  } } }, choice("Choose a kind", "", !picker.kind), picker.kinds.map((k) => choice(k.name, k.id, k.id === picker.kind)));
  drawWorkouts();
  drawAbout();
  return h("div", { class: "picker" }, h("label", { class: "block", for: "pick-kind" }, "What kind of day?"), kinds, workouts, about, use);
}
