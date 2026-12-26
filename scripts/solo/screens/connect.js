// Connecting intervals.icu: docs/intervals-icu.md, with the steps this page can do for you. It
// never asks for the API key: that goes in a file, by hand.
import { render, run } from "../app.js";
import { ask } from "../api.js";
import { button, h, link, note, second } from "../dom.js";
import { S } from "../state.js";

const fresh = () => ({ guide: null, id: "", said: {}, failed: false });
let C = fresh(), loading = false;

export default function connect() {
  if (!C.guide) {
    if (!loading && !C.failed) setTimeout(load);
    return [h("h1", { tabindex: "-1" }, "Connecting intervals.icu"), C.failed ? link("Try again", () => { C = fresh(); render(); }) : h("p", null, "Opening…")];
  }
  const boxes = { "3": athleteId, "4": keyFile, "5": check }, out = [];
  let box = null;
  for (const b of C.guide.blocks) {
    if (b.type === "heading" || b.type === "title") {
      if (box) out.push(box());
      const step = b.type === "heading" ? b.lines[0][0].text.match(/^\d+/)?.[0] : null;
      box = boxes[step] || null;
      delete boxes[step];
    }
    out.push(block(b));
  }
  return [out, box?.(), Object.values(boxes).map((b) => b())];
}

function load() {
  run(async () => {
    loading = true;
    try {
      C.guide = await ask("/api/setup/guide");
      C.id = C.guide.id;
    } catch (e) {
      C.failed = true;
      throw e;
    } finally { loading = false; }
  }, "#main h1");
}

const span = (s) => (s.href?.startsWith("https://") ? h("a", { href: s.href, target: "_blank", rel: "noopener noreferrer" }, s.text)
  : s.bold ? h("b", null, s.text) : s.code ? h("code", null, s.text) : s.text);

function block(b) {
  if (b.type === "title") return h("h1", { tabindex: "-1" }, b.lines[0].map(span));
  if (b.type === "heading") return h("h2", null, b.lines[0].map(span));
  if (b.type === "text") return h("p", null, b.lines[0].map(span));
  return h(b.type === "steps" ? "ol" : "ul", { class: "guide" }, b.lines.map((l) => h("li", null, l.map(span))));
}

const said = (id) => (C.said[id] ? h("p", { class: "ok", role: "status" }, C.said[id]) : null);

function saveId() {
  run(async () => {
    C.id = (await ask("/api/setup/athlete-id", { id: C.id })).id;
    C.said = { id: "Saved." };
  }, "#save-id");
}

function athleteId() {
  return h("div", { class: "box" }, h("label", { class: "block", for: "athlete-id" }, "Your athlete ID"),
    h("div", { class: "acts" }, h("input", { type: "text", id: "athlete-id", value: C.id, maxlength: "20", autocomplete: "off", on: { input: (e) => { C.id = e.target.value; } } }),
      second("Save the ID", saveId, { id: "save-id" })), said("id"));
}

function keyFile() {
  return h("div", { class: "box" }, h("p", null, "The file for your API key is:"), h("p", { id: "key-path", tabindex: "-1" }, h("code", null, C.guide.keyFile)),
    C.guide.keyFileThere ? h("p", null, "The file is there. Open it in a text editor to paste your key.")
      : second("Make the empty file", () => run(async () => {
        await ask("/api/setup/key-file");
        C.guide.keyFileThere = true;
      }, "#key-path"), { id: "make-key-file" }));
}

function check() {
  const c = C.said.check;
  return h("div", { class: "box" }, button("Check connection", () => run(async () => {
    C.said = { check: await ask("/api/setup/connection") };
    if (C.said.check.status === "ok" && S.opened) S.opened.connected = true;
  }, "#check-connection"), { id: "check-connection" }),
  c ? h("div", { role: "status" }, result(c)) : null);
}

function result(c) {
  const who = c.name ? `${c.name} (${c.id})` : c.id;
  if (c.status === "ok") return h("p", { class: "ok" }, `Connected as ${who}.`);
  if (c.status === "no-key") return note("warn", h("p", null, "There's no API key yet. Paste it into the file above, save the file, and check again."));
  return note("warn", h("p", null, c.status === "no-id" ? `Your key works: you're ${who}. Your athlete ID isn't saved yet.` : `Your key belongs to ${who}, which isn't the athlete ID you saved.`),
    link(`Use ${c.id}`, () => { C.id = c.id; saveId(); }));
}
