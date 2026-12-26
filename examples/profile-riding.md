---
tiers:
  ride: primary
  mobility: primary
  strength: secondary
  run: occasional
  walk: occasional
other: []
places:
  home: [bodyweight, smart-trainer, hr-strap]
experience: some
availability:
  days_per_week: 6
  fixed: {}
easy_run_pace: "6:00–6:30/km"
pairings: [mobility+strength]
alternatives: on
ftp: 210
lthr: 165
max_hr: 184
setup:
  sync_verified: no
  strava_connected: no
---

# Athlete Profile

An invented example: someone who mostly rides, on a smart trainer at home, and keeps up mobility work and a little strength with just their body. Six training days. A run is only a swap on the day. Your own profile lives in `athlete/profile.md`. The format is in `docs/athlete-profile.md`.

## Week Templates

| Day | Light | Normal | Push |
|-----|-------|--------|------|
| Mon | Strength: mobility, strength | Strength: mobility, strength | Strength: mobility, strength |
| Tue | Quality: ride | Quality: ride | Quality: ride |
| Wed | Endurance: ride (alt: run) + Add-on | Endurance: ride (alt: run) + Add-on | Endurance: ride (alt: run) + Add-on |
| Thu | Recovery: mobility | Quality: ride | Quality: ride |
| Fri | Recovery: mobility or walk | Recovery: mobility | Endurance: ride (alt: run) |
| Sat | Endurance: ride (alt: run) | Endurance: ride (alt: run) | Endurance: ride (alt: run) |
| Sun | Recovery: mobility | Recovery: mobility or walk | Recovery: mobility or walk |

How the rules in `docs/planning-rules.md` were applied (its worked example has the same week):
- **Training days:** 4 (Light), 5 (Normal) and 6 (Push), so Push keeps Sunday as a Recovery Day.
- **Quality:** ride is the only Primary sport with Ladders, so it gets both slots, Tuesday and Thursday. Light keeps one, on Tuesday.
- **Tiers:** ride and mobility, both Primary, are on at least 2 days at every Level. Strength, Secondary, is Monday plus Wednesday's Add-on. Run, Occasional, is only the Alternative, and the walk can replace mobility on one Recovery Day.
- **Dose:** Saturday is the long day.

## Notes

- No Bank gaps: strength and mobility are composed from the bodyweight Exercises, which cover every pattern and area.
