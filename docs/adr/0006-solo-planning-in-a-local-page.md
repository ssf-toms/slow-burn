# Solo planning runs in a local page: code drafts the week, the prose defines the rules

A Check-in, Adjustment or Setup can be **solo** (on your own) as well as **guided** (with Claude), so Slow Burn is usable without a Claude subscription. Solo runs in a web page served from the athlete's own computer by a Python script with no dependencies. It reads and writes the same Athlete Profile and Week Records as the guided skills, so solo and guided weeks can follow each other.

Solo needs the planning and picking rules in code, and until now they existed only as prose that Claude follows. The prose (`docs/planning-rules.md`, `bank/README.md`) stays the definition. The code implements it to draft solo weeks only: Claude still builds guided weeks from the prose, because fitting a week around someone's life is what the conversation is good at. We considered making the code's draft the start of guided weeks too, which would stop the two drifting apart, and turned it down because it changes a flow that works and could make guided weeks more rigid. We also considered a hosted website, which needs no install and works on a phone, but its storage would be separate from the local files that are the source of truth (ADR 0001).

## Consequences

- The rules exist in two places. A change to a picking or planning rule must be made in the prose and in the code, in the same commit.
- Checks on the whole week (Quality spacing, repeated Workouts, strength balance) are shared by solo and guided weeks, and only ever warn.
- Solo never blocks on a training rule: it warns, and can push after one confirmation. Guided weeks keep `push-week`'s refusal, which catches Claude's mistakes.
- intervals.icu becomes optional in solo. Without it, rides are reported by the athlete, like every other Session.
