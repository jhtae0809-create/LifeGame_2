# LifeGame User Guide

_Last updated 2026-12-03. This guide is updated whenever a feature is added or changed._

## 1. What is LifeGame?
LifeGame turns your day into an RPG, run by a Telegram bot.
- Tell the bot what you did in one line, and your character earns XP.
- Studying raises 🧠 Intelligence. Working out raises 💪 Fitness.
- Every night, a diary of your day is written to your Obsidian notes.

You just chat. The bot does the counting and the writing.

## 2. Getting started
- Open the bot (@Jhtae_Lifegame_V2_Bot) in Telegram and send `/start`.
- It asks your name, then offers a 2-minute tutorial. Each step teaches one thing by having you do it
  (log something, open /status, add a to-do, open /plan, follow a briefing topic, write your diary). Skip a step or the whole tutorial anytime.
- The tutorial only covers what your level has unlocked. When you level up, it offers a short walkthrough
  of the new feature on your next message or `/status`, wherever the XP came from (demo XP too).
- When the last step is done, it says "✅ Walkthrough done" with your level and the next unlock.
- `/tutorial` replays everything up to your level. `/tutorial current` shows only what your level just unlocked.
- The bot answers only its owner. Messages from anyone else are ignored.

## 3. Everyday use: just talk
No commands needed. Send what you did, the way you would text a friend:
- "Did my DS330 homework for 2 hours"
- "Gym for an hour"
- "Had dinner with friends"
- "Going to bed"

The bot replies right away:
> 📝 Logged · 🧠 Intelligence +36 XP (Lv.3 · 45/300)

- **AI understands** the message: what kind of activity, how hard, and how long.
- **Python does the math**: the same activity always gives the same XP.
- If something was logged wrong, send `/undo` to take back the last entry.

### Agent mode (default) and manual mode
In **agent mode** you can talk to the bot like a person. It works out what you mean:
- "My class just ended" → logged, XP added.
- "I have a meeting with my professor tomorrow" → it asks to add it to your calendar, and asks the time.
- "Finished gym. Remind me to buy protein" → logs the workout, then offers to add the to-do.
- **Tense comes first.** Anything said in the past or as ongoing is a report, never a plan, whatever the clock says:
  - "I started doing projects from 1PM, still doing it" at 4 AM → a session that started yesterday 13:00
    ("backdated to Sat 13:00"). It still pays XP when you end it, even though it started more than 12 hours ago.
- Only a time with no tense and no day ("3:20-5:30 symposium talk") is checked against the clock:
  - already over → logged as done;
  - still ahead today → it asks **📅 Plan it / ✅ Already did it / Neither**;
  - "tomorrow 3:20-5:30 …" → offered as a calendar event for tomorrow.
  If it offers a calendar event whose time has already passed, you get **✅ Log it / 📅 Add anyway / No**.
- **It knows your calendar** (last 24 hours and next 7 days). Report something that's on it and it's matched:
  - "15:00-16:00 meeting with my teammate" or "had the meeting with my teammate" →
    **📅 "Meeting with teammate" (Sat 12/05 15:00–16:00) marked done on your plan.**, then logged with XP.
    `/plan` and the diary's plan vs actual show it as "Done (you confirmed)".
  - A time you give must fit the event: "4-5pm meeting" won't match a 15:00–16:00 meeting.
  - Something already on the calendar is never added twice. Ask to add it again and you get
    **📅 Already on your calendar: …**. Titles must share a word and the same numbers, so "DS 330 hw6" matches
    "DS 330 Hw6", but "DS 330 presentation" is not "DS 402 Presentation".
- **List several things at once** ("Today I have to do A, B, C and D"): you get one question per item, and every
  question's buttons keep working, in any order. Items already on your calendar get an "Already on your calendar" line instead.
  To give one of them a time, swipe left on that question (Telegram reply) and type the time, like `4pm`.
  If only one question is waiting, just type the time.
  - To do this, agent mode sends your calendar event titles and times to the AI that reads your message.
- A vague line that earns no XP ("professor was brutal today", "4-5 went ok") is checked against today's calendar.
  If an event fits the time (and shares a word with it, or you gave a time), the bot asks
  **📅 Is this "Meeting with professor" (16:00–17:00) from your calendar?** — **✅ Yes, I did it** marks that event
  done in `/plan` (shown as "Done (you confirmed)") and logs it as that activity, so the XP is settled. **No** keeps it as a note.
- "How do I add a quest?" → explains (and says which level unlocks it).
- "Show me my stats" / "How much did I code today?" → shows it.
- It remembers your last 4 messages and its replies (even from yesterday or earlier). A short follow-up like "?" or "no, it isn't" is answered about
  its last reply, and nothing gets logged twice.
- A photo with a caption ("lunch: chicken bowl") is logged like a message when no quest is waiting for proof.

Anything that changes your data (adding events or to-dos) waits for your **Add / All day / No** button.
It can never reset the game, delete data, or give XP. Those stay as commands: say "cancel that" and it points you to `/undo`, which takes back your last entry.

`/reset_game` wipes stats, XP, gold, titles and quest history (it asks first).

In **manual mode** every message is just logged as an activity. Switch with `/mode manual` or `/mode agent`.

## 4. Seeing your character
- `/status` shows your status window: six stats, levels, and XP bars.
- Stats: 🧠 Intelligence · 📋 Diligence · 💪 Fitness · 🔥 Mental · 🤝 Social · 🌱 Self-Care

## 5. Features unlock as you level up
You don't get everything at once. New features open as you grow.

| Level | Unlocks |
|---|---|
| Lv.1 | Logging, status window, nightly diary, bedtime quest, `/plan` (to-do + calendar), reminders, morning briefing + audio, agent mode |
| Lv.4 | Wake-up quest (say "I'm up" on time for a reward) |
| Lv.5 | Food and calorie log (`/eat`, `/kcal`) |
| Lv.6 | Penalties: failed quests now cost XP |
| Lv.7 | Daily quests |
| Lv.8 | Sudden quests |
| Lv.9 | Gold shop, titles, passes |
| Lv.10 | Weekly and main quests, money tracking |

Each level-up also gives gold. Spend it in the shop on rewards you give yourself, like "30 min of games" or "1 hour of Netflix".

### Special XP for demo
Want to show every feature without leveling up first? On the computer, before the demo, run:
```
cd ~/projects/LifeGame_v2 && .venv/bin/python -m processor.demo_xp
```
1. You get enough special XP to reach Lv.10 (everything unlocked), for 7 days. `--xp 10000 --days 3` sets your own amount.
2. `/status` shows it on its own line: **🎬 Special XP for demo +33243 (until 12/13)**. It's never mixed into your stats or the XP ledger.
3. It only raises your player level. Penalties still follow your real level, so a demo never costs XP.
4. It ends by itself. To end it now: `.venv/bin/python -m processor.demo_xp --off`. Check it with `--show`.

## 6. Quests
- **Routine quests**: habits with a deadline, like bedtime and wake-up. Send "going to bed" before the deadline to get the reward.
- **Daily quests**: today's missions. Anything not done is marked failed at the nightly check.
- **Sudden quests**: surprise offers during the day. Accept within 15 minutes for double XP.
- **Weekly and main quests**: this week's goals and your big long-term goals.
- Taking a break? `/pause 3d` turns on vacation mode. No penalties while it is on.

## 7. Your day: `/plan` (to-do + calendar in one place)
`/plan` shows one screen:
- **Schedule**: today's calendar events, each judged against what actually happened:
  > 📉 14:00–17:00 Assignment → Claude Code 1h 10m (−1h 50m)
  - Events with "sleep" are compared with when you actually fell asleep.
  - Events with "gym" check for a workout log around that time.
  - Events with "study", "assignment", "coding", ... are compared with your computer work time.
  - Other events (flights, meetups) are just listed.
- **To-do**: today's tasks, with a ✓ button to check each one off. Overdue tasks are listed too.
- **Next 7 days**: upcoming events and tasks.

Add a task with `/plan buy groceries tomorrow` (several at once: `/plan groceries; dentist friday`). In agent mode you can also just type it.
(`/todo` was merged into `/plan`. The old `/todo` still works.)
With Google Calendar connected, a task is saved as an all-day event on your calendar, so it shows up on your
phone too. Before that, it is kept inside LifeGame.

**Reminders**: 60 and 30 minutes before each timed event, the bot sends you a reminder.

**How did it go?** When a timed event ends, the bot asks once: `📅 How did "Meeting with teammate" (15:00–16:00) go?`
- **✅ Done** checks it off on `/plan` and logs it, so you get XP for it.
- **🌓 Partly** logs it (XP for what you did) but leaves it unchecked.
- **❌ Skipped** only writes a note. No XP, no penalty.

You can also just type what happened instead ("meeting went well") — the agent matches it to the event.
No question comes for events you already reported, sleep events, all-day events, or while `/pause` is on.

### Morning briefing (with audio)
Every morning at 9 the bot sends your briefing as a few short messages (today's timed events, then today's and
overdue to-dos, then one message per topic you follow) with news (new popular GitHub repos from the last week and Hacker News stories from the last 3 days,
each with a one-line note and its link). Right after it comes an English audio version you can play like a
short podcast.
- `/interest add ai agents` follows a topic (up to 5). `/interest remove ai agents` drops it. `/interest` lists them.
- `/brief` sends the briefing right now.
- `/listen` reads your latest diary aloud.
- The briefing never sends your calendar titles to the AI. Only the public news items are summarized.
- The last message may be a **📣 Sponsored** line from a shop (demo shops for now). It is picked by plain keyword
  matching on your interests, today's schedule and to-dos, on this computer.
  The shop never sees your data, only how many times its line was shown. Nothing matches → no ad.
  (Agent mode is different: it shows the AI your calendar so it can match what you report.)
- Vacation mode (`/pause`) skips the morning briefing. It also waits until you finish the tutorial, and if you
  already used `/brief` that day, the 9 o'clock one is skipped.

## 8. Other logs
- **Food**: `/eat chicken bowl` → AI estimates the calories and shows progress toward your daily goal (2,200 kcal).
- **Money**: `/spend 12000 lunch`, `/income 500000 part-time`, and `/money` for this week's in and out.
- **AI use**: `/ai` shows today's Claude Code work time per project, plus how long the Claude app was on screen
  (Mac and iPhone, from Screen Time). The Mac Claude app also holds the Code tab, so the two can overlap.
  `/ai week` covers 7 days. `/cost` shows today's AI cost.
- **Screen time and sleep**: `/apps` shows minutes per app today (from 4 AM) on your iPhone and your Mac, and last night's sleep.
  `/apps yesterday` or `/apps 12/5` shows a past day. The nightly diary gets a 📱 line with the top 3 apps per device.
  Screen time comes in by itself (see *Screen time* below); sleep comes from the iPhone Shortcut.

### From your iPhone (Shortcuts, no typing)
Your iPhone can log things by itself. Each Shortcut saves one tiny JSON file into
**iCloud Drive → LifeGame → inbox**. The Mac bot checks that folder every minute, logs the file, and moves it to
`done/` (or to `bad/` if it can't read it). Any file name works; a file must be under 2 KB.

You build one small Shortcut, then an Automation that runs it. It ends with a three-step save, explained first.

#### The common ending: save the JSON into the inbox
After the **Text** action that holds the JSON, add:
1. **Format Date** — Date: *Current Date*, Format: *Custom*, Format String: `yyyyMMdd-HHmmss`.
2. **Set Name** — Input: the *Text*, Name: `sleep-` + *Formatted Date* + `.json`.
   A unique name means two files fired in the same minute never overwrite each other.
3. **Save File** — Input: *Renamed Item*. Tap the arrow to expand it:
   - **Ask Where to Save**: off
   - **Destination**: tap the folder, pick **iCloud Drive → LifeGame → inbox** (make the folders in the Files app first if they're missing)
   - **Overwrite If File Exists**: off

To put a variable (a time, an amount) inside the Text box, tap where it goes and pick it from the variable bar above
the keyboard. Keep the quotes exactly as shown: a stray `"` makes the file land in `bad/`.

#### 1. Sleep (checks off the Wake-up quest)
Shortcut name: **LG Sleep**
1. **Find Health Samples** — Type: *Sleep Analysis*. Add filter *Start Date is in the last 1 day*.
   Sort by *Start Date*, Order *Oldest First*.
2. **Get Item from List** — *First Item* (from Health Samples) → **Get Details of Health Sample** → *Start Date*.
   Then **Format Date** — Custom `HH:mm`. This is your bed time.
3. **Get Item from List** — *Last Item* (from the same Health Samples) → **Get Details of Health Sample** → *End Date*
   → **Format Date** — Custom `HH:mm`. This is your wake time.
4. **Text**: `{"kind": "sleep", "bed": "<bed time>", "wake": "<wake time>"}` (put the two formatted dates in the brackets' place).
5. The common ending, with the name `sleep-`.

Automation (Automation tab → **+** → **Alarm** → *Is Stopped*, pick your morning alarm; or **Sleep** → *Wake Up*
if you use a Sleep schedule) → **Run Immediately**, *Notify When Run* off → choose **LG Sleep**.
No Apple Watch? The iPhone still records "In Bed" from your Sleep schedule, which is enough.

#### 2. Screen time (no Shortcut needed)
`/apps` reads Apple's own Screen Time records on the Mac: every app open and close, to the second, for this Mac
and for your iPhone. Turn it on once:
1. **iPhone**: Settings → Screen Time → **Share Across Devices** on (same Apple ID as the Mac).
2. **Mac**: System Settings → Privacy & Security → **Full Disk Access** → **+** → press ⌘⇧G and paste
   `~/.pyenv/versions/3.12.4/bin/python3.12` → Open → switch it on. (This is the python the bot runs with; without
   it, macOS blocks the bot from reading Screen Time.)

The iPhone part arrives through iCloud and runs a few hours behind, so `/apps` shows "synced up to HH:MM".
It syncs when the iPhone is unlocked, on Wi-Fi and charging, so a night's use may only show up the next day.
System screens (lock screen, Control Center, …) are left out. Many short checks add up: four 30-second looks = 2 min.
Until step 2 is done, `/apps` says so and falls back to any app open/close Shortcuts you made earlier.

#### Check it works
1. Open each Shortcut and press ▶ once by hand (for Sleep, last night's data is used).
2. Within a minute, sleep gets a Telegram reply.
3. Nothing came? Open **Files → iCloud Drive → LifeGame → inbox**. A file still sitting there means the Mac hasn't
   synced yet (is it awake and online?). A file in `bad/` means the JSON was off; compare it with the examples above.
   The noon self-check also sends a 🚨 if the Mac can't read the inbox folder.

Sleep from a Shortcut checks off the Wake-up quest just like typing it. The same sleep sent twice counts once. (Apple Pay payments are off for now.)
App names are only stored, never sent to the AI.

### Ask Claude about your data (read-only)
Claude Code and Claude Desktop can read your LifeGame data through a small read-only server (`mcp_server.py`).
Open Claude Code in the LifeGame_v2 folder and ask things like "how did my week go?" or "what's still on my to-do list?".
It can see your status, raw logs, diaries, to-dos, screen time, and AI work hours. It can't change anything.

## 9. What happens every night
The bot closes out your day:
1. Writes a diary in your Obsidian `Dailynotes/<date>.md` (the vault's daily notes folder) from today's messages. A new note starts from your DailyTemplate;
   the bot only writes the 🎮 diary block, so anything you write in the note yourself stays. Your AI time (from 4 AM to 4 AM) goes in as a 🤖 line at the top and one line in the list: Claude Code per project,
   and the Claude app on screen per device (needs Screen Time access, see section 8).
2. Adds today's XP, quest results, and the plan vs actual table.
3. Sends you a summary on Telegram, with tomorrow's routines.

Don't want to wait? `/diary` writes it now.

### Past diaries
- `/diary 2026/12/5` (or `/diary 12/5`, `/diary yesterday`) shows the diary saved for that day.
- Add `redo` to rewrite it from that day's logs: `/diary 12/5 redo`. Handy when you confirmed a
  calendar event later, or stayed up past 4 AM: the day ends at 4 AM, so `/diary` at 5 AM writes the new day.
- Rewriting only replaces the diary block. XP, quests and calories are not settled again.

### Daily check (noon)
At 12:00 LifeGame checks itself. If everything is running, you get nothing. If something stopped
(the bot, last night's diary, or the iCloud inbox), a 🚨 message arrives with sound and says which one.
If the bot is down, the message has the one command that restarts it.

## 10. Command cheat sheet
| Everyday | Sometimes |
|---|---|
| (just talk) log, plan, or ask | `/undo` take back the last entry |
| `/status` status window | `/pause` vacation mode |
| `/plan` today: schedule, to-do, next 7 days | `/shop` `/buy` reward shop |
| `/plan <task>` add a task | `/titles` titles |
| `/tutorial` replay the tutorial | `/mode agent` / `/mode manual` |
| `/quests` `/daily` quests | `/help` all commands |
| `/eat` `/kcal` food | `/ai` `/cost` AI usage |
| `/brief` morning briefing now | `/interest` briefing topics |
| `/listen` hear your diary | `/apps` screen time and sleep |
