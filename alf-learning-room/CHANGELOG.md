# Changelog

## 0.16.8
- Checked facts now really come first: matches from the facts shelf are put ahead of the manuals and other shelves (by score alone a manual page pushed the Apple TV re-pair fact out). VERSION constant tidied (it still said 0.16.3).

## 0.16.7
- New library shelf facts: checked fact cards about his own devices (RS90 remote and TV first), each checked by Claude against the maker's pages or his device notes. Looked up straight after house-rules, before the manuals (Michael 31 Dec 2026, his Q1 A). Unsure cards stay off.

## 0.16.6
- "How Alf is doing" for My Alf (Michael 31 Dec 2026, his Look D): status passes on doing.json from the Mini PC.

## 0.16.5
- New library shelf house-rules: Michael's own rules and decisions, and Claude's notes about his home and every device. Looked up first in chats and practice.

## 0.16.4
- Fix: the learning step no longer overwrites answers and right/wrong marks made while it was thinking (it re-reads the lists and only adds its new notes and questions). This stopped answered questions coming back as repeats.

## 0.16.3
- His card marks are kept in the add-on's own data folder (the shared folder is read-only in here) and read by the Mini PC through GET /api/whatido-marks.

## 0.16.2
- Michael 30 Dec 2026 (his Q1 D): busy all day too, the same jobs as at night in small batches, about 80% of the laptop (the laptop's own cap is now 80%); fans stay on the laptop's own control by day; the heat rest applies by day too.
- His A: stops while he chats and starts again by himself 3 minutes after his last message (was 5).
- "What I'd do" practice cards (his Q2 B, look C): cards and Claude's marks from the Mini PC in whatido.json, shown in status; his Right/Wrong through the note mark route, kept in whatido-marks.json. Pretend only, nothing switched.

## 0.16.1
- My Alf Chat 4 (Michael 28 Dec 2026): a quiet route for Alf's part in a group Discuss or Consensus round (his first answer, his review, or the final combined answer). Nothing is saved to his My Alf chat, and nothing is offered or switched.

## 0.16.0
- Alf sees his whole home (his Q2 A): a new "his-home" shelf with every device, its room, its parts and readings, what it works with, and every automation, script and group.
- Lights (Michael 28 Dec 2026, his Q3 B 'all the lights' + Q4 A): when he asks Alf to switch a light, Alf asks Claude Code to check it is safe and sensible, and does it straight away after Claude's yes, without asking him. Claude's no, or no answer in 10 minutes, leaves the light as it is, and Alf says so in the chat. The never list, 'stop switching' and 'never while he is asleep' still come first, checked again at the moment of doing it. Other kinds of device still wait for his own yes.

## 0.15.8
- When Alf answers with only a list of A/B/C choices, the list is still cut (Michael's rule), but he is now asked once more to answer in plain sentences, so the answer is no longer just 'Let me check...'.

## 0.15.5
- Version label inside the program brought up to date (0.15.4 still reported 0.15.3).

## 0.15.4
- Power cut (Gemini's idea, Michael's A 27 Dec 2026): while the house power cut flag is on, Alf does no brain jobs (like when the laptop is on battery); the light code-only jobs carry on, and chat still works.

## 0.15.3
- The 'lessons' shelf is in the list of shelves Alf loads (0.15.1 looked it up but never loaded it).

## 0.15.2
- The library is re-read (only changed shelves) at most every 5 minutes when Alf looks something up, so each new lesson reaches him within minutes instead of the next night.

## 0.15.1
- Claude's lessons (Michael 27 Dec 2026, his Q2 A + Q3 B): the new 'lessons' library shelf (made-up Home Assistant problems Alf has practised, with Claude's answers) is looked up in chats, like the manuals.

## 0.15.0
- The weekly Brain test (Michael 27 Dec 2026, his Q1 A): /api/exam asks one test question through exactly the same prompt as a real chat (memory, readings, house history, library, character), with nothing saved, offered or switched. Only Claude Code can call it. The chat prompt is now built in chat_prompt(), shared by the chat and the test.
- Status gives the Brain scores (brain.json, scores only) for My Alf's new Brain page.

## 0.14.0
- On and off history (Michael 27 Dec 2026, his Q1 A + Q2 B): lights, every presence zone on its own, TVs, doors and windows, fans, heating (when it was actually heating), Milo's room and the rest are read from the long-term store (InfluxDB) with Alf's own look-only login (/config/influx.json, private). Code works out each day's times on, time on in all, first on and last off, and drop-outs; the brain only writes patterns. Records go back to 23 Oct 2026.
- Three tracks with their own bookmarks: useful number readings, on and off devices, then batteries and light levels last (they start once the first two are up to date). The 0.13.0 bookmark carries on as the first track; that week starts again from part 1.
- Faster at night (his words: "Surely it's better to go a lot faster at night?"): while he sleeps, 4 busy jobs in 9 read the house history back to back. One piece at a time (a lock), so the daytime step and the night jobs never read the same piece twice.

## 0.13.1
- A learning step every 2 minutes while Michael is up (was 5; still every 15 while he sleeps). His Q1 A, 27 Dec 2026. The laptop's heat guard keeps the processor and graphics card inside their limits.

## 0.13.0
- The history sweep (Michael 27 Dec 2026: "give him the full history to look at"). Home Assistant's detailed history only keeps 2 days, but its hourly averages for number readings go back to 1 Sep 2026. Alf now works through ALL of it with a bookmark: week by week from the first week (7 readings per step), then month by month for longer patterns, then each new week and month as it ends.
- While history is left, 3 learning steps in 4 read the history; the 4th still learns from the last 6 hours (areas take turns on their own count).
- Code works out each day's low, high, average and the usual time of day; the brain only writes patterns. Faults Claude wrote down from that time, and his own device notes (2 matching words, same room), come along to explain odd readings.
- A note from the history waits until it shows up in 2 different weeks (or months) before it reaches Michael's list. The bookmark only moves on after the brain answered.
- Status: history_sweep (done, left, from, now). Spare-copy test: one step 24 seconds on the laptop.

## 0.12.5
- A small learning step every 5 minutes while Michael is up (still every 15 while he sleeps). His Q1 B, 27 Dec 2026.

## 0.12.4
- Switch words (27 Dec 2026, from the first busy test): "unplug the ...", "kill the power to ..." and "cut ..." now offer to switch the plug off (before, they offered nothing). A plain "switch off the bedroom air purifier" still means the purifier itself (his rule: the plug only when he says plug).
- Busy-mode rewording checks skip a rewording that adds or drops the word plug, as that names a different device (it had wrongly counted Alf's right pick as a miss).

## 0.12.3
- Gentle learning all day (Michael's Q3 A, 27 Dec 2026): while he is up, the laptop plugged in and not warm, Alf does one short job a minute (3 checked commands, practising a miss, 2 device readings, 1 command in other words; each 3-14 seconds) at the laptop's normal speed, and stops for 5 minutes whenever he chats. Night busy mode is unchanged. The laptop's own heat guard keeps the processor and graphics card under 75% of their top temperature.

## 0.12.2
- The five parts still missing from Michael's lists, all at once (his Q1 D): camera events in the round-ups (how often each camera saw movement or a person); rule ideas from his records each night (counted facts only, every number checked, kept for Claude, never added by themselves); Alf goes back to the last good set of his examples by himself when Claude's change scores worse, then re-tests; a fast setting (one or two facts are written by code at once, short time limits for small wording jobs; the thinking window stays 8192 so the brain is never reloaded); Bluetooth facts on the house reference sheet (v2).
- Busy while he is asleep (his Q2 D): when Sleep as Android says he is asleep (night or nap), the laptop is plugged in and not hot, Alf works back to back with a 15-second rest: more of his checked commands, his commands in other words (must still pick the same device), checks that he reads real devices right, practising misses, learning steps and the nightly rule ideas. Still look only, one job at a time; rests 5 minutes if a laptop part gets near its limit. Day pace is unchanged.

## 0.12.1
- The rest of Michael's parts 4 and 5 (his Q1 B, 27 Dec 2026). Patrols every 15 minutes, code only and look only: batteries draining fast (10 points in 24 hours, charged things skipped), his main devices dropping out 3 times in 24 hours or offline for a day, heating on while a window in that room has been open 10 minutes, power jumps well above a reading's own 7-day highest, automations switched off, failing to load or gone. Put-away things are never reported (put_away.json). Findings go into the round-ups (first) and briefings, at most once a day each; no phone messages.
- Morning (08:30) and evening (17:00) briefings made ready before he asks; "briefing", "what did I miss" or "catch me up" answers at once.
- Commands that worked after his yes are kept privately (verified.jsonl); every 5th kind of sentence is a kept-apart test set. The golden set plus the test set run every Sunday 04:00 and whenever Claude changes his examples; a score below the best is a round-up warning so Claude undoes the change.
- Near-repeat notes in his long memory listed each night at 03:45 for Claude to check (tidy.json); nothing changed by itself.
- On the laptop the brain now stays loaded for the laptop's own 30 minutes (was cut to 5 by Alf's requests).
- New shelf name ready for his devices' manuals, people's tips and app buttons ("manuals").

## 0.12.0
- Grounded idle jobs instead of self-study (Michael's plan, Q1 B, Q2 B, and his two addenda): a round-up every hour of new Home Assistant errors (from Claude's masked error watch), odd readings, devices that newly stopped answering and Alf's own failed jobs (the big kind overnight 23:00-07:00 UK); code gathers the facts, the brain only words them and must keep every number. Real checks of his 78 checked examples through the real switch picking, checked by code against Home Assistant's own devices and actions (6 every 30 minutes; golden set of 16). Real misses list with the right answer. Look only, time and word limits, 5-minute rest between jobs, one job at a time, never while he chats, during a test, on the mini PC or on battery. House reference sheet after the character sheet. Quick code answers for low batteries and "how's the house". Reading time logged to show prompt-cache hits. Fallback summary hours fixed (looks are every 15 minutes).

## 0.11.8
- Laptop part for My Alf (Michael's A + A): the engine report now includes the laptop's own watch (fans, processor, graphics card, storage, power, busiest programs, brain, fan diary, last 24 hours), and Alf tells the laptop which job he is doing while its brain works, so the fan diary can say why the fan sped up.

## 0.11.7
- Day-by-day lines from his apps (tablets, sleep, health, watched, takeaways) leave the long memory; when he asks about a day (today, last night, Tuesday, 24 Dec) Alf reads that day's lines by date (Michael's A).

## 0.11.6
- Alf's own notes about one time or the last few hours (a spike, last night's sleep) stay out of his long memory; readings are looked up live (Gemini's tip, Michael's yes).

## 0.11.5
- Every 4th thing Michael says, Alf gets a short reminder (stay short, British English, UK time, no guessed numbers, one catchphrase at most). Gemini's tip; in a 12-turn test it halved repeated catchphrases.

## 0.11.4
- Status shows the right version.

## 0.11.3
- Alf's own brain (8B on the laptop) now also picks which switch Michael meant, reading his own checked request examples first (shelf his-requests). Spare-copy test: 155 of 155 right, no brain swap.
- "The hall fan" means the fan itself; its plug only when he says plug (his answer, 26 Dec 2026).
- Two of the same kind in one room and he did not say which (Living Room Fan / My Fan): Alf asks "which one?", then offers the one he names. Put-away devices are never a choice.
- New shelves read in chats: UK bank holidays, every room and its devices.

## 0.11.2
- The status page now shows the right version number.

## 0.11.1
- The 4B Home Assistant brain on the laptop only picks which switch Michael meant (faster). Alf's own brain does all the talking; the never list still checks every pick. Laptop off = his usual brain.

## 0.11.0

- Library shelves Claude builds from public downloads: Home Assistant's own help pages, examples from blueprints and other people's setups, and examples of what people say and the Home Assistant action it means. Looked up in chats (general, never about his house); re-read when rebuilt, no restart.
- Any reading in the house: the chat looks up the readings whose names match his words (read only).
- Switching after his yes: when he asks, Alf offers ("Shall I turn the ... on?") and does it only after "yes", within 5 minutes. The program checks the device is the one he named, refuses the never list and does nothing while he is asleep. Every switch is logged; My Alf can show the last ones and change his own never list.
- A new question that means the same as one already asked (in other words) is not asked again.
- House history search floor 0.60 -> 0.63 (unrelated questions were pulling entries in).
- Fixes from the spare-copy tests (26 Dec 2026): his own words decide on or off (asked "on", the brain offered "off"); any lock request gets a fixed "not allowed" answer and there is no lock reading, so Alf never says locked or unlocked; on/off readings come with what they mean (door "off = shut"); "shut", "warm" and similar words find the right reading; the A./B./C. choice list the brain tacks on is cut.
## 0.10.1

- One catchphrase at most in a reply, never the same as last time, and "Ha! I kill me!" never as the opening.
- Each night at 03:15 (laptop only) Alf reads the past faults in the house history and picks which reading would show each coming back; code checks the pick is the same device. A match on 2 looks in a row goes to Claude's check.

## 0.10.0

- House history: a private shelf of short entries Claude writes (what went wrong in the home and what fixed it). Alf looks it up in chats and adds it to unusual readings for Claude. Re-read whenever the file changes, no restart.

## 0.9.2

- A chat line with no new facts is marked as looked at, so it is not asked about again every 30 seconds.

## 0.9.1

- Status shows the right version.

## 0.9.0

- Company chats a few times a week (at most 3, one a day), only while Michael sits in his chair, awake, inside 11:00-14:00 or 19:30-21:30 UK, never while he watches full screen, never a follow-up if he doesn't answer.
- /api/say also takes reminders (up to 2 a day), the Friday round-up of new films and shows, and one-off lists, from Claude Code only; an urgent flag lets Home Assistant send it even while he watches.

## 0.8.0
- Alf talks by himself (step 3, his Q2 A): a morning hello at his first chair sit (My Chair zone on for 2 looks) or TV on between 5am and noon, and a hello after his afternoon nap (a Sleep as Android sleep that started 12:00-17:59) at his first chair sit or TV on within 4 hours. The facts (anything unusual overnight or while he slept, My Calendar today, three temperatures) are always said plainly; the laptop brain only adds a short opener with no house details. Never while he is asleep, once each a day. The 10pm round-up comes from Claude Code (POST /api/say, Claude only): sorted today, always "not confirmed yet", and anything that could not be sorted. All go in the My Alf chat; GET /api/said lets Home Assistant send one quiet message. Still look only.
## 0.7.0
- Alf spots anything unusual, energy jumps too (step 2). Once a day he works out each number reading's range at each hour of the day from Home Assistant's own hourly readings (4 weeks, read only). A reading beyond anything seen at that time of day in 4 weeks, on 2 looks in a row (30 min), is unusual; a one-look blip is forgotten. Plain counting, no brain. /api/unusual lists them in plain words; Claude Code answers each one (fine or problem, with the reason) through POST /api/unusual/<key>.
## 0.6.1
- Facts from the chat are steadier: worked examples, a second "did he really say this?" check, and every number or name in a fact must be in his own words (the first live run wrote 'likes the heating at 21°C' when he never said 21).
## 0.6.0
- Alf's bigger memory, step 1: the laptop brain pulls new facts out of what Michael says in the chat (up to 5 a message, health/money and other locked areas left out). Each one goes on his "to check" list as a chat note, so nothing reaches Alf's memory until he marks it right. Already-known or marked-wrong facts are left out. Laptop only: lines said while it is off wait until it is back.
## 0.5.2
- The weekly Clever test scores (clever.json, written each week from the mini PC side) are shown in the status, so My Alf can draw the score graph.
## 0.5.1
- My Alf can send Partly right as one word ("partly:" and his version), so it works before Home Assistant's next restart.
## 0.5.0
- Alf's full character (his yes 25 Dec 2026): chats send his character sheet first as a fixed message and the clock last (Gemini's speed tip), with extra chat rules. Only when he thinks on the laptop's bigger brain; on the mini PC's small brain he talks as before.
- Partly right (his A, 25 Dec 2026): a note can be marked partly right with Michael's right version. The old note is kept out (with his version as the reason) and his version becomes a "You told Alf" note.
## 0.4.8
- Michael 26 Dec 2026 (his Q2 A): Alf can think on the laptop's bigger brain (settings brain_url and brain_model). When the laptop does not answer, he uses the mini PC's small brain as before, by himself. His memory stays on the mini PC.
## 0.4.7
- Michael 26 Dec 2026 (his Q1 C, Q2 A, Q3 A): Claude Code may answer Alf's questions and mark his notes, only from Michael's own notes and records. Its answers are saved as "Claude answered from Michael's own notes and records"; every mark records who made it ("by"), so Michael can see and change it.
- A note marked wrong can carry the reason ("why"); Alf now sees WHY each wrong note is wrong, not only that it is wrong.
- Extra rules from Claude Code (rules.json in the add-on's private folder, each with its reason) are added after Alf's six simple rules, when he keeps making the same mistake.
## 0.4.6
- Michael 26 Dec 2026 (he marked 23 notes wrong in one morning): every learning step now shows Alf the notes Michael marked wrong, with "never say these again", plus six simple rules (one event is not a pattern, an unchanged reading means nothing happened, check the order of times, check against what Michael told you, use the real room names, no questions built on unchecked notes).
- A new note that means the same as a wrong note is left out; so is a question built on one (meaning measured by the memory model).
- Alf only brings a note once he has seen it on 2 different days; until then it waits in held.json (kept 7 days).
## 0.4.5
- His My apps (Michael 25 Dec 2026): Home Assistant sends each app's facts every 15 minutes (look only). New facts become notes Alf knows; a changed fact replaces the old one so he never holds two answers; the next learning step looks at the app that changed. Progress per app (facts in his memory) in the status.
- Health and money are no longer locked from Alf (his rule: full access to all his apps all the time).
- Chat memory updates run one at a time.
## 0.4.4
- New facts from his private teach list go into Alf's chat memory at the look that teaches them (before: only when the helper started). Michael 25 Dec 2026.
- The status page shows the right version number.
## 0.4.3
- A small learning step every 15 minutes (was 30), Michael 25 Dec 2026.
- With many device facts taught, each learning step always includes his own rules plus a fresh mix of right notes from the area being learned (was simply the newest 40).

## 0.4.2
- Hourly batches (Michael 25 Dec 2026): a device or fact in watch.json or teach.json with a "from" time stays out until that UK time, so new readings arrive a batch each hour.
- A small learning step now fetches only its own area's history, 40 devices at a time; when there is too much to read at once it starts at a different place each time so nothing is always left out.

## 0.4.1
- Alf can look at Michael's main devices (lights, TVs, movement, doors and windows, Milo, fans and appliances), listed in his private watch.json. Still look only.
- A small learning step only reads the area it is learning about, and the readings are kept to a size the brain can take in.

## 0.4.0
- Health and money can be unlocked (Michael 25 Dec 2026): the 'never talk about' line only names areas still locked; health and money join the learning turns.
- Reads Michael's rules from a private teach.json in the add-on's own config folder (read only, never in git) and keeps each once as a note he told Alf.

## 0.3.0
- Learns all day, slowly (Michael 25 Dec 2026): a look every 15 minutes, a small learning step every 30 minutes (2 notes and 1 question at most, one area at a time), using at most half the processor; waits while the mini PC is busy or Michael is chatting. The big 02:30 review stays.
- No near-repeats; never guesses why something happens; areas Alf cannot see yet get a question only.

## 0.2.0
- Engine numbers: processor, memory, temperature, disk, brain memory and answer speed, every 10 minutes, kept 7 days.
- Plain counting: exact on/off times and highs/lows from Home Assistant's own history (read only); the brain only words them.
- mem0 memory library (right notes only, never locked areas, quick add with no brain call) used by the new chat.
- Chat with Alf; the My Alf app can reach the API through Home Assistant's my_alf part.
## 0.1.1
- Reads its Home Assistant key from the add-on settings folder too, so the hourly look can read the house.
## 0.1.0
- First version: read-only access ladder, hourly look, nightly notes and questions from Alf, small private API for the My Alf app.
