# Slow Burn

A weekly training planner for aerobic fitness and durability, not racing. It plans your mix of cycling (indoors or out), running, strength and mobility around the Equipment you have. Once a week you look back at the week just gone and get a plan for the next one. There are two ways to do that, and you can switch between them from week to week:

- **[Without Claude](#without-claude) (solo):** on a page in your own browser. It drafts the week, and you change what you like. It's free and needs no accounts.
- **[With Claude](#with-claude) (guided):** in a short conversation with [Claude Code](https://claude.com/claude-code), which fits the week around your life.

Either way the week can go to [intervals.icu](https://intervals.icu), a free training calendar. From there, rides can sync to a trainer app such as MyWhoosh, and every Session shows up in your calendar. Solo weeks can also be printed, or added to your calendar as a file.

## The idea

- **Start from you.** A one-time **Setup** builds your **Athlete Profile**: a **Sport Tier** for each activity (Primary, Secondary, Occasional), the **Equipment** you have, your experience and the days you can train. It generates your **Week Templates** from that, and only plans Workouts your Equipment allows. Where the Bank has nothing to fill a slot (there are no swim Ladders yet, for example), Setup tells you instead of inventing one, and can help you add your own **Personal Workout** or Exercise, checked against the Bank's principles (`/add-workout`).
- **Plan the week before it starts.** A Sunday **Check-in** reviews the week and picks a **Week Level**: Light, Normal or Push. A Level picks how many of your available days are training days, and the Dose of each Workout (rounds for strength, minutes for an Endurance ride).
- **Climb slowly.** Quality rides and runs sit on **Ladders** (Sweet Spot or run Tempo, Threshold, VO2max). You move up a step only after finishing the current one at an effort of 7/10 or below.
- **Back off before you need to.** **Load Warnings** suggest a Light week after a run of hard weeks, or when fitness and fatigue numbers look stretched. They're advice only: you decide.
- **Real life wins.** An **Adjustment** reshuffles the rest of the week when you're ill, short of time or travelling, or the weather is good, without breaking the spacing rules.

The vocabulary is defined in [`GLOSSARY.md`](GLOSSARY.md), the rules in [`docs/planning-rules.md`](docs/planning-rules.md) and [`bank/README.md`](bank/README.md), and the design decisions in [`docs/adr/`](docs/adr/).

## What's here

| Path | What it is |
|------|------------|
| `bank/` | The **Workout Bank**: one Markdown file per Workout. Ride files hold intervals.icu workout text in %FTP |
| `docs/` | Planning rules, the Athlete Profile and Week Record formats, connecting intervals.icu, ADRs |
| `.claude/skills/` | The `/setup` skill that builds your profile and connects intervals.icu, the `/checkin` and `/adjust` skills that run the weekly conversation, and `/add-workout`, which adds a Personal Workout or Exercise |
| `scripts/icu.py` | intervals.icu client: push a week, list events, rides and fitness |
| `scripts/planner.py` | The planning rules in code, for solo planning: drafting a week, swaps, climbing, Load Warnings |
| `scripts/solo.py` | Plan a week without Claude, on a page in your browser: `python3 scripts/solo.py`. The page is in `scripts/solo/`, its answers in `scripts/solo_*.py` |
| `examples/` | Invented Athlete Profiles and Week Records |
| `athlete/` | **Yours**: your Athlete Profile, Week Records (`athlete/weeks/`) and Personal Workouts and Exercises (`athlete/bank/`). Ignored by this repo. `/setup` makes it its own private git repo; on the page it's just a folder |

## Without Claude

Slow Burn runs on your own computer and opens as a page in your browser. You need a Mac or a Windows PC. You don't need a Claude subscription, git or an intervals.icu account. It's been tested on a Mac. Windows should work too, but hasn't been tried yet.

### Install it

**1. Install Python,** the free program Slow Burn runs on.

- **Mac:** open [python.org/downloads](https://www.python.org/downloads/), click the download button, open the file you get and follow the steps. At the end a folder called Python opens. Double-click **Install Certificates.command** in it, which lets Python connect to websites safely.
- **Windows:** open [python.org/downloads](https://www.python.org/downloads/), click the download button for the Python install manager, open the file you get and choose **Install**.

**2. Download Slow Burn.** Open [github.com/ssf-toms/slow-burn](https://github.com/ssf-toms/slow-burn), click the **Code** button above the list of files, then **Download ZIP**.

**3. Unpack it.** On a Mac, double-click the ZIP file. On Windows, right-click it and choose **Extract All**. Move the folder you get, `slow-burn-main`, to where you want to keep it, such as your Documents. If it has another `slow-burn-main` inside it, use the inner one. Your plans will be saved in there.

### Start it

Do this each time you want to use it.

**On a Mac**

1. Open Terminal: click the magnifying glass in the menu bar, type `Terminal`, and click it.
2. Type `python3` and a space. Don't press Return yet.
3. In Finder, open the `slow-burn-main` folder, then `scripts`. Drag the file `solo.py` onto the Terminal window, and press Return.

**On Windows**

1. Open the Start menu, type `Command Prompt`, and open it.
2. In File Explorer, open the `slow-burn-main` folder, then `scripts`. Hold Shift, right-click the file `solo.py` (it may show as just `solo`, next to a folder with the same name), and choose **Copy as path**.
3. In the Command Prompt window, type `py` and a space, press Ctrl+V, and press Enter. The first time, this may also download Python itself. If it asks about a setting called PATH, either answer is fine.

Slow Burn opens in your browser. If it doesn't, copy the address from the window, which starts with `http://127.0.0.1`, into your browser. Keep the window open while you use the page. To stop, close it. Nobody else can open the page, and what you write stays on your computer unless you choose to send it to intervals.icu.

### Use it

- **The first time (Setup):** choose the ready-made week closest to you, then change what's different: what you like to do, what you have, and the days you can train.
- **On Sunday or Monday (Check-in):** say how last week went, mark the days you can't train, and choose how hard the week should be. You get a week with a reason for each day. Change anything you like, save it, then print it or add it to your calendar.
- **When something comes up (Adjustment):** open the page again and change the days that are left, just as freely.
- **If you want intervals.icu:** choose it at the top of the page, which walks you through connecting it.

### Make the week your own

The plan is a suggestion. At a Check-in and an Adjustment, you can open any day that's still to come and:

- **Swap it:** the list starts with what fits best. **Choose something else** below it lets you pick any kind of day, such as a VO2max ride instead of a walk.
- **Move it:** the two days change places.
- **Add an Add-on:** a few strength or mobility exercises straight after any Session. A rest day can't have one.
- **Change single exercises:** swap, add or remove them, in an Add-on or a whole Session.

The lists follow your profile: they leave out activities you don't do, exercises you avoid, and anything you don't have the Equipment for. If something you want is missing, change your profile. A walk is always there.

**What the warnings mean.** When a choice goes against the planning rules, you get a warning and can go ahead anyway. The usual ones are:

- **More hard days or training days than the Level has.** The week is harder than the Light, Normal or Push you chose. It stays in your records under that name, and later advice to take a Light week goes by the name.
- **Hard days in a row, or strength exercises after a hard Session.** There's less rest between the hard parts.
- **A step above yours.** A harder version of a Session than the one you've worked up to. If you finish it at an effort of 7/10 or below, you climb from there. If it's too hard, you stay on your step.

Only a day marked **Can't be saved** has to be put right first. Before a week with warnings is sent to intervals.icu, the page asks once more.

### Your data

It's in the folder `athlete`, inside the Slow Burn folder. Copy it somewhere safe now and then. To get a newer version of Slow Burn, download and unpack it again, and move your `athlete` folder into the new folder. If you use intervals.icu, connect it again there.

### If it doesn't start

- **`command not found` or `not recognized`:** Python isn't installed yet, or the window was already open when you installed it. Open a new window and try again.
- **On Windows, `can't open file`:** an older Python may be in the way. In Settings, open **Installed apps**, look for **Python launcher**, and uninstall it.
- **Your Mac asks whether Terminal may open files in a folder:** choose Allow. That's where Slow Burn is.

### What Claude adds

The rules, your profile and your saved weeks are the same both ways. With Claude you also get:

- a conversation, so a week can be shaped around things a form doesn't ask about, and around your profile's notes, which the page can only show you;
- Week Templates made for you from your answers, instead of a ready-made week you change yourself;
- help adding your own Workouts and Exercises (`/add-workout`). Once they're added, the page uses them too.

## With Claude

You need a Mac or PC (macOS, Windows or Linux), Python 3.9 or newer, git, [Claude Code](https://claude.com/claude-code) with a Claude plan that includes it, and a free intervals.icu account (Setup helps you make one). On Windows, install [Git for Windows](https://git-scm.com/downloads/win). Windows and Linux are supported as best effort: tested on macOS only so far.

It needs a computer that keeps your files; it doesn't run from the phone or claude.ai alone.

1. Clone this repo.
2. Open the repo in Claude Code, in the terminal or in the Claude Desktop app's Code tab (a Local session), and run `/setup`. It asks about your sports, Equipment and week, shows you the Week Templates it generates, then walks you through intervals.icu, the calendar feed and a test ride. You paste the API key into a local file yourself; it never goes in the chat.
3. Push `athlete/` to a **private** remote if you want a backup.
4. Run `/checkin` to plan your first week.

If you've already planned weeks on the page, move your `athlete` folder into the cloned repo before step 2: `/setup` finds your profile and asks what you want to change.

Run `/setup` again whenever your sports, Equipment or availability change.

### Each week

- **Sunday (or Monday morning):** `/checkin`. Review last week, choose a Level, approve the Week Plan, and it's pushed and committed to `athlete/weeks/`.
- **Mid-week, if needed:** `/adjust`. Reshuffle the rest of the week and re-push it.
- **Whenever you want something the Bank lacks:** `/add-workout`. Describe it or paste your own routine; it's checked against the Bank's principles and saved to `athlete/bank/`.

Runs, swims, strength, mobility and walks aren't synced: you report them at the Check-in ([ADR 0002](docs/adr/0002-runs-reported-not-synced.md)).

On the go? Run `/remote-control` in a Slow Burn session on your computer and carry on from the Claude app. The computer has to stay on.

## License

[MIT](LICENSE)
