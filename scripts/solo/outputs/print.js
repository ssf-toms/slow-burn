// Printing the saved week: a page to hang up, then what to do on each day. It's built just before
// printing, however that was started, and print.css shows it on paper only.
import { instructions } from "../day.js";
import { h } from "../dom.js";
import { changed } from "../adjust.js";
import { S } from "../state.js";

const paper = document.getElementById("print");

/** The saved week that's on the page, if one is: changes that aren't saved are printed as they look. */
const shown = () => (location.hash !== "#now" || !S.now ? S.saved : changed() ? null : S.now.view);

addEventListener("beforeprint", () => {
  const view = shown();
  document.documentElement.classList.toggle("on-paper", Boolean(view));
  paper.replaceChildren(...(view ? pages(view) : []));
});

function pages(view) {
  const planned = (d) => d.look !== "gap";
  return [
    h("h1", null, `Your ${view.levelName} week`),
    h("p", null, view.dates),
    h("table", null,
      h("thead", null, h("tr", null, ["Day", "Session", "Details", "Done"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", null, view.days.map((d) => h("tr", null,
        h("th", { scope: "row" }, d.name, h("br"), d.dateText),
        h("td", null, planned(d) ? d.title : ""),
        h("td", null, planned(d) || d.summary ? [d.summary, d.place ? h("div", null, `Place: ${d.place}`) : null] : ""),
        h("td"))))),
    h("div", { class: "sessions" }, view.days.filter((d) => d.parts.length || (planned(d) && d.look !== "rest")).map((d) => h("section", null,
      h("h2", null, `${d.name}: ${d.title}`), h("p", { class: "sum" }, d.summary), instructions(d)))),
  ];
}

export default {
  id: "print",
  heading: () => "Print it",
  text: () => "A page for the fridge, with the instructions for each day.",
  action: () => "Print",
  async act() {
    window.print();
    return null;
  },
};
