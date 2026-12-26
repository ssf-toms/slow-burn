// The ways to take a saved week along, in the order the last screen shows them. Each has
//   id        for its button
//   heading, text()   what it is
//   action    the button's words, or null for no button
//   act(view)         does it, and returns the sentence to show under it, or null
// Write a new one in outputs/, and add it here.
import calendar from "./outputs/calendar.js";
import intervals from "./outputs/intervals.js";
import print from "./outputs/print.js";

export const OUTPUTS = [print, calendar, intervals];
