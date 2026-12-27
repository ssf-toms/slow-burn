# Connecting intervals.icu

[intervals.icu](https://intervals.icu) is a free training calendar website. Connected to it, Slow Burn can put your week on your calendar, pass rides on to your trainer app, and read back the rides you did. You can plan and follow your weeks without it.

It takes about 15 minutes, and you do it once. Skip any step you've already done.

## 1. Make an account

1. Open <https://intervals.icu> and sign up, or sign in.
2. If you ride, open <https://intervals.icu/settings> and look under Ride. Your FTP is in the Power level settings, and your heart rate numbers are in the HR Zone settings. Make them the same as in your Athlete Profile. A rough guess is fine.

## 2. Link your trainer app and Strava

Skip what you don't use.

- **MyWhoosh,** if you ride on a smart trainer: sign in at <https://www.mywhoosh.com> and open your account's connection settings (look for Connections or Integrations). Choose intervals.icu and approve it with the same intervals.icu account. Planned rides reach MyWhoosh up to 7 days ahead, and finished rides come back.
- **Strava:** open <https://intervals.icu/settings> and look at the 3rd party connections. If Strava is already connected, leave it: disconnecting it can remove the history it brought in.

## 3. Copy your athlete ID

1. Open <https://intervals.icu/settings> and scroll down to Developer Settings.
2. Copy your athlete ID. It looks like `i12345`, and it isn't a secret.
3. Give it to Slow Burn: type it on the Connect page, or tell Claude if you're using `/setup`. You can also put it in the file `.env` in the Slow Burn folder yourself, as the line `INTERVALS_ATHLETE_ID=i12345`.

## 4. Save your API key

The API key is like a password for your account. It goes in one file on your computer, and nowhere else: never into a web page, a chat or an email.

1. In Developer Settings, create an API key if there isn't one, and copy it.
2. Open the file `.intervals-key` in the Slow Burn folder with a plain text editor, such as TextEdit or Notepad. The Connect page can make the empty file for you, and shows where it is. Its name starts with a dot, so your computer may hide it. On a Mac, press Cmd+Shift+. (full stop) to show hidden files. On Windows, choose View, Show, Hidden items.
3. Paste the key as the only line, and save.

If the key ever ends up somewhere it shouldn't, delete it in Developer Settings and make a new one.

## 5. Check the connection

Press "Check connection" on the Connect page, or run `python3 scripts/icu.py whoami` in the Slow Burn folder (on Windows, `py scripts/icu.py whoami`).

- **No API key:** `.intervals-key` is empty, or wasn't saved.
- **The key was rejected:** copy it again from Developer Settings, and save the file again.
- **The athlete ID is a different one:** use the ID it shows you.

## 6. See your week in your own calendar

1. Open <https://intervals.icu/calendar>, choose Options, then Export Calendar, and copy the link. Anyone with the link can see your calendar without signing in, so keep it to yourself.
2. Add it to your calendar app. Look for "subscribe", "add calendar from URL" or "from internet".
3. Name it Training, and pick the shortest refresh time on offer.

In Apple Calendar it's File, then New Calendar Subscription. In Google Calendar it's the + next to Other calendars, then From URL.

## 7. Try it out

The first week you send is a good test. If you'd rather try with one short ride first:

1. Run `python3 scripts/icu.py test-ride 2026-11-03` with tomorrow's date. It prints a number: keep it for the last step.
2. Look for "Setup test (delete me)" on tomorrow, in your calendar app after a refresh, and in your trainer app if you use one. It can take a few minutes.
3. Run `python3 scripts/icu.py delete-event` followed by the number.
