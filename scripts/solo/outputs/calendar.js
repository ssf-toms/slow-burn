// The saved week as a file for a calendar app.
import { ask } from "../api.js";
import { h } from "../dom.js";
import { S } from "../state.js";

export default {
  id: "calendar",
  heading: () => "Add it to your calendar",
  text: () => (S.opened.connected
    ? "You use intervals.icu, and it has a calendar link of its own: look for it in its settings, and subscribe to it in your calendar app. A file from here as well would show your Sessions twice."
    : "Makes a file that opens in Apple Calendar, Google Calendar or Outlook. Put it in a separate calendar, called “Training” for example. If you change the week later, some calendar apps keep the old entries, and that calendar is easy to empty before you add the new file."),
  action: () => (S.opened.connected ? null : "Make calendar file"),
  async act(view) {
    const file = await ask("/api/calendar", { week: view.week });
    const url = URL.createObjectURL(new Blob([file.text], { type: "text/calendar;charset=utf-8" }));
    h("a", { href: url, download: file.name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    return `Your browser saves the file “${file.name}”, usually in your Downloads folder. Open it to add the week. For Google Calendar, use a computer: Settings, then Import and export.`;
  },
};
