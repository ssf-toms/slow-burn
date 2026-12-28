// Screen 3: the week. A day opens to show what to do, and to swap or move its Session.
import { go } from "../app.js";
import { ask } from "../api.js";
import { changer } from "../change.js";
import { burn, dayCard, instructions, warningsNote } from "../day.js";
import { button, h, link, listed, note, second, title } from "../dom.js";
import { S, changeWeek, request } from "../state.js";

const edit = changer({
  at: () => S,
  load: async (kind, day, more) => (await ask(`/api/${kind}s`, request({ day, ...more }))).options,
  put: changeWeek,
  takeBack: () => Object.assign(S, S.undo, { undo: null, box: null }),
});

export default function week() {
  const view = S.saved || S.view;
  const names = (days) => view.days.filter((d) => days.includes(d.day)).map((d) => d.name);
  const around = S.saved ? [] : view.days.filter((d) => S.away.includes(d.day) && d.look === "rest");
  return [
    title(`Your ${view.levelName} week`),
    h("p", null, `${view.dates}. Taller means longer. Open a day to see what to do${S.saved ? "" : ", or to change it"}.`),
    burn(view, edit.jump),
    around.length ? note("", h("p", null, h("b", null, "Planned around the days you can't train")), h("ul", null, around.map((d) => h("li", null, d.reason)))) : null,
    view.empty.length ? note("", h("p", null, h("b", null, `${listed(names(view.empty))} ${view.empty.length === 1 ? "is" : "are"} empty.`),
      " Slow Burn has nothing that fits there."), S.saved ? null : link(`Choose something for ${names(view.empty)[0]}`, () => edit.openBox("swap", view.empty[0]))) : null,
    warningsNote(view),
    S.saved || !S.gaps.length ? null : note("", h("p", null, h("b", null, "Not covered this week")), h("ul", null, S.gaps.map((g) => h("li", null, g)))),
    S.saved || !S.notes ? null : h("details", null, h("summary", null, "Your profile's own notes"),
      h("p", { class: "quiet" }, "Slow Burn can't follow these by itself. Check that the week fits them."), h("p", { class: "own-words" }, S.notes)),
    h("ol", { class: "week" }, view.days.map((d) => dayCard(d, {
      open: S.open === d.day, toggle: () => edit.toggle(d.day), body: () => dayBody(d),
      warnings: view.warnings.filter((w) => w.days.includes(d.day)),
    }))),
    h("div", { class: "nav" }, S.saved ? button("Print or send it", () => go("done"))
      : [button("I'm happy with this week", () => go("done")), second("Back to this week's choices", () => go("plan"))]),
  ];
}

function dayBody(d) {
  if (S.saved) return instructions(d);
  const empty = d.look === "gap";
  return [
    instructions(d, edit.tools(d)),
    h("div", { class: "acts" },
      edit.openButton(empty ? `Choose something for ${d.name}` : `Swap ${d.name}'s Session`, "swap", d.day),
      empty || d.look === "rest" ? null : edit.openButton("Move it to another day", "move", d.day),
      edit.addonButton(d)),
    edit.lists(d, empty, "Leave it empty for now"),
  ];
}
