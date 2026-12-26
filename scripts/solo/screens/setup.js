// No Athlete Profile yet. Setup on this page is to come: until then, say what's missing.
import { S } from "../state.js";
import { h, title } from "../dom.js";

export default () => [
  title("Slow Burn doesn't know you yet"),
  h("p", null, "Before it can plan a week, it needs your Athlete Profile: what you like to do, the equipment you have and the days you can train."),
  h("p", null, "This page can't make one yet. For now there are two ways:"),
  h("ul", null,
    h("li", null, "with Claude Code: open the Slow Burn folder in it and type /setup;"),
    h("li", null, "by hand: copy one of the example profiles from the examples folder, and change it to fit you. docs/athlete-profile.md explains each line.")),
  h("p", null, "The profile is a file called profile.md. Slow Burn looks for it in this folder:"),
  h("p", null, h("b", null, S.opened.folder)),
  h("p", null, "When it's there, reload this page."),
];
