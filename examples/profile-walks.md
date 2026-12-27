---
tiers:
  strength: primary
  walk: primary
  mobility: secondary
other: []
places:
  home: [bodyweight]
availability:
  days_per_week: 4
  fixed: {}
pairings: []
setup:
  sync_verified: no
  strava_connected: no
---

# Athlete Profile

An invented example: a beginner who trains at home with nothing but their body, two to four times a week, and walks on the days between. No ride, run or swim, so no Quality Sessions, FTP, heart rate or run pace. Your own profile lives in `athlete/profile.md`. The format is in `docs/athlete-profile.md`.

## Week Templates

| Day | Light | Normal | Push |
|-----|-------|--------|------|
| Mon | Strength: strength | Strength: strength | Strength: strength |
| Tue | Recovery: walk | Recovery: walk | Strength: strength |
| Wed | Recovery: rest | Strength: strength | Recovery: walk |
| Thu | Strength: strength | Recovery: mobility | Strength: strength |
| Fri | Recovery: mobility | Strength: strength | Strength: strength |
| Sat | Recovery: walk | Recovery: walk | Recovery: walk |
| Sun | Recovery: rest | Recovery: rest | Recovery: mobility |

How the rules in `docs/planning-rules.md` were applied:
- **Training days:** 2 (Light), 3 (Normal) and 4 (Push), all strength.
- **Quality:** none. No Primary sport has Ladders.
- **Tiers:** strength, Primary, is on at least 2 days at every Level. The walk, Primary, is on 2 Recovery Days. Mobility, Secondary, is on 1.
- **Pairings:** none, so every day has one short thing to do.
- **Dose:** the Level sets the rounds of each Strength Session.

## Notes

- No Bank gaps: the bodyweight Exercises cover every pattern and mobility area. `bear-crawl` is the only carry.
