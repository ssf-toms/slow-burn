// Changing a week by opening its days and choosing from lists. The Check-in's week and the current
// week both work this way. They differ in where they keep things and what they ask the server.
import { render, run, toast } from "./app.js";
import { second } from "./dom.js";
import { exerciseTools } from "./exercises.js";
import { optionsBox } from "./options.js";
import { pickerBox } from "./picker.js";
import { S } from "./state.js";

/** `at()` holds the open day and the open list (`open`, `box`). `load(kind, day, more)` gets a
 *  list's options, for the kinds "swap", "move", "kind" (anything the day could hold), "addon" and
 *  "exercise" (one to add). `more` is what the request says besides the day. An open list's
 *  `item` is the Exercise to swap, or the block to add one to. `put(rows)` changes the week and
 *  returns how many warnings that adds, and `takeBack()` undoes it. `reveal(day)` makes sure a day can be seen. */
const ITEM = { swap: "exercise", exercise: "block" };  // what the request calls an open list's `item`

export function changer({ at, load, put, takeBack, reveal = () => {} }) {
  const opener = (kind, day, item) => [kind, day, item].filter(Boolean).join("-");
  const isOpen = (kind, day, item) => {
    const { box } = at();
    return box?.kind === kind && box.day === day && box.item === item;
  };
  const show = (day) => Object.assign(at(), { open: day, box: null });

  function toggle(day) {
    toast();
    show(at().open === day ? null : day);
    render(`#day-${day}`);
  }

  function jump(day) {
    show(day);
    reveal(day);
    render();
    const el = document.getElementById(`day-${day}`);
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }

  function openBox(kind, day, item) {
    toast();
    if (isOpen(kind, day, item)) { closeBox(kind, day, item); return; }
    run(async () => {
      const options = await load(kind, day, item ? { [ITEM[kind]]: item } : {});
      Object.assign(at(), { open: day, box: { kind, day, item, options } });
    }, "#box-title");
  }

  function closeBox(kind, day, item) {
    at().box = null;
    render(`#${opener(kind, day, item)}`);
  }

  /** "Choose something else", below the swaps: the picker opens under its button. */
  function openPicker(day) {
    const { box } = at();
    if (box.picker) { box.picker = null; render("#something-else"); return; }
    run(async () => { box.picker = { kinds: await load("kind", day), kind: "", n: 0 }; }, "#pick-kind");
  }

  function somethingElse(d, choose) {
    const { picker } = at().box;
    return [second("Choose something else", () => openPicker(d.day), { id: "something-else", "aria-expanded": String(Boolean(picker)) }),
      picker ? pickerBox({ picker, day: d.name, choose }) : null];
  }

  /** Put `rows` in the week and say so. `focus` finds where the person goes on, if not at the day. */
  function change(rows, said, day, focus) {
    let added = 0;
    run(async () => { added = await put(rows); }, focus || `#day-${day}`).then(() => {
      if (!S.error) toast(`${said}${added ? ` This gives ${added === 1 ? "a warning" : `${added} warnings`}.` : ""}`, undo);
    });
  }

  function undo() {
    takeBack();
    toast("Changed back.");
    render(at().open ? `#day-${at().open}` : "#main h1");
  }

  /** What a button that opens a list needs, besides its text. */
  const opens = (kind, day, item) => [() => openBox(kind, day, item),
    { id: opener(kind, day, item), "aria-expanded": String(isOpen(kind, day, item)) }];
  const openButton = (text, kind, day) => second(text, ...opens(kind, day));

  /** The list that's open for a day's Session, if one is. */
  function lists(d, empty, keepEmpty) {
    const swap = (o) => change([o.row], `${d.name} is now: ${o.title}.`, d.day);
    if (isOpen("swap", d.day)) return optionsBox({
      heading: empty ? "What would you like to do?" : `Instead of ${d.title}`, text: "Best fit first.", options: at().box.options,
      choose: swap, after: somethingElse(d, swap),
      close: () => closeBox("swap", d.day), closeText: empty ? keepEmpty : `Keep ${d.title}`,
    });
    if (isOpen("move", d.day)) return optionsBox({
      heading: `Move ${d.title} to`, text: "The two days change places, so nothing is lost.", options: at().box.options,
      choose: (o) => { at().open = o.day; change(o.rows, o.said, o.day); },
      close: () => closeBox("move", d.day), closeText: `Keep it on ${d.name}`,
    });
    if (isOpen("addon", d.day)) return optionsBox({
      heading: `Add an Add-on to ${d.name}`,
      text: at().box.options.length ? "A few exercises, done straight after the Session. You can change them once they're in." : "There are no exercises for it that you have what you need for.",
      options: at().box.options,
      choose: (o) => change([o.row], `${d.name} has a ${o.title.toLowerCase()} Add-on now.`, d.day),
      close: () => closeBox("addon", d.day), closeText: "No Add-on",
    });
    return null;
  }

  /** The button to add an Add-on to a day, or to remove the one it has. */
  function addonButton(d) {
    if (d.edits.canAdd) return openButton("Add an Add-on", "addon", d.day);
    const { withoutAddon } = d.edits;
    return withoutAddon ? second("Remove the Add-on", () => change([withoutAddon], `${d.name} has no Add-on now.`, d.day), { id: `addon-${d.day}` }) : null;
  }

  const edit = { isOpen, toggle, jump, openBox, closeBox, change, opens, openButton, lists, addonButton, options: () => at().box.options };
  edit.tools = (d) => exerciseTools(d, edit);
  return edit;
}
