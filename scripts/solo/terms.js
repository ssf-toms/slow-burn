// Slow Burn's own words, explained where they first appear (GLOSSARY.md, in plain words).
import { h } from "./dom.js";

const TERMS = {
  session: ["Session", "The one main thing you do on a day: a ride, a strength session, a walk."],
  quality: ["Quality", "A Quality Session is a hard one, with planned blocks of harder riding or running. One or two a week is plenty."],
  endurance: ["Endurance", "Easy, steady riding, running or swimming. You can hold a conversation the whole way. It should feel almost too easy."],
  recovery: ["Recovery Days", "Days to let your body catch up: gentle mobility work, a walk, or nothing at all."],
  mobility: ["Mobility work", "Slow, gentle stretches and movements that keep you supple. No sweat needed."],
  addon: ["Add-on", "A few strength or mobility exercises, done straight after the day's Session."],
  load: ["Load Warning", "A nudge to consider an easier week. It is only advice, and you always decide."],
  level: ["Week Level", "How hard the whole week is meant to be: Light, Normal or Push. It sets how many days you train and how much you do on each."],
  "Sweet Spot": ["Sweet Spot", "Comfortably hard riding. You can still say a short sentence."],
  Tempo: ["Tempo", "Comfortably hard running. You can still say a short sentence."],
  Threshold: ["Threshold", "Hard but controlled. You could hold it for about an hour if you had to."],
  VO2max: ["VO2max", "Short, very hard efforts with easy ones in between. The last minute of each is uncomfortable."],
  ladder: ["step", "Hard Sessions come in small steps, each slightly harder than the last. You move up when one felt manageable, and repeat it when it did not."],
  watts: ["Watts", "How hard you push the pedals. A trainer app that controls your smart trainer sets this for you. The numbers come from the FTP in your profile: an estimate of what you could hold for about an hour."],
  rounds: ["rounds", "Do every exercise once, one after the other. That is one round. Rest a minute or two, then go again."],
  alternative: ["Alternative", "Something of similar effort in another sport. Swap it in on the day if you prefer, without changing the plan."],
  bank: ["Workout Bank", "The collection of ready-made workouts and exercises Slow Burn picks from."],
  icu: ["intervals.icu", "A free training calendar website. It can pass your rides on to your bike computer or trainer app."],
};
let count = 0;

/** A word that opens its explanation. */
export function term(key, text) {
  if (!TERMS[key]) return text || key;
  const def = h("span", { class: "def", id: `def-${++count}`, hidden: true }, TERMS[key][1]);
  const word = h("button", {
    type: "button", class: "term", "aria-expanded": "false", "aria-controls": def.id,
    on: { click() { def.hidden = !def.hidden; word.setAttribute("aria-expanded", String(!def.hidden)); } },
  }, text || TERMS[key][0]);
  return [word, def];
}
