// Sending the saved week to intervals.icu.
import { confirm } from "../app.js";
import { ask } from "../api.js";
import { h } from "../dom.js";
import { S } from "../state.js";
import { term } from "../terms.js";

export default {
  id: "push",
  heading: () => ["Send it to ", term("icu")],
  text: () => (S.opened.connected ? "Puts every Session on your calendar there. Rides also reach your trainer app."
    : "Not connected, and you don't need it: printing or the calendar file works just as well."),
  action: () => (S.opened.connected ? "Send to intervals.icu" : null),
  async act(view) {
    let got = await ask("/api/push", { week: view.week, from: view.from });
    if (got.confirm) {
      const things = got.confirm.length === 1 ? "one thing" : `${got.confirm.length} things`;
      const sure = await confirm({
        heading: "Send it as it is?", yes: "Send anyway", no: "Don't send it",
        body: [h("p", null, `Your week has ${things} to check:`), h("ul", null, got.confirm.map((t) => h("li", null, t)))],
      });
      if (!sure) return null;
      got = await ask("/api/push", { week: view.week, from: view.from, confirmed: true });
    }
    return got.errors.length ? `Sent, but intervals.icu couldn't pass everything on: ${got.errors.join("; ")}` : "Sent to intervals.icu.";
  },
};
