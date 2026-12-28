// Changing the Exercises of a day one at a time: swap, remove or add one, in an Add-on or in a
// composed Session. `instructions` in day.js puts these in the list. The rows to change to come
// from the server (`edits` in scripts/solo_week.py).
import { h, hidden, link } from "./dom.js";
import { optionsBox } from "./options.js";

/** What `instructions` adds for the day `d`. `edit` is the screen's changer. */
export function exerciseTools(d, edit) {
  const addButton = (p) => `#exercise-${d.day}-${p.block}`;

  function remove(p, m) {
    const row = d.edits.without[m.id], gone = p.field === "addon" && !row.addon.length;
    edit.change([row], gone ? `${m.name} was the last one, so ${d.name}'s Add-on is gone.` : `${m.name} is removed from ${d.name}.`, d.day,
      row.workouts.length ? (gone ? `#addon-${d.day}` : addButton(p)) : undefined);
  }

  /** For one Exercise: its buttons, and what goes below it. */
  function exercise(p, m) {
    const removable = Boolean(d.edits.without[m.id]);
    return [
      h("div", { class: "exacts" }, link(["Swap", hidden(` ${m.name}`)], ...edit.opens("swap", d.day, m.id)),
        removable ? link(["Remove", hidden(` ${m.name}`)], () => remove(p, m)) : null),
      removable ? null : h("p", { class: "quiet" }, "This is the last one, so it stays. You can swap it, or change the whole day below."),
      edit.isOpen("swap", d.day, m.id) ? swapBox(p, m) : null,
    ];
  }

  function swapBox(p, m) {
    const same = edit.options().filter((o) => o.same), others = edit.options().filter((o) => !o.same);
    return optionsBox({
      heading: `Instead of ${m.name}`,
      text: !same.length ? `There's no other ${p.mobility ? "gentle exercise for the same part of the body" : `${m.pattern} exercise`} that you have what you need for.`
        : p.mobility ? "Other gentle exercises you have what you need for:" : `These are also ${m.pattern} exercises (${m.about}), and you have what they need:`,
      options: same, more: others, moreText: "Show other kinds of exercise",
      choose: (o) => edit.change([o.row], `${m.name} is now: ${o.title}.`, d.day),
      close: () => edit.closeBox("swap", d.day, m.id), closeText: `Keep ${m.name}`,
    });
  }

  /** Below a list of Exercises: the button to add one, and its list when it's open. The
   *  server says whether the day's Exercises can be joined by another. */
  function block(p) {
    if (!d.edits.canAddExercises) return null;
    const to = p.field === "addon" ? "the Add-on" : p.mobility ? "the mobility exercises" : "the strength exercises";
    if (!edit.isOpen("exercise", d.day, p.block)) return addLink(p, to);
    const options = edit.options();
    return [addLink(p, to), optionsBox({
      heading: `Add to ${to}`,
      text: options.length ? "What your week needs most comes first. You have what you need for all of these." : "There's nothing left to add that you have what you need for.",
      options: options.filter((o) => o.same), more: options.filter((o) => !o.same), moreText: "Show more exercises",
      choose: (o) => edit.change([o.row], `${o.title} is added to ${d.name}.`, d.day, addButton(p)),
      close: () => edit.closeBox("exercise", d.day, p.block), closeText: "Add nothing",
    })];
  }

  const addLink = (p, to) => link(["Add an exercise", hidden(` to ${to}`)], ...edit.opens("exercise", d.day, p.block));
  return { exercise, block };
}
