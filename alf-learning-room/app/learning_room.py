"""Alf's Learning Room (Michael's home).

Reads Home Assistant (states, history, statistics). Since 0.11.0 (Michael 26 Dec 2026, Q1 A + Q2 A) the ONE write is
act(): a single turn on/off (or open/close) of one light, switch, fan, media player, input boolean or cover, only after
Michael says yes to Alf's offer in the chat, and only past gate() (fixed never list in code + his own list, never while
he is asleep). The brain never calls it.

Data lives in /data (the add-on's own folder, inside Home Assistant backups):
  ladder.json      what Alf may look at, with last checked
  readings.jsonl   hourly readings (never for locked areas)
  notes.json       Alf's notes about Michael and the home (new / right / wrong)
  questions.json   Alf's questions for Michael (at most 100 waiting)
  status.json      what Alf is doing now, last hourly look, last night's learning
  engine.jsonl     Alf's engine every 10 minutes (processor, memory, temperature), 7 days
  chat.json        his chat with Alf (last 300 lines)
  /config/rules.json  extra rules Claude Code gave Alf, each with its reason (private add-on folder)
  memory/          the memory library's store (right notes only, never locked areas)

0.2.0 (25 Dec 2026, Michael's Q2 C): engine numbers, plain counting (code works out the exact times from
Home Assistant's own history; the brain only puts them into words), the mem0 memory library, and a chat.
"""
import difflib
import hashlib
import json
import os
import random
import re
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
DATA = os.environ.get("ALF_DATA", "/data")   # a spare folder for tests
OPTIONS = os.path.join(DATA, "options.json")
LADDER = os.path.join(DATA, "ladder.json")
READINGS = os.path.join(DATA, "readings.jsonl")
NOTES = os.path.join(DATA, "notes.json")
QUESTIONS = os.path.join(DATA, "questions.json")
HELD = os.path.join(DATA, "held.json")   # notes seen on one day only, kept back until seen again on another day
STATUS = os.path.join(DATA, "status.json")
LOG = os.path.join(DATA, "learn-log.jsonl")
ENGINE = os.path.join(DATA, "engine.jsonl")
CHAT = os.path.join(DATA, "chat.json")
MEMORY_DIR = os.path.join(DATA, "memory")
NORMALS = os.path.join(DATA, "normals.json")   # 0.7.0: each reading's normal range for each hour of the day
UNUSUAL = os.path.join(DATA, "unusual.json")   # 0.7.0: readings outside their normal range, and what Claude said about each
APPS_DIR = os.path.join(DATA, "apps")   # facts from Michael's own My apps, sent in by Home Assistant every 15 min (his yes 25 Dec 2026)
VERSION = "0.16.8"
CHAT_LIMIT = 900   # 0.15.6 (his Q3 A, 27 Dec): most words a chat answer may have, so a loop can never run on

AREAS = {
    "day": "You and your day",
    "home": "Home and rooms",
    "milo": "Milo",
    "devices": "Devices",
    "health": "Health",
    "money": "Money",
    "likes": "Likes and dislikes",
    "people": "People",
}
MAX_WAITING_QUESTIONS = 100
QUESTION_SAME = 0.92           # 0.11.0: a new question this alike to an asked one is the same question (repeats measured 0.95-1.00)
NOTES_FOR_FULL_METER = 25      # right notes in an area that fill its "Knows you" bar
READINGS_KEEP_DAYS = 60
# Slow, all-day learning (Michael 25 Dec 2026: "let it run constantly but at a slower speed so it's just constantly learning")
LOOK_EVERY_MIN = 15            # a look round the home every 15 minutes (was every hour)
STEP_EVERY_MIN = 15            # a small learning step every 15 minutes, day and night (his B, 25 Dec 2026); the big 02:30 review stays
STEP_EVERY_UP_MIN = 2          # every 2 minutes while he is up (his Q1 A, 27 Dec 2026, was 5); still 15 while he sleeps; the laptop heat guard keeps it cool


def step_gap():
    return STEP_EVERY_MIN if asleep() else STEP_EVERY_UP_MIN
STEP_NOTES, STEP_QUESTIONS = 2, 1
# Michael 26 Dec 2026 (his A, after marking 23 notes wrong in one morning): never repeat a wrong note, and only bring
# a note once it was seen on 2 different days. Same meaning = memory-model likeness at or above these levels
# (measured on his real notes: true repeats 0.96-0.99, same topic but a different claim 0.92-0.95).
SAME_AS_WRONG, SAME_NOTE, QUESTION_ON_WRONG = 0.96, 0.95, 0.90
HELD_KEEP_DAYS = 7
GENTLE_THREADS = 4             # the brain uses at most half of the mini PC's 8 processor parts, so it is slower but gentle
BUSY_PROCESSOR = 60            # skip a step while the mini PC is busier than this (%), try again next time
FOCUS_ORDER = ["day", "home", "health", "milo", "money", "devices", "likes", "people"]   # locked ones are skipped
TEACH = os.environ.get("ALF_TEACH", "/config/teach.json")   # his private rules (addon_config folder, never in git)
CHARACTER = os.environ.get("ALF_CHARACTER", "/config/character.md")   # who Alf is and how he talks (his yes 25 Dec 2026), private
HISTORY = os.environ.get("ALF_HISTORY", "/config/history.json")   # 0.10.0: the house history Claude writes (his A 26 Dec 2026), private
HISTORY_VECS = os.path.join(DATA, "history_vecs.json")   # meaning of each history entry, worked out once
HISTORY_HINTS = os.path.join(DATA, "history_hints.json")   # 0.10.1: for each past fault, the reading that would show it back
HINTS_AT = "03:15"             # 0.10.1 (his Q2 A): each night on the laptop, after the 02:30 review
HISTORY_FLOOR = 0.63           # an entry is only used when it is this close in meaning to what he asked
WATCH = os.environ.get("ALF_WATCH", "/config/watch.json")   # his main devices for Alf to look at (his yes 25 Dec 2026), private
SUMMARY_MAX_CHARS = 6000      # keeps a learning step inside the brain's 8192 reading space now he sees many devices
ALLOWED_IPS = {"172.30.32.2", "172.30.32.1"}   # only Home Assistant (its ingress, and the My Alf app's my_alf part) may talk to the API
# Michael 26 Dec 2026 (his Q1 C, Q2 A, Q3 A + 'give Alf new rules ... and explain why'): Claude Code (inside the Alf Ai add-on)
# may answer Alf's questions and mark his notes, always with the reason, and add rules with a why. Looked up by name each time.
CLAUDE_HOST = "289857c9-my-claude-code-ui"
RULES = os.environ.get("ALF_RULES", "/config/rules.json")   # extra rules Claude Code gave Alf, each with its why (private)
CLEVER = os.environ.get("ALF_CLEVER", "/config/clever.json")   # weekly Clever test scores from the mini PC side (scores only, 0.5.2)
BRAIN = os.environ.get("ALF_BRAIN", "/config/brain.json")   # 0.15.0: weekly Brain test scores from the Mini PC side (scores only)
# 0.16.2 (Michael 30 Dec 2026, his Q2 B + Q1 C): "What I'd do" practice cards. The Mini PC (alf_whatido.py) writes the
# cards and Claude's marks here; Michael's own Right/Wrong from My Alf go to WHATIDO_MARKS (own data folder: /config is
# read-only in here), which the Mini PC reads through GET /api/whatido-marks.
# Pretend only: nothing on a card is ever switched.
WHATIDO = os.environ.get("ALF_WHATIDO", "/config/whatido.json")
DOING = os.environ.get("ALF_DOING", "/config/doing.json")   # 0.16.6 (Michael 31 Dec 2026, his Look D): "How Alf is doing", written by the Mini PC (alf_doing.py)
WHATIDO_MARKS = os.path.join(DATA, "whatido-marks.json")
# 0.6.0 (Michael 26 Dec 2026, Alf's bigger memory, agreed order step 1): the laptop brain pulls new facts out of what
# Michael says in the chat. Only on the laptop (the mini PC took 232 s for one sentence, 25 Dec). Each fact goes on his
# "to check" list like any note Alf works out himself, so nothing reaches Alf's memory until Michael marks it right.
CHAT_FACTS_MAX = 5            # at most this many facts from one message
# 0.7.0 (Michael 26 Dec 2026, agreed order step 2): Alf spots anything unusual, energy jumps too, and passes it to Claude.
# Plain counting, no brain: the normal range for each number reading at each hour of the day comes from Home Assistant's
# own hourly averages (kept for months; history itself only keeps 2 days). Outside it on 2 looks in a row (30 min) = unusual.
NORMAL_DAYS = 28              # days of hourly readings the normal range is worked out from
NORMAL_MIN_DAYS = 10          # an hour needs this many days before Alf judges it
UNUSUAL_LOOKS = 2             # looks in a row outside the range before it counts
UNUSUAL_KEEP = 300
UNUSUAL_MARGIN = {"W": 30, "°C": 1.0, "%": 5, "ppm": 100, "µg/m³": 10, "kWh": 0.5}   # least gap outside the range, by unit
CHAT_FACTS_BATCH = 5          # messages looked at in one go (older ones wait for the next pass)
# 0.8.0 (his Q2 A, 26 Dec 2026): Alf talks by himself: a morning hello, an after-nap hello and the 10pm round-up. They go
# into the My Alf chat; Home Assistant's my_alf part sends one quiet message to phone + tablet that opens My Alf.
TALK = os.path.join(DATA, "talk.json")
CHAIR = "binary_sensor.presence_sensor_fp2_presence_sensor_2_living_room_aqara"   # the My Chair zone of the Living Room FP2
TV = "media_player.oled_tv_living_room_lg"
ASLEEP = "binary_sensor.sleeping_bedroom_sleep_as_android"   # his sleep rule: asleep = Sleep as Android on, nothing else
MORNING_HOURS = (5, 12)       # first chair sit or TV on between 5am and noon = the morning hello (he is up 9-10am)
NAP_START_HOURS = (12, 18)    # a sleep that starts 12:00-17:59 is a nap (nights start 18:00-05:00)
NAP_HELLO_WITHIN = timedelta(hours=4)   # the after-nap hello comes at his first chair sit or TV on within 4 hours of getting up
# 0.9.0 (Michael 26 Dec 2026, Alf's extras): company chats "whenever he wants but not to close to a normal sleep time ...
# & if I don't reply then get him to just stop"; nothing while he watches full screen (HA's own check, below)
WATCHING = "binary_sensor.watching_full_screen_living_room_alf"
CHAT_WINDOWS = ((11, 0, 14, 0), (19, 30, 21, 30))   # well clear of his nap (3-5pm, up 5-7pm) and night (11pm-9am)
CHATS_A_WEEK = 3              # his "a few times a week"; never two on one day, never a second message if he didn't answer
CHAT_CHANCE = 1 / 90          # each 30 s look in a window while he sits in his chair: spreads them out at random
CHAT_WAIT_AFTER_UP = timedelta(minutes=90)
REMINDERS_A_DAY = 2           # his "up to 2 a day"
CHAT_STARTERS = ["Hello, pal! I was just thinking about Melmac. Do you ever wonder what's out there?",
                 "Michael! Quick question from your friendly alien: what's the best film you've seen this year?",
                 "Hello! I've been reading about Earth snacks again. Prawn cocktail crisps still number one?",
                 "Hi pal! If you could watch any old show again for the first time, which would it be?",
                 "Hello, Michael. Back on Melmac we had a saying: never trust a cat. Got any good sayings?"]
TOPIC_SKIP = re.compile(r"\b(ipswich|football|match|town|leiston|health|tablet\w*|pain|money|pound\w*|debt|bill\w*|pip|uc|doctor|gp)\b", re.I)
CHAIR_LOOKS = 2               # the chair zone on for 2 looks in a row (30 s apart) = he sat down, not a flicker
TALK_BUSY = threading.Lock()

LOCK = threading.Lock()
HISTORY_LOCK = threading.Lock()   # 0.14.0: one history piece at a time (learning steps and the night jobs both read it)


def now_uk():
    return datetime.now(UK)


def stamp():
    return now_uk().isoformat(timespec="seconds")


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def log(kind, **info):
    with open(LOG, "a") as f:
        f.write(json.dumps({"t": stamp(), "kind": kind, **info}, ensure_ascii=False) + "\n")
    print(stamp(), kind, json.dumps(info, ensure_ascii=False)[:300], flush=True)


def options():
    return load(OPTIONS, {})


def locked_areas():
    return set(options().get("locked_areas", ["health", "money"]))


def set_status(**changes):
    with LOCK:
        s = load(STATUS, {})
        s.update(changes)
        save(STATUS, s)


def env(name):
    """Add-on settings from Home Assistant; under s6 they may only be in its env folder."""
    v = os.environ.get(name, "")
    if not v:
        try:
            with open("/run/s6/container_environment/" + name) as f:
                v = f.read().strip()
        except OSError:
            pass
    return v


class ReadOnlyHA:
    """The ONLY way this add-on touches Home Assistant: read one entity's state."""

    BASE = "http://supervisor/core/api/states/"

    def get_state(self, entity_id):
        if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", entity_id):
            raise ValueError("bad entity id")
        req = urllib.request.Request(
            self.BASE + entity_id,
            method="GET",
            headers={"Authorization": "Bearer " + env("SUPERVISOR_TOKEN")},
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    def get_hourly(self, entity_ids, days, start=None, end=None, period="hour"):
        """Read Home Assistant's own hourly averages (min, max, mean) for number readings. One websocket question,
        recorder/statistics_during_period only: it reads, it never writes."""
        import base64, struct
        ids = sorted(set(e for e in entity_ids if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", e)))
        if not ids:
            return {}
        s = socket.create_connection(("supervisor", 80), timeout=60)
        try:
            key = base64.b64encode(os.urandom(16)).decode()
            s.sendall(("GET /core/websocket HTTP/1.1\r\nHost: supervisor\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += s.recv(4096)
            head, st = buf.split(b"\r\n\r\n", 1)
            if b" 101 " not in head.split(b"\r\n")[0]:
                raise OSError("websocket refused")
            box = {"b": st}

            def need(n):
                while len(box["b"]) < n:
                    chunk = s.recv(65536)
                    if not chunk:
                        raise OSError("websocket closed")
                    box["b"] += chunk
                out, box["b"] = box["b"][:n], box["b"][n:]
                return out

            def recv():
                data = b""
                while True:
                    h = need(2)
                    fin, op, n = h[0] & 0x80, h[0] & 0xF, h[1] & 0x7F
                    if n == 126:
                        n = struct.unpack(">H", need(2))[0]
                    elif n == 127:
                        n = struct.unpack(">Q", need(8))[0]
                    payload = need(n)
                    if op == 8:
                        raise OSError("websocket closed")
                    if op in (0, 1):
                        data += payload
                        if fin:
                            return json.loads(data.decode())

            def send(obj):
                d, mask = json.dumps(obj).encode(), os.urandom(4)
                n = len(d)
                hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536
                                       else bytes([0xFF]) + struct.pack(">Q", n))
                s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(d)))

            recv()
            send({"type": "auth", "access_token": env("SUPERVISOR_TOKEN")})
            if recv().get("type") != "auth_ok":
                raise OSError("websocket sign-in refused")
            ask = {"id": 1, "type": "recorder/statistics_during_period", "statistic_ids": ids, "period": period,
                   "start_time": (start or datetime.now(UK) - timedelta(days=days)).isoformat(timespec="seconds"),
                   "types": ["mean", "min", "max"]}
            if end:   # 0.13.0: a set stretch of the full history (the history sweep)
                ask["end_time"] = end.isoformat(timespec="seconds")
            send(ask)
            while True:
                r = recv()
                if r.get("id") == 1 and r.get("type") == "result":
                    return r.get("result") or {}
        finally:
            s.close()

    def get_history(self, entity_ids, hours):
        """Read (GET) Home Assistant's own history for a few entities: exact change times, nothing written."""
        ids = sorted(set(entity_ids))
        if not ids or not all(re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", e) for e in ids):
            return []
        start = (now_uk() - timedelta(hours=hours)).isoformat(timespec="seconds")
        out = []
        for n in range(0, len(ids), 40):   # 40 at a time keeps the web address short now he sees many devices
            url = ("http://supervisor/core/api/history/period/" + urllib.parse.quote(start)
                   + "?filter_entity_id=" + ",".join(ids[n:n + 40]) + "&significant_changes_only=0")
            req = urllib.request.Request(url, method="GET", headers={"Authorization": "Bearer " + env("SUPERVISOR_TOKEN")})
            with urllib.request.urlopen(req, timeout=60) as r:
                out.extend(json.load(r) or [])
        return out


HA = ReadOnlyHA()

# First access ladder = the readings Alf already sees in his chat (25 Dec 2026).
# value: "state" or "attr:<name>"; the asleep reading is health, so it is never stored while health is locked.
FIRST_LADDER = [
    {"entity_id": "sensor.heating_zone_temperature_bedroom_tado", "name": "Bedroom temperature", "area": "home", "value": "state", "unit": "°C"},
    {"entity_id": "climate.heating_zone_b_bedroom_tado", "name": "Bedroom heating", "area": "home", "value": "attr:hvac_action"},
    {"entity_id": "sensor.heating_zone_temperature_living_room_and_kitchen_tado", "name": "Living Room and Kitchen temperature", "area": "home", "value": "state", "unit": "°C"},
    {"entity_id": "climate.heating_zone_lr_k_living_room_and_kitchen_tado", "name": "Living Room and Kitchen heating", "area": "home", "value": "attr:hvac_action"},
    {"entity_id": "weather.home", "name": "Outside weather", "area": "home", "value": "state"},
    {"entity_id": "weather.home", "name": "Outside temperature", "area": "home", "value": "attr:temperature", "unit": "°C"},
    {"entity_id": "binary_sensor.sleeping_bedroom_sleep_as_android", "name": "Michael asleep in bed", "area": "health", "value": "state"},
]

# Facts Michael has already given (his rules), so they start as right. No health details.
FIRST_NOTES = [
    ("day", "Michael usually gets up between 9 and 10am UK time."),
    ("day", "Michael usually has an afternoon nap in bed sometime between 3 and 5pm, and gets up again between 5 and 7pm."),
    ("day", "Michael's night sleep is usually sometime between 11pm and 9am."),
    ("day", "Going to bed is not always night time: in the afternoon it is usually his nap."),
    ("home", "Michael's flat is his whole world, so comfort, peace and quiet come first."),
    ("home", "The rooms are Living Room, Kitchen, Hall, Bedroom, Toilet and Outside."),
    ("home", "Michael likes slow, gentle lighting."),
    ("milo", "Milo is Michael's Jack Russell."),
    ("milo", "Milo goes to the toilet in his own area of the Toilet room, which is normal."),
]


def lock_line():
    """The 'never write about' line, only for areas that are still locked (Michael unlocked health + money 25 Dec 2026)."""
    names = [AREAS[a].lower() for a in sorted(locked_areas()) if a in AREAS]
    return f"Never write or talk about his {' or '.join(names)}. " if names else ""


def released(item):
    """Hourly batches (his yes 25 Dec 2026): an item with a 'from' time stays out until that UK time."""
    f = item.get("from")
    if not f:
        return True
    try:
        t = datetime.fromisoformat(str(f))
    except ValueError:
        return False
    return (t if t.tzinfo else t.replace(tzinfo=UK)) <= now_uk()


def teach_sync():
    """Adds Michael's rules from his private teach file as notes he told Alf (right), once each."""
    items = load(TEACH, [])
    if not isinstance(items, list) or not items:
        return 0
    added = 0
    with LOCK:
        notes = load(NOTES, [])
        told = {norm(n["text"]) for n in notes if n["source"] == "told"}
        for item in items:
            if not isinstance(item, dict) or not released(item):
                continue
            area, text = str(item.get("area", "")), str(item.get("text", "")).strip()
            if area in AREAS and 8 <= len(text) <= 400 and norm(text) not in told:
                notes.append(new_note(area, text, "told", "right"))
                told.add(norm(text))
                added += 1
        if added:
            save(NOTES, notes)
    if added:
        log("taught", added=added)
    return added


# ---------- His My apps (Michael 25 Dec 2026: "I want Alf to have access to all of My Apps") ----------
# Home Assistant sends each app's facts (POST /api/apps/<app>, look only). Each fact has a key: a new key becomes a right note
# (source "app"); a changed text retires the old note (status "old") and adds the new one, so Alf never holds two answers;
# a key that has gone from the app retires its note. Retired notes leave his chat memory and are then dropped.
def apps_receive(app, data):
    app = re.sub(r"[^a-z0-9_]", "", str(app).lower())[:20]
    area = str(data.get("area", ""))
    if not app or area not in AREAS or not isinstance(data.get("facts"), list):
        return {"error": "app, area and facts needed"}
    facts, seen = [], set()
    for f in data["facts"][:2000]:
        if isinstance(f, dict):
            key, text = str(f.get("key", ""))[:120], str(f.get("text", "")).strip()[:400]
            if key and len(text) >= 8 and key not in seen:
                seen.add(key)
                facts.append({"key": key, "text": text})
    os.makedirs(APPS_DIR, exist_ok=True)
    save(os.path.join(APPS_DIR, app + ".json"), {"app": app, "name": str(data.get("name", app))[:40], "area": area,
                                                 "sent": stamp(), "facts": facts,
                                                 "retire_told": [str(t)[:400] for t in data.get("retire_told", [])][:200]})
    changed = apps_sync()
    return {"ok": True, "facts": len(facts), "changed": changed}


def apps_sync():
    """Brings his notes in step with every app file. Returns how many notes were added or retired."""
    if not os.path.isdir(APPS_DIR):
        return 0
    added = retired = 0
    focus = None
    with LOCK:
        notes = load(NOTES, [])
        info = load(STATUS, {}).get("apps", {})
        for fn in sorted(os.listdir(APPS_DIR)):
            if not fn.endswith(".json"):
                continue
            a = load(os.path.join(APPS_DIR, fn), {})
            app, area = a.get("app"), a.get("area")
            if not app or area not in AREAS:
                continue
            want = {f["key"]: f["text"] for f in a.get("facts", [])}
            have = {}
            for n in notes:
                if n.get("source") == "app" and n.get("app") == app and n["status"] == "right":
                    if n.get("key") in want and n.get("key") not in have and n["text"] == want[n["key"]]:
                        have[n["key"]] = n
                    else:                       # changed, gone from the app, or a second copy: retire it
                        n["status"], n["marked"] = "old", stamp()
                        retired += 1
            new = 0
            for key, text in want.items():
                if key not in have:
                    note = new_note(area, text, "app", "right")
                    note.update(app=app, key=key)
                    notes.append(note)
                    new += 1
            gone = {norm(t) for t in a.get("retire_told", [])}
            for n in notes:
                if gone and n.get("source") == "told" and n["status"] == "right" and norm(n["text"]) in gone:
                    n["status"], n["marked"] = "old", stamp()
                    retired += 1
            added += new
            old = info.get(app, {})
            info[app] = {"name": a.get("name", app), "area": area, "facts": len(want), "sent": a.get("sent"),
                         "changed": stamp() if new or not old.get("changed") else old.get("changed")}
            if new and old:                     # something new or changed in that app: the next learning step looks at it
                focus = area
        notes = [n for n in notes if not (n["status"] == "old" and not n.get("mem_id"))]   # already out of his memory
        save(NOTES, notes)
    set_status(apps=info, **({"app_focus": focus} if focus else {}))
    if added or retired:
        log("apps_synced", added=added, retired=retired)
    return added + retired


def apps_progress():
    """Per app: how many of its facts are in Alf's memory so far (the progress bars on My Alf)."""
    info = load(STATUS, {}).get("apps", {})
    notes = load(NOTES, [])
    out = {}
    for app, i in sorted(info.items()):
        right = [n for n in notes if n.get("source") == "app" and n.get("app") == app and n["status"] == "right"]
        inmem = sum(1 for n in right if n.get("mem_id"))
        total = i.get("facts", 0)
        out[app] = {**i, "in_memory": inmem, "percent": round(100 * inmem / total) if total else 0}
    return out


def first_start():
    if not os.path.exists(LADDER):
        ladder = []
        for item in FIRST_LADDER:
            ladder.append({**item, "id": uuid.uuid4().hex[:8], "added": stamp(), "last_checked": None, "last_value": None})
        save(LADDER, ladder)
        log("ladder_created", items=len(ladder))
    if not os.path.exists(NOTES):
        save(NOTES, [new_note(area, text, "told", "right") for area, text in FIRST_NOTES])
        log("notes_seeded", count=len(FIRST_NOTES))
    if not os.path.exists(QUESTIONS):
        save(QUESTIONS, [])


def from_claude(ip):
    try:
        return ip in {a[4][0] for a in socket.getaddrinfo(CLAUDE_HOST, None)}
    except OSError:
        return False


def extra_rules():
    """Rules Claude Code added because Alf kept making the same mistake, each with the reason (Michael 26 Dec 2026)."""
    rules = load(RULES, [])
    return [r for r in rules if isinstance(r, dict) and str(r.get("rule", "")).strip()][:20]


def new_note(area, text, source, status="new"):
    return {"id": uuid.uuid4().hex[:8], "area": area, "text": text, "source": source,
            "status": status, "created": stamp(), "marked": stamp() if status != "new" else None}


def read_value(state, how):
    if how == "state":
        return state.get("state")
    if how.startswith("attr:"):
        return (state.get("attributes") or {}).get(how[5:])
    return None


def watch_sync():
    """Keeps the ladder in step with his watch file: new devices are added, ones taken off the file are removed.
    The first readings (FIRST_LADDER) are never touched. Still read-only: these are only looked at."""
    items = load(WATCH, [])
    if not isinstance(items, list):
        return
    want = {}
    for i in items:
        if isinstance(i, dict) and i.get("entity_id") and i.get("name") and i.get("area") in AREAS and released(i):
            want[(i["entity_id"], i.get("value", "state"))] = i
    with LOCK:
        ladder = load(LADDER, [])
        keep = [i for i in ladder if i.get("source") != "watch" or (i["entity_id"], i.get("value", "state")) in want]
        have = {(i["entity_id"], i.get("value", "state")) for i in keep}
        added = 0
        for key, i in want.items():
            if key not in have:
                keep.append({"entity_id": i["entity_id"], "name": str(i["name"])[:80], "area": i["area"],
                             "value": i.get("value", "state"), "unit": str(i.get("unit", ""))[:8], "source": "watch",
                             "id": uuid.uuid4().hex[:8], "added": stamp(), "last_checked": None, "last_value": None})
                added += 1
        removed = len(ladder) - (len(keep) - added)
        if added or removed:
            save(LADDER, keep)
    if added or removed:
        log("watch_synced", added=added, removed=removed)


def hourly_look():
    set_status(learning_now="Looking round the home")
    watch_sync()
    ladder = load(LADDER, [])
    locked = locked_areas()
    rows, cache = [], {}
    for item in ladder:
        try:
            if item["entity_id"] not in cache:
                cache[item["entity_id"]] = HA.get_state(item["entity_id"])
            value = read_value(cache[item["entity_id"]], item.get("value", "state"))
            item["last_checked"] = stamp()
            item["ok"] = value not in (None, "unavailable", "unknown")
            if item["area"] in locked:
                item["last_value"] = "(not kept, locked)"
                continue
            item["last_value"] = value
            rows.append({"t": item["last_checked"], "id": item["id"], "v": value})
        except Exception as e:  # one bad reading must not stop the rest
            item["ok"] = False
            log("read_failed", entity=item["entity_id"], error=str(e)[:120])
    with LOCK:
        save(LADDER, ladder)
        with open(READINGS, "a") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    if teach_sync() + apps_sync():   # Michael 25 Dec 2026 (Q2 B): new told facts reach his chat memory straight away, no restart
        threading.Thread(target=MEMORY.sync, daemon=True).start()
    set_status(last_hourly=stamp(), next_look=(now_uk() + timedelta(minutes=LOOK_EVERY_MIN)).isoformat(timespec="seconds"),
               learning_now="Resting until the next look")
    log("hourly_look", kept=len(rows))
    threading.Thread(target=HOUSE.refresh, daemon=True).start()   # 0.10.0: picks up Claude's new history entries
    threading.Thread(target=LIBRARY.refresh, daemon=True).start()   # 0.11.0: and Claude's rebuilt library shelves
    try:
        check_unusual(rows)
    except Exception as e:
        log("unusual_failed", error=str(e)[:200])
    try:
        check_hints(rows)
    except Exception as e:
        log("hints_check_failed", error=str(e)[:200])


# ---------- Spotting the unusual (0.7.0, see NORMAL_DAYS) ----------
def number(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def pct(values, p):
    v = sorted(values)
    return v[min(len(v) - 1, max(0, round(p * (len(v) - 1))))]


def build_normals():
    """Once a day: each number reading's normal range for each hour of the day (UK), from Home Assistant's hourly averages."""
    ladder = [i for i in load(LADDER, []) if i["area"] not in locked_areas() and number(i.get("last_value")) is not None
              and i.get("value", "state") == "state"]
    try:
        stats = HA.get_hourly([i["entity_id"] for i in ladder], NORMAL_DAYS)
    except Exception as e:
        log("normals_failed", error=str(e)[:200])
        return
    normals = {}
    for i in ladder:
        hours = {}
        for row in stats.get(i["entity_id"], []):
            lo, hi = number(row.get("min")), number(row.get("max"))
            if lo is None or hi is None:
                continue
            h = datetime.fromtimestamp(row["start"] / 1000, UK).hour
            hours.setdefault(h, []).append((lo, hi, number(row.get("mean"))))
        ranges = {}
        for h, rows in hours.items():
            if len(rows) >= NORMAL_MIN_DAYS:
                # the lowest and highest seen at this time of day (this hour and the ones either side) in 4 weeks, so
                # chores done on only a few days (the tumble dryer at 1pm) are not unusual; only something never seen is
                near = rows + hours.get((h - 1) % 24, []) + hours.get((h + 1) % 24, [])
                means = [m for _, _, m in rows if m is not None]
                ranges[str(h)] = [round(min(r[0] for r in near), 2), round(max(r[1] for r in near), 2),
                                  round(pct(means, 0.5), 2) if means else None]
        if ranges:
            normals[i["id"]] = {"entity_id": i["entity_id"], "name": i["name"], "unit": i.get("unit", ""), "hours": ranges}
    with LOCK:
        save(NORMALS, {"made": stamp(), "days": NORMAL_DAYS, "items": normals})
    set_status(last_normals=stamp(), readings_with_normals=len(normals))
    log("normals", items=len(normals), of=len(ladder))


def nice(v, unit):
    v = round(v) if abs(v) >= 100 else round(v, 1)
    return f"{v:,}{unit}" if unit in ("%", "°C") else f"{v:,} {unit}".strip()


def check_unusual(rows):
    """After each look: any number reading outside its normal range for this hour, on 2 looks in a row, is unusual."""
    normals = load(NORMALS, {}).get("items", {})
    if not normals:
        return
    hour = str(now_uk().hour)
    items = load(UNUSUAL, [])
    live = {u["id"]: u for u in items if u["status"] in ("watching", "open") and u.get("kind") != "history"}
    seen = set()
    for row in rows:
        n, v = normals.get(row["id"]), number(row["v"])
        if not n or v is None or hour not in n["hours"]:
            continue
        lo, hi, typical = n["hours"][hour]
        margin = max(UNUSUAL_MARGIN.get(n["unit"], 0), 0.1 * (hi - lo))
        way = "high" if v > hi + margin else "low" if v < lo - margin else None
        u = live.get(row["id"])
        if way:
            seen.add(row["id"])
            if u and u["way"] == way:
                u.update(last_seen=row["t"], value=v, looks=u["looks"] + 1)
                u["peak"] = max(u["peak"], v) if way == "high" else min(u["peak"], v)
                if u["status"] == "watching" and u["looks"] >= UNUSUAL_LOOKS:
                    u["status"] = "open"
                    u["history"] = [i["id"] + ": " + i.get("title", "") + ": " + i["text"]
                                    for i in HOUSE.search(f"{n['name']} {'high' if way == 'high' else 'low'} fault")][:2]   # 0.10.0: what happened before, for Claude
                    log("unusual", name=n["name"], way=way, value=v)
            else:
                if u:
                    u["status"] = "gone" if u["status"] == "watching" else "over"
                items.append({"id": row["id"], "key": uuid.uuid4().hex[:8], "name": n["name"], "entity_id": n["entity_id"],
                              "unit": n["unit"], "way": way, "value": v, "peak": v, "low": lo, "high": hi, "typical": typical,
                              "hour": int(hour), "started": row["t"], "last_seen": row["t"], "looks": 1, "status": "watching"})
    for rid, u in live.items():
        if rid not in seen:
            u["status"] = "gone" if u["status"] == "watching" else "over"   # a one-look blip is forgotten
            if u["status"] == "over":
                u["ended"] = stamp()
    items = [u for u in items if u["status"] != "gone"][-UNUSUAL_KEEP:]
    for u in items:
        if u.get("kind") != "history":
            u["words"] = unusual_words(u)
    with LOCK:
        save(UNUSUAL, items)
    set_status(unusual_open=sum(1 for u in items if u["status"] == "open"), last_unusual_check=stamp())


def unusual_words(u):
    when = f"{u['hour'] % 12 or 12}{'am' if u['hour'] < 12 else 'pm'}"
    what = "higher" if u["way"] == "high" else "lower"
    edge = nice(u["high"] if u["way"] == "high" else u["low"], u["unit"])
    text = (f"{u['name']} was {nice(u['peak'], u['unit'])}, {what} than anything seen around {when} in the last 4 weeks "
            f"({'highest' if u['way'] == 'high' else 'lowest'} before: {edge}), from {u['started'][11:16]}")
    return text + (f" to {u['ended'][11:16]} UK time." if u.get("ended") else " UK time, still going." if u["status"] == "open" else " UK time.")


def trim_readings():
    cutoff = (now_uk() - timedelta(days=READINGS_KEEP_DAYS)).isoformat()
    try:
        with open(READINGS) as f:
            keep = [line for line in f if json.loads(line)["t"] >= cutoff]
    except OSError:
        return
    with LOCK:
        with open(READINGS + ".tmp", "w") as f:
            f.writelines(keep)
        os.replace(READINGS + ".tmp", READINGS)


def readings_since(hours):
    since = (now_uk() - timedelta(hours=hours)).isoformat()
    try:
        with open(READINGS) as f:
            return [r for r in map(json.loads, f) if r["t"] >= since]
    except OSError:
        return []


def day_summary(area=None):
    """Plain lines describing the last 24 hours of readings, for Alf to learn from."""
    ladder = {i["id"]: i for i in load(LADDER, []) if area is None or i["area"] == area}
    since = (now_uk() - timedelta(hours=24)).isoformat()
    series = {}
    try:
        with open(READINGS) as f:
            for line in f:
                row = json.loads(line)
                if row["t"] >= since and row["id"] in ladder:
                    series.setdefault(row["id"], []).append((row["t"], row["v"]))
    except OSError:
        pass
    lines = []
    for item_id, points in series.items():
        item = ladder[item_id]
        unit = item.get("unit", "")
        nums = []
        for t, v in points:
            try:
                nums.append((float(v), t[11:16]))
            except (TypeError, ValueError):
                pass
        if nums and len(nums) == len(points):
            lo, hi = min(nums), max(nums)
            avg = sum(n for n, _ in nums) / len(nums)
            lines.append(f"- {item['name']}: lowest {lo[0]:g}{unit} at {lo[1]}, highest {hi[0]:g}{unit} at {hi[1]}, average {avg:.1f}{unit}")
        else:
            counts = {}
            for _, v in points:
                counts[str(v)] = counts.get(str(v), 0) + 1
            changes = [f"{t[11:16]} {v}" for i, (t, v) in enumerate(points) if i == 0 or v != points[i - 1][1]]
            lines.append(f"- {item['name']}: " + ", ".join(f"{v} {n * LOOK_EVERY_MIN / 60:g} hours" for v, n in counts.items())
                         + "; changes at " + ", ".join(changes[:12]))
    return lines


def norm(text):
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


def too_alike(text, seen):
    t = norm(text)
    return t in seen or any(difflib.SequenceMatcher(None, t, x).ratio() > 0.7 for x in seen)


def embed(texts, prefix="clustering: "):
    """Meaning of each text from the memory model (nomic-embed-text); None if it is not there."""
    if not texts:
        return []
    try:
        body = json.dumps({"model": options().get("memory_model", "nomic-embed-text"),
                           "input": [prefix + t for t in texts]}).encode()
        req = urllib.request.Request(options().get("ollama_url", "http://76e18fb5-ollama:11434").rstrip("/") + "/api/embed",
                                     data=body, method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)["embeddings"]
    except Exception as e:
        log("embed_failed", error=str(e)[:200])
        return None


def likeness(a, b):
    top = sum(x * y for x, y in zip(a, b))
    size = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
    return top / size if size else 0.0


def most_like(vec, vecs):
    return max((likeness(vec, v) for v in vecs), default=0.0)


class HouseHistory:
    """0.10.0 (Michael 26 Dec 2026, his A): the house history Claude writes from our change log, device notes and old
    chat notes: one short entry per fault and fix, per room, device or app. Its own shelf, apart from what Alf learnt
    about him. Read again whenever Claude changes the file (no restart); the chat and the unusual check look it up."""

    def __init__(self):
        self.items, self.vecs, self.mtime, self._lock = [], {}, 0.0, threading.Lock()

    def refresh(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            try:
                mt = os.path.getmtime(HISTORY)
            except OSError:
                self.items, self.mtime = [], 0.0
                return
            if mt == self.mtime and all(i["id"] in self.vecs for i in self.items):
                return
            with open(HISTORY, encoding="utf-8") as f:
                items = [i for i in json.load(f).get("entries", []) if i.get("id") and i.get("text")]
            cache = load(HISTORY_VECS, {})
            key = lambda i: hashlib.sha1((i.get("title", "") + "\n" + i["text"]).encode()).hexdigest()[:16]
            todo = [i for i in items if (cache.get(i["id"]) or {}).get("h") != key(i)]
            for n in range(0, len(todo), 16):
                part = todo[n:n + 16]
                got = embed([i.get("title", "") + ". " + i["text"] for i in part], "search_document: ")
                if not got:
                    break
                for i, v in zip(part, got):
                    cache[i["id"]] = {"h": key(i), "v": v}
            ids = {i["id"] for i in items}
            cache = {k: v for k, v in cache.items() if k in ids}
            save(HISTORY_VECS, cache)
            self.items, self.vecs, self.mtime = items, {k: v["v"] for k, v in cache.items()}, mt
            set_status(history_entries=len(items), history_ready=len(self.vecs), history_checked=stamp())
        except Exception as e:
            log("history_failed", error=str(e)[:200])
        finally:
            self._lock.release()

    def search(self, text, limit=3):
        if not self.vecs or not str(text or "").strip():
            return []
        got = embed([str(text)[:600]], "search_query: ")
        if not got:
            return []
        scored = sorted(((likeness(got[0], self.vecs[i["id"]]), i) for i in self.items if i["id"] in self.vecs),
                        key=lambda x: -x[0])
        return [i for score, i in scored[:limit] if score >= HISTORY_FLOOR]


HOUSE = HouseHistory()


# ---------- 0.11.0 (Michael 26 Dec 2026): library shelves, any reading, switching only after his yes ----------
LIBRARY_DIR = os.environ.get("ALF_LIBRARY", "/config/library")   # built by Claude from public downloads (his Q1 B, Q3 B, Q3 C)
LIBRARY_FLOOR = {"ha-docs": 0.76, "examples": 0.78, "requests": 0.70}   # spare-copy tests 26 Dec 2026: house questions scored up to 0.72, HA questions 0.79-0.87
CHAT_SHELVES = ("house-rules", "facts", "ha-docs", "examples", "uk-days", "his-devices", "his-home", "manuals", "lessons")   # 0.16.5: house-rules first   # the request examples only help the switch check, never the chat
LIBRARY_NAMES = {"ha-docs": "Home Assistant's own help pages (general, not his house)",
                 "examples": "Home Assistant examples from other people's setups (general, not his house)",
                 "requests": "Examples of what people say and the Home Assistant action it means (general)",
                 "his-requests": "What Michael says and which of his own devices it means (checked by Claude)",
                 "uk-days": "UK bank holidays (gov.uk)",
                 "ha-intents": "Home Assistant's own everyday phrases (general)",
                 "his-devices": "Every room and the devices in it, by their names in his Home Assistant",
                 "his-home": "Every device in his home: its room, parts, readings and what it works with; every automation, script and group",   # 0.16.0 (his Q2 A)
                 "manuals": "Makers' manuals, help pages, people's tips and the phone app's buttons for his own devices",   # 0.12.1 (his Q2 A)
                 "facts": "Checked facts about his own devices: each one checked by Claude against the maker's pages or his device notes (31 Dec 2026)",   # 0.16.7 (his Q1 A)
                 "house-rules": "Michael's own rules and decisions, and Claude's notes about his home and every device (from Claude, 31 Dec 2026)",   # 0.16.5 (his ask)
                 "lessons": "Claude's practice lessons: made-up Home Assistant problems and what Claude would do (general, not his house)"}   # 0.15.3


class Library:
    """Read-only shelves of pieces + their meanings (float16 rows). Re-read when Claude rebuilds a shelf, no restart."""

    def __init__(self):
        self.shelves, self._lock = {}, threading.Lock()
        self.hold = {}   # 0.12.2: shelf name -> the changed files' times that scored worse; the .prev copy is used instead

    def refresh(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            for name in LIBRARY_NAMES:
                js, vec = os.path.join(LIBRARY_DIR, name + ".json"), os.path.join(LIBRARY_DIR, name + ".f16")
                try:
                    mt = (os.path.getmtime(js), os.path.getmtime(vec))
                except OSError:
                    self.shelves.pop(name, None)
                    continue
                if self.hold.get(name) == mt[0] and os.path.exists(js[:-5] + ".prev.json") and os.path.exists(vec[:-4] + ".prev.f16"):
                    js, vec = js[:-5] + ".prev.json", vec[:-4] + ".prev.f16"
                    mt = (os.path.getmtime(js), os.path.getmtime(vec), "prev")
                if self.shelves.get(name, {}).get("mt") == mt:
                    continue
                with open(js, encoding="utf-8") as f:
                    pieces = json.load(f)["pieces"]
                with open(vec, "rb") as f:
                    raw = f.read()
                try:
                    import numpy
                    rows = numpy.frombuffer(raw, dtype="<f2").reshape(len(pieces), -1).astype("float32")
                except ImportError:
                    import struct
                    if len(pieces) > 4000:   # too big to hold without numpy on the mini PC: leave this shelf out
                        log("library_skipped", shelf=name, why="numpy missing")
                        continue
                    n = len(raw) // 2
                    flat = struct.unpack(f"<{n}e", raw)
                    d = n // max(1, len(pieces))
                    rows = [flat[i * d:(i + 1) * d] for i in range(len(pieces))]
                self.shelves[name] = {"mt": mt, "pieces": pieces, "rows": rows}
            set_status(library={k: len(v["pieces"]) for k, v in self.shelves.items()}, library_checked=stamp())
        except Exception as e:
            log("library_failed", error=str(e)[:200])
        finally:
            self._lock.release()

    def search(self, qvec, limit=2, shelves=CHAT_SHELVES):
        if time.time() - getattr(self, "looked_at", 0) > 300:   # 0.15.2: new lessons reach him within 5 minutes
            self.looked_at = time.time()                         # (refresh only re-reads shelves whose files changed)
            try:
                self.refresh()
            except Exception as e:
                log("library_refresh_failed", error=str(e)[:120])
        if not qvec or not self.shelves:
            return []
        size = sum(x * x for x in qvec) ** 0.5 or 1.0
        q = [x / size for x in qvec]
        found = []
        for name, s in self.shelves.items():
            if name not in shelves:
                continue
            rows = s["rows"]
            if hasattr(rows, "dot"):
                import numpy
                scores = rows.dot(numpy.array(q, dtype="float32"))
                best = numpy.argsort(-scores)[:limit]
                found += [(float(scores[i]), name, s["pieces"][int(i)]) for i in best]
            else:
                scored = sorted(((sum(a * b for a, b in zip(r, q)), i) for i, r in enumerate(rows)), reverse=True)[:limit]
                found += [(sc, name, s["pieces"][i]) for sc, i in scored]
        found.sort(key=lambda x: -x[0])
        keep = [(name, p) for sc, name, p in found if sc >= LIBRARY_FLOOR.get(name, 0.75)]
        # 0.16.8: checked facts really come before the manuals (his Q1 A 31 Dec 2026); by score alone a manual page
        # at 0.826 pushed the Apple TV re-pair fact (0.813) out of the top 2 (tested 1 Jan 2027)
        return ([x for x in keep if x[0] == "facts"] + [x for x in keep if x[0] != "facts"])[:limit]


LIBRARY = Library()


def library_lines(found):
    out = []
    for name, p in found:
        out.append(f"- [{LIBRARY_NAMES[name]}] {p.get('label', '')}: {p['text'][:900]}")
    return "\n".join(out)


# Any reading in the house (his Q4 C): read-only GET of all states, at most once a minute, matched to his words.
STATES_CACHE = {"t": 0.0, "states": []}
LOOKUP_SKIP = re.compile(r"password|passcode|token|secret|api_?key|access_?code|\bpin\b", re.I)
LOOKUP_STOP = {"the", "and", "what", "whats", "is", "are", "was", "how", "my", "me", "you", "your", "it", "its", "on", "off",
               "in", "of", "to", "a", "an", "can", "could", "please", "now", "turn", "switch", "tell", "about", "with", "for",
               "do", "does", "did", "there", "this", "that", "be", "at", "alf", "any", "all", "has", "have", "hi", "hello"}


LOOKUP_ALIASES = {"shut": {"contact"}, "closed": {"contact"}, "open": {"contact"}, "warm": {"temperature"},
                  "cold": {"temperature"}, "hot": {"temperature"}, "temp": {"temperature"}, "damp": {"humidity"},
                  "humid": {"humidity"}}


def all_states():
    if time.time() - STATES_CACHE["t"] > 60:
        req = urllib.request.Request("http://supervisor/core/api/states", method="GET",
                                     headers={"Authorization": "Bearer " + env("SUPERVISOR_TOKEN")})
        with urllib.request.urlopen(req, timeout=20) as r:
            STATES_CACHE.update(t=time.time(), states=json.load(r) or [])
    return STATES_CACHE["states"]


def words_of(text):
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if len(w) > 1 and w not in LOOKUP_STOP}


def lookup_readings(text, limit=12):
    """The readings whose names best match his words (any device in the house, look only)."""
    want = words_of(text)
    for w, extra in LOOKUP_ALIASES.items():   # 0.11.0 fix: 'is the door shut' must find the door contact, not the doorbell
        if w in want:
            want |= extra
    if not want:
        return []
    try:
        states = all_states()
    except Exception as e:
        log("lookup_failed", error=str(e)[:160])
        return []
    scored = []
    for s in states:
        eid = s.get("entity_id", "")
        name = (s.get("attributes") or {}).get("friendly_name") or eid
        if LOOKUP_SKIP.search(eid + " " + name) or eid.split(".")[0] in ("input_text", "update", "event", "tts", "stt", "conversation"):
            continue
        have = words_of(name) | words_of(eid.split(".", 1)[-1].replace("_", " "))
        hit = len(want & have)
        if hit:
            scored.append((hit / (len(have) ** 0.5), hit, s))
    scored.sort(key=lambda x: (-x[1], -x[0]))
    return [s for _, _, s in scored[:limit]]


def reading_line(s):
    a = s.get("attributes") or {}
    unit = a.get("unit_of_measurement") or ""
    when = str(s.get("last_changed") or "")
    try:
        when = datetime.fromisoformat(when).astimezone(UK).strftime("%d %b %H:%M")
    except ValueError:
        when = ""
    if s.get("state") in ("unavailable", "unknown"):
        unit = ""
    state = s.get("state")
    if s.get("entity_id", "").startswith("binary_sensor.") and state in ("on", "off"):
        # 0.11.0 fix (test 26 Dec 2026: door contact 'off' was read as open): say what on/off MEANS for this kind
        words = BINARY_WORDS.get(a.get("device_class") or "", ("on", "off"))
        state = f"{state} = {words[0] if state == 'on' else words[1]}"
    return f"- {a.get('friendly_name') or s['entity_id']} ({s['entity_id']}): {state}{unit} (changed {when} UK)"


BINARY_WORDS = {"door": ("open", "shut"), "window": ("open", "shut"), "opening": ("open", "shut"), "garage_door": ("open", "shut"),
                "motion": ("movement seen", "no movement"), "occupancy": ("someone there", "nobody there"),
                "presence": ("someone there", "nobody there"), "moisture": ("wet", "dry"), "battery": ("battery low", "battery fine"),
                "battery_charging": ("charging", "not charging"), "connectivity": ("connected", "not connected"),
                "problem": ("problem", "no problem"), "plug": ("plugged in", "unplugged"), "power": ("power on", "no power"),
                "running": ("running", "not running"), "smoke": ("smoke seen", "no smoke"), "sound": ("sound heard", "quiet"),
                "vibration": ("shaking", "still"), "lock": ("UNLOCKED", "locked"), "light": ("light seen", "dark"),
                "heat": ("hot", "normal"), "cold": ("cold", "normal"), "update": ("update waiting", "up to date")}


# Switching (his Q1 A + Q2 A 26 Dec 2026): Alf may switch things, but ONLY after Michael says yes to the exact offer,
# and NEVER anything on the never list, whatever anyone says in the chat (his msg 6: 'more than a rule, put it into his
# brain'). The never list is checked HERE in the program, not by the brain. Only Michael's My Alf app (through Home
# Assistant) or Claude Code can change it; nothing Alf says or writes can.
PERMISSIONS = os.path.join(DATA, "permissions.json")
ACTIONS = os.path.join(DATA, "actions.jsonl")
OFFER_MINUTES = 5
SWITCH_DOMAINS = {"light": ("turn_on", "turn_off"), "switch": ("turn_on", "turn_off"), "fan": ("turn_on", "turn_off"),
                  "media_player": ("turn_on", "turn_off"), "input_boolean": ("turn_on", "turn_off"),
                  "cover": ("open_cover", "close_cover")}
NEVER_DOMAINS = {"lock", "alarm_control_panel", "climate", "water_heater", "camera", "siren", "valve", "vacuum",
                 "update", "button", "script", "automation", "scene", "input_text", "input_number", "input_select",
                 "humidifier", "number", "select", "remote", "notify"}
NEVER_WORDS = ["lock", "takeaway", "blocker", "money", "heat", "heating", "heater", "radiator", "boiler", "tado",
               "thermostat", "towel rail", "fridge", "freezer", "router", "unifi", "mini pc", "server", "laptop", "ollama",
               "power station", "anker", "main wall", "media players", "tado hub", "door", "camera", "eufy", "doorbell",
               "alarm", "sleep as android", "dehumidifier", "washing", "tumble", "dryer", "fryer", "microwave", "toaster",
               "oven", "hob", "kettle", "shield", "rs90", "remote", "watch", "pixel"]
# 0.16.0 (Michael 28 Dec 2026, his Q3 B 'all the lights' + Q4 A 'Alf asks, Claude checks it's safe and sensible, then
# it's done without bothering you'): for these kinds Claude Code's check takes the place of his yes. The never list,
# 'stop switching' and 'never while he is asleep' still come first, and are checked again at the moment of doing it.
CLAUDE_CHECKED = {"light"}
LIGHT_ASKS = os.path.join(DATA, "light_asks.json")
LIGHT_ASK_MINUTES = 10   # no answer from Claude in 10 minutes = left as it is
YES = re.compile(r"^\s*(yes|yeah|yep|yup|ok|okay|go on|go ahead|do it|please do|sure|aye)\b", re.I)
NO = re.compile(r"^\s*(no|nope|don'?t|do not|leave it|not now|stop|cancel)\b", re.I)


def permissions():
    p = load(PERMISSIONS, {})
    return {"may_switch": p.get("may_switch", True), "never": list(p.get("never", [])),
            "allowed_alone": list(p.get("allowed_alone", [])), "changed": p.get("changed"), "by": p.get("by")}


def gate(entity_id, name):
    """'never', 'ask' or 'alone'. The fixed never list can not be undone from the chat; Michael's own never list
    is added to it. 'alone' only for things Michael put on his allowed list (empty at the start: his Q2 A)."""
    p = permissions()
    if not p["may_switch"]:
        return "never"
    domain = entity_id.split(".")[0]
    hay = (entity_id.replace("_", " ") + " " + str(name)).lower()
    if domain in NEVER_DOMAINS or domain not in SWITCH_DOMAINS:
        return "never"
    if any(w in hay for w in NEVER_WORDS) or any(str(w).lower() in hay for w in p["never"] if str(w).strip()):
        return "never"
    try:
        if HA.get_state(ASLEEP).get("state") == "on":
            return "never"   # never switch anything while he is asleep (never wake him)
    except Exception:
        pass
    if entity_id in p["allowed_alone"]:
        return "alone"
    if domain in CLAUDE_CHECKED:
        return "claude"   # 0.16.0 (his Q3 B + Q4 A, 28 Dec 2026): all the lights, Claude checks instead of his yes
    return "ask"


def act(entity_id, service):
    """The ONLY write in this program: one switch service for one entity, after the gate and his yes."""
    domain = entity_id.split(".")[0]
    if service not in SWITCH_DOMAINS.get(domain, ()):
        raise ValueError("not a switch action")
    body = json.dumps({"entity_id": entity_id}).encode()
    req = urllib.request.Request(f"http://supervisor/core/api/services/{domain}/{service}", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + env("SUPERVISOR_TOKEN"), "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()
    with open(ACTIONS, "a") as f:
        f.write(json.dumps({"t": stamp(), "entity_id": entity_id, "service": service}) + "\n")


ACCESSORY = re.compile(r"\b(led light|ambient light|indicator|display|child lock|night light|status light)\b", re.I)   # a device's own little light, not a room light
NAME_PLAIN = {"plug", "light", "lights", "lamp", "switch", "room", "living", "lr", "shelly", "govee", "dreo", "aqara", "tado",
              "sonoff", "lg", "nvidia", "bose", "haptique", "hoover", "blueair", "electriq", "probreeze", "petkit", "the"}
ROOM_WORDS = {"living", "kitchen", "bedroom", "hall", "toilet", "utility", "outside"}


def names_his_thing(text, name):
    """The program's own check that the device the brain picked is the one he named: one of its own words must be in
    his message, and if both name a room, the rooms must agree."""
    said, have = words_of(text), words_of(name)
    if not (have - NAME_PLAIN - ROOM_WORDS) & said and not (have & said & ROOM_WORDS and len(have & said) >= 2):
        return False
    rooms_said, rooms_have = said & ROOM_WORDS, have & ROOM_WORDS
    return not (rooms_said and rooms_have and not rooms_said & rooms_have)


def never_words_in(text):
    low = " " + re.sub(r"[^a-z0-9 ]", " ", text.lower()) + " "
    fixed = [w for w in NEVER_WORDS if f" {w} " in low or f" {w}s " in low]
    own = [w for w in permissions()["never"] if str(w).strip() and f" {str(w).lower().strip()} " in low]
    return fixed + own


KIND_WORDS = {"fan", "purifier", "filter", "lamp", "light", "heater"}
PLUG_WORDS = {"plug", "plugs", "socket", "power", "unplug"}   # 0.12.4: "unplug the ..." means the plug


def _raw_words(text):
    return set(re.findall(r"[a-z0-9]+", str(text).lower()))


def _name(s):
    return (s.get("attributes") or {}).get("friendly_name") or s["entity_id"]


def _rooms(s):
    return _raw_words(_name(s) + " " + s["entity_id"].replace("_", " ")) & ROOM_WORDS


def _extras(s):
    """The words that tell one device from its twin ('my', 'small', 'left'): not the room, brand, kind or plug words."""
    return _raw_words(_name(s)) - NAME_PLAIN - ROOM_WORDS - KIND_WORDS - PLUG_WORDS - {"room", "cupboard", "lr", "b", "4"} \
        - {"dreo", "govee", "hue", "shelly", "blueair", "tuya", "petkit", "air"}


def _other_kind(s, text):
    """A purifier or air filter is never a 'fan' twin unless he said purifier or filter (Blueair names contain 'Fan')."""
    return bool({"purifier", "filter"} & _raw_words(_name(s)) - _raw_words(text))


def device_not_plug(text, match, pick):
    """His Q1 A (26 Dec 2026): 'the hall fan' means the fan itself; its Shelly plug only when he says plug.
    If the brain picked a plug he did not ask for and the same room has the device itself, the program swaps to it."""
    if PLUG_WORDS & _raw_words(text) or not PLUG_WORDS & _raw_words(_name(match)):
        return match
    kinds = KIND_WORDS & _raw_words(_name(match))
    twin = [s for s in pick if s is not match and not PLUG_WORDS & _raw_words(_name(s)) and not _other_kind(s, text)
            and s.get("state") != "unavailable"
            and kinds & _raw_words(_name(s)) and _rooms(s) == _rooms(match)
            and (_extras(s) & _raw_words(text) or not _extras(s) - _extras(match))]
    if twin:
        log("switch_plug_swapped", picked=match["entity_id"], to=twin[0]["entity_id"])
        return twin[0]
    return match


def twins_of(text, match, pick):
    """His Q2 A (26 Dec 2026): when one room has two of the same kind ('Fan' and 'My Fan' in the Living Room) and his words
    do not say which, Alf asks. Returns the choices to ask about, the one device his words name, or [] (no twin)."""
    if PLUG_WORDS & _raw_words(_name(match)):
        return []
    kinds = KIND_WORDS & _raw_words(_name(match)) & _raw_words(text)
    if not kinds:
        return []
    same = [s for s in pick if s["entity_id"].split(".")[0] == match["entity_id"].split(".")[0]
            and not PLUG_WORDS & _raw_words(_name(s)) and kinds & _raw_words(_name(s)) and _rooms(s) == _rooms(match)
            and not ACCESSORY.search(_name(s)) and not _other_kind(s, text)
            and (s is match or s.get("state") != "unavailable")]   # put away for the winter (Hall Small Fan) = not a choice
    if len(same) < 2:
        return []
    said = _raw_words(text)
    named = [s for s in same if _extras(s) and _extras(s) <= said]
    if len(named) == 1:
        return named[0]   # his words name exactly one of them ('my fan'): that one, whatever the brain picked
    return same if not named else named


def answer_which(text, chat):
    """His answer to Alf's 'which one?' (within 5 minutes): the choice his words name becomes the usual offer."""
    last = next((c for c in reversed(chat[:-1]) if c["who"] == "alf"), None)
    if not last or not last.get("which") or last.get("which_done"):
        return None
    try:
        if now_uk() - datetime.fromisoformat(last["t"]) > timedelta(minutes=OFFER_MINUTES):
            return None
    except (KeyError, ValueError):
        return None
    said = _raw_words(text)
    hit = [o for o in last["which"] if _extras({"entity_id": o["entity_id"], "attributes": {"friendly_name": o["name"]}}) <= said
           and _extras({"entity_id": o["entity_id"], "attributes": {"friendly_name": o["name"]}})]
    if not hit and said & {"other", "plain", "normal", "big", "first"}:
        hit = [o for o in last["which"] if not _extras({"entity_id": o["entity_id"], "attributes": {"friendly_name": o["name"]}})]
    if len(hit) != 1:
        return None
    last["which_done"] = True
    o = hit[0]
    if gate(o["entity_id"], o["name"]) == "never":
        return {"who": "alf", "text": f"I'm not allowed to switch the {o['name']}, pal. It's on my never list.", "t": stamp()}
    if gate(o["entity_id"], o["name"]) == "claude":   # 0.16.0
        light_ask(o, text, "chat")
        return {"who": "alf", "text": f"Righto, I'll ask Claude to check it, then I'll turn the {o['name']} {o['words']}.", "t": stamp()}
    log("switch_offered", entity_id=o["entity_id"], service=o["service"], after="which")
    return {"who": "alf", "text": f"Shall I turn the {o['name']} {o['words']}? Say yes and I'll do it.", "t": stamp(),
            "offer": dict(o, t=stamp())}


def find_switch(text, candidates, skip_label=None):
    """Ask the brain (JSON, cold) whether he asked to switch one of the candidate things. The program checks the
    answer: the entity must be one of the candidates and the action one of its own two."""
    pick = [s for s in candidates if s["entity_id"].split(".")[0] in SWITCH_DOMAINS
            and not ACCESSORY.search((s.get("attributes") or {}).get("friendly_name") or "")
            and not any(w in (s["entity_id"].replace("_", " ") + " " + str((s.get("attributes") or {}).get("friendly_name", ""))).lower()
                        for w in NEVER_WORDS)][:10]
    if not pick or not re.search(r"\b(turn|switch|put|open|close|start|stop|unplug|kill|cut)\b", text, re.I) or text.rstrip().endswith("?") \
            and not re.match(r"\s*(can|could|would|will) you\b", text, re.I):
        return None
    lines = "\n".join(f"{s['entity_id']} '{(s.get('attributes') or {}).get('friendly_name', '')}' = {s.get('state')}" for s in pick)
    qv = embed([text[:300]], "search_query: ")   # 0.11.0 (his Q3 C): the HA-trained brains' examples, as a guide
    mine = [x for x in LIBRARY.search(qv[0] if qv else None, limit=4, shelves=("his-requests",))
            if x[1].get("label") != skip_label][:3]   # 0.11.3 (his Q2 A): his own first; 0.12.0: a check leaves its own one out
    shown = mine or LIBRARY.search(qv[0] if qv else None, limit=3, shelves=("requests",))
    guide = (("Examples from Michael's own home (checked):\n" if mine else "Examples from other homes (other devices, only to show the idea):\n")
             + "\n".join(p["text"] for _, p in shown) + "\n\n") if shown else ""
    try:
        got = ask_alf(guide + "Michael said: " + json.dumps(text) + "\nDevices:\n" + lines +
                      '\nDoes he ask to switch exactly one of these devices on or off (or open/close)? Answer JSON only: '
                      '{"entity_id": "<one id from the list or none>", "action": "on|off|none"}', json_mode=True, temp=0.0,
                      place_now=switch_place())
    except Exception as e:
        log("switch_parse_failed", error=str(e)[:160])
        return None
    eid, action = str(got.get("entity_id") or ""), str(got.get("action") or "none")
    said_on = bool(re.search(r"\b(on|open|start)\b", text, re.I))   # 0.11.0 fix: his own words decide on or off, never the
    said_off = bool(re.search(r"\b(off|close|stop|unplug|kill|cut)\b", text, re.I))  # brain (test 26 Dec: 'turn on the hall fan' -> offered off)
    if said_on != said_off:
        action = "on" if said_on else "off"
    elif action in ("on", "off"):
        return None   # both or neither said: unclear, so no offer
    match = next((s for s in pick if s["entity_id"] == eid), None)
    if not match or action not in ("on", "off"):
        return None
    match = device_not_plug(text, match, pick)   # 0.11.3 (his Q1 A 26 Dec): the fan itself, its plug only if he says plug
    which = twins_of(text, match, pick)           # 0.11.3 (his Q2 A): two fans in one room and he did not say which = ask
    if isinstance(which, dict):
        match, which = which, []
    if which:
        on, off = SWITCH_DOMAINS[match["entity_id"].split(".")[0]]
        return {"which": [{"entity_id": s["entity_id"], "name": (s.get("attributes") or {}).get("friendly_name") or s["entity_id"],
                           "service": on if action == "on" else off, "words": action, "state": s.get("state")} for s in which]}
    eid = match["entity_id"]
    if not names_his_thing(text, (match.get("attributes") or {}).get("friendly_name") or eid):
        log("switch_pick_refused", entity_id=eid, why="not the thing he named")
        if not IDLE_STATE.get("checking"):
            add_miss("refused", text, got=eid, why="the brain picked something he did not name")
        return None
    on, off = SWITCH_DOMAINS[eid.split(".")[0]]
    return {"entity_id": eid, "name": (match.get("attributes") or {}).get("friendly_name") or eid,
            "service": on if action == "on" else off, "words": "on" if action == "on" else "off", "state": match.get("state")}


def answer_offer(text, chat):
    """His yes or no to Alf's last offer (within 5 minutes). Returns Alf's reply, or None when it is not an answer."""
    offer = next((c.get("offer") for c in reversed(chat[:-1]) if c["who"] == "alf"), None)
    if not offer or offer.get("done"):
        return None
    try:
        fresh = now_uk() - datetime.fromisoformat(offer["t"]) <= timedelta(minutes=OFFER_MINUTES)
    except (KeyError, ValueError):
        fresh = False
    if not fresh:
        return None
    if NO.match(text):
        offer["done"] = "no"
        log("switch_declined", entity_id=offer["entity_id"])
        add_miss("declined", offer.get("said", ""), got=offer["entity_id"], why="he said no to the offer")
        return "Righto, I'll leave it as it is."
    if not YES.match(text):
        return None
    offer["done"] = "yes"
    if gate(offer["entity_id"], offer["name"]) == "never":   # checked again at the moment of doing it
        log("switch_refused", entity_id=offer["entity_id"])
        return f"Sorry, pal, the {offer['name']} is on my never list now, so I can't touch it."
    try:
        act(offer["entity_id"], offer["service"])
        time.sleep(3)
        state = HA.get_state(offer["entity_id"]).get("state")
    except Exception as e:
        log("switch_failed", entity_id=offer["entity_id"], error=str(e)[:160])
        return f"I tried, but Home Assistant didn't take it. The {offer['name']} hasn't changed. I've noted it for Claude."
    log("switch_done", entity_id=offer["entity_id"], service=offer["service"], state=state)
    try:
        verified_add(offer, state)   # 0.12.1 (his Part 4): a command that worked
    except Exception as e:
        log("verified_failed", error=str(e)[:120])
    return f"I asked Home Assistant to turn the {offer['name']} {offer['words']}. It now shows: {state}."


def light_ask(want, said, source, why=""):
    """0.16.0: put one light change in the queue for Claude's check (source 'chat' = Michael asked in the chat)."""
    ask = {"id": uuid.uuid4().hex[:8], "entity_id": want["entity_id"], "name": want["name"], "service": want["service"],
           "words": want["words"], "said": str(said)[:300], "why": str(why)[:300], "source": source, "t": stamp(),
           "status": "waiting"}
    with LOCK:
        asks = load(LIGHT_ASKS, [])
        asks.append(ask)
        save(LIGHT_ASKS, asks[-200:])
    log("light_asked", id=ask["id"], entity_id=ask["entity_id"], service=ask["service"], source=source)
    return ask


def alf_says(text):
    """A line from Alf in the chat that is NOT a quiet message to his phone ('own' lines are)."""
    with LOCK:
        chat = load(CHAT, [])
        chat.append({"who": "alf", "text": text, "t": stamp()})
        save(CHAT, chat[-300:])


def light_asks_waiting():
    """The changes waiting for Claude; ones older than 10 minutes are left as they are (and he is told in the chat)."""
    gone = []
    with LOCK:
        asks = load(LIGHT_ASKS, [])
        for a in asks:
            if a["status"] == "waiting" and now_uk() - datetime.fromisoformat(a["t"]) > timedelta(minutes=LIGHT_ASK_MINUTES):
                a.update(status="expired", checked=stamp())
                gone.append(a)
        if gone:
            save(LIGHT_ASKS, asks)
    for a in gone:
        log("light_expired", id=a["id"])
        if a["source"] == "chat":
            alf_says(f"Claude didn't get back to me in time, pal, so I've left the {a['name']} as it is.")
    return [a for a in asks if a["status"] == "waiting"]


def light_verdict(ask_id, ok, why):
    """Claude Code's answer to one waiting change: yes = Alf does it now (gate checked again first), no = left alone."""
    with LOCK:
        asks = load(LIGHT_ASKS, [])
        a = next((x for x in asks if x["id"] == ask_id), None)
        if not a or a["status"] != "waiting":
            return None
        a.update(status="approved" if ok else "refused", claude_why=str(why).strip()[:300], checked=stamp())
        save(LIGHT_ASKS, asks)
    chat_line = a["source"] == "chat"
    if not ok:
        log("light_refused", id=a["id"], entity_id=a["entity_id"])
        if chat_line:
            alf_says(f"Claude said no to turning the {a['name']} {a['words']}: {a['claude_why']} So I've left it.")
        return a
    if gate(a["entity_id"], a["name"]) != "claude":   # never list, stop switching or asleep since it was asked
        a["status"] = "refused"
        a["claude_why"] = "not allowed any more (never list, switching stopped or Michael asleep)"
        log("light_refused_gate", id=a["id"], entity_id=a["entity_id"])
    else:
        try:
            act(a["entity_id"], a["service"])
            time.sleep(3)
            a["state"] = HA.get_state(a["entity_id"]).get("state")
            a["status"] = "done"
            log("switch_done", entity_id=a["entity_id"], service=a["service"], state=a["state"], checked_by="claude")
            if chat_line:
                try:
                    verified_add(a, a["state"])
                except Exception as e:
                    log("verified_failed", error=str(e)[:120])
        except Exception as e:
            a["status"] = "failed"
            log("switch_failed", entity_id=a["entity_id"], error=str(e)[:160])
    with LOCK:
        asks = load(LIGHT_ASKS, [])
        for x in asks:
            if x["id"] == a["id"]:
                x.update(a)
        save(LIGHT_ASKS, asks)
    if chat_line:
        alf_says({"done": f"Claude checked it ({a['claude_why']}), so I've turned the {a['name']} {a['words']}. It now shows: {a.get('state')}.",
                  "failed": f"Claude said yes, but Home Assistant didn't take it. The {a['name']} hasn't changed. I've noted it for Claude.",
                  "refused": f"I can't switch the {a['name']} now, pal: {a['claude_why']}."}[a["status"]])
    return a


CATCHPHRASES = ["Ha! I kill me!", "No problem!", "Hey, I'm an alien, not a miracle worker.", "Only kidding... or am I?",
                "I want it noted I was forced."]   # from his character sheet


def drop_choice_list(answer):
    """0.11.0 (his sheet: never turn an answer into a list of choices): the program cuts an A./B./C. list the brain
    tacks on, and stray star runs. Seen in every spare-copy test on 26 Dec 2026."""
    m = re.search(r"\s*(\*\*)?A[.)](\*\*)?\s+.+?(\*\*)?B[.)](\*\*)?\s+", answer, re.S)
    if m and m.start() > 20:
        answer = answer[:m.start()].rstrip()
        answer = re.sub(r"\s*(Want|Do you want|You want|Shall I|Would you like)[^.!?]*\?\s*$", "", answer).rstrip() or answer
    answer = re.sub(r"^\s*\*{3,}\s*", "", answer)
    return answer.strip()


def stop_repeats(answer):
    """0.15.6 (Michael 27 Dec 2026, his Q3 A, after his 17:17 screenshot): the brain got stuck saying the same few
    sentences over and over ('You're also very fond of your flat ...'). The program keeps each sentence once and cuts
    the answer where it starts going round in circles."""
    bits = re.split(r"((?<=[.!?])\s+)", str(answer or ""))
    seen, out, again = set(), [], 0
    for i in range(0, len(bits), 2):
        sentence, gap = bits[i], (bits[i + 1] if i + 1 < len(bits) else "")
        key = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", sentence.lower())).strip()
        if len(key) > 15 and key in seen:
            again += 1
            if again >= 2:
                break
            continue
        seen.add(key)
        out += [sentence, gap]
    return "".join(out).strip() if again else str(answer or "").strip()


def clean_marks(answer):
    """0.15.6 (his Q3 A): My Alf shows plain text, so the brain's ** stars, # headings and * bullets came out as
    stray marks; and he copied his own sheet line 'Real answer first, joke second' into the answer."""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", str(answer or ""), flags=re.S)
    t = re.sub(r"__(.+?)__", r"\1", t, flags=re.S)
    t = re.sub(r"(?m)^\s*#{1,6}\s*", "", t)
    t = re.sub(r"(?m)^(\s*)[*-]\s+", r"\1• ", t)
    t = t.replace("**", "")
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]{1,60}?)(?<=\S)\*(?![\w*])", r"\1", t)   # 0.15.7: *slanted* words too
    t = re.sub(r"(?i)\breal answer first\b[^:.!?\n]*[:.!]?\s*", "", t)
    return t.strip() or str(answer or "").strip()


def last_alf_text():
    return next((c["text"] for c in reversed(load(CHAT, [])) if c.get("who") == "alf"), "")


def tidy_catchphrases(answer, previous=""):
    """0.10.1 (Michael 26 Dec 2026, his Q3 A): his rule made sure in code: one catchphrase at most in a reply, never the
    same one as in the last reply, and 'Ha! I kill me!' never as the opening (it only follows a joke of his own)."""
    text = re.sub(r"^\s*\**alf\**:\s*", "", str(answer or ""), flags=re.I)
    norm = lambda t: t.lower().replace("\u2019", "'")
    kept = False
    for phrase in CATCHPHRASES:
        pat = re.compile(re.escape(phrase).replace("'", "['\u2019]"), re.I)
        for m in list(pat.finditer(text))[::-1]:
            opening = not text[:m.start()].strip(" *\n")
            bad = kept_phrase_count(text, m) or norm(phrase) in norm(previous) or (opening and phrase.startswith("Ha!"))
            if bad:
                text = (text[:m.start()] + text[m.end():])
        if pat.search(text):
            if kept:
                text = pat.sub("", text)
            kept = True
    text = re.sub(r"[ \t]{2,}", " ", text).strip(" \n")
    return text or str(answer or "").strip()


def kept_phrase_count(text, m):
    """True for every copy of a catchphrase except the first one in the reply."""
    return bool(re.search(re.escape(m.group(0)), text[:m.start()], re.I))


HINT_PLAIN = {"power", "plug", "temperature", "humidity", "sensor", "living", "room", "kitchen", "bedroom", "hall", "toilet",
              "outside", "online", "state", "level", "battery", "light", "lights", "main", "switch", "energy", "today"}
STUCK = re.compile(r"by itself|stuck|left on|stayed on|stayed off|would not|wouldn't|kept turning", re.I)   # on/off only for these


def names_match(name, text):
    """A hint's reading must be the same device the fault was about: one of its own words (not a plain one) is in the entry."""
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) >= 3 and w not in HINT_PLAIN]
    low = text.lower()
    return any(re.search(r"\b" + re.escape(w), low) for w in words)


def make_hints():
    """0.10.1 (Michael 26 Dec 2026, his Q2 A): each night the laptop brain reads every past fault in the house history and
    picks which of the readings Alf watches would show it coming back (or none). Only new or changed entries are read again.
    Every pick is checked in code: the reading must be one of his, the sign must fit it. Laptop only."""
    HOUSE.refresh()
    LIBRARY.refresh()
    here = brain_place()
    if here[0] != "laptop":
        return log("hints_waiting", why="laptop off")
    ladder = [i for i in load(LADDER, []) if i["area"] not in locked_areas()]
    menu = "\n".join(f"{n + 1}. {i['name']} (now {i.get('last_value')}{i.get('unit', '')})" for n, i in enumerate(ladder))
    doc = load(HISTORY_HINTS, {"items": {}})
    key = lambda e: hashlib.sha1((e.get("title", "") + "\n" + e["text"]).encode()).hexdigest()[:16]
    faults = [e for e in HOUSE.items if e.get("kind") == "fault"]
    made = 0
    for e in faults:
        if (doc["items"].get(e["id"]) or {}).get("h") == key(e):
            continue
        prompt = ("Here is a fault that happened before in Michael's home, from Claude's records:\n"
                  f"{e.get('title', '')}: {e['text']}\n\nHere are the readings Alf can watch:\n{menu}\n\n"
                  "Which ONE reading would show this same fault coming back? Only pick one if it clearly would; most faults "
                  "have none. Never pick 'off' or standby for something that normally rests off (a TV, a Shield, a lamp). Answer in JSON: {\"reading\": the number from the list or 0 for none, \"sign\": one of "
                  "\"unavailable\", \"on\", \"off\", \"above\", \"below\", \"value\": a number for above/below or null, "
                  "\"why\": one short plain sentence}. Never guess: 0 is a good answer.")
        try:
            out = ask_alf(prompt, place_now=here, temp=0.1)
        except Exception as ex:
            log("hints_failed", error=str(ex)[:160])
            break
        hint = {"h": key(e), "reading": None, "made": stamp()}
        try:
            n = int(out.get("reading") or 0)
        except (TypeError, ValueError):
            n = 0
        sign, value = str(out.get("sign") or "").lower(), number(out.get("value"))
        if 1 <= n <= len(ladder) and sign in ("unavailable", "on", "off", "above", "below"):
            item = ladder[n - 1]
            now = item.get("last_value")
            fits = (sign == "unavailable" or (sign in ("on", "off") and str(now).lower() in ("on", "off") and STUCK.search(e["text"]))
                    or (sign in ("above", "below") and value is not None and number(now) is not None))
            fits = fits and names_match(item["name"], e.get("title", "") + " " + e["text"])   # 26 Dec test: it picked a Hall plug for a Shield fault
            if fits:
                hint.update(reading=item["id"], name=item["name"], sign=sign, value=value, why=str(out.get("why") or "")[:200])
        doc["items"][e["id"]] = hint
        made += 1
    ids = {e["id"] for e in faults}
    doc["items"] = {k: v for k, v in doc["items"].items() if k in ids}
    doc["made"] = stamp()
    with LOCK:
        save(HISTORY_HINTS, doc)
    set_status(last_hints=stamp(), hints_read=made, hints_watching=sum(1 for v in doc["items"].values() if v.get("reading")))
    log("hints", read=made, watching=sum(1 for v in doc["items"].values() if v.get("reading")))


def check_hints(rows):
    """0.10.1: after each look, a reading that matches a past fault's sign on 2 looks in a row goes to Claude's check
    with that fault's history (as an unusual item of kind 'history'); the same fault at most once a day."""
    hints = load(HISTORY_HINTS, {}).get("items", {})
    if not hints:
        return
    vals = {r["id"]: r["v"] for r in rows}
    titles = {e["id"]: e for e in HOUSE.items}
    items = load(UNUSUAL, [])
    today = now_uk().date().isoformat()
    for eid, h in hints.items():
        if not h.get("reading") or h["reading"] not in vals or eid not in titles:
            continue
        v, sign = vals[h["reading"]], h["sign"]
        hit = ((sign == "unavailable" and v in (None, "unavailable", "unknown")) or (sign in ("on", "off") and str(v).lower() == sign)
               or (sign == "above" and number(v) is not None and number(v) > h["value"])
               or (sign == "below" and number(v) is not None and number(v) < h["value"]))
        u = next((x for x in items if x.get("kind") == "history" and x["id"] == "hist:" + eid and x["status"] in ("watching", "open")), None)
        if not hit:
            if u:
                u["status"] = "gone" if u["status"] == "watching" else "over"
                u["ended"] = stamp()
            continue
        if u:
            u.update(looks=u["looks"] + 1, last_seen=stamp(), value=v)
            if u["status"] == "watching":
                u["status"] = "open"
                log("history_match", entry=eid, name=h["name"], value=v)
            continue
        if any(x.get("kind") == "history" and x["id"] == "hist:" + eid and (x.get("started") or "")[:10] == today for x in items):
            continue
        e = titles[eid]
        items.append({"id": "hist:" + eid, "kind": "history", "key": uuid.uuid4().hex[:8], "name": h["name"], "entity_id": "",
                      "unit": "", "way": sign, "value": v, "hour": now_uk().hour, "started": stamp(), "last_seen": stamp(),
                      "looks": 1, "status": "watching",
                      "words": f"{h['name']} is {v} now, which looks like a past fault: {e.get('title', '')}. Last time: {e['text']}"[:900],
                      "history": [eid + ": " + e.get("title", "")]})
    items = [u for u in items if u["status"] != "gone"][-UNUSUAL_KEEP:]
    with LOCK:
        save(UNUSUAL, items)


def history_lines(entries):
    return "\n".join(f"- {i.get('title', '')}: {i['text']}" for i in entries)


LAPTOP_SEEN = {"t": 0.0, "up": False}


def brain_place():
    """0.4.8 (26 Dec 2026, his Q2 A): Alf thinks on the laptop's bigger brain when it answers, otherwise on the
    mini PC's small brain. Memory (meanings, memory library) always stays on the mini PC."""
    opts = options()
    url = (opts.get("brain_url") or "").strip()
    if url:
        if time.time() - LAPTOP_SEEN["t"] > 60:
            try:
                with urllib.request.urlopen(url.rstrip("/") + "/api/version", timeout=3):
                    LAPTOP_SEEN["up"] = True
            except Exception:
                LAPTOP_SEEN["up"] = False
            LAPTOP_SEEN["t"] = time.time()
        if LAPTOP_SEEN["up"]:
            return "laptop", url, opts.get("brain_model") or opts.get("model", "qwen3.5:4b")
    return "mini PC", opts.get("ollama_url", "http://76e18fb5-ollama:11434"), opts.get("model", "qwen3.5:4b")


SWITCH_MODEL = ""   # 0.11.3 (his Q2 A 26 Dec 2026): Alf's own 8B picks too (teacher test: 155/155 with his own examples);
                   # was "hf.co/your-model-man/qwen3.5-4b-home-assistant:Q4_K_M" (the 4B swap cost about 8 s a pick)


def switch_place():
    """0.11.1 (Michael 26 Dec 2026, his Q2 A): the 4B Home Assistant brain on the laptop ONLY picks which switch he
    meant (switch test: 9/10 at 1.6 s against 6.2 s, and it picked the right Bedroom light). Alf's own brain does all
    the talking, and the gate and never list still check every pick. Laptop off = Alf's usual brain picks."""
    place, url, model = brain_place()
    if place == "laptop":
        return place, url, (options().get("switch_model") or SWITCH_MODEL or model).strip()
    return place, url, model


def character():
    """Alf's character sheet; read fresh each chat so a new version works without a restart."""
    try:
        with open(CHARACTER, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def ask_alf(prompt, json_mode=True, gentle=False, system="", place_now=None, temp=0.4, limit=None):
    place, url, model = place_now or brain_place()
    try:
        return _ask_alf(prompt, json_mode, gentle, place, url, model, system, temp, limit)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        if place != "laptop":
            raise
        log("laptop_brain_failed", error=str(e)[:160])
        LAPTOP_SEEN.update({"t": time.time(), "up": False})
        opts = options()
        return _ask_alf(prompt, json_mode, gentle, "mini PC", opts.get("ollama_url", "http://76e18fb5-ollama:11434"),
                        opts.get("model", "qwen3.5:4b"), system, temp, limit)


# 0.11.8 (Michael 26 Dec 2026, his A + A): the laptop part of My Alf. Alf tells the laptop's own watch what job he is
# doing while its brain works, so the fan diary can say why the fan sped up. Look only, never stops a job.
JOB_WORDS = {"chat_with_alf": "Alf answering you in chat", "find_switch": "Alf working out which switch you meant",
             "make_hints": "Alf making memory hints", "learn": "Alf learning from the house",
             "_chat_facts": "Alf picking facts out of your chat", "say_chat": "Alf thinking of something to say",
             "say_hello": "Alf saying hello", "roundup": "Alf writing his round-up",
             "check_examples": "Alf checking his switch picks against Home Assistant"}


def _job_word():
    f = sys._getframe(2)
    while f is not None:
        if f.f_code.co_name in JOB_WORDS:
            return JOB_WORDS[f.f_code.co_name]
        f = f.f_back
    return "Alf using his brain"


def laptop_watch_url():
    u = urllib.parse.urlparse((options().get("brain_url") or "").strip())
    return f"http://{u.hostname}:11435" if u.hostname else ""


def laptop_say(text, seconds):
    w = laptop_watch_url()
    if not w:
        return
    try:
        req = urllib.request.Request(w + "/reason", data=json.dumps({"text": text, "seconds": seconds}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=1).close()
    except Exception:
        pass


def laptop_status():
    w = laptop_watch_url()
    if not w:
        return {"ok": False, "problem": "no laptop set"}
    try:
        with urllib.request.urlopen(w + "/status", timeout=3) as r:
            out = json.load(r)
        out["ok"] = True
        return out
    except Exception as e:
        return {"ok": False, "problem": "laptop not answering", "error": str(e)[:120]}


def _ask_alf(prompt, json_mode, gentle, place, url, model, system="", temp=0.4, limit=None, timeout=900):
    if place == "laptop":
        laptop_say(_job_word(), min(timeout, 900))
        try:
            return _ask_alf_now(prompt, json_mode, gentle, place, url, model, system, temp, limit, timeout)
        finally:
            laptop_say("", 0)
    return _ask_alf_now(prompt, json_mode, gentle, place, url, model, system, temp, limit, timeout)


def _ask_alf_now(prompt, json_mode, gentle, place, url, model, system="", temp=0.4, limit=None, timeout=900):
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    req_body = {
        "model": model,
        "messages": messages,
        "stream": False, "think": False,
        "options": {"temperature": temp, "num_ctx": 8192},
    }
    if place != "laptop":
        req_body["keep_alive"] = "5m"   # 0.12.1 (his Part 4): on the laptop its own 30 minutes win (OLLAMA_KEEP_ALIVE=30m)
    if gentle and place == "mini PC":
        req_body["options"]["num_thread"] = GENTLE_THREADS
    if limit:
        req_body["options"]["num_predict"] = int(limit)   # 0.12.0: idle jobs have a word limit
    if json_mode:
        req_body["format"] = "json"
    else:   # 0.15.6 (his Q3 A): look further back for repeats (Ollama's own default only looks back 64 pieces of words)
        req_body["options"].update({"repeat_penalty": 1.15, "repeat_last_n": 256})
    body = json.dumps(req_body).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/chat",
                                 data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    # speed of this answer, straight from the brain's own timings (one word is about 1.3 tokens)
    ev, evd = out.get("eval_count") or 0, out.get("eval_duration") or 0
    pe, ped = out.get("prompt_eval_count") or 0, out.get("prompt_eval_duration") or 0
    if ev and evd:
        LAST_SPEED.update({"t": stamp(), "tokens_per_second": round(ev / (evd / 1e9), 1),
                           "words_per_second": round(ev / (evd / 1e9) / 1.3, 1),
                           "reading_tokens_per_second": round(pe / (ped / 1e9), 1) if pe and ped else None,
                           "answer_tokens": ev, "question_tokens": pe,
                           "reading_seconds": round(ped / 1e9, 2) if ped else None,   # 0.12.0: short = the start was kept ready
                           "load_seconds": round((out.get("load_duration") or 0) / 1e9, 2),
                           "seconds": round((out.get("total_duration") or 0) / 1e9, 1), "brain": model, "where": place})
        set_status(last_speed=dict(LAST_SPEED))
    content = out["message"]["content"]
    return json.loads(content) if json_mode else content


def night_learning():
    return learn("night")


def learning_step():
    """A small learning step (every 2 minutes while he is up, 15 while he sleeps): one area at a time, last 6 hours, gentle on the processor."""
    s = load(STATUS, {})
    try:
        cpu = float(HA.get_state(SYSTEM_READINGS["processor"]).get("state"))
    except Exception:
        cpu = 0.0
    chat = load(CHAT, [])
    chatting = chat and now_uk() - datetime.fromisoformat(chat[-1]["t"]) < timedelta(minutes=5)
    if cpu > BUSY_PROCESSOR or chatting:
        why = "you were chatting" if chatting else f"the mini PC was busy ({cpu:.0f}%)"
        set_status(last_step=stamp(), last_step_result=f"Waited: {why}", next_step=_next_step())
        log("step_waited", cpu=cpu, chatting=bool(chatting))
        return {"ok": True, "waited": why}
    open_focus = [a for a in FOCUS_ORDER if a not in locked_areas()]
    turn = int(s.get("focus_count", s.get("step_count", 0)))   # 0.13.0: its own count, so history steps don't skip areas
    focus = open_focus[turn % len(open_focus)] if open_focus else None
    if s.get("app_focus") in open_focus:      # an app just changed: look at that first (his ask, 25 Dec 2026)
        focus = s["app_focus"]
        set_status(app_focus=None)
        return learn("step", focus)
    n = int(s.get("step_count", 0))
    set_status(step_count=n + 1)
    if n % SWEEP_EVERY != SWEEP_EVERY - 1 and HISTORY_LOCK.acquire(blocking=False):   # 0.13.0 the history sweep
        try:                                   # (his E then A, 27 Dec 2026); the lock stops the night jobs reading the same piece
            unit = history_unit()
            if unit:
                out = learn("step", unit["area"], history=unit)
                if out.get("ok"):
                    sweep_advance(unit["track"])
                return out
        finally:
            HISTORY_LOCK.release()
    set_status(focus_count=turn + 1)
    return learn("step", focus)


def _next_step():
    return (now_uk() + timedelta(minutes=step_gap())).isoformat(timespec="seconds")


# ---------- 0.13.0 The history sweep (Michael 27 Dec 2026, his E then A: "give him the full history to look at") ----------
# Home Assistant's detailed history only keeps 2 days, but its hourly averages for number readings go back months (from
# 8 Sep 2026). Alf works through ALL of it, a piece at a time, with a bookmark: first week by week from the very first
# week, a few readings per step; then month by month for the longer patterns; then each new week and month as it ends.
# Code works out the numbers (lowest, highest, average, the usual time of day); the brain only writes down patterns.
# Past faults Claude wrote down from that time and his own device notes come along to explain odd readings.
# A note from the history is only brought to Michael once it shows up in 2 DIFFERENT weeks (or months).
SWEEP = os.path.join(DATA, "sweep.json")
SWEEP_CHUNK = 7               # readings in one step (keeps a step inside the brain's reading space)
SWEEP_MAX_CHARS = 4500        # the readings; leaves room for past faults and device notes
SWEEP_EVERY = 4               # while history is left: 3 steps in 4 read the history, the 4th still learns the last 6 hours
SWEEP_FIXES, SWEEP_PAGES = 4, 3
SWEEP_PLAIN_WORDS = {"plug", "power", "sensor", "temperature", "humidity", "room", "living", "kitchen", "bedroom", "toilet",
                     "hall", "the", "battery", "level", "and", "outside", "energy", "use", "left", "right", "main", "small",
                     "utility", "cupboard", "window", "front", "back", "drive", "end", "door", "flat", "today", "yesterday"}
# 0.14.0 (his Q1 A + Q2 B, 27 Dec 2026): three tracks, each with its own bookmark. "numbers" = the useful number readings,
# "onoff" = lights, presence (every zone on its own), TV, doors, heating and the rest, read from the long-term store
# (InfluxDB, Alf's own look-only login), "later" = batteries and light levels, started only when the first two are up to
# date ("learn it all, the useful ones first and batteries and light levels last").
SWEEP_LATER_WORDS = ("battery", "light level")
SWEEP_TRACKS = ("numbers", "onoff", "later")
INFLUX = os.environ.get("ALF_INFLUX", "/config/influx.json")   # Alf's own look-only login (private, never in git)
OFF_WORDS = {"off", "closed", "idle", "standby", "not_home", "disarmed", "paused", "false", "none", "no"}
GONE_WORDS = {"unavailable", "unknown", ""}
MANY_STATE_KINDS = ("alarm_control_panel", "sensor", "select", "input_select", "device_tracker", "person")
DATE_FULL = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (20\d\d)\b")


def _monday(d):
    d = d.astimezone(UK)
    return datetime(d.year, d.month, d.day, tzinfo=UK) - timedelta(days=d.weekday())


def _month_after(d):
    return datetime(d.year + (d.month == 12), d.month % 12 + 1, 1, tzinfo=UK)


def _later(i):
    n = i["name"].lower()
    return any(w in n for w in SWEEP_LATER_WORDS)


def sweep_chunks(track="numbers"):
    """The readings for one track, grouped by area and name, SWEEP_CHUNK at a time, and the first day it has."""
    ladder = [i for i in load(LADDER, []) if i["area"] not in locked_areas() and (i.get("value", "state") == "state" or
              (track == "onoff" and i.get("value") == "attr:hvac_action"))]   # heating: when it was actually heating
    ids = sorted({i["entity_id"] for i in ladder})
    if track == "onoff":
        have, first = influx_have(ids), None
        if have:
            first = min(have.values())
        have = set(have)
        stats_have = {k for k, v in HA.get_hourly(ids, 0, start=datetime(2020, 1, 1, tzinfo=UK), period="month").items() if v}
        have -= stats_have                    # number readings are read from the hourly averages instead
    else:
        stats = HA.get_hourly(ids, 0, start=datetime(2020, 1, 1, tzinfo=UK), period="month")
        have = {k for k, v in stats.items() if v and (_later({"name": next(i["name"] for i in ladder if i["entity_id"] == k)})
                                                       == (track == "later"))}
        starts = [v[0]["start"] for k, v in stats.items() if v and k in have]
        first = datetime.fromtimestamp(min(starts) / 1000, UK) if starts else None
    items, seen = [], set()
    for i in sorted(ladder, key=lambda i: (i["area"], i["name"])):
        if i["entity_id"] in have and i["entity_id"] not in seen:
            seen.add(i["entity_id"])
            items.append({"entity_id": i["entity_id"], "name": i["name"], "area": i["area"], "unit": i.get("unit", "")})
    chunks = [items[n:n + SWEEP_CHUNK] for n in range(0, len(items), SWEEP_CHUNK)]
    return chunks, first


def _new_track(track):
    chunks, first = sweep_chunks(track)
    if not first or not chunks:
        return None
    return {"started": stamp(), "first": first.date().isoformat(), "week": _monday(first).isoformat(),
            "month": datetime(first.year, first.month, 1, tzinfo=UK).isoformat(), "chunk": 0, "chunks": chunks,
            "done": 0, "caught_up": None}


def sweep_all():
    """All three tracks (0.14.0). The 0.13.0 bookmark becomes the 'numbers' track; that week starts again from part 1
    because batteries and light levels moved to the 'later' track."""
    sw = load(SWEEP, {})
    if sw.get("week"):
        old = dict(sw, chunk=0)
        try:
            old["chunks"] = sweep_chunks("numbers")[0] or old["chunks"]
        except Exception as e:
            log("sweep_failed", error=str(e)[:200])
        sw = {"v": 2, "turn": 0, "tracks": {"numbers": old}}
        save(SWEEP, sw)
    sw.setdefault("v", 2)
    sw.setdefault("tracks", {})
    for track in SWEEP_TRACKS:
        if not sw["tracks"].get(track) and not sw.get("tried_" + track) == stamp()[:13]:
            try:
                made = _new_track(track)
            except Exception as e:
                log("sweep_failed", track=track, error=str(e)[:200])
                made = None
            sw["tried_" + track] = stamp()[:13]    # an empty track is tried again once an hour
            if made:
                sw["tracks"][track] = made
            save(SWEEP, sw)
    return sw


def sweep_state(track="numbers"):
    return (sweep_all().get("tracks") or {}).get(track)


def sweep_next(sw):
    """('week' or 'month', start, end) of the next stretch to read, or None when Alf is up to date."""
    now = now_uk()
    wk = datetime.fromisoformat(sw["week"])
    if wk + timedelta(days=7) <= now:
        return "week", wk, wk + timedelta(days=7)
    mo = datetime.fromisoformat(sw["month"])
    if _month_after(mo) <= now:
        return "month", mo, _month_after(mo)
    return None


def sweep_total(sw):
    """Steps still to go before one track is up to date (for the status line)."""
    now, per = now_uk(), max(1, len(sw.get("chunks") or []))
    weeks = max(0, int((now - datetime.fromisoformat(sw["week"])).days // 7))
    months, mo = 0, datetime.fromisoformat(sw["month"])
    while _month_after(mo) <= now:
        months, mo = months + 1, _month_after(mo)
    return max(0, (weeks + months) * per - int(sw.get("chunk", 0)))


# ---------- 0.14.0 The long-term store (InfluxDB): exact on/off times, Alf's own look-only login ----------
def influx_query(q):
    c = load(INFLUX, {})
    if not c.get("password"):
        raise RuntimeError("no long-term store login")
    p = {"u": c["username"], "p": c["password"], "db": c.get("database", "home_assistant"), "epoch": "s", "q": q}
    url = f"http://{c.get('host', 'a0d7b954-influxdb')}:{c.get('port', 8086)}/query?" + urllib.parse.urlencode(p)
    with urllib.request.urlopen(url, timeout=120) as r:
        res = json.load(r)["results"][0]
    if res.get("error"):
        raise RuntimeError(res["error"][:150])
    return res.get("series") or []


def _ident(e):
    return '"' + e.replace('"', '') + '"'


def influx_have(ids):
    """{entity_id: first time it has an on/off state} for the watched devices the long-term store keeps."""
    names = {v[0] for s in influx_query("SHOW MEASUREMENTS") for v in s["values"]}
    out = {}
    for e in ids:
        if e not in names:
            continue
        s = influx_query(f"SELECT first(state) FROM {_ident(e)}")
        if s and s[0]["values"]:
            out[e] = datetime.fromtimestamp(s[0]["values"][0][0], UK)
    return out


def _state_word(e, state, action):
    """What one recorded state means: 'on', 'off', 'gone' (dropped out) or, for many-state things, the state itself."""
    st = str(state or "").strip()
    if st.lower() in GONE_WORDS:
        return "gone"
    dom = e.split(".")[0]
    if dom in MANY_STATE_KINDS:
        return st.replace("_", " ")
    if dom == "climate" and action is not None:
        a = str(action).lower()
        return "on" if a in ("heating", "cooling", "drying", "fan") else "off"
    if dom == "media_player":
        return "off" if st.lower() in ("off", "standby") else "on"
    return "off" if st.lower() in OFF_WORDS else "on"


def influx_runs(e, start, end):
    """[(from, to, word)] for one device between start and end: what it was doing and when, the state it was in at
    the start included. Repeats (the store also saves a line when only a detail changes) are joined up."""
    fields = "state, hvac_action_str" if e.startswith("climate.") else "state"
    before = influx_query(f"SELECT last(state) FROM {_ident(e)} WHERE time < {int(start.timestamp())}s")
    rows = []
    for s in influx_query(f"SELECT {fields} FROM {_ident(e)} WHERE time >= {int(start.timestamp())}s AND "
                          f"time < {int(end.timestamp())}s"):
        cols = s["columns"]
        for v in s["values"]:
            r = dict(zip(cols, v))
            rows.append((r["time"], _state_word(e, r.get("state"), r.get("hvac_action_str") if "hvac_action_str" in r else None)))
    if e.startswith("climate.") and before:
        b = influx_query(f"SELECT last(state), last(hvac_action_str) FROM {_ident(e)} WHERE time < {int(start.timestamp())}s")
        first_word = _state_word(e, b[0]["values"][0][1], b[0]["values"][0][2]) if b else None
    else:
        first_word = _state_word(e, before[0]["values"][0][1], None) if before else None
    runs, cur, since = [], first_word, start
    for ts, word in sorted(rows):
        t = datetime.fromtimestamp(ts, UK)
        if word == cur:
            continue
        if cur is not None and t > since:
            runs.append((since, t, cur))
        cur, since = word, t
    if cur is not None:
        runs.append((since, min(end, now_uk()), cur))
    return runs


def _dur(sec):
    m = int(round(sec / 60))
    return f"{m // 60}h {m % 60}m" if m >= 60 else f"{m}m"


def _day_split(runs):
    """Cuts runs at midnight (UK) so each day stands on its own."""
    out = {}
    for a, b, w in runs:
        while a < b:
            nxt = datetime(a.year, a.month, a.day, tzinfo=UK) + timedelta(days=1)
            c = min(b, nxt)
            out.setdefault(a.date(), []).append((a, c, w))
            a = c
    return out


def _median_time(ts):
    if not ts:
        return None
    m = sorted(t.hour * 60 + t.minute for t in ts)[len(ts) // 2]
    return f"{m // 60:02d}:{m % 60:02d}"


def onoff_week_lines(chunk, start, end):
    lines = []
    for i in chunk:
        e = i["entity_id"]
        runs = influx_runs(e, start, end)
        if not runs:
            continue
        days = _day_split(runs)
        gone = [r for r in runs if r[2] == "gone"]
        many = e.split(".")[0] in MANY_STATE_KINDS
        words = {r[2] for r in runs if r[2] != "gone"}
        if len(words) == 1 and not gone:
            lines.append(f"{i['name']}: stayed {words.pop()} " + ("all week." if len(days) >= 7 else
                         f"the whole time it has records this week ({len(days)} day{'s' if len(days) != 1 else ''})."))
            continue
        parts, firsts, lasts = [], [], []
        for d, rs in sorted(days.items()):
            if many:
                tot = {}
                for a, b, w in rs:
                    if w != "gone":
                        tot[w] = tot.get(w, 0) + (b - a).total_seconds()
                top = sorted(tot.items(), key=lambda x: -x[1])[:3]
                parts.append(f"{d:%a %-d %b} " + ", ".join(f"{w} {_dur(s)}" for w, s in top))
                continue
            on = [(a, b) for a, b, w in rs if w == "on"]
            starts = [a for a, b, w in rs if w == "on" and a > datetime(d.year, d.month, d.day, tzinfo=UK)]
            if not on:
                parts.append(f"{d:%a %-d %b} off all day")
                continue
            total = sum((b - a).total_seconds() for a, b in on)
            if total >= 86340:
                parts.append(f"{d:%a %-d %b} on all day")
                continue
            ends = [b for a, b in on if b < datetime(d.year, d.month, d.day, tzinfo=UK) + timedelta(days=1) - timedelta(seconds=60)]
            if starts:
                firsts.append(starts[0])
            if ends:
                lasts.append(ends[-1])
            parts.append(f"{d:%a %-d %b} on {len(starts)} time{'s' if len(starts) != 1 else ''}, {_dur(total)} in all"
                         + (f", first on {starts[0]:%H:%M}" if starts else "") + (f", last off {ends[-1]:%H:%M}" if ends else ""))
        line = f"{i['name']}: " + "; ".join(parts) + "."
        if firsts or lasts:
            line += " Across the week it usually" + (f" first came on about {_median_time(firsts)}" if firsts else "") + \
                    (" and" if firsts and lasts else "") + (f" last went off about {_median_time(lasts)}" if lasts else "") + "."
        if gone:
            line += f" It dropped out of Home Assistant {len(gone)} time{'s' if len(gone) != 1 else ''} ({_dur(sum((b - a).total_seconds() for a, b, _ in gone))} in all)."
        lines.append(line)
    return lines


def onoff_month_lines(chunk, start, end):
    prev = datetime(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1, tzinfo=UK)
    lines = []
    for i in chunk:
        e = i["entity_id"]
        runs = influx_runs(e, prev, end)
        days = _day_split(runs)
        this = {d: rs for d, rs in days.items() if d >= start.date()}
        before = {d: rs for d, rs in days.items() if d < start.date()}
        if len(this) < 7:
            continue
        words = {w for rs in this.values() for a, b, w in rs}
        if len(words) == 1:
            lines.append(f"{i['name']} in {start:%B %Y}: stayed {words.pop()} all month.")
            continue
        many = e.split(".")[0] in MANY_STATE_KINDS
        def per_day(group, word=None):
            tot = {}
            for rs in group.values():
                for a, b, w in rs:
                    if w != "gone":
                        tot[w] = tot.get(w, 0) + (b - a).total_seconds()
            return {w: s / max(1, len(group)) for w, s in tot.items()}
        if many:
            avg = sorted(per_day(this).items(), key=lambda x: -x[1])[:3]
            line = f"{i['name']} in {start:%B %Y}: on an average day " + ", ".join(f"{w} {_dur(s)}" for w, s in avg) + "."
            if len(before) >= 7:
                old = sorted(per_day(before).items(), key=lambda x: -x[1])[:3]
                line += f" In {prev:%B}: " + ", ".join(f"{w} {_dur(s)}" for w, s in old) + "."
            lines.append(line)
            continue
        weeks = {}
        for d, rs in this.items():
            on = sum((b - a).total_seconds() for a, b, w in rs if w == "on")
            times = sum(1 for a, b, w in rs if w == "on" and a > datetime(d.year, d.month, d.day, tzinfo=UK))
            weeks.setdefault(_monday(datetime(d.year, d.month, d.day, tzinfo=UK)).date(), []).append((on, times))
        wk = ", ".join(f"week of {d:%-d %b} {_dur(sum(x[0] for x in v) / len(v))} a day ({sum(x[1] for x in v) / len(v):.0f} times)"
                       for d, v in sorted(weeks.items()))
        line = f"{i['name']} in {start:%B %Y}: on {_dur(per_day(this).get('on', 0))} on an average day; weekly: {wk}."
        if len(before) >= 7:
            line += f" In {prev:%B} it was on {_dur(per_day(before).get('on', 0))} on an average day."
        gone = sum(1 for rs in this.values() for a, b, w in rs if w == "gone")
        if gone:
            line += f" It dropped out {gone} time{'s' if gone != 1 else ''} this month."
        lines.append(line)
    return lines


def _hour_word(h):
    return f"{h:02d}:00"


def sweep_week_lines(chunk, start, end):
    stats = HA.get_hourly([i["entity_id"] for i in chunk], 0, start=start, end=end)
    lines = []
    for i in chunk:
        rows = [r for r in stats.get(i["entity_id"], []) if number(r.get("mean")) is not None]
        if len(rows) < 24:
            continue
        unit, days, by_hour = i.get("unit", ""), {}, {}
        for r in rows:
            t = datetime.fromtimestamp(r["start"] / 1000, UK)
            days.setdefault(t.date(), []).append((t, number(r.get("min")), number(r.get("max")), number(r["mean"])))
            by_hour.setdefault(t.hour, []).append(number(r["mean"]))
        parts, flat = [], set()
        for d, rs in sorted(days.items()):
            lo = min(rs, key=lambda x: x[1] if x[1] is not None else x[3])
            hi = max(rs, key=lambda x: x[2] if x[2] is not None else x[3])
            lov, hiv = (lo[1] if lo[1] is not None else lo[3]), (hi[2] if hi[2] is not None else hi[3])
            avg = sum(x[3] for x in rs) / len(rs)
            if nice(lov, unit) == nice(hiv, unit):     # it did not move all day: say so in a few words
                flat.add(nice(lov, unit))
                parts.append(f"{d:%a %-d %b} stayed at {nice(lov, unit)}")
            else:
                parts.append(f"{d:%a %-d %b} low {nice(lov, unit)} about {lo[0]:%H}:00, high {nice(hiv, unit)} about "
                             f"{hi[0]:%H}:00, average {nice(avg, unit)}")
        if len(flat) == 1 and len(parts) == len(days) and all("stayed at" in x for x in parts):
            lines.append(f"{i['name']}: stayed at {flat.pop()} all week ({len(days)} days with readings).")
            continue
        shape = {h: sum(v) / len(v) for h, v in by_hour.items() if v}
        usual = ""
        if len(shape) >= 18 and max(shape.values()) != min(shape.values()):
            usual = (f" Across the week it was usually lowest about {_hour_word(min(shape, key=shape.get))} and highest "
                     f"about {_hour_word(max(shape, key=shape.get))}.")
        lines.append(f"{i['name']}: " + "; ".join(parts) + "." + usual)
    return lines


def sweep_month_lines(chunk, start, end):
    prev = datetime(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1, tzinfo=UK)
    stats = HA.get_hourly([i["entity_id"] for i in chunk], 0, start=prev, end=end, period="day")
    lines = []
    for i in chunk:
        unit, this, before = i.get("unit", ""), [], []
        for r in stats.get(i["entity_id"], []):
            if number(r.get("mean")) is None:
                continue
            t = datetime.fromtimestamp(r["start"] / 1000, UK)
            (this if t >= start else before).append((t, number(r.get("min")), number(r.get("max")), number(r["mean"])))
        if len(this) < 7:
            continue
        lo = min(this, key=lambda x: x[1] if x[1] is not None else x[3])
        hi = max(this, key=lambda x: x[2] if x[2] is not None else x[3])
        avg = sum(x[3] for x in this) / len(this)
        weeks = {}
        for t, _, _, m in this:
            weeks.setdefault(_monday(t).date(), []).append(m)
        wk = ", ".join(f"week of {d:%-d %b} {nice(sum(v) / len(v), unit)}" for d, v in sorted(weeks.items()))
        line = (f"{i['name']} in {start:%B %Y}: lowest {nice(lo[1] if lo[1] is not None else lo[3], unit)} on {lo[0]:%a %-d %b}, "
                f"highest {nice(hi[2] if hi[2] is not None else hi[3], unit)} on {hi[0]:%a %-d %b}, average {nice(avg, unit)}; "
                f"weekly averages: {wk}.")
        if len(before) >= 7:
            line += f" The month before ({prev:%B}) averaged {nice(sum(x[3] for x in before) / len(before), unit)}."
        lines.append(line)
    return lines


def sweep_fixes(chunk, start, end):
    """Past faults and fixes Claude wrote down with a date inside this stretch (closest to these readings first)."""
    words = set()
    for i in chunk:
        words |= set(words_of(i["name"]))
    found = []
    for e in HOUSE.items:
        text = (e.get("title", "") + " " + e.get("text", ""))
        for d, m, y in DATE_FULL.findall(text):
            try:
                when = datetime(int(y), MONTHS.index(m.lower()) + 1, int(d), tzinfo=UK)
            except ValueError:
                continue
            if start <= when < end:
                found.append((-len(words & set(words_of(text))), e))
                break
    found.sort(key=lambda x: x[0])
    return [f"- {e.get('title', '')}: {e['text'][:260]}" for _, e in found[:SWEEP_FIXES]]


def sweep_pages(chunk):
    """His own device entries (Claude's device notes, in the house history) for these readings: same room and 2 shared
    real words in the name. Exact, his own devices; the makers' manuals are left out here because a name like
    'Bedroom dehumidifier plug' cannot tell which model it is (spare-copy test 27 Dec 2026 matched the wrong one)."""
    rooms = ("living room", "kitchen", "hall", "bedroom", "toilet", "outside", "utility")
    out, seen = [], set()
    for i in chunk:
        name = i["name"].lower()
        room = next((r for r in rooms if r in name), None)
        own = set(words_of(name)) - SWEEP_PLAIN_WORDS
        for e in HOUSE.items:
            if e.get("kind") != "device" or e["id"] in seen or len(own & set(words_of(e.get("title", "")))) < 2:   # 1 word matched wrong ones in tests
                continue
            if room and room not in (str(e.get("room", "")) + " " + e.get("title", "")).lower():
                continue
            seen.add(e["id"])
            out.append(f"- {e.get('title', '')}: {e['text'][:260]}")
            break
    return out[:SWEEP_PAGES]


def _track_unit(track, sw, allsw):
    """The next piece of one track, or None when that track is up to date (bookmarks of empty pieces move on)."""
    for _ in range(40):                       # skip pieces with no readings (a device added later) without a brain call
        nxt = sweep_next(sw)
        if not nxt:
            if not sw.get("caught_up"):
                sw["caught_up"] = stamp()
                save(SWEEP, allsw)
                log("sweep_caught_up", track=track, done=sw.get("done", 0))
            return None
        kind, start, end = nxt
        if int(sw.get("chunk", 0)) == 0:        # a new stretch: pick up readings added since
            try:
                sw["chunks"] = sweep_chunks(track)[0] or sw["chunks"]
            except Exception as e:
                log("sweep_failed", track=track, error=str(e)[:200])
        chunks = sw["chunks"]
        k = int(sw.get("chunk", 0)) % max(1, len(chunks))
        chunk = chunks[k]
        if track == "onoff":
            make = onoff_week_lines if kind == "week" else onoff_month_lines
        else:
            make = sweep_week_lines if kind == "week" else sweep_month_lines
        try:
            lines = make(chunk, start, end)
        except Exception as e:
            log("sweep_failed", track=track, error=str(e)[:200])
            return None
        span = (f"week of {start:%a %-d %b %Y}" if kind == "week" else f"{start:%B %Y}")
        label = f"{span}, part {k + 1} of {len(chunks)}" + (" (on and off)" if track == "onoff" else
                                                             " (batteries and light levels)" if track == "later" else "")
        if lines:
            area = max({i["area"] for i in chunk}, key=lambda a: sum(1 for i in chunk if i["area"] == a))
            extra = ""
            fixes = sweep_fixes(chunk, start, end)
            if fixes:
                extra += "Faults and fixes Claude wrote down from that time (they may explain odd readings):\n" + "\n".join(fixes) + "\n\n"
            try:
                pages = sweep_pages(chunk)
            except Exception:
                pages = []
            if pages:
                extra += "What Claude's notes say about these devices:\n" + "\n".join(pages) + "\n\n"
            if track == "onoff":
                header = ((f"Facts worked out by code from the exact times each device changed, kept in the long-term store, for "
                           f"the {span} (UK time). 'On' means on, open, someone there, playing or heating; 'dropped out' means "
                           "Home Assistant could not reach it. Use the numbers and times as they are. Look for what happens "
                           "again and again across the days of this week:\n") if kind == "week" else
                          (f"Facts worked out by code from the exact times each device changed, for {span} (UK time). Use the "
                           "numbers as they are. Look for longer patterns: how this month differs from the month before and "
                           "from week to week:\n"))
            else:
                header = ((f"Facts worked out by code from Home Assistant's hourly averages for the {span} (UK time). A time means "
                           "'during that hour'; a low or high is the lowest or highest reading in that hour. Use the numbers as they "
                           "are. Look for what happens again and again across the days of this week:\n") if kind == "week" else
                          (f"Facts worked out by code from Home Assistant's daily averages for {span} (UK time). Use the numbers as "
                           "they are. Look for longer patterns: how this month differs from the month before and from week to week:\n"))
            return {"lines": lines, "header": header, "extra": extra, "key": f"{kind}-{start.date().isoformat()}",   # same week = same "day", whichever track
                    "label": label, "area": area, "kind": kind, "track": track}
        _advance(sw)
        save(SWEEP, allsw)
    return None


def history_unit():
    """The next piece of the full history for a learning step, or None when Alf is up to date. The useful number
    readings and the on/off devices take turns; batteries and light levels only start once both are up to date
    (his Q1 A, 27 Dec 2026), and after that all three take turns with each new week and month."""
    try:
        allsw = sweep_all()
    except Exception as e:
        log("sweep_failed", error=str(e)[:200])
        return None
    tracks = allsw.get("tracks") or {}
    if not tracks:
        return None
    first_done = all(tracks.get(t, {}).get("caught_up") or t not in tracks for t in ("numbers", "onoff"))
    order = [t for t in SWEEP_TRACKS if t in tracks and (t != "later" or first_done)]
    turn = int(allsw.get("turn", 0))
    unit = None
    for n in range(len(order)):
        track = order[(turn + n) % len(order)]
        unit = _track_unit(track, tracks[track], allsw)
        if unit:
            allsw["turn"] = (turn + n + 1) % max(1, len(order))
            save(SWEEP, allsw)
            break
    done = sum(int(s.get("done", 0)) for s in tracks.values())
    left = sum(sweep_total(s) for t, s in tracks.items())
    first = min((s.get("first") for s in tracks.values() if s.get("first")), default=None)
    if unit:
        set_status(history_sweep={"done": done, "left": left, "caught_up": None, "from": first,
                                  "now": f"Reading the {unit['label']}"})
    else:
        last = max((s.get("caught_up") or "" for s in tracks.values()), default="") or stamp()
        set_status(history_sweep={"done": done, "left": 0, "caught_up": last, "from": first,
                                  "now": "Up to date: reads each new week and month as it ends"})
    return unit


def _advance(sw):
    nxt = sweep_next(sw)
    if not nxt:
        return
    kind, start, end = nxt
    sw["chunk"] = int(sw.get("chunk", 0)) + 1
    sw["done"] = int(sw.get("done", 0)) + 1
    if sw["chunk"] >= len(sw.get("chunks") or []):
        sw["chunk"] = 0
        sw["week" if kind == "week" else "month"] = end.isoformat()


def sweep_advance(track="numbers"):
    """Moves one track's bookmark on by one piece (only after the brain answered, so a failed step is tried again)."""
    with LOCK:
        allsw = load(SWEEP, {})
        sw = (allsw.get("tracks") or {}).get(track)
        if sw:
            _advance(sw)
            save(SWEEP, allsw)


def learn(kind="night", focus=None, history=None):
    """history (0.13.0, the history sweep): {"lines", "header", "extra", "key", "label"} from history_step(): a stretch of
    the full history instead of the last 6 hours; key = the week it covers, so 'seen on 2 different days' means 2 weeks."""
    step = kind == "step"
    set_status(learning_now=(f"Reading the house history: {history['label']}" if history else
                             f"Learning a little about {AREAS[focus].lower()}" if step and focus
                             else "Thinking about today and writing notes"))
    started = time.time()
    locked = locked_areas()
    open_areas = {k: v for k, v in AREAS.items() if k not in locked}
    notes = load(NOTES, [])
    questions = load(QUESTIONS, [])
    base_n, base_q = {n.get("id") for n in notes}, {q.get("id") for q in questions}   # 30 Dec 2026: see the save below
    waiting = [q for q in questions if q["status"] == "waiting"]
    right = [n for n in notes if n["status"] == "right"]
    # Many device facts now (25 Dec 2026): his own rules always come along, plus a fresh mix from the area being learned.
    rules = [n["text"] for n in right if n["source"] == "told" and n["area"] in ("likes", "day", "people")][:20]
    pool = [n["text"] for n in right if n["text"] not in rules and (not (step and focus) or n["area"] == focus)]
    known = rules + random.sample(pool, min(25, len(pool)))
    unsure = [n["text"] for n in notes if n["status"] == "new"][-20:]
    wrong_all = [n for n in notes if n["status"] == "wrong"]
    def with_why(n):   # the reason it is wrong, when Michael or Claude gave one, so Alf learns WHY and not only "wrong"
        return n["text"] + (f" (WHY it is wrong: {n['why']})" if n.get("why") else "")
    wrong = [with_why(n) for n in wrong_all if not (step and focus) or n["area"] == focus][-25:]
    wrong += [with_why(n) for n in wrong_all[-10:] if with_why(n) not in wrong]
    more = extra_rules()
    if history:
        facts, summary, cap = history["lines"], list(history["lines"]), SWEEP_MAX_CHARS
    else:
        facts = count_patterns(6 if step else 24, focus if step else None)   # a small step only reads its own area
        summary, cap = [f["text"] for f in facts] or day_summary(focus if step else None), SUMMARY_MAX_CHARS
    if len("\n".join(summary)) > cap and not history:   # too many to read at once: start somewhere new each time
        k = random.randrange(len(summary))
        summary = summary[k:] + summary[:k]
    while len("\n".join(summary)) > cap and len(summary) > 1:
        summary.pop()
    hours = len({r["t"][:13] for r in readings_since(24)})
    if not step and not facts and hours < 6:  # too little to learn from yet (e.g. the first day)
        set_status(last_night=stamp(), learning_now="Resting until the next look",
                   last_night_result=f"Skipped: only {hours} hours of readings so far")
        log("night_skipped", hours=hours)
        return {"ok": True, "skipped": hours}
    room = MAX_WAITING_QUESTIONS - len(waiting)
    max_notes, max_q = (STEP_NOTES, STEP_QUESTIONS) if step else (5, 5)
    can_see = {i["area"] for i in load(LADDER, [])}
    blind = step and focus and focus not in can_see and not history   # no readings for this area yet: only ask him, never invent a note
    if blind:
        max_notes, summary = 0, []
    hours_back = 6 if step else 24
    prompt = (
        "You are Alf, learning about Michael and his flat in the UK so you can help him. "
        "Write in plain, short, friendly UK English.\n\n"
        "What you already know (Michael said these are right):\n" + "\n".join("- " + t for t in known) + "\n\n"
        "Notes Michael marked WRONG. Never write these again, not in new words and not with new numbers, and never ask a "
        "question built on them:\n" + ("\n".join("- " + t for t in wrong) or "- none") + "\n\n"
        "Notes you wrote that Michael has not checked yet:\n" + ("\n".join("- " + t for t in unsure) or "- none") + "\n\n"
        "Questions already waiting for Michael:\n" + ("\n".join("- " + q["text"] for q in waiting[-30:]) or "- none") + "\n\n"
        + (history["header"] if history else
           f"Facts worked out by code from his home's own history, last {hours_back} hours, UK time. These times are EXACT: use them "
           f"as they are. 'already ... at the start' means it was like that before the {hours_back} hours began, NOT that it changed then:\n")
        + ("\n".join("- " + t for t in summary) or "- none yet") + "\n\n"
        + ((history.get("extra") or "") if history else "") +
        f"Task: write up to {max_notes} NEW notes you can learn from these readings (patterns, not single numbers), and up to "
        f"{min(max_q, max(room, 0))} NEW short questions for Michael that would help you know him and his home better. "
        + (f"This time think only about the area '{focus}' ({AREAS[focus]}). " if step and focus else "")
        + (f"You have NO readings about '{focus}', so write no notes; ask about it without linking it to the readings. "
           if blind else "") +
        "Never repeat a note or question above, not even in new words. Never guess facts you cannot see. "
        "Rules for every note: (1) ONE event is not a pattern: only write about something that happens again and again. "
        "(2) A reading that stays the same means nothing happened: it does NOT mean something went on for hours "
        "(a water or food count that has not changed is NOT drinking or eating). (3) Check the order of the times: a thing "
        "cannot be caused by something that happened after it. (4) Check every note against what Michael told you above "
        "(his routine, his rooms, Milo, his devices); if it does not fit, do not write it. (5) Use room and device names "
        "exactly as they are in the readings. (6) Only ask questions about the readings or what he told you, never about a "
        "note he has not marked right. "
        + "".join(f"({7 + i}) {r['rule'].strip()} Why: {str(r.get('why', '')).strip()} " for i, r in enumerate(more)) +
        "Never guess WHY something happens (the heating switches itself on and off by its own schedule): write what the "
        "readings show, or ask Michael why. "
        "Only use these areas: " + ", ".join(f"{k} ({v})" for k, v in open_areas.items()) + ". "
        + lock_line() +
        'Answer only with JSON: {"notes":[{"area":"home","text":"..."}],"questions":[{"area":"day","text":"..."}]}'
    )
    try:
        answer = ask_alf(prompt, gentle=step)
    except Exception as e:
        if step:
            set_status(learning_now="Resting until the next step", last_step=stamp(), next_step=_next_step(),
                       last_step_result="My brain didn't answer, I'll try again next time")
        else:
            set_status(learning_now="Resting (last night's learning failed, will try again tomorrow)")
        log(kind + "_failed", error=str(e)[:200])
        return {"ok": False, "error": str(e)[:200]}
    seen = {norm(n["text"]) for n in notes} | {norm(q["text"]) for q in questions}
    today = history["key"] if history else now_uk().date().isoformat()
    held = [h for h in load(HELD, []) if now_uk() - datetime.fromisoformat(h["created"]) < timedelta(days=HELD_KEEP_DAYS)]
    cands = [(str(i.get("area", "")), str(i.get("text", "")).strip()) for i in (answer.get("notes") or [])[:max_notes]]
    cands = [(a, t) for a, t in cands if a in open_areas and 8 <= len(t) <= 300 and not too_alike(t, seen)]
    qcands = [(str(i.get("area", "")), str(i.get("text", "")).strip()) for i in (answer.get("questions") or [])[:max_q]]
    qcands = [(a, t) for a, t in qcands if a in open_areas and 8 <= len(t) <= 300 and not too_alike(t, seen)]
    wrong_texts = [n["text"] for n in wrong_all]
    vecs = embed(wrong_texts + [h["text"] for h in held] + [t for _, t in cands] + [t for _, t in qcands])
    if vecs is None:   # memory model not there: hold every note, ask no questions this time (never risk a repeat)
        wv, hv, cv, qv = [], [], [None] * len(cands), []
        qcands = []
    else:
        a, b, c = len(wrong_texts), len(wrong_texts) + len(held), len(wrong_texts) + len(held) + len(cands)
        wv, hv, cv, qv = vecs[:a], vecs[a:b], vecs[b:c], vecs[c:]
    added_notes, added_questions, dropped, kept_back = 0, 0, 0, 0
    for (area, text), v in zip(cands, cv):
        if v is not None and most_like(v, wv) >= SAME_AS_WRONG:
            dropped += 1           # he already said this is wrong
            continue
        match = None
        if v is not None:
            for h, hvec in zip(held, hv):
                if h.get("seen", h["created"][:10]) != today and likeness(v, hvec) >= SAME_NOTE:
                    match = h
                    break
        if match:                  # seen on 2 different days: now he may check it (the earlier wording, first seen)
            notes.append(new_note(match["area"], match["text"], "alf"))
            held.remove(match)
            seen.add(norm(match["text"]))
            added_notes += 1
        elif v is not None and any(h.get("seen", h["created"][:10]) == today and likeness(v, hvec) >= SAME_NOTE
                                   for h, hvec in zip(held, hv)):
            dropped += 1           # already held from earlier today
        else:
            held.append({"area": area, "text": text, "created": stamp(), "seen": today})
            if v is not None:
                hv.append(v)
            seen.add(norm(text))
            kept_back += 1
    asked = [q["text"] for q in questions[-150:]] if qcands else []
    av = (embed(asked) or []) if asked else []   # 0.11.0: the same question in new words is not asked again (26 Dec 2026)
    for (area, text), v in zip(qcands, qv):
        if room <= 0:
            break
        if most_like(v, wv) >= QUESTION_ON_WRONG:
            dropped += 1           # built on a note he marked wrong
            continue
        if most_like(v, av) >= QUESTION_SAME:
            dropped += 1           # already asked (waiting, answered or skipped), only worded differently
            continue
        av.append(v)
        questions.append({"id": uuid.uuid4().hex[:8], "area": area, "text": text, "created": stamp(),
                          "status": "waiting", "answer": None, "answered": None})
        seen.add(norm(text))
        added_questions += 1
        room -= 1
    with LOCK:   # 30 Dec 2026 fix: this step thinks for minutes, so answers and marks made meanwhile (Claude, Michael) must
        # never be overwritten by the old copy loaded at the start: re-read both lists now and only ADD the new items
        cur_n, cur_q = load(NOTES, []), load(QUESTIONS, [])
        have_n, have_q = {n.get("id") for n in cur_n}, {q.get("id") for q in cur_q}
        cur_n += [n for n in notes if n.get("id") not in base_n and n.get("id") not in have_n]
        cur_q += [q for q in questions if q.get("id") not in base_q and q.get("id") not in have_q]
        save(NOTES, cur_n)
        save(QUESTIONS, cur_q)
        save(HELD, held)
    secs = round(time.time() - started)
    result = f"{added_notes} notes and {added_questions} questions in {secs} seconds"
    if kept_back or dropped:
        result += f" ({kept_back} kept back until seen on another day, {dropped} left out as repeats)"
    log("note_filter", kept_back=kept_back, dropped=dropped, held=len(held))
    if step:
        set_status(last_step=stamp(), next_step=_next_step(), learning_now="Resting until the next step",
                   last_step_result=result + (f" (history: {history['label']})" if history else f" ({AREAS[focus]})" if focus else ""))
        log("learning_step", focus=focus, notes=added_notes, questions=added_questions, seconds=secs,
            **({"history": history["label"]} if history else {}))
        return {"ok": True, "notes": added_notes, "questions": added_questions, "seconds": secs}
    set_status(last_night=stamp(), learning_now="Resting until the next look", last_night_result=result)
    log("night_learning", notes=added_notes, questions=added_questions, seconds=secs)
    trim_readings()
    trim_engine()
    return {"ok": True, "notes": added_notes, "questions": added_questions, "seconds": secs}


# ---------- 0.12.0 Grounded idle jobs (Michael 27 Dec 2026: his plan instead of self-study, Q1 B, Q2 B + addendum) ----------
# His brain does not change by itself, so idle time goes on grounded, gated jobs: (1) round-ups every hour (the big kind
# overnight) of new Home Assistant errors, odd readings and devices that dropped out; (2) real checks: his checked
# examples run through the switch picking, and code (not the brain) checks every pick against Home Assistant's own list
# of devices and actions; (3) rest when nothing is due. Hard limits: look only (these jobs never switch or write anything
# in Home Assistant), a time and word limit on every brain call, a rest gap between jobs, never while he chats or a test
# runs, never on the mini PC (round-ups are then written by code alone). Real misses go on a list with the right answer.
ROUNDUPS = os.path.join(DATA, "roundups.json")
MISSES = os.path.join(DATA, "misses.json")
CHECKS = os.path.join(DATA, "checks.json")
ERRORS_FEED = os.environ.get("ALF_ERRORS", "/config/errors.json")   # written by Claude's error watch every 30 min (masked)
REFERENCE = os.environ.get("ALF_REFERENCE", "/config/reference.md")   # the house reference sheet Claude keeps (private)
IDLE = {"roundup": {"every_min": 60, "seconds": 120, "tokens": 320, "hours": 1, "lines": 6},
        "roundup_big": {"seconds": 300, "tokens": 700, "hours": 8, "lines": 10},
        "checks": {"every_min": 30, "batch": 6, "seconds": 60}}
BIG_FROM, BIG_TO = 23, 7       # his Q2 B: "plus big ones overnight": the hourly round-up is the big kind 23:00-07:00 UK
IDLE_GAP = 300                 # rest at least 5 minutes between two idle jobs
IDLE_PAUSE_WORDS = ("weekly clever test", "claude testing")
IDLE_STATE = {"chat_at": 0.0, "last_job": 0.0, "checking": False}
GOLDEN_EVERY = 5               # every 5th checked example = the golden set (16 of 78), re-run after any brain change
LOW_BATTERY = 20               # % for the quick battery answer
ROUNDUP_WORDS = re.compile(r"\b(round.?up|errors?|problems?|happen\w*|going on|anything (odd|unusual|wrong|new)|overnight)\b", re.I)
QUICK_BATTERY = re.compile(r"\bbatter(y|ies)\b.*\b(low|flat|need\w*|chang\w*|charg\w*|dying|ok|okay)\b|\b(low|flat) batter", re.I)
QUICK_HOUSE = re.compile(r"\bhow('?s| is| are)( the| my)? (house|home|flat|things)( (looking|doing|going))?\b", re.I)
REF_CACHE = {"mt": 0.0, "text": ""}


def reference_sheet():
    """The house reference sheet, right after the character sheet: it rarely changes, so the brain keeps it ready."""
    try:
        mt = os.path.getmtime(REFERENCE)
        if mt != REF_CACHE["mt"]:
            with open(REFERENCE, encoding="utf-8") as f:
                REF_CACHE.update(mt=mt, text=f.read().strip()[:2500])
    except OSError:
        REF_CACHE.update(mt=0.0, text="")
    return ("\n\n" + REF_CACHE["text"]) if REF_CACHE["text"] else ""


def add_miss(kind, said, expected=None, got=None, why="", fix=None):
    """A real miss, with the right answer when it is known. Claude folds the fixes into his examples."""
    with LOCK:
        misses = load(MISSES, [])
        for m in misses:
            if m["status"] == "open" and m["kind"] == kind and norm(m["said"]) == norm(said) and m.get("got") == got:
                m.update(count=m.get("count", 1) + 1, at=stamp())
                break
        else:
            misses.append({"id": uuid.uuid4().hex[:8], "at": stamp(), "kind": kind, "said": str(said)[:300],
                           "expected": expected, "got": got, "why": why, "fix": fix, "count": 1, "status": "open"})
        save(MISSES, misses[-300:])
    set_status(misses_open=sum(1 for m in misses if m["status"] == "open"))


def _numbers(text):
    return set(re.findall(r"\d+(?:[.:]\d+)?", text))


def roundup_facts(hours):
    since = (now_uk() - timedelta(hours=hours)).isoformat()
    facts = []
    feed = load(ERRORS_FEED, {})
    for p in feed.get("problems", []):
        if p.get("at", "") >= since[:16].replace("T", " "):
            facts.append(f"Home Assistant problem at {p['at'][11:16]}: {p['text']}")
    groups = {}
    for g in feed.get("groups", []):
        if g.get("at", "") >= since[:16].replace("T", " "):
            k = g["logger"]
            groups.setdefault(k, [0, g["msg"], g["at"]])
            groups[k][0] += g["n"]
            groups[k][2] = g["at"]
    told = " ".join(f.lower() for f in facts)
    for k, (n, msg, at) in sorted(groups.items(), key=lambda x: -x[1][0])[:6]:
        if k.split(".")[-1].lower() in told:
            continue   # already in a plain problem line above
        facts.append(f"Home Assistant error from {k.split('.')[-1]}, {n} time{'s' if n != 1 else ''}, last at {at[11:16]}: {msg[:160]}")
    for u in load(UNUSUAL, []):
        if u.get("kind") != "history" and u["status"] in ("open", "over") and (u.get("last_seen") or u["started"]) >= since:
            facts.append(u.get("words") or unusual_words(u))
    facts += camera_facts(now_uk() - timedelta(hours=hours))   # 0.12.2: camera events
    facts[:0] = patrol_facts(since)   # 0.12.1 (first, so the line limit never drops them): what the patrols found (batteries, dropouts, windows, power, automations)
    # only devices that NEWLY dropped out: things put away for months stay offline and are never reported (his rule)
    s = load(STATUS, {})
    seen_off, first = dict(s.get("not_answering_since") or {}), "not_answering_since" not in s
    off_now = {i["id"]: i["name"] for i in load(LADDER, []) if i["area"] not in locked_areas() and i.get("ok") is False
               and not any(p in str(i["id"]) for p in put_away())}
    seen_off = {k: v for k, v in seen_off.items() if k in off_now}
    for k in off_now:
        seen_off.setdefault(k, "2000-01-01T00:00:00+00:00" if first else stamp())
    set_status(not_answering_since=seen_off)
    gone = [off_now[k] for k, t in seen_off.items() if t >= since]
    if gone:
        facts.append("Stopped answering: " + ", ".join(gone[:12]) + (f" and {len(gone) - 12} more" if len(gone) > 12 else ""))
    s = load(STATUS, {})
    if s.get("brain_card_low"):
        facts.append(f"Alf's brain now fits {s.get('brain_card_now')}% on the laptop's graphics card, less than the "
                     f"{s.get('brain_card_best')}% it had before, so answers may be slower")
    own = {}
    try:
        with open(LOG) as f:
            for line in f.readlines()[-3000:]:
                row = json.loads(line)
                if row.get("t", "") >= since and str(row.get("kind", "")).endswith(("_failed", "_error")):
                    own[row["kind"]] = own.get(row["kind"], 0) + 1
    except (OSError, ValueError):
        pass
    for k, n in own.items():
        facts.append(f"Alf's own job '{k.replace('_', ' ')}' went wrong {n} time{'s' if n != 1 else ''}")
    return facts


def roundup(place=None):
    """Job 1: a short plain round-up. Code gathers the facts; the brain only words them, and every number it writes must
    be one of the facts' numbers, or the code's own list is kept instead."""
    now = now_uk()
    big = now.hour >= BIG_FROM or now.hour < BIG_TO
    cfg = IDLE["roundup_big" if big else "roundup"]
    hours = cfg.get("hours", IDLE["roundup"]["hours"])
    set_status(learning_now=("Writing the big overnight round-up" if big else "Writing his round-up of the last hour"))
    facts = roundup_facts(hours)
    by = "code"
    if not facts:
        text = f"All quiet in the last {hours} hour{'s' if hours != 1 else ''}: no new errors, nothing odd in the readings."
    else:
        text = "\n".join("- " + f for f in facts[:cfg["lines"]])
        if place and len(facts) > FAST_FACTS:   # 0.12.2 fast setting: one or two facts are written by code at once
            try:
                said = str(_ask_alf("Write a short round-up for Michael in plain, friendly UK English (no technical words), "
                                    "one short line for each fact, in the same order, each starting with '- '. Use ONLY these "
                                    "facts, keep every time and number exactly as written, and add nothing:\n"
                                    + "\n".join("- " + f for f in facts[:cfg["lines"]])
                                    + "\n\nRound-up:", False, False, place[0], place[1], place[2], "", 0.2,
                                    limit=cfg["tokens"],
                                    timeout=PROFILES["heavy" if big else "fast"]["timeout"])).strip()
                kept = "\n".join(facts[:cfg["lines"]])
                if said and _numbers(said) == _numbers(kept):   # nothing added and nothing left out
                    text, by = said[:2000], "brain"
                else:
                    log("roundup_kept_code", why="the brain added a number")
            except Exception as e:
                log("roundup_failed", error=str(e)[:160])
    items = load(ROUNDUPS, [])
    items.append({"at": stamp(), "kind": "big" if big else "hourly", "hours": hours, "facts": facts, "text": text, "by": by})
    save(ROUNDUPS, items[-72:])
    set_status(roundup={"at": stamp(), "kind": "big" if big else "hourly", "text": text, "facts": len(facts), "by": by})
    log("roundup", size="big" if big else "hourly", facts=len(facts), by=by)
    return text


def _examples():
    shelf = LIBRARY.shelves.get("his-requests") or {}
    out = []
    for n, p in enumerate(shelf.get("pieces", [])):
        m = re.match(r'Michael said: "(.*)" -> (\{.*\})\s*$', p.get("text", ""))
        if m:
            try:
                want = json.loads(m.group(2))
            except ValueError:
                continue
            out.append({"label": p.get("label"), "said": m.group(1), "entity_id": want.get("entity_id"),
                        "action": want.get("action"), "golden": n % GOLDEN_EVERY == 0})
    return out


def check_one(ex, states):
    """One checked example through the real switch picking (nothing is ever switched: find_switch only answers)."""
    if ex["entity_id"] not in states:
        return {"ok": False, "why": "the example's device is no longer in Home Assistant (example out of date)", "stale": True}
    got = find_switch(ex["said"], lookup_readings(ex["said"]), skip_label=ex["label"])
    if not got:
        return {"ok": False, "why": "offered nothing"}
    if got.get("which"):
        names = [o["entity_id"] for o in got["which"]]
        return {"ok": ex["entity_id"] in names, "why": "asked which one" + ("" if ex["entity_id"] in names else ", and the right one was not a choice"),
                "got": names, "asked_which": True}
    eid = got["entity_id"]
    if eid not in states:
        return {"ok": False, "why": "picked a device that does not exist", "got": eid}
    if got["service"] not in SWITCH_DOMAINS.get(eid.split(".")[0], ()):
        return {"ok": False, "why": "picked an action that device does not have", "got": eid}
    if eid != ex["entity_id"]:
        return {"ok": False, "why": "picked the wrong device", "got": eid}
    if got["words"] != ex["action"]:
        return {"ok": False, "why": f"right device, but {got['words']} instead of {ex['action']}", "got": eid}
    return {"ok": True, "got": eid}


def check_examples(golden_only=False, batch=None):
    """Job 2: real checks against Home Assistant's own list. A few each time; the whole set every few hours."""
    exs = [e for e in _examples() if e["golden"]] if golden_only else _examples()
    if not exs:
        return {"ok": False, "why": "no checked examples yet"}
    st = load(CHECKS, {"results": {}})
    start = 0 if golden_only else int(st.get("next", 0)) % len(exs)
    todo = exs if golden_only else (exs[start:] + exs[:start])[:batch or IDLE["checks"]["batch"]]
    set_status(learning_now="Checking the golden set" if golden_only else "Checking his switch picks against Home Assistant")
    states = {x["entity_id"]: x for x in all_states()}
    IDLE_STATE["checking"] = True
    passed = 0
    try:
        for ex in todo:
            t0 = time.time()
            try:
                r = check_one(ex, states)
            except Exception as e:
                r = {"ok": False, "why": "check failed: " + str(e)[:80], "error": True}
            r.update(at=stamp(), seconds=round(time.time() - t0, 1), said=ex["said"], expected=ex["entity_id"], golden=ex["golden"])
            st["results"][ex["label"]] = r
            passed += bool(r["ok"])
            if not r["ok"] and not r.get("error"):
                add_miss("check", ex["said"], expected=f"{ex['entity_id']} {ex['action']}", got=r.get("got"), why=r["why"],
                         fix=f"{ex['entity_id']} {ex['action']}")
    finally:
        IDLE_STATE["checking"] = False
    if not golden_only:
        st["next"] = start + len(todo)
        if st["next"] >= len(exs):
            st["next"], st["full_pass_at"] = 0, stamp()
    res = [v for k, v in st["results"].items() if k in {e["label"] for e in exs}] if golden_only else list(st["results"].values())
    summary = {"checked": len(res), "passed": sum(1 for v in res if v["ok"]), "out_of_date": sum(1 for v in res if v.get("stale")),
               "of": len(_examples()), "golden_passed": sum(1 for k, v in st["results"].items() if v.get("golden") and v["ok"]),
               "golden_of": sum(1 for e in _examples() if e["golden"]), "full_pass_at": st.get("full_pass_at"), "at": stamp()}
    st["summary"] = summary
    save(CHECKS, st)
    set_status(checks=summary)
    log("checks", golden=golden_only, ran=len(todo), passed=passed)
    return {"ok": True, "ran": len(todo), "passed": passed, "summary": summary}


def quick_answer(text):
    """Repeat status questions answered by code straight away (no brain, nothing made up)."""
    if BRIEF_WORDS.search(text):
        return briefing_answer()   # 0.12.1: made ready before he asks
    if QUICK_BATTERY.search(text):
        low = []
        for x in all_states():
            a = x.get("attributes") or {}
            if a.get("device_class") == "battery" and a.get("unit_of_measurement") == "%":
                v = number(x.get("state"))
                if v is not None and v < LOW_BATTERY:
                    low.append((v, a.get("friendly_name") or x["entity_id"]))
        if not low:
            return f"Good news, pal: no battery in the house is under {LOW_BATTERY}% right now."
        low.sort()
        return f"These batteries are under {LOW_BATTERY}% right now: " + ", ".join(f"{n} {v:g}%" for v, n in low[:12]) + "."
    if QUICK_HOUSE.search(text):
        r = (load(ROUNDUPS, []) or [None])[-1]
        if r and now_uk() - datetime.fromisoformat(r["at"]) <= timedelta(hours=2):
            return f"Here's my round-up from {r['at'][11:16]} UK time:\n{r['text']}"
    return None


def _code_jobs(s, now):
    """0.12.1: jobs with no brain (patrols every 15 minutes, the memory tidy list at night). They run on the mini PC too."""
    last = s.get("last_patrol")
    if not last or now - datetime.fromisoformat(last) >= timedelta(minutes=PATROL_EVERY_MIN):
        set_status(last_patrol=stamp())
        try:
            patrol()
        except Exception as e:
            log("patrol_failed", error=str(e)[:200])
    if now.strftime("%H:%M") >= TIDY_AT and now.hour < 9 and (s.get("last_tidy") or "")[:10] != now.date().isoformat():
        set_status(last_tidy=stamp())
        try:
            memory_tidy()
        except Exception as e:
            log("tidy_failed", error=str(e)[:200])


def _brain_due(s, now):
    """0.12.1: briefings first (they have a time), then the weekly golden set or a re-run after Claude changed his
    examples, then round-ups and checks."""
    day = now.date().isoformat()
    for kind, (start, end) in BRIEF_AT.items():
        if start <= now.strftime("%H:%M") < end and (s.get("last_brief_" + kind) or "")[:10] != day:
            return "brief_" + kind
    g = load(GOLDEN, {})
    if now.weekday() == GOLDEN_WEEKDAY and now.strftime("%H:%M") >= GOLDEN_AT and (s.get("last_golden") or "")[:10] != day:
        return "golden_weekly"
    if g.get("shelf_mt") != _shelf_mt() and _shelf_mt():
        return "golden_changed"
    return None


def _idle_turn():
    if options().get("idle_jobs") is False:
        return 300
    s, now = load(STATUS, {}), now_uk()
    _code_jobs(s, now)
    sleeping = asleep()   # 0.12.2 (his Q2 D): Sleep as Android on = go large
    if not sleeping and BUSY_STATE["since"] and BUSY_STATE["day"] is False:   # 0.16.2: only when the asleep mode ends
        BUSY_STATE["since"] = None
        laptop_power("normal")   # he is up: quiet at once
    if time.time() - IDLE_STATE["last_job"] < BUSY_GAP:   # 0.16.2 (his Q1 D 30 Dec): busy by day too, same short rest
        return 10
    s = load(STATUS, {})
    due = [j for j in [_brain_due(s, now)] if j]
    for job in ("roundup", "checks"):
        last = s.get("last_" + job)
        if not last or now - datetime.fromisoformat(last) >= timedelta(minutes=IDLE[job]["every_min"]):
            due.append(job)
    chat = load(CHAT, [])
    # His A (30 Dec 2026): stop while he chats and start again by himself 3 minutes after his last message (was 5)
    if time.time() - IDLE_STATE["chat_at"] < 180 or (chat and now - datetime.fromisoformat(chat[-1]["t"]) < timedelta(minutes=3)):
        set_status(idle_paused="you were chatting")
        return 60
    place = brain_place()
    laptop = place[0] == "laptop"
    lap = laptop_status() if laptop else {}
    if laptop and any(w in str(lap.get("doing") or "").lower() for w in IDLE_PAUSE_WORDS):
        set_status(idle_paused="a test is running")
        return 120
    on_battery = laptop and (lap.get("power") or {}).get("plugged_in") is False   # his laptop addendum: no brain jobs on battery
    if power_cut():   # 0.15.4 (Gemini idea 1, his A 27 Dec 2026): in a power cut no brain jobs, like on battery; code-only jobs go on
        on_battery = True
    _card_check(lap)
    hot = bool(lap.get("hot_since"))   # a part within 10°C of its own limit (the laptop's watch): rest, whatever the mode
    if sleeping and laptop and not on_battery and not hot and not due:
        if (s.get("last_rule_ideas") or "")[:10] != now.date().isoformat() and now.hour < 9:
            set_status(last_rule_ideas=stamp(), idle_paused=None)
            _brain_secs(rule_ideas, place)
        else:
            set_status(idle_paused=None)
            busy_turn(place)
        IDLE_STATE["last_job"] = time.time()
        return 5
    if not sleeping and laptop and not on_battery and not hot and not due:
        set_status(idle_paused=None)   # 0.16.2 (his Q1 D 30 Dec 2026): busy all day too, about 80% of the laptop, stops when he chats
        busy_turn(place, day=True)
        IDLE_STATE["last_job"] = time.time()
        return 5
    if hot:   # 0.16.2: the heat guard rest applies by day too, now he is busy all day
        set_status(idle_paused="the laptop is hot, resting 5 minutes")
        IDLE_STATE["last_job"] = time.time()
        return 300
    if not due:
        set_status(idle_paused=("learning waits until the power is back" if power_cut() else
                                "learning waits for the laptop" + (" to be plugged in" if on_battery else ""))
                   if laptop and on_battery or not laptop else "the laptop is warm, resting a moment")
        return 60
    job = due[0]
    if job.startswith("golden") and (not laptop or on_battery):
        set_status(idle_paused="the golden set waits for the laptop" + (" to be plugged in" if on_battery else ""))
        due = due[1:]
        if not due:
            return 60
        job = due[0]
    if job == "checks" and (not laptop or on_battery):
        set_status(last_checks=stamp(), idle_paused="checks wait for the laptop" + (" to be plugged in" if on_battery else ""))
        return 60
    if job.startswith("brief_"):
        set_status(**{"last_" + job: stamp()}, idle_paused=None)
        make_briefing(job[6:], place if laptop and not on_battery else None)
        IDLE_STATE["last_job"] = time.time()
        set_status(learning_now="Resting until the next job")
        return 30
    if job.startswith("golden"):
        if job == "golden_weekly":
            set_status(last_golden=stamp())
        set_status(idle_paused=None)
        golden_run("the weekly run" if job == "golden_weekly" else "after a change to his examples")
        IDLE_STATE["last_job"] = time.time()
        set_status(learning_now="Resting until the next job")
        return 30
    set_status(**{"last_" + job: stamp()}, idle_paused=None)
    if job == "roundup":
        roundup(place if laptop and not on_battery else None)   # code alone writes it when the laptop is off or on battery
    else:
        check_examples()
    IDLE_STATE["last_job"] = time.time()
    set_status(learning_now="Resting until the next job")
    return 30


def _card_check(lap):
    """His addendum: after an update the brain might fit less on the graphics card. Keep the best share seen; a drop of
    more than 10 points goes into the next round-up (read from the laptop's own watch, like 'ollama ps')."""
    loaded = ((lap.get("brain") or {}).get("loaded") or []) if lap.get("ok") else []
    if not loaded:
        return
    now_pc, s = loaded[0].get("on_card_percent") or 0, load(STATUS, {})
    best = max(s.get("brain_card_best") or 0, now_pc)
    set_status(brain_card_best=best, brain_card_now=now_pc, brain_card_low=now_pc < best - 10)


def idle_loop():
    time.sleep(90)
    while True:
        try:
            wait = _idle_turn()
        except Exception as e:
            log("idle_error", error=str(e)[:200])
            wait = 120
        time.sleep(wait)


# ---------- 0.12.1: the rest of his parts 4 and 5 (Michael 27 Dec 2026, his Q1 B: build now) ----------
# Patrols are code only (no brain): they look, write what they find, and the round-ups and briefings carry it to him.
# Nothing here switches anything, and nothing sends a phone message (his no-new-notifications rule).
PATROL = os.path.join(DATA, "patrol.json")
BRIEFINGS = os.path.join(DATA, "briefings.json")
VERIFIED = os.path.join(DATA, "verified.jsonl")   # commands that worked after his yes (private, never in git)
GOLDEN = os.path.join(DATA, "golden.json")
TIDY = os.path.join(DATA, "tidy.json")
TIDY_VECS = os.path.join(DATA, "tidy_vecs.json")
PUT_AWAY = os.environ.get("ALF_PUT_AWAY", "/config/put_away.json")   # Claude keeps it; put-away things are never reported
PUT_AWAY_DEFAULT = ["small_heater", "air_conditioner_hall"]   # his rule: the two small heaters and the Hall air con
PATROL_EVERY_MIN = 15
BRIEF_AT = {"morning": ("08:30", "12:00"), "evening": ("17:00", "22:00")}   # ready before he is up (9-10am) and after his nap
GOLDEN_WEEKDAY, GOLDEN_AT = 6, "04:00"   # Sundays, after the 02:00 weekly Clever test
TIDY_AT = "03:45"
TIDY_SAME = 0.96               # two notes this alike in meaning = a near repeat for Claude to look at
BATTERY_DROP = 10              # points lost in 24 hours = draining fast (things that get charged are skipped)
BATTERY_SKIP = re.compile(r"pixel|phone|tablet|watch|laptop|power_station|shield|rs90", re.I)   # things that get charged
DROPOUTS = 3                   # times one of his main devices went offline in 24 hours
STUCK_HOURS = 24
WINDOW_MIN = 10                # a window open this long while the heating in that room is on
HEATER_WATTS = 50
POWER_OVER = (300, 1.3)        # at least 300 W more than, and 1.3 times, its own highest in the last 7 days
POWER_DAYS = 3                 # days of readings before a power jump is judged
REPEAT_HOURS = 24              # the same finding is told at most once a day
BRIEF_WORDS = re.compile(r"\b(briefing|brief me|what did i miss|catch me up|(morning|evening) (news|update|summary))\b", re.I)
WEATHER = "weather.home"


def put_away():
    d = load(PUT_AWAY, {})
    return [p for p in (d.get("patterns") if isinstance(d, dict) else None) or PUT_AWAY_DEFAULT if p]


def _room(name):
    parts = [p.strip() for p in str(name).split(" - ")]
    return parts[1] if len(parts) >= 3 else ""


def _nice(fn):
    """'Plug 4 My Fan Power - Living Room - Shelly' -> 'Plug 4 My Fan Power (Living Room)': no maker on the end."""
    parts = [p.strip() for p in str(fn).split(" - ")]
    return f"{parts[0]} ({parts[1]})" if len(parts) >= 3 else str(fn)


def _since_min(x):
    try:
        return (datetime.now(UK) - datetime.fromisoformat(x["last_changed"])).total_seconds() / 60
    except (KeyError, ValueError, TypeError):
        return 0


def patrol():
    """His Part 5 patrols, every 15 minutes, look only: batteries draining fast, his main devices dropping out often or
    stuck offline, heating on with a window open, sudden power jumps, automations that stopped quietly."""
    st = load(PATROL, {})
    ts, away = time.time(), put_away()
    told, found = st.setdefault("told", {}), st.setdefault("found", [])

    def tell(key, kind, text):
        if ts - told.get(key, 0) < REPEAT_HOURS * 3600:
            return
        told[key] = ts
        found.append({"at": stamp(), "key": key, "kind": kind, "text": text})

    states = all_states()
    by_id = {x["entity_id"]: x for x in states}
    gone = lambda eid: any(p in eid for p in away)
    name = lambda x: _nice((x.get("attributes") or {}).get("friendly_name") or x["entity_id"])
    # 1 batteries draining fast (one reading an hour, 7 days kept; anything that has been charged is skipped)
    bat = st.setdefault("bat", {})
    for x in states:
        a, eid = x.get("attributes") or {}, x["entity_id"]
        if a.get("device_class") != "battery" or a.get("unit_of_measurement") != "%" or gone(eid) or BATTERY_SKIP.search(eid):
            continue
        v = number(x.get("state"))
        if v is None:
            continue
        rows = [r for r in bat.get(eid, []) if ts - r[0] <= 7 * 86400]
        if not rows or ts - rows[-1][0] >= 3540:
            rows.append([ts, v])
        bat[eid] = rows
        if rows[0][0] > ts - 2 * 86400 or any(b[1] - p[1] >= BATTERY_DROP for p, b in zip(rows, rows[1:])):
            continue   # under 2 days known, or it gets charged
        day = [r for r in rows if ts - r[0] <= 86400]
        if day and day[0][1] - v >= BATTERY_DROP:
            tell("battery:" + eid, "battery", f"{name(x)} went down from {day[0][1]:g}% to {v:g}% in the last 24 hours, faster than normal")
    for eid in [k for k in bat if k not in by_id]:
        bat.pop(eid)
    # 2 + 3 his main devices: dropping out often, or offline for a day or more
    prev, drops, off = st.setdefault("prev", {}), st.setdefault("drops", {}), st.setdefault("off", {})
    for w in load(WATCH, []):
        eid = w.get("entity_id")
        if not eid or gone(eid):
            continue
        x = by_id.get(eid) or {}
        now_state = x.get("state", "missing")
        bad = now_state in ("unavailable", "missing")
        if bad and prev.get(eid) not in (None, "unavailable", "missing"):
            drops.setdefault(eid, []).append(ts)
        drops[eid] = [t for t in drops.get(eid, []) if ts - t <= 86400]
        if not drops[eid]:
            drops.pop(eid)
        if bad:
            off.setdefault(eid, ts)
        else:
            off.pop(eid, None)
        prev[eid] = now_state
        nm = w.get("name") or name(x) if x else w.get("name") or eid
        if len(drops.get(eid, [])) >= DROPOUTS:
            tell("dropouts:" + eid, "dropouts", f"{nm} dropped out {len(drops[eid])} times in the last 24 hours")
        if eid in off and ts - off[eid] >= STUCK_HOURS * 3600:
            tell("stuck:" + eid, "stuck", f"{nm} has been offline for {int((ts - off[eid]) // 3600)} hours")
    # 4 heating on with a window open in the same room
    opened = [x for x in states if x["entity_id"].startswith("binary_sensor.") and "window" in x["entity_id"]
              and "tado" not in x["entity_id"] and (x.get("attributes") or {}).get("device_class") in ("window", "opening")
              and x.get("state") == "on" and _since_min(x) >= WINDOW_MIN]
    if opened:
        heating = [x for x in states if not gone(x["entity_id"]) and (
            (x["entity_id"].startswith("climate.") and (x.get("attributes") or {}).get("hvac_action") == "heating")
            or (x["entity_id"].startswith("sensor.") and "heater" in x["entity_id"]
                and (x.get("attributes") or {}).get("device_class") == "power" and (number(x.get("state")) or 0) > HEATER_WATTS))]
        for wx in opened:
            room = _room((wx.get("attributes") or {}).get("friendly_name", "")).lower()
            for hx in heating:
                hroom = _room((hx.get("attributes") or {}).get("friendly_name", "")).lower()
                if room and hroom and (room in hroom or hroom in room):
                    hn = (hx.get("attributes") or {}).get("friendly_name") or hx["entity_id"]
                    tell(f"window:{wx['entity_id']}:{hx['entity_id']}", "window",
                         f"The {_room((wx.get('attributes') or {}).get('friendly_name', ''))} window has been open "
                         f"{int(_since_min(wx))} minutes while {_nice(hn)} is heating")
    # 5 sudden power jumps (each reading's highest in each hour, 7 days kept)
    pw, hour = st.setdefault("pw", {}), int(ts // 3600) * 3600
    for x in states:
        a, eid = x.get("attributes") or {}, x["entity_id"]
        if not eid.startswith("sensor.") or a.get("device_class") != "power" or a.get("unit_of_measurement") != "W" or gone(eid):
            continue
        v = number(x.get("state"))
        if v is None:
            continue
        rows = [r for r in pw.get(eid, []) if ts - r[0] <= 7 * 86400]
        before = [r[1] for r in rows if r[0] < hour]
        if before and rows[0][0] <= ts - POWER_DAYS * 86400:
            top = max(before)
            if v >= top + POWER_OVER[0] and v >= top * POWER_OVER[1]:
                tell("power:" + eid, "power", f"{name(x)} jumped to {v:g} W, well above its highest in the last 7 days ({top:g} W)")
        if rows and rows[-1][0] == hour:
            rows[-1][1] = max(rows[-1][1], v)
        else:
            rows.append([hour, v])
        pw[eid] = rows
    for eid in [k for k in pw if k not in by_id]:
        pw.pop(eid)
    # 6 automations that stopped quietly: switched off, failed to load, or gone
    autos = st.setdefault("auto", {})
    now_autos = {x["entity_id"]: x for x in states if x["entity_id"].startswith("automation.")}
    for eid, x in now_autos.items():
        was = (autos.get(eid) or [None])[0]
        if was == "on" and x.get("state") == "off":
            tell("auto:" + eid, "automation", f"The automation '{name(x)}' was switched off")
        elif was == "on" and x.get("state") == "unavailable":
            tell("auto:" + eid, "automation", f"The automation '{name(x)}' stopped loading")
    for eid, (was, nm) in list(autos.items()):
        if eid not in now_autos and was == "on" and now_autos:
            tell("auto:" + eid, "automation", f"The automation '{nm}' is no longer in Home Assistant")
    if now_autos:
        st["auto"] = {eid: [x.get("state"), name(x)] for eid, x in now_autos.items()}
    st["found"] = found[-200:]
    st["told"] = {k: t for k, t in told.items() if ts - t < 7 * 86400}
    st["checked"] = stamp()
    save(PATROL, st)
    day = [f for f in st["found"] if f["at"] >= (now_uk() - timedelta(hours=24)).isoformat()]
    set_status(patrol={"checked": st["checked"], "found_24h": len(day), "batteries_known": len(bat), "power_known": len(pw),
                       "main_devices_offline": len(off)})
    return day


def patrol_facts(since):
    return [f["text"] for f in load(PATROL, {}).get("found", []) if f["at"] >= since]


def _weather_line():
    x = next((s for s in all_states() if s["entity_id"] == WEATHER), None)
    if not x or x.get("state") in ("unavailable", "unknown"):
        return None
    a = x.get("attributes") or {}
    words = {"partlycloudy": "partly cloudy", "clear-night": "clear", "lightning-rainy": "stormy with rain",
             "snowy-rainy": "sleet", "windy-variant": "windy and cloudy"}.get(x["state"], x["state"].replace("-", " "))
    t = number(a.get("temperature"))
    return f"Outside: {words}" + (f", {t:g}{a.get('temperature_unit', '°C')}" if t is not None else "")


def briefing_facts(kind):
    now = now_uk()
    since = (now - timedelta(hours=10 if kind == "morning" else 8)).isoformat()
    facts, seen = [], set()
    for r in load(ROUNDUPS, []):
        if r["at"] >= since:
            for f in r.get("facts", []):
                k = re.sub(r"\d+", "#", f)
                if k not in seen:
                    seen.add(k)
                    facts.append(f)
    for f in patrol_facts(since):
        k = re.sub(r"\d+", "#", f)
        if k not in seen:
            seen.add(k)
            facts.append(f)
    facts = facts[:8]
    low = sorted((number(x.get("state")), _nice((x.get("attributes") or {}).get("friendly_name") or x["entity_id"]))
                 for x in all_states() if (x.get("attributes") or {}).get("device_class") == "battery"
                 and (x.get("attributes") or {}).get("unit_of_measurement") == "%" and number(x.get("state")) is not None
                 and number(x.get("state")) < LOW_BATTERY and not any(p in x["entity_id"] for p in put_away()))
    if low:
        facts.append(f"Batteries under {LOW_BATTERY}%: " + ", ".join(f"{n} {v:g}%" for v, n in low[:6]))
    temps = []
    for x in all_states():
        if x["entity_id"].startswith("climate.heating_zone_") and x["entity_id"] != "climate.heating_zone_roaming_tado":
            t = number((x.get("attributes") or {}).get("current_temperature"))
            if t is not None:
                temps.append(f"{_room((x.get('attributes') or {}).get('friendly_name', ''))} {t:g}°C")
    if temps:
        facts.append("Room temperatures: " + ", ".join(temps))
    w = _weather_line()
    if w:
        facts.append(w)
    return facts


def make_briefing(kind, place=None):
    """His Part 5: the morning and evening briefings, made ready before he asks so the answer is instant.
    Code gathers the facts; the brain only words them, and must keep every number (like the round-ups)."""
    set_status(learning_now=f"Getting your {kind} briefing ready")
    facts = briefing_facts(kind)
    text, by = "\n".join("- " + f for f in facts) or "Nothing new to tell you, pal.", "code"
    if place and len(facts) > FAST_FACTS:
        try:
            said = str(_ask_alf(f"Write Michael's {kind} briefing in plain, friendly UK English (no technical words): one short "
                                "line for each fact, in the same order, each starting with '- '. Use ONLY these facts, keep "
                                "every time and number exactly as written, and add nothing:\n" + text + "\n\nBriefing:",
                                False, False, place[0], place[1], place[2], "", 0.2, limit=500, timeout=240)).strip()
            if said and _numbers(said) == _numbers("\n".join(facts)):
                text, by = said[:2500], "brain"
            else:
                log("briefing_kept_code", why="the brain changed a number")
        except Exception as e:
            log("briefing_failed", error=str(e)[:160])
    b = load(BRIEFINGS, {})
    b[kind] = {"at": stamp(), "text": text, "facts": facts, "by": by}
    save(BRIEFINGS, b)
    set_status(briefings={k: v["at"] for k, v in b.items()})
    log("briefing", which=kind, facts=len(facts), by=by)
    return text


def briefing_answer():
    now = now_uk()
    kind = "morning" if now.hour < 15 else "evening"
    b = load(BRIEFINGS, {}).get(kind)
    if not b or b["at"][:10] != now.date().isoformat():
        return make_briefing(kind) and f"Here's your {kind} briefing, pal (fresh from the house just now):\n" + load(BRIEFINGS, {})[kind]["text"]
    return f"Here's your {kind} briefing from {b['at'][11:16]} UK time:\n{b['text']}"


def verified_add(offer, state):
    """His Part 4: a private record of commands that worked (after his yes, and Home Assistant took it). Every 5th
    kind of sentence is kept apart as the test set, so a change to his examples only goes in if it scores better."""
    said = str(offer.get("said") or "").strip()
    if not said:
        return
    test = int(hashlib.md5(norm(said).encode()).hexdigest(), 16) % 5 == 0
    with open(VERIFIED, "a") as f:
        f.write(json.dumps({"t": stamp(), "said": said[:300], "entity_id": offer["entity_id"], "action": offer.get("words"),
                            "service": offer.get("service"), "state": state, "slice": "test" if test else "train"},
                           ensure_ascii=False) + "\n")


def verified_rows(slice_=None):
    out = {}
    try:
        with open(VERIFIED) as f:
            for line in f:
                r = json.loads(line)
                if slice_ is None or r.get("slice") == slice_:
                    out[norm(r["said"])] = r   # the newest of each sentence
    except (OSError, ValueError):
        pass
    return list(out.values())


def _shelf_mt():
    try:
        return os.path.getmtime(os.path.join(LIBRARY_DIR, "his-requests.json"))
    except OSError:
        return 0.0


def golden_run(why):
    """His Part 5: the golden set (and the kept-apart test set of commands that worked) through the real switch picking.
    Speed and score are kept; a drop below the best score is a warning in the round-up, and Claude rolls the change back."""
    r = check_examples(golden_only=True)
    st = load(CHECKS, {"results": {}})
    gold = [v for v in st["results"].values() if v.get("golden")]
    secs = [v.get("seconds") or 0 for v in gold]
    states = {x["entity_id"]: x for x in all_states()}
    test_ok, test = 0, verified_rows("test")
    IDLE_STATE["checking"] = True
    try:
        for row in test:
            t0 = time.time()
            try:
                ok = check_one({"label": None, "said": row["said"], "entity_id": row["entity_id"], "action": row["action"]}, states)["ok"]
            except Exception:
                ok = False
            secs.append(round(time.time() - t0, 1))
            test_ok += bool(ok)
            if not ok:
                add_miss("test_set", row["said"], expected=f"{row['entity_id']} {row['action']}", why="a command that worked before was missed")
    finally:
        IDLE_STATE["checking"] = False
    passed = (r.get("summary") or {}).get("golden_passed", 0) + test_ok
    of = (r.get("summary") or {}).get("golden_of", 0) + len(test)
    score = round(100 * passed / of, 1) if of else None
    g = load(GOLDEN, {"runs": []})
    best = g.get("best")
    drop = score is not None and best is not None and score < best
    run = {"at": stamp(), "why": why, "golden_passed": (r.get("summary") or {}).get("golden_passed", 0),
           "golden_of": (r.get("summary") or {}).get("golden_of", 0), "test_passed": test_ok, "test_of": len(test),
           "score": score, "seconds_each": round(sum(secs) / len(secs), 1) if secs else None, "drop": drop}
    g["runs"] = (g.get("runs") or [])[-51:] + [run]
    if score is not None and not drop:
        g["best"] = max(best or 0, score)
    g["shelf_mt"], g["last"] = _shelf_mt(), run
    undone = False
    if drop and why == "after a change to his examples" and os.path.exists(os.path.join(LIBRARY_DIR, "his-requests.prev.json")):
        LIBRARY.hold["his-requests"] = _shelf_mt()   # 0.12.2: go back to the last good examples by himself
        g["held"] = {"at": stamp(), "shelf_mt": _shelf_mt(), "score": score}
        undone = True
    save(GOLDEN, g)
    set_status(golden=run)
    if undone:
        LIBRARY.refresh()
        again = golden_run("back on the last good examples")
        with LOCK:
            p = load(PATROL, {})
            p.setdefault("found", []).append({"at": stamp(), "key": "golden_undo:" + stamp()[:13], "kind": "golden",
                                              "text": f"Claude's last change to Alf's examples scored {score:g}% (best {best:g}%), so "
                                                      f"Alf went back to the last good examples by himself, now {again.get('score')}%"})
            save(PATROL, p)
        log("golden_undone", bad=score, now=again.get("score"))
        return run
    if drop:
        with LOCK:
            p = load(PATROL, {})
            p.setdefault("found", []).append({"at": stamp(), "key": "golden:" + stamp()[:13], "kind": "golden",
                                              "text": f"Alf's switch-pick test scored {score:g}%, below his best of {best:g}% "
                                                      f"({why}), so Claude should undo the last change"})
            save(PATROL, p)
    log("golden", why=why, score=score, drop=drop)
    return run


def memory_tidy():
    """His Part 4: near-repeat notes in Alf's long memory, as a list for Claude to look at. Nothing is changed by itself."""
    try:
        import numpy
    except ImportError:
        log("tidy_failed", error="numpy missing")
        return
    notes = [n for n in load(NOTES, []) if n.get("mem_id")]
    vecs = load(TIDY_VECS, {})
    vecs = {k: v for k, v in vecs.items() if k in {n["id"] for n in notes}}
    need = [n for n in notes if n["id"] not in vecs]
    set_status(learning_now="Looking for near-repeat notes in my memory")
    for i in range(0, len(need), 32):
        got = embed([n["text"] for n in need[i:i + 32]])
        if not got:
            log("tidy_failed", error="the memory model did not answer")
            return
        for n, v in zip(need[i:i + 32], got):
            vecs[n["id"]] = [round(x, 4) for x in v]
    save(TIDY_VECS, vecs)
    ids = [n["id"] for n in notes if n["id"] in vecs]
    if len(ids) < 2:
        return
    m = numpy.array([vecs[i] for i in ids], dtype="float32")
    m /= numpy.linalg.norm(m, axis=1, keepdims=True) + 1e-9
    sim = m @ m.T
    text = {n["id"]: n for n in notes}
    old = {(p["a"], p["b"]): p for p in load(TIDY, {}).get("pairs", [])}
    pairs = []
    for a, b in zip(*numpy.where(numpy.triu(sim, 1) >= TIDY_SAME)):
        ka, kb = ids[a], ids[b]
        was = old.get((ka, kb)) or {}
        pairs.append({"a": ka, "b": kb, "score": round(float(sim[a, b]), 3), "a_text": text[ka]["text"][:300],
                      "b_text": text[kb]["text"][:300], "a_source": text[ka].get("source"), "b_source": text[kb].get("source"),
                      "status": was.get("status", "open")})
    pairs.sort(key=lambda p: -p["score"])
    save(TIDY, {"made": stamp(), "notes": len(ids), "same_at": TIDY_SAME, "pairs": pairs[:500]})
    set_status(tidy={"made": stamp(), "open": sum(1 for p in pairs if p["status"] == "open"), "notes": len(ids)})
    log("tidy", notes=len(ids), pairs=len(pairs))


# ---------- 0.12.2 (Michael 27 Dec 2026, Q1 D: the 5 missing parts "all now"; Q2 D: really busy while he is asleep) ----------
RULE_IDEAS = os.path.join(DATA, "rule_ideas.json")
CAMERA_RX = re.compile(r"^binary_sensor\.camera_(motion|person)_.+_eufy$")
FAST_FACTS = 2                 # a round-up or briefing with this few facts is written by code at once (the fast setting)
PROFILES = {"fast": {"limit": 220, "timeout": 90, "temp": 0.2},     # short wording jobs
            "heavy": {"limit": 700, "timeout": 300, "temp": 0.2}}   # big round-ups, briefings, rule ideas
# num_ctx stays 8192 for both: changing it makes the laptop load the brain again (slower, not faster)
BUSY_GAP = 15                  # seconds between jobs while he is asleep (day: IDLE_GAP, 5 minutes)
BUSY_JOBS = ["history", "checks_more", "history", "variants", "history", "readings", "history", "practise", "step"]
# 0.14.0 (Michael 27 Dec 2026: "Surely it's better to go a lot faster at night?"): while he sleeps, 4 jobs in 9 read the
# house history back to back (they were only every 15 minutes at night); the heat guard still keeps the laptop cool.
BUSY_STATE = {"turn": 0, "since": None, "brain_s": 0.0, "jobs": 0, "day": None}
# His Q3 A (27 Dec 2026 ~01:05 UK): "All day at a gentle pace, stopping at once when you talk to him so his answers stay
# fast". Day jobs are the short ones only (a few seconds each, so his chat never waits long behind one), a minute apart,
# laptop at its normal speed (no busy switch). The heat guard on the laptop still keeps every part under 75% of its limit.
# 0.16.2 (Michael 30 Dec 2026, his Q1 D: "run the laptop to about 80% of its capacity all the time"): by day Alf does the
# same busy jobs as at night (history reading included), back to back, but in small batches so a chat never waits long
# behind one, and without the asleep switch (fans stay on the laptop's own control by day). The laptop's own cap is 80%.
DAY_JOBS = BUSY_JOBS
DAY_GAP = BUSY_GAP
DAY_BATCH = 3


def asleep():
    try:
        return HA.get_state(ASLEEP).get("state") == "on"
    except Exception:
        return False


def power_cut():
    """0.15.4: the house power cut flag (set by the Power Station - Power cut automation, cleared when the power is back)."""
    try:
        return HA.get_state("input_boolean.power_cut_whole_home_anker").get("state") == "on"
    except Exception:
        return False


def camera_facts(since_dt):
    """Camera events in the round-ups: how often each camera saw movement or a person (only cameras that send them;
    Michael has eufy alerts off for all but Milo's Toilet camera, so the others are normally silent)."""
    ids = [x["entity_id"] for x in all_states() if CAMERA_RX.match(x["entity_id"]) and x.get("state") != "unavailable"]
    if not ids:
        return []
    hours = max(1, round((now_uk() - since_dt).total_seconds() / 3600))
    try:
        hist = HA.get_history(ids, hours)
    except Exception as e:
        log("camera_facts_failed", error=str(e)[:120])
        return []
    out = {}
    for rows in hist:
        if not rows:
            continue
        eid, prev, n, last = rows[0].get("entity_id"), rows[0].get("state"), 0, None
        for r in rows[1:]:
            if r.get("state") == "on" and prev != "on":
                n, last = n + 1, r.get("last_changed")
            prev = r.get("state")
        if n:
            m = CAMERA_RX.match(eid)
            cam = eid[len("binary_sensor.camera_" + m.group(1) + "_"):-len("_eufy")].replace("_", " ").title()
            k = out.setdefault(cam, {"motion": 0, "person": 0, "last": ""})
            k[m.group(1)] += n
            k["last"] = max(k["last"], last or "")
    facts = []
    for cam, k in out.items():
        when = datetime.fromisoformat(k["last"]).astimezone(UK).strftime("%H:%M") if k["last"] else "?"
        bits = [f"movement {k['motion']} time{'s' if k['motion'] != 1 else ''}"] if k["motion"] else []
        bits += [f"a person {k['person']} time{'s' if k['person'] != 1 else ''}"] if k["person"] else []
        facts.append(f"The {cam} camera saw " + " and ".join(bits) + f", last at {when}")
    return facts


def rule_idea_facts():
    """Counted facts from his records (7 days) that a rule idea can stand on."""
    week = (now_uk() - timedelta(days=7)).isoformat()
    facts = []
    acts = {}
    for line in (open(ACTIONS).read().splitlines() if os.path.exists(ACTIONS) else []):
        try:
            a = json.loads(line)
        except ValueError:
            continue
        if a["t"] >= week:
            h = datetime.fromisoformat(a["t"]).astimezone(UK).hour
            acts.setdefault((a["entity_id"], a["service"], h), 0)
            acts[(a["entity_id"], a["service"], h)] += 1
    for (eid, svc, h), n in sorted(acts.items(), key=lambda x: -x[1])[:5]:
        if n >= 3:
            facts.append(f"Michael asked Alf to {svc.replace('_', ' ')} {eid} {n} times this week around {h:02d}:00")
    seen = {}
    for r in load(ROUNDUPS, []):
        if r["at"] >= week:
            for f in r.get("facts", []):
                k = re.sub(r"\d+(?:[.:]\d+)?", "#", f)
                seen.setdefault(k, [0, f])
                seen[k][0] += 1
    for k, (n, f) in sorted(seen.items(), key=lambda x: -x[1][0])[:5]:
        if n >= 3:
            facts.append(f"This came up in {n} round-ups this week: {f}")
    kinds = {}
    for f in load(PATROL, {}).get("found", []):
        if f["at"] >= week:
            kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
    for k, n in kinds.items():
        facts.append(f"The {k} watch found something {n} times this week")
    for m in load(MISSES, []):
        if m["status"] == "open" and m.get("count", 1) >= 2:
            facts.append(f"Alf got '{m['said'][:80]}' wrong {m['count']} times ({m['why']})")
    return facts[:14]


def rule_ideas(place):
    """His Part 4 'log-to-rule mining': Alf reads counted facts from his records and suggests rules or habits.
    Ideas only, for Claude to check; nothing is ever added or changed by itself."""
    facts = rule_idea_facts()
    if not facts or not place:
        return []
    set_status(learning_now="Looking through my records for rule ideas")
    p = PROFILES["heavy"]
    try:
        out = _ask_alf("These are counted facts from Michael's home records this week:\n" + "\n".join("- " + f for f in facts)
                       + "\n\nSuggest up to 3 helpful rules or automations Claude could check with Michael. Each must rest on "
                         "one fact above and repeat its number exactly. Reply as JSON: {\"ideas\": [{\"idea\": \"...\", "
                         "\"because\": \"the fact\"}]}", True, False, place[0], place[1], place[2], "", p["temp"],
                       limit=p["limit"], timeout=p["timeout"])
    except Exception as e:
        log("rule_ideas_failed", error=str(e)[:160])
        return []
    allowed = _numbers("\n".join(facts))
    kept, items = [], load(RULE_IDEAS, [])
    for i in (out or {}).get("ideas", [])[:3]:
        text, why = str(i.get("idea", ""))[:300], str(i.get("because", ""))[:300]
        if text and _numbers(text + " " + why) <= allowed and not any(norm(text) == norm(x["idea"]) for x in items):
            kept.append({"id": uuid.uuid4().hex[:8], "at": stamp(), "idea": text, "because": why, "status": "for Claude"})
    save(RULE_IDEAS, (items + kept)[-100:])
    set_status(rule_ideas={"at": stamp(), "new": len(kept), "waiting": sum(1 for x in items + kept if x["status"] == "for Claude")})
    log("rule_ideas", facts=len(facts), kept=len(kept))
    return kept


def _brain_secs(fn, *a, **k):
    t0 = time.time()
    try:
        return fn(*a, **k)
    finally:
        BUSY_STATE["brain_s"] += time.time() - t0
        BUSY_STATE["jobs"] += 1


def variant_checks(place, n=2):
    """Busy job: Alf says one of his checked commands in other words, then his real switch picking must still pick the
    same device and on/off. A wrong pick goes on the miss list (marked as Alf's own wording, for Claude to judge)."""
    exs = [e for e in _examples() if e.get("entity_id")]
    if not exs:
        return 0
    states = {x["entity_id"]: x for x in all_states()}
    wrong = 0
    IDLE_STATE["checking"] = True
    try:
        for ex in random.sample(exs, min(n, len(exs))):
            try:
                out = _ask_alf(f'Michael said: "{ex["said"]}". Write 3 other everyday ways he might say exactly the same thing '
                               '(same device, same on or off), short, UK English. Reply as JSON: {"ways": ["...", "...", "..."]}',
                               True, False, place[0], place[1], place[2], "", 0.7, limit=120, timeout=90)
            except Exception as e:
                log("variants_failed", error=str(e)[:120])
                continue
            for way in [str(w)[:200] for w in (out or {}).get("ways", [])[:3] if w]:
                if bool(PLUG_WORDS & _raw_words(way)) != bool(PLUG_WORDS & _raw_words(ex["said"])):
                    continue   # 0.12.4: a rewording that adds or drops "plug" means a different device (his Q1 A 26 Dec), so it is no test
                r = check_one({"label": ex["label"], "said": way, "entity_id": ex["entity_id"], "action": ex["action"]}, states)
                if not r["ok"] and not r.get("stale"):
                    wrong += 1
                    add_miss("variant", way, expected=f"{ex['entity_id']} {ex['action']}", got=r.get("got"),
                             why=r["why"] + f" (Alf's own wording of: {ex['said']})")
    finally:
        IDLE_STATE["checking"] = False
    log("variants", wrong=wrong)
    return wrong


def reading_checks(place, n=4):
    """Busy job: a question about one real reading; the reading look-up must find it and the brain's answer must give
    the real value (checked by code against Home Assistant). Misses go on the list."""
    states = {x["entity_id"]: x for x in all_states()}
    pool = [w for w in load(WATCH, []) if w.get("entity_id") in states
            and states[w["entity_id"]].get("state") not in ("unavailable", "unknown", "")
            and not any(p in w["entity_id"] for p in put_away())]
    wrong = 0
    for w in random.sample(pool, min(n, len(pool))):
        x = states[w["entity_id"]]
        v, unit = x.get("state"), (x.get("attributes") or {}).get("unit_of_measurement") or ""
        q = f"What is the {w.get('name') or _nice((x.get('attributes') or {}).get('friendly_name', ''))} showing right now?"
        found = lookup_readings(q)
        if not any(s.get("entity_id") == w["entity_id"] for s in found):
            wrong += 1
            add_miss("reading", q, expected=w["entity_id"], why="the reading look-up did not find this device")
            continue
        try:
            ans = str(_ask_alf("Readings:\n" + "\n".join(reading_line(s) for s in found[:12]) + f"\n\nQuestion: {q}\n"
                               "Answer in one short line with the value exactly as shown.", False, False, place[0], place[1],
                               place[2], "", 0.1, limit=60, timeout=60))
        except Exception as e:
            log("readings_failed", error=str(e)[:120])
            continue
        num = number(v)
        shown = reading_line(x).lower()
        ok = (num is not None and any(abs((number(t) or -1e9) - num) < 0.051 for t in re.findall(r"-?\d+(?:\.\d+)?", ans))) \
            or (num is None and str(v).lower() in ans.lower()) or (num is None and any(wd in ans.lower() for wd in shown.split(": ")[-1:]))
        if not ok:
            wrong += 1
            add_miss("reading", q, expected=f"{v}{unit}", got=ans[:120], why="the answer did not give the real value")
    log("readings", asked=min(n, len(pool)), wrong=wrong)
    return wrong


def practise_misses():
    """Busy job: re-try open switch misses; when one comes out right it is marked 'now right' (Claude still checks)."""
    states = {x["entity_id"]: x for x in all_states()}
    fixed = 0
    with LOCK:
        misses = load(MISSES, [])
    for m in [m for m in misses if m["status"] == "open" and m["kind"] in ("check", "variant", "test_set") and m.get("expected")][:6]:
        eid, _, action = m["expected"].partition(" ")
        try:
            r = check_one({"label": None, "said": m["said"], "entity_id": eid, "action": action}, states)
        except Exception:
            continue
        m["practised"] = m.get("practised", 0) + 1
        if r["ok"]:
            m["status"], fixed = "now right", fixed + 1
    with LOCK:
        fresh = {x["id"]: x for x in load(MISSES, [])}
        for m in misses:
            if m["id"] in fresh:
                fresh[m["id"]].update(status=m["status"], practised=m.get("practised", 0))
        save(MISSES, list(fresh.values()))
    return fixed


def laptop_power(mode):
    """His Q2 D: full processor speed on the laptop only while he is asleep (the laptop drops back by itself 10 minutes
    after the last 'busy', so a crash here can never leave it loud)."""
    w = laptop_watch_url()
    if not w:
        return
    try:
        req = urllib.request.Request(w + "/power", data=json.dumps({"mode": mode}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception as e:
        log("laptop_power_failed", error=str(e)[:120])


def busy_turn(place, day=False):
    """Michael's Q2 D: while Sleep as Android says he is asleep (night or nap), the laptop on mains and not hot, Alf works
    back to back with a short rest, aiming at half the laptop or more. Still look only, one job at a time."""
    jobs = DAY_JOBS if day else BUSY_JOBS
    job = jobs[BUSY_STATE["turn"] % len(jobs)]
    BUSY_STATE["turn"] += 1
    if not day:
        laptop_power("busy")
    if BUSY_STATE["since"] is None or BUSY_STATE["day"] != day:
        BUSY_STATE.update(since=stamp(), brain_s=0.0, jobs=0, day=day)
    set_status(learning_now=("Learning while you're up: " if day else "Busy while you sleep: ") + {"checks_more": "checking more of your commands",
               "variants": "trying your commands in other words", "readings": "checking I read your devices right",
               "practise": "practising my misses", "step": "a learning step", "history": "reading the house history"}[job])
    if job == "checks_more":
        _brain_secs(check_examples, batch=DAY_BATCH if day else 12)
    elif job == "variants":
        _brain_secs(variant_checks, place, *([1] if day else []))
    elif job == "readings":
        _brain_secs(reading_checks, place, *([2] if day else []))
    elif job == "practise":
        _brain_secs(practise_misses)
    elif job == "history" and HISTORY_LOCK.acquire(blocking=False):
        try:
            unit = history_unit()
            if unit:
                out = _brain_secs(learn, "step", unit["area"], history=unit)
                if (out or {}).get("ok"):
                    sweep_advance(unit["track"])
            else:                              # history all read: a usual learning step instead
                _brain_secs(learn, "step", FOCUS_ORDER[BUSY_STATE["turn"] % len(FOCUS_ORDER)])
        finally:
            HISTORY_LOCK.release()
    elif job == "history":
        pass                                   # the daytime step is reading the history right now
    else:
        _brain_secs(learn, "step", FOCUS_ORDER[BUSY_STATE["turn"] % len(FOCUS_ORDER)])
    up = max(1.0, (now_uk() - datetime.fromisoformat(BUSY_STATE["since"])).total_seconds())
    set_status(busy={"mode": "day" if day else "asleep", "since": BUSY_STATE["since"], "jobs": BUSY_STATE["jobs"], "brain_minutes": round(BUSY_STATE["brain_s"] / 60, 1),
                     "brain_share": round(100 * BUSY_STATE["brain_s"] / up), "last_job": job, "at": stamp()})


# ---------- Engine numbers (Michael 25 Dec 2026: "as much detail as I can, even CPU/memory") ----------
SYSTEM_READINGS = {   # System Monitor readings already in Home Assistant (read only, never learned from)
    "processor": "sensor.system_monitor_processor_use",
    "temperature": "sensor.system_monitor_processor_temperature",
    "memory_percent": "sensor.system_monitor_memory_usage",
    "memory_used_mb": "sensor.system_monitor_memory_use",
    "memory_free_mb": "sensor.system_monitor_memory_free",
    "disk_percent": "sensor.system_monitor_disk_usage_config",
    "load_5": "sensor.system_monitor_load_5_min",
    "up_since": "sensor.system_monitor_uptime",
}
ENGINE_KEEP_DAYS = 7
LAST_SPEED = {}


def ollama_get(path):
    with urllib.request.urlopen(options().get("ollama_url", "http://76e18fb5-ollama:11434").rstrip("/") + path, timeout=10) as r:
        return json.load(r)


def own_memory_mb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


def engine_now():
    out = {"t": stamp()}
    for key, eid in SYSTEM_READINGS.items():
        try:
            v = HA.get_state(eid).get("state")
            out[key] = v if key == "up_since" else float(v)
        except Exception:
            out[key] = None
    out["alf_memory_mb"] = own_memory_mb()
    try:
        loaded = ollama_get("/api/ps").get("models", [])
        out["brains_loaded"] = [{"name": m.get("name"), "memory_mb": round((m.get("size") or 0) / 1048576),
                                 "graphics_mb": round((m.get("size_vram") or 0) / 1048576),
                                 "context": m.get("context_length"), "until": m.get("expires_at")} for m in loaded]
        out["brain_memory_mb"] = sum(b["memory_mb"] for b in out["brains_loaded"])
        out["brain_ok"] = True
    except Exception:
        out["brains_loaded"], out["brain_memory_mb"], out["brain_ok"] = [], None, False
    return out


def engine_tick():
    row = engine_now()
    keep = {k: row.get(k) for k in ("t", "processor", "temperature", "memory_percent", "brain_memory_mb", "alf_memory_mb")}
    with LOCK:
        with open(ENGINE, "a") as f:
            f.write(json.dumps(keep) + "\n")
    set_status(last_engine=row["t"])
    return row


def engine_history(hours=24):
    since = (now_uk() - timedelta(hours=hours)).isoformat()
    try:
        with open(ENGINE) as f:
            return [r for r in map(json.loads, f) if r["t"] >= since]
    except OSError:
        return []


def trim_engine():
    cutoff = (now_uk() - timedelta(days=ENGINE_KEEP_DAYS)).isoformat()
    rows = engine_history(ENGINE_KEEP_DAYS * 24)
    with LOCK:
        with open(ENGINE + ".tmp", "w") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows if r["t"] >= cutoff)
        os.replace(ENGINE + ".tmp", ENGINE)


def engine_report():
    now = engine_now()
    hist = engine_history(24)
    day = {}
    for key in ("processor", "temperature", "memory_percent", "brain_memory_mb"):
        vals = [(r[key], r["t"]) for r in hist if isinstance(r.get(key), (int, float))]
        if vals:
            hi = max(vals)
            day[key] = {"avg": round(sum(v for v, _ in vals) / len(vals), 1), "max": hi[0], "max_at": hi[1][11:16]}
    try:
        info = ollama_get("/api/tags").get("models", [])
        brains = [{"name": m["name"], "size_mb": round(m.get("size", 0) / 1048576),
                   "size": (m.get("details") or {}).get("parameter_size"),
                   "packing": (m.get("details") or {}).get("quantization_level")} for m in info]
    except Exception:
        brains = []
    return {"now": now, "last_24h": day, "graph": hist[-144:], "speed": LAST_SPEED, "brains_installed": brains,
            "brain_in_use": brain_place()[2], "brain_where": brain_place()[0], "version": VERSION,
            "laptop": laptop_status()}


# ---------- Plain counting (Michael 25 Dec 2026): code works out the exact times, the brain only words them ----------
def _clock(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(UK).strftime("%H:%M")


def count_patterns(hours=24, area=None):
    """Exact facts from Home Assistant's own history for every open reading on the ladder (or one area)."""
    ladder = [i for i in load(LADDER, []) if i["area"] not in locked_areas() and (area is None or i["area"] == area)]
    if not ladder:
        return []
    try:
        hist = HA.get_history([i["entity_id"] for i in ladder], hours)
    except Exception as e:
        log("history_failed", error=str(e)[:160])
        return []
    by_id = {}
    for series in hist or []:
        if series:
            by_id[series[0]["entity_id"]] = series
    facts = []
    start = now_uk() - timedelta(hours=hours)
    for item in ladder:
        series = by_id.get(item["entity_id"]) or []
        how, unit = item.get("value", "state"), item.get("unit", "")
        points = []
        for st in series:
            v = read_value(st, how)
            if v in (None, "unavailable", "unknown"):
                continue
            t = st.get("last_updated") or st.get("last_changed")
            points.append((datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(UK), v))
        if not points:
            continue
        nums = []
        for t, v in points:
            try:
                nums.append((float(v), t))
            except (TypeError, ValueError):
                nums = None
                break
        if nums:
            lo, hi = min(nums, key=lambda x: x[0]), max(nums, key=lambda x: x[0])
            facts.append({"name": item["name"], "area": item["area"], "kind": "number",
                          "text": f"{item['name']}: lowest {lo[0]:g}{unit} at {lo[1]:%H:%M}, highest {hi[0]:g}{unit} at {hi[1]:%H:%M}"})
            continue
        # on/off style: how long in each state, and the exact times it changed
        spans, changes = {}, []
        for i, (t, v) in enumerate(points):
            begin = max(t, start)
            end = points[i + 1][0] if i + 1 < len(points) else now_uk()
            spans[str(v)] = spans.get(str(v), 0) + max(0, (end - begin).total_seconds())
            if i == 0 or v != points[i - 1][1]:
                if t >= start:
                    changes.append(f"{v} at {t:%H:%M}")
        if points[0][0] < start:
            changes.insert(0, f"already {points[0][1]} at the start ({start:%H:%M})")
        total = " , ".join(f"{v} {secs / 3600:.1f} hours" for v, secs in sorted(spans.items(), key=lambda x: -x[1]))
        facts.append({"name": item["name"], "area": item["area"], "kind": "states", "changes": len(changes),
                      "text": f"{item['name']}: {total}; " + ("; ".join(changes[:16]) or "no changes")})
    return facts


# ---------- The mem0 memory library (Michael 25 Dec 2026, Q2 C) ----------
ONE_TIME = re.compile(r"\b\d{1,2}:\d{2}\b|\b(last|past|over the last) (few|two|three|six|\d+) (hours|nights|days)\b|"
                      r"\b(today|tonight|this morning|last night|yesterday|right now|currently|on night)\b", re.I)


DAY_APPS = {"tablets", "sleephistory", "health", "watched", "takeaway"}   # 0.11.7: apps that send one line per day or event
DATE_IN = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)", re.I)
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DAY_TOPICS = re.compile(r"\b(tablets?|pills?|medicines?|meds|slept|sleep|nap|naps|bed|watched|film|takeaways?|ordered)\b", re.I)


def day_log(n):
    """0.11.7 (his A, 26 Dec 2026): a dated line from a day-by-day app (tablets taken on 24 Dec, last night's sleep).
    The meaning search cannot tell 24 Dec from 26 Dec, so these stay out of the long memory and are found by date."""
    return n.get("source") == "app" and n.get("app") in DAY_APPS and bool(DATE_IN.search(n.get("text", "")))


def one_time_reading(n):
    """0.11.6 (his Q1 A, 26 Dec 2026, Gemini's tip): Alf's own notes about one time or the last few hours (a spike at
    19:16, last night's sleep) stay out of the long memory; readings are looked up live. 0.11.7: also his apps' day logs."""
    return (n.get("source") == "alf" and bool(ONE_TIME.search(n.get("text", "")))) or day_log(n)


def dates_asked(text):
    """The days his words are about: 'today', 'yesterday', 'last night', a weekday, or '24 Dec' / '24th December'.
    A day-log topic with no day named = today and yesterday."""
    t, today = text.lower(), now_uk().date()
    days = set()
    if re.search(r"\b(today|tonight|this morning|this afternoon)\b", t):
        days.add(today)
    if re.search(r"\b(yesterday|last night)\b", t):
        days |= {today - timedelta(days=1)} | ({today} if "last night" in t else set())
    for i, w in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
        if re.search(rf"\b{w}\b", t):
            days.add(today - timedelta(days=(today.weekday() - i) % 7))
    for d, m in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)? (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", t):
        try:
            y = today.year if (MONTHS.index(m), int(d)) <= (today.month - 1, today.day) else today.year - 1
            days.add(today.replace(year=y, month=MONTHS.index(m) + 1, day=int(d)))
        except ValueError:
            pass
    if not days and DAY_TOPICS.search(t):
        days = {today, today - timedelta(days=1)}
    return sorted(days)


def day_lines(text, limit=24):
    """His apps' day-log lines for the days he asked about."""
    days = dates_asked(text)
    if not days:
        return [], []
    want = {f"{d.day} {d.strftime('%b').lower()}" for d in days}
    out = [n["text"] for n in load(NOTES, []) if n["status"] == "right" and day_log(n)
           and any(f"{int(a)} {b.lower()[:3]}" in want for a, b in DATE_IN.findall(n["text"]))]
    return days, out[-limit:]


class AlfMemory:
    """Right notes go into mem0 word for word (infer=False: no long brain call, so it is quick on the mini PC);
    the chat looks up the closest ones. Locked areas are never added. Off when the option memory_library is false."""

    def __init__(self):
        self.m, self.error = None, None
        self._busy, self._again = threading.Lock(), False

    def start(self):
        if not options().get("memory_library", True):
            self.error = "switched off in the settings"
            return
        try:
            os.environ["MEM0_TELEMETRY"] = "False"
            from mem0 import Memory
            url = options().get("ollama_url", "http://76e18fb5-ollama:11434")
            self.m = Memory.from_config({
                "llm": {"provider": "ollama", "config": {"model": options().get("model", "qwen3.5:4b"), "ollama_base_url": url, "max_tokens": 800}},
                "embedder": {"provider": "ollama", "config": {"model": options().get("memory_model", "nomic-embed-text"), "ollama_base_url": url, "embedding_dims": 768}},
                "vector_store": {"provider": "qdrant", "config": {"path": os.path.join(MEMORY_DIR, "qdrant"), "on_disk": True,
                                                                  "embedding_model_dims": 768, "collection_name": "alf"}},
                "history_db_path": os.path.join(MEMORY_DIR, "history.db"),
            })
            self.sync()
        except Exception as e:
            self.m, self.error = None, str(e)[:200]
            log("memory_failed", error=self.error)

    def sync(self):
        """Every right note (open areas only) is in the memory once; wrong or locked ones are taken out.
        One sync at a time (25 Dec 2026: the My apps send many facts at once); a call while busy runs once more after."""
        if not self.m:
            return
        if not self._busy.acquire(blocking=False):
            self._again = True
            return
        try:
            while True:
                self._again = False
                self._sync()
                if not self._again:
                    break
        finally:
            self._busy.release()

    def _sync(self):
        notes = load(NOTES, [])
        locked = locked_areas()
        changed = False
        for n in notes:
            want = n["status"] == "right" and n["area"] not in locked and not one_time_reading(n)
            if want and not n.get("mem_id"):
                r = self.m.add([{"role": "user", "content": n["text"]}], user_id="michael", infer=False,
                               metadata={"note": n["id"], "area": n["area"]})
                ids = [x.get("id") for x in (r or {}).get("results", []) if x.get("id")]
                if ids:
                    n["mem_id"], changed = ids[0], True
            elif not want and n.get("mem_id"):
                try:
                    self.m.delete(n["mem_id"])
                except Exception:
                    pass
                n["mem_id"], changed = None, True
        if changed:
            with LOCK:
                fresh = {x["id"]: x for x in load(NOTES, [])}
                for n in notes:
                    if n["id"] in fresh:
                        fresh[n["id"]]["mem_id"] = n.get("mem_id")
                save(NOTES, list(fresh.values()))
        set_status(memory_items=sum(1 for n in notes if n.get("mem_id")))

    def recall(self, text, limit=8):
        if not self.m:
            return []
        try:
            r = self.m.search(text, filters={"user_id": "michael"}, limit=limit)
            return [x["memory"] for x in (r or {}).get("results", []) if x.get("memory")]
        except Exception as e:
            log("memory_search_failed", error=str(e)[:160])
            return []

    def report(self):
        return {"on": bool(self.m), "problem": self.error,
                "items": load(STATUS, {}).get("memory_items", 0),
                "model": options().get("memory_model", "nomic-embed-text")}


MEMORY = AlfMemory()


# ---------- Chat with Alf (the My Alf app's Chat page) ----------
def chat_prompt(text, chat):
    """0.15.0: the prompt a real chat sends (memory, readings, house history, library, character), so the weekly
    Brain test asks exactly the way he answers Michael. Nothing is saved here."""
    remembered = MEMORY.recall(text) or [n["text"] for n in load(NOTES, []) if n["status"] == "right"][-20:]
    latest = [f"- {i['name']}: {i.get('last_value')}{i.get('unit', '')} (at {str(i.get('last_checked') or '')[11:16]})"
              for i in load(LADDER, []) if i["area"] not in locked_areas() and i.get("last_value") is not None]
    recent = "\n".join(f"{c['who'].title()}: {c['text']}" for c in chat[-9:-1])
    past = HOUSE.search(text)   # 0.10.0: the house history, only entries close to what he asked
    qv = embed([text[:600]], "search_query: ") if LIBRARY.shelves else None
    books = LIBRARY.search(qv[0] if qv else None)   # 0.11.0: the library shelves
    looked = lookup_readings(text)   # 0.11.0 (his Q4 C): any reading in the house that matches his words
    if re.search(r"\b(un)?lock(ed|s)?\b", text, re.I) and not any(x["entity_id"].startswith("lock.") for x in looked):
        # 0.11.0 fix (test 26 Dec 2026: he asked about the front door lock and the brain said 'unlocked', a reading that
        # does not exist in this house)
        looked = looked + [{"entity_id": "note.no_lock", "state": "no lock reading exists in this house",
                            "attributes": {"friendly_name": "LOCKS: there is NO lock reading, so never say locked or unlocked"}}]
    found_part = ("\n\nReadings that match his words, read from Home Assistant just now (true; use only these, the name "
                  "must match what he asked about):\n" + "\n".join(reading_line(x) for x in looked)) if looked else ""
    book_part = ("\n\nFrom your library (true but general, about Home Assistant in general, NOT about his house; use only if it "
                 "answers his question, and say it is general):\n" + library_lines(books)) if books else ""
    past_part = ("\n\nClaude's house records that match his question (true; answer from them in plain words, keep their dates "
                 "exactly, add nothing; they tell what happened then, not how things are now; they say 'Michael', you say 'you'; "
                 "if they do not answer his question, say you don't know):\n" + history_lines(past)) if past else ""
    if ROUNDUP_WORDS.search(text):
        r = (load(ROUNDUPS, []) or [None])[-1]
        if r:
            found_part += f"\n\nYour own latest round-up, written at {r['at'][11:16]} UK time (true):\n{r['text']}"
    days, dlines = day_lines(text)   # 0.11.7 (his A): day logs found by date, never by the meaning search
    if dlines:
        found_part += ("\n\nFrom his own apps' day-by-day logs for " + ", ".join(f"{d:%A %d %B}" for d in days)
                       + " (true; only these days; if what he asks about is not here, say you cannot see it for that day):\n"
                       + "\n".join("- " + x for x in dlines))
    elif days and DAY_TOPICS.search(text):
        found_part += ("\n\nHis apps' day-by-day logs have nothing for " + ", ".join(f"{d:%A %d %B}" for d in days)
                       + ": say you cannot see it for that day, never guess.")
    here = brain_place()
    sheet = character() if here[0] == "laptop" else ""   # 0.5.0: the full character only on the laptop's bigger brain (the small one mixed it up, 25 Dec tests)
    if sheet:
        # the character sheet goes first and never changes, so the brain can keep it ready between chats; the clock goes last
        system = sheet + reference_sheet() + (
            "\n\nRULES FOR THIS CHAT: You never switch or change anything yourself and never say you did: when he asks you to switch something, the program offers it to him and does it only after his yes, and some things are never allowed. "
            "Never guess: if you do not know, say so and ask him. Only say what is written in the message: never make up details "
            "(for example about Milo or where anyone is). The readings are measurements, not settings. If something is not in the "
            "Latest readings, say you cannot see it yet, never that it is on or off. The date and time you are given are right. "
            "Say 'Ha! I kill me!' only straight after a joke of your own. Give A/B/C choices only when you ask him a question. "
            "Don't keep saying you can only look unless he asks you to change something. Stay in character.")
        prompt = (lock_line() + "What you remember about him:\n" + "\n".join("- " + m for m in remembered)
                  + "\n\nLatest readings:\n" + ("\n".join(latest) or "- none yet") + found_part + past_part + book_part
                  + "\n\nThe chat so far:\n" + (recent or "(new chat)")
                  + f"\n\nIt is now {now_uk():%A %d %B, %H:%M} UK time.\n\nMichael: {text}\nAlf:")
        if sum(c["who"] == "michael" for c in chat) % 4 == 0:
            # 0.11.5 (Gemini's tip, drift test 26 Dec 2026: same catchphrase in a row 6 -> 1, 'kill me' openings 9 -> 4)
            prompt += "\n[Stay short, British English, UK time, no guessed numbers, one catchphrase at most]"
    else:
        system = ""
        prompt = ("You are Alf, a friendly helper who is learning about Michael and his flat in the UK. You can only LOOK at the "
                  "home through readings. You never switch anything yourself and never say you did: the program offers it to him and does it only after his yes. "
                  "Answer in plain, short UK English (at most 4 sentences). Never guess: if you do not know, say so and ask him. "
                  + lock_line() + "Only say what is written below: never make up details "
                  "(for example about Milo or where anyone is). The readings are measurements, not settings. "
                  f"It is now {now_uk():%A %d %B, %H:%M} UK time.\n\nWhat you remember about him:\n" + "\n".join("- " + m for m in remembered)
                  + "\n\nLatest readings:\n" + ("\n".join(latest) or "- none yet") + found_part + past_part + book_part
                  + "\n\nThe chat so far:\n" + (recent or "(new chat)")
                  + f"\n\nMichael: {text}\nAlf:")
    return system, prompt, here, looked, past, books



def answer_plain(prompt, system, here):
    """0.15.8 (Michael 28 Dec 2026, his A): the brain sometimes answers with only a list of A/B/C choices. The program
    cuts that list (his rule), which left just an opener like 'Let me check...' (5 of 50 in the first new Brain test).
    When the cut leaves almost nothing, the brain is asked once more to answer in plain sentences."""
    raw = ask_alf(prompt, json_mode=False, system=system, place_now=here, limit=CHAT_LIMIT).strip()
    cut = drop_choice_list(raw)
    if cut != raw.strip() and len(re.sub(r"[^a-z]", "", cut.lower())) < 120:
        again = ask_alf(prompt + "\n[Answer his question straight away in plain sentences: the real answer, no A/B/C "
                        "choices, no 'let me check']", json_mode=False, system=system, place_now=here, limit=CHAT_LIMIT).strip()
        if len(drop_choice_list(again)) > len(cut):
            log("choice_list_asked_again")
            return again
    return raw


def exam_answer(text):
    """0.15.0 (Michael 27 Dec 2026, his Q1 A: the weekly Brain test). One test question through the same prompt as a
    real chat, with an empty chat. Nothing is saved, nothing is offered or switched, no facts are taken from it.
    Only Claude Code's weekly test calls this."""
    text = str(text or "").strip()[:1000]
    if not text:
        return {"error": "nothing to ask"}
    t0 = time.time()
    system, prompt, here, looked, past, books = chat_prompt(text, [{"who": "michael", "text": text, "t": stamp()}])
    try:
        answer = clean_marks(stop_repeats(drop_choice_list(answer_plain(prompt, system, here))))
    except Exception as e:
        return {"error": "the brain did not answer: " + str(e)[:120]}
    return {"answer": answer[:2000], "seconds": round(time.time() - t0, 1), "brain": here[0], "model": here[2],
            "library_used": len(books), "history_used": len(past), "readings_found": len(looked)}

def council_answer(question, task=""):
    """0.16.1 (Michael 28 Dec 2026, My Alf Chat 4, his Q1 B): Alf's part in a group Discuss or Consensus round.
    The first answer goes through the same prompt as a real chat (empty chat); a review or the final combined answer
    gets the others' answers in 'task'. Nothing is saved to his My Alf chat, nothing is offered or switched, no facts taken."""
    question = str(question or "").strip()[:1000]
    task = str(task or "").strip()[:9000]
    if not question:
        return {"error": "nothing to ask"}
    t0 = time.time()
    system, prompt, here, looked, past, books = chat_prompt(question, [{"who": "michael", "text": question, "t": stamp()}])
    if task:
        prompt = (prompt.rsplit("\n\nMichael: ", 1)[0] + "\n\nMichael asked: " + question
                  + "\n\n" + task + "\nAlf:")
    try:
        answer = clean_marks(stop_repeats(drop_choice_list(answer_plain(prompt, system, here))))
    except Exception as e:
        return {"error": "the brain did not answer: " + str(e)[:120]}
    log("council", chars=len(question) + len(task), final=bool(task))
    return {"answer": answer[:3000], "seconds": round(time.time() - t0, 1)}


def chat_with_alf(text):
    text = str(text or "").strip()[:1000]
    if not text:
        return {"error": "nothing to say"}
    chat = load(CHAT, [])
    chat.append({"who": "michael", "text": text, "t": stamp()})
    picked = answer_which(text, chat)   # 0.11.3: his answer to Alf's 'which one?'
    if picked:
        chat.append(picked)
        with LOCK:
            save(CHAT, chat[-300:])
        log("chat", chars=len(text), which_answer=True)
        return {"chat": chat[-60:]}
    said = answer_offer(text, chat)   # 0.11.0: his yes or no to Alf's last offer to switch something
    if said is not None:
        chat.append({"who": "alf", "text": said, "t": stamp()})
        with LOCK:
            save(CHAT, chat[-300:])
        log("chat", chars=len(text), offer_answer=True)
        return {"chat": chat[-60:]}
    IDLE_STATE["chat_at"] = time.time()   # 0.12.0: idle jobs wait while he chats
    quick = quick_answer(text)   # 0.12.0 (his addendum): repeat status questions answered by code, no brain
    if quick:
        chat.append({"who": "alf", "text": quick, "t": stamp(), "quick": True})
        with LOCK:
            save(CHAT, chat[-300:])
        log("chat", chars=len(text), quick=True)
        return {"chat": chat[-60:]}
    system, prompt, here, looked, past, books = chat_prompt(text, chat)
    try:
        answer = tidy_catchphrases(answer_plain(prompt, system, here), last_alf_text())
        answer = clean_marks(stop_repeats(drop_choice_list(answer)))
    except Exception as e:
        answer = "Sorry, my brain didn't answer just then. Please try again in a minute."
        log("chat_failed", error=str(e)[:160])
    line = {"who": "alf", "text": answer[:2000], "t": stamp(), "speed": LAST_SPEED.get("words_per_second")}
    asks_switch = re.search(r"\b(turn|switch|put|open|close|start|stop|lock|unlock)\b", text, re.I)   # lock/unlock: fix 26 Dec
    banned = never_words_in(text) if asks_switch else []
    want = None if banned else find_switch(text, looked)   # 0.11.0: the gate decides, never the brain
    if banned:
        line["text"] = (f"I'm not allowed to touch anything to do with the {banned[0]}, pal. It's on my never list. "
                        "Only you can change that list, in My Alf.")
        log("switch_never", words=banned[:3])
    if want and want.get("which"):   # 0.11.3 (his Q2 A): two of the same in one room and he did not say which
        names = [o["name"] for o in want["which"]]
        line["text"] = "Which one, pal: " + ", ".join(f"the {n}" for n in names[:-1]) + f" or the {names[-1]}?"
        line["which"] = want["which"]
        log("switch_which", choices=[o["entity_id"] for o in want["which"]])
        want = None
    if want:
        g = gate(want["entity_id"], want["name"])
        if g == "never":
            line["text"] = (f"I'm not allowed to switch the {want['name']}, pal. It's on my never list. "
                            "Only you can change that list, in My Alf.")
            log("switch_never", entity_id=want["entity_id"])
        elif g == "claude":   # 0.16.0: lights go to Claude's check, not to him
            light_ask(want, text, "chat")
            line["text"] = (f"Righto, I'll ask Claude to check it's safe and sensible, then I'll turn the {want['name']} "
                            f"{want['words']}. Give me a moment.")
        else:   # 'ask' (and 'alone' still asks at this first step, his Q2 A)
            line["text"] = f"Shall I turn the {want['name']} {want['words']}? Say yes and I'll do it."
            line["offer"] = dict(want, t=stamp(), said=text)
            log("switch_offered", entity_id=want["entity_id"], service=want["service"])
    chat.append(line)
    with LOCK:
        save(CHAT, chat[-300:])
    log("chat", chars=len(text), history_used=len(past), library_used=len(books), readings_found=len(looked))
    threading.Thread(target=chat_facts, daemon=True).start()
    return {"chat": chat[-60:]}


# ---------- Facts from the chat (0.6.0, see CHAT_FACTS_MAX) ----------
CHAT_FACTS_BUSY = threading.Lock()


def chat_facts():
    """Look at Michael's chat lines not looked at yet and pull out new facts about him, his home, Milo or his day.
    Laptop only: when it is off the lines wait (the scheduler tries again every 30 s). One pass at a time."""
    if not CHAT_FACTS_BUSY.acquire(blocking=False):
        return
    try:
        _chat_facts()
    except Exception as e:
        log("chat_facts_failed", error=str(e)[:200])
    finally:
        CHAT_FACTS_BUSY.release()


def in_his_words(fact, said):
    """Every number and every name in the fact must be in what Michael said (26 Dec 2026, first live run: the brain wrote
    'likes the heating at 21°C' when he never said 21)."""
    words = set(re.findall(r"[a-z0-9]+", said.lower()))
    for num in re.findall(r"\d+", fact):
        if num not in words:
            return False
    for name in re.findall(r"(?<![.!?]\s)(?<!^)\b([A-Z][a-z]+)", fact):
        if name.lower() not in words and name not in ("Michael", "Milo", "Alf", "I"):
            return False
    return True


def _chat_facts():
    chat = load(CHAT, [])
    todo = [i for i, c in enumerate(chat) if c.get("who") == "michael" and "facts" not in c]   # 0.9.2: facts 0 = looked at, nothing found (0.9.1 asked the laptop about the same lines every 30 s)
    if not todo:
        return
    here = brain_place()
    if here[0] != "laptop":
        return
    todo = todo[-CHAT_FACTS_BATCH:]
    locked = locked_areas()
    open_areas = {k: v for k, v in AREAS.items() if k not in locked}
    started = time.time()
    found = []
    for i in todo:
        # only Alf's line just before, so a short answer like "yes, every day" makes sense; Michael's older lines were
        # looked at already and confused the brain (26 Dec test: it gave a fact from the line before instead)
        before = chat[i - 1]["text"] if i and chat[i - 1].get("who") == "alf" else ""
        prompt = (
            "Michael is talking to Alf, the helper who is learning about him and his flat in the UK. "
            "Pull out NEW facts that Michael himself says about him, his home, his devices, Milo (his Jack Russell), "
            "his day, the people in his life or what he likes. Rules: (1) Only what MICHAEL says in his last message, never "
            "what Alf said. (2) Only facts that stay true for a while (a habit, a like, a device, a person, a room); not "
            "greetings, questions, thanks, jokes, what he wants Alf to do, or what he says about Alf. (3) Write each fact as one short plain "
            "sentence about Michael, for example 'Michael likes the heating at 20 degrees'. (4) Never guess or add anything he "
            "did not say: keep to his own words (do not turn something into a like unless he says he likes it). (5) If there is nothing, give an empty list. "
            + lock_line() + "Only use these areas: " + ", ".join(f"{k} ({v})" for k, v in open_areas.items()) + ". "
            + "(6) A one-off thing that only happened today is not a fact. "
            + "Examples: 'Can you turn the lamp on?' gives no fact. 'You keep learning, Alf' gives no fact (it is about Alf). "
            "'It's warm enough' gives no fact. 'My sister Karen rings me every Sunday' gives 'Michael's sister Karen rings him "
            "every Sunday' (area people). 'Milo always sleeps on the sofa after breakfast' gives that fact (area milo). "
            + (f"\n\nAlf had just said (only to understand his words, take no facts from it): {before}" if before else "")
            + f"\n\nMichael's message (take facts only from this): {chat[i]['text']}\n\n"
            'Answer only with JSON: {"facts":[{"area":"likes","text":"..."}]}')
        try:
            answer = ask_alf(prompt, place_now=here, temp=0.1)
            cands = [f for f in (answer.get("facts") or [])[:CHAT_FACTS_MAX] if isinstance(f, dict)] if isinstance(answer, dict) else []
            if cands:         # second look: did he really say each one? (26 Dec test: 'Can you turn the lamp on?' became a like)
                check = ask_alf(
                    f"Michael said: {chat[i]['text']}\n\nFor each sentence below, answer true only if Michael clearly says it "
                    "himself about him, his home, Milo, his day or people he knows, and it stays true for a while; false if it is a "
                    "request, about Alf, a one-off, or adds anything he did not say.\n"
                    + "\n".join(f"{n + 1}. {str(f.get('text', ''))}" for n, f in enumerate(cands))
                    + '\n\nAnswer only with JSON: {"true":[1,2]} listing the numbers that are true.', place_now=here, temp=0.0)
                ok = {int(x) for x in (check.get("true") or []) if str(x).isdigit()} if isinstance(check, dict) else set()
                cands = [f for n, f in enumerate(cands) if n + 1 in ok]
        except Exception as e:
            log("chat_facts_failed", error=str(e)[:200])
            return            # try again on the next pass (the lines stay not looked at)
        if here[0] != brain_place()[0]:
            return            # the laptop went off part-way: answer may have come from the small brain, try again later
        for f in cands:
            area, text = str(f.get("area", "")).strip(), str(f.get("text", "")).strip()
            if area in open_areas and 8 <= len(text) <= 300 and in_his_words(text, chat[i]["text"]):
                found.append((area, text, chat[i]["t"]))
    with LOCK:
        notes = load(NOTES, [])
        seen = {norm(n["text"]) for n in notes}
        right = [n["text"] for n in notes if n["status"] == "right"]
        wrong = [n["text"] for n in notes if n["status"] in ("wrong", "old")]
    found = [(a, t, w) for a, t, w in found if not too_alike(t, seen)]
    added, dropped = [], 0
    if found:
        vecs = embed(wrong + right + [t for _, t, _ in found])
        if vecs is None:
            return            # no memory model: never risk a repeat, try again later
        wv, rv, fv = vecs[:len(wrong)], vecs[len(wrong):len(wrong) + len(right)], vecs[len(wrong) + len(right):]
        kept = []
        for (area, text, when), v in zip(found, fv):
            if most_like(v, wv) >= SAME_AS_WRONG or most_like(v, rv) >= SAME_NOTE or any(likeness(v, k) >= SAME_NOTE for k in kept):
                dropped += 1      # he already marked it wrong, Alf already knows it, or the same fact twice
                continue
            kept.append(v)
            note = new_note(area, text, "chat")
            note["said"] = when
            added.append(note)
    with LOCK:
        notes = load(NOTES, [])
        notes.extend(added)
        save(NOTES, notes)
        fresh = load(CHAT, [])
        done = {chat[i]["t"] for i in todo}
        for c in fresh:
            if c.get("who") == "michael" and c.get("t") in done:
                c["facts"] = len([n for n in added if n["said"] == c["t"]])
        save(CHAT, fresh)
    secs = round(time.time() - started)
    set_status(last_chat_facts=stamp(), last_chat_facts_result=f"{len(added)} new facts from {len(todo)} messages in {secs} seconds"
               + (f" ({dropped} left out as already known or marked wrong)" if dropped else ""))
    log("chat_facts", messages=len(todo), added=len(added), dropped=dropped, seconds=secs)


# ---------- Alf talks by himself (0.8.0, see TALK) ----------
def _on(entity_id):
    st = HA.get_state(entity_id)
    return str(st.get("state", "")).lower(), st.get("last_changed")


def talk_watch():
    """Every 30 s from the scheduler: three readings only. Decides if a hello is due; the words are made in a thread."""
    st = load(TALK, {})
    now = now_uk()
    today = now.date().isoformat()
    try:
        sleep_state, sleep_changed = _on(ASLEEP)
        chair_state, _ = _on(CHAIR)
        tv_state, _ = _on(TV)
    except Exception as e:
        st["error"] = str(e)[:150]
        save(TALK, st)
        return
    st.pop("error", None)
    asleep = sleep_state == "on"
    if asleep and st.get("asleep") is False:
        st["sleep_start"] = sleep_changed or stamp()
    if not asleep and st.get("asleep") is True:
        start = st.get("sleep_start")
        if start:
            t = datetime.fromisoformat(start).astimezone(UK)
            if NAP_START_HOURS[0] <= t.hour < NAP_START_HOURS[1]:
                st["nap"] = {"start": t.isoformat(timespec="seconds"), "end": stamp()}
    st["asleep"] = asleep
    chair = chair_state == "on"
    st["chair_looks"] = st.get("chair_looks", 0) + 1 if chair else 0
    sat_down = st["chair_looks"] == CHAIR_LOOKS
    tv = tv_state not in ("off", "unavailable", "unknown", "standby", "")
    tv_went_on = tv and st.get("tv") is False
    st["tv"] = tv
    st["last_checked"] = stamp()
    kind = None
    if (sat_down or tv_went_on) and not asleep:
        why = "sat in your chair" if sat_down else "put the TV on"
        nap = st.get("nap") or {}
        if MORNING_HOURS[0] <= now.hour < MORNING_HOURS[1] and st.get("morning_said") != today:
            kind, st["morning_said"] = "morning", today
        elif nap.get("end", "")[:10] == today and st.get("nap_said") != today \
                and now - datetime.fromisoformat(nap["end"]) <= NAP_HELLO_WITHIN:
            kind, st["nap_said"] = "nap", today
    save(TALK, st)
    if kind and TALK_BUSY.acquire(blocking=False):
        threading.Thread(target=_hello_thread, args=(kind, why, dict(st.get("nap") or {})), daemon=True).start()


def _in_window(now):
    m = now.hour * 60 + now.minute
    return any(a * 60 + b <= m < c * 60 + d for a, b, c, d in CHAT_WINDOWS)


def chat_watch():
    """0.9.0: now and then Alf starts a little company chat. Only while Michael sits in his chair, awake, not watching
    full screen, inside the chat windows, at most CHATS_A_WEEK a week and one a day. One message only: if he doesn't
    answer, Alf just stops (no follow-up)."""
    st = load(TALK, {})
    now = now_uk()
    today = now.date().isoformat()
    week = [d for d in st.get("chat_days", []) if d >= (now.date() - timedelta(days=6)).isoformat()]
    if st.get("chat_day") == today or len(week) >= CHATS_A_WEEK or not _in_window(now) or st.get("asleep"):
        return
    if not st.get("chair_looks"):
        return
    nap = st.get("nap") or {}
    if nap.get("end", "")[:10] == today and now - datetime.fromisoformat(nap["end"]) < CHAT_WAIT_AFTER_UP:
        return
    if _on(WATCHING)[0] == "on" or random.random() > CHAT_CHANCE:
        return
    st["chat_day"], st["chat_days"] = today, week + [today]
    save(TALK, st)
    if TALK_BUSY.acquire(blocking=False):
        threading.Thread(target=_chat_thread, daemon=True).start()


def _chat_thread():
    try:
        say_chat()
    except Exception as e:
        log("chat_failed", error=str(e)[:160])
    finally:
        TALK_BUSY.release()


def say_chat():
    """The laptop brain writes a short chat starter in character about one thing he likes (never Ipswich, health or money);
    when the laptop is off, or its words are not safe, a ready-made starter is used."""
    text, how = random.choice(CHAT_STARTERS), "plain"
    here = brain_place()
    sheet = character() if here[0] == "laptop" else ""
    if sheet:
        likes = [n["text"] for n in load(NOTES, []) if n.get("area") == "likes" and n.get("status") == "right"
                 and not TOPIC_SKIP.search(n.get("text", ""))]
        topic = random.choice(likes) if likes and random.random() < 0.7 else "life on Melmac, your home planet"
        prompt = ("Start a little friendly company chat with Michael, in character, 1 or 2 short sentences ending with one light "
                  "question. Do NOT mention the home, the TV, Milo, sleep, health, money, Ipswich or anything that happened today, "
                  "and make up no facts about him. No numbers.\nTopic: " + topic[:300] + f"\nIt is {now_uk():%A}.\nAlf:")
        try:
            out = tidy_catchphrases(ask_alf(prompt, json_mode=False, system=sheet, place_now=here, temp=0.8).strip().strip('"').splitlines()[0].strip(), last_alf_text())
            if 10 <= len(out) <= 220 and not HOUSE_WORDS.search(out) and not TOPIC_SKIP.search(out):
                text, how = out, "brain"
            else:
                log("chat_words_dropped", text=out[:200])
        except Exception as e:
            log("chat_brain_failed", error=str(e)[:160])
    add_own_message("chat", text)
    log("chat", how=how)


def say_items(data):
    """0.9.0: reminders (up to REMINDERS_A_DAY a day), the Friday round-up of new films and shows, and one-off lists,
    sent by Claude Code as plain lines. Alf says them exactly as given."""
    kind = data.get("kind")
    items = [str(x).strip()[:300] for x in data.get("items", []) if str(x).strip()]
    if not items:
        return {"skipped": "nothing to say"}
    st = load(TALK, {})
    today = now_uk().date().isoformat()
    if kind == "remind":
        done = st.get("reminders", {}).get(today, 0)
        items = items[:max(0, REMINDERS_A_DAY - done)]
        if not items:
            return {"skipped": "2 reminders already today"}
        text = ("A little reminder, Michael: " if len(items) == 1 else "A couple of little reminders, Michael: ") + " ".join("• " + x for x in items)
        st["reminders"] = {today: done + len(items)}
    elif kind == "friday":
        if st.get("friday_said") == today and not data.get("again"):
            return {"skipped": "already said today"}
        text = "It's Friday, so here's my round-up of new films and shows coming out that I think you'd like: " + " ".join("• " + x for x in items[:10])
        st["friday_said"] = today
    else:   # lrlist and any other one-off list
        text = (str(data.get("intro") or "").strip()[:300] + " " + " ".join("• " + x for x in items[:12])).strip()
    entry = add_own_message(kind, text)
    if data.get("urgent"):
        with LOCK:
            chat = load(CHAT, [])
            for c in chat:
                if c.get("id") == entry["id"]:
                    c["urgent"] = entry["urgent"] = True
            save(CHAT, chat)
    save(TALK, st)
    log("said_items", what=kind, n=len(items))
    return {"ok": True, "said": entry}


def talk_loop():
    """Its own thread, so a long learning step never delays a hello."""
    while True:
        try:
            talk_watch()
            chat_watch()
        except Exception as e:
            log("talk_error", error=str(e)[:200])
        time.sleep(30)


def _hello_thread(kind, why, nap):
    try:
        say_hello(kind, why, nap)
    except Exception as e:
        log("hello_failed", what=kind, error=str(e)[:160])
    finally:
        TALK_BUSY.release()


def _clock_words(iso):
    t = datetime.fromisoformat(iso).astimezone(UK)
    return t.strftime("%-I:%M%p").lower().replace(":00", "")


def hello_facts(kind, nap):
    """Only true things Alf can see, written plainly. The words he says are built from these and nothing else."""
    now = now_uk()
    if kind == "nap" and nap.get("start"):
        since, label = nap["start"], f"while you were asleep ({_clock_words(nap['start'])} to {_clock_words(nap['end'])})"
    else:
        since, label = (now - timedelta(hours=12)).isoformat(timespec="seconds"), "overnight"
    facts = []
    odd = [u for u in load(UNUSUAL, []) if u["status"] in ("open", "over") and u["started"] >= since]
    if odd:
        for u in odd[-3:]:
            facts.append(f"Something unusual {label}: {u['words']}"
                         + (f" Claude checked it: {u['why']}" if u.get("verdict") == "fine" and u.get("why") else ""))
    else:
        facts.append(f"Nothing unusual {label}.")
    if kind == "morning":
        cal = load(os.path.join(APPS_DIR, "calendar.json"), {}).get("facts", [])
        day = now.strftime("%-d %B")
        todays = [f["text"] for f in cal if day in f["text"] or "today" in f["text"].lower()]
        facts.append("In My Calendar today: " + "; ".join(todays[:3]) if todays else "Nothing in My Calendar for today.")
    temps = {i.get("name"): i for i in load(LADDER, []) if i.get("last_value") is not None and i.get("unit") == "°C"}
    for name, say in (("Outside temperature", "Outside"), ("Living Room and Kitchen temperature", "Living Room"),
                      ("Bedroom temperature", "Bedroom")):
        v = number((temps.get(name) or {}).get("last_value"))
        if v is not None:
            facts.append(f"{say} is {v:.1f}°C now.")
    return facts[:8]


HELLO_OPENERS = {   # used when the laptop brain is off or its opener is not safe
    "morning": ["Morning, pal!", "Good morning, Michael!", "Morning! Another day on planet Earth.", "Good morning, Michael. Ready when you are."],
    "nap": ["Hello again, Michael!", "Welcome back, pal!", "There you are! Hope that rest did you good.", "Hello again! Nice to see you up."],
}
HOUSE_WORDS = re.compile(r"\b(heat\w*|milo|dog|tv|telly|light\w*|lamp\w*|door\w*|window\w*|temp\w*|warm\w*|cold\w*|cos[iy]\w*|coz[iy]\w*|"
                         r"nipp\w*|chill\w*|weather|rain\w*|sun|sunny|sunshine|snow\w*|work\w*|busy|kitchen|bedroom|toilet|hall|outside|quiet|unusual|calendar|"
                         r"snooz\w*|slept|sleep\w*|asleep|nap\w*|\d+)\b", re.I)


def say_hello(kind, why, nap):
    """The facts are always said plainly, exactly as Alf sees them; the laptop brain only adds a short friendly opener with
    no house details in it (26 Dec 2026 test: left free, it made up 'the heating is resting' and 'while I was snoozing')."""
    facts = hello_facts(kind, nap)
    opener, how = random.choice(HELLO_OPENERS[kind]), "plain"
    here = brain_place()
    sheet = character() if here[0] == "laptop" else ""
    if sheet:
        what = "a morning hello" if kind == "morning" else "a hello now he is up again after his afternoon nap"
        prompt = (f"Write ONLY a short friendly opener for {what} to Michael, at most 12 words, in character. Do NOT mention the home, "
                  "the weather, temperatures, the TV, Milo, sleep or anything that happened: the facts follow after it. No numbers, "
                  f"no questions.\nIt is {now_uk():%A}.\nAlf:")
        try:
            out = tidy_catchphrases(ask_alf(prompt, json_mode=False, system=sheet, place_now=here, temp=0.7).strip().strip('"').splitlines()[0].strip(), last_alf_text())
            if 4 <= len(out) <= 90 and not HOUSE_WORDS.search(out):
                opener, how = out, "brain"
            else:
                log("hello_words_dropped", what=kind, text=out[:200])
        except Exception as e:
            log("hello_brain_failed", error=str(e)[:160])
    add_own_message(kind, opener + " " + " ".join(facts))
    log("hello", what=kind, how=how, why=why)


def add_own_message(kind, text):
    entry = {"who": "alf", "text": text[:2000], "t": stamp(), "own": kind, "id": uuid.uuid4().hex[:8]}
    with LOCK:
        chat = load(CHAT, [])
        chat.append(entry)
        save(CHAT, chat[-300:])
    set_status(last_said={"kind": kind, "t": entry["t"], "id": entry["id"]})
    return entry


def evening_note(data):
    """10pm round-up (Claude Code sends the lists). Sorted things say 'not confirmed yet'; 'couldn't sort' is the only
    problem news, by his rule. One a day."""
    st = load(TALK, {})
    today = now_uk().date().isoformat()
    if st.get("evening_said") == today and not data.get("again"):
        return {"skipped": "already said today"}
    sorted_ = [str(x).strip()[:240] for x in data.get("sorted", []) if str(x).strip()][:8]
    not_sorted = [str(x).strip()[:240] for x in data.get("not_sorted", []) if str(x).strip()][:5]
    parts = ["Here's my 10pm round-up, Michael."]
    if sorted_:
        parts.append("Sorted today (not confirmed yet): " + " ".join("• " + x for x in sorted_))
    if not_sorted:
        parts.append("Couldn't be sorted, so it needs you: " + " ".join("• " + x for x in not_sorted))
    if not sorted_ and not not_sorted:
        parts.append("Nothing needed sorting today. A nice quiet one!")
    entry = add_own_message("evening", " ".join(parts))   # My Alf shows a message as one paragraph
    st["evening_said"] = today
    save(TALK, st)
    log("evening_note", sorted=len(sorted_), not_sorted=len(not_sorted))
    return {"ok": True, "said": entry}


def whatido_cards():
    """0.16.2: the practice cards with Michael's own marks laid over them (his marks are kept apart, so the Mini PC can
    rewrite the cards file at any time without losing one)."""
    d, marks = load(WHATIDO, {}), load(WHATIDO_MARKS, {})
    for c in d.get("cards") or []:
        mk = marks.get(c.get("id"))
        if mk:
            c["michael"], c["michael_at"] = mk.get("mark"), mk.get("at")
    return d


def status_report():
    notes = load(NOTES, [])
    questions = load(QUESTIONS, [])
    ladder = load(LADDER, [])
    locked = locked_areas()
    meters = {}
    for key, name in AREAS.items():
        right = sum(1 for n in notes if n["area"] == key and n["status"] == "right")
        meters[key] = {"name": name, "right_notes": right, "locked": key in locked,
                       "percent": min(100, round(100 * right / NOTES_FOR_FULL_METER))}
    s = load(STATUS, {})
    return {
        **s,
        "now": stamp(),
        "knows_you": meters,
        "counts": {
            "notes_right": sum(1 for n in notes if n["status"] == "right"),
            "notes_to_check": sum(1 for n in notes if n["status"] == "new"),
            "notes_wrong": sum(1 for n in notes if n["status"] == "wrong"),
            "notes_from_apps": sum(1 for n in notes if n["status"] == "right" and n.get("source") == "app"),
            "unusual_open": sum(1 for u in load(UNUSUAL, []) if u["status"] == "open"),
            "unusual_this_week": sum(1 for u in load(UNUSUAL, []) if u["started"] >= (now_uk() - timedelta(days=7)).isoformat()),
            "notes_from_chat": sum(1 for n in notes if n["status"] == "right" and n.get("source") == "chat"),
            "chat_facts_to_check": sum(1 for n in notes if n["status"] == "new" and n.get("source") == "chat"),
            "questions_waiting": sum(1 for q in questions if q["status"] == "waiting"),
            "notes_marked_by_claude": sum(1 for n in notes if n.get("by") == "claude" and n["source"] != "told"),
            "questions_answered_by_claude": sum(1 for q in questions if q.get("by") == "claude"),
            "rules_from_claude": len(extra_rules()),
            "things_alf_can_see": len(ladder),
        },
        "read_only": False,
        "switching": dict(permissions(), fixed_never_words=len(NEVER_WORDS), done_today=sum(
            1 for l in (open(ACTIONS).read().splitlines() if os.path.exists(ACTIONS) else []) if l[7:17] == stamp()[:10])),
        "version": VERSION,
        "memory": MEMORY.report(),
        "apps": apps_progress(),
        "speed": s.get("last_speed") or {},
        "clever": load(CLEVER, {}),
        "whatido": whatido_cards(),   # 0.16.2
        "doing": load(DOING, {}),   # 0.16.6: How Alf is doing (score, lessons marked strictly, tutoring, practice, road)
        "brain": load(BRAIN, {}),   # 0.15.0: the weekly Brain scores (overall + 10 Home Assistant subjects)
        "talk": {k: v for k, v in load(TALK, {}).items() if k in ("morning_said", "nap_said", "evening_said", "nap", "last_checked", "error")},
    }


class Api(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False, indent=1).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        if self.client_address[0] not in ALLOWED_IPS and not from_claude(self.client_address[0]):
            self.reply(403, {"error": "only through Home Assistant"})
            return False
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        if not self.allowed():
            return
        path = self.path.split("?")[0].rstrip("/")
        if path in ("", "/api/status"):
            return self.reply(200, status_report())
        if path == "/api/ladder":
            return self.reply(200, load(LADDER, []))
        if path == "/api/whatido-marks":   # 0.16.3: Michael's own Right/Wrong on the practice cards, for the Mini PC
            return self.reply(200, load(WHATIDO_MARKS, {}))
        if path == "/api/notes":
            return self.reply(200, load(NOTES, []))
        if path == "/api/questions":
            return self.reply(200, load(QUESTIONS, []))
        if path == "/api/engine":
            return self.reply(200, engine_report())
        if path == "/api/roundups":   # 0.12.0
            return self.reply(200, load(ROUNDUPS, [])[-24:])
        if path == "/api/misses":
            return self.reply(200, load(MISSES, []))
        if path == "/api/patrol":   # 0.12.1
            p = load(PATROL, {})
            return self.reply(200, {"checked": p.get("checked"), "found": p.get("found", [])[-60:], "put_away": put_away()})
        if path == "/api/briefings":
            return self.reply(200, load(BRIEFINGS, {}))
        if path == "/api/rule-ideas":   # 0.12.2
            return self.reply(200, load(RULE_IDEAS, []))
        if path == "/api/golden":
            return self.reply(200, load(GOLDEN, {}))
        if path == "/api/tidy":
            return self.reply(200, load(TIDY, {}))
        if path == "/api/verified":
            return self.reply(200, {"rows": verified_rows()[-200:]})
        if path == "/api/checks":
            return self.reply(200, load(CHECKS, {}))
        if path == "/api/patterns":
            return self.reply(200, count_patterns(24))
        if path == "/api/chat":
            return self.reply(200, {"chat": load(CHAT, [])[-60:]})
        if path == "/api/apps":
            return self.reply(200, apps_progress())
        if path == "/api/said":   # 0.8.0: what Alf said by himself, for Home Assistant's quiet message
            return self.reply(200, {"said": [c for c in load(CHAT, []) if c.get("own")][-20:]})
        if path == "/api/permissions":   # 0.11.0
            return self.reply(200, dict(permissions(), fixed_never_domains=sorted(NEVER_DOMAINS), fixed_never_words=NEVER_WORDS))
        if path == "/api/actions":   # 0.11.0: the last 30 things Alf switched (after Michael's yes)
            try:
                rows = [json.loads(l) for l in open(ACTIONS).read().splitlines()[-30:]]
            except OSError:
                rows = []
            return self.reply(200, {"actions": rows[::-1]})
        if path == "/api/light-asks":   # 0.16.0: the light changes waiting for Claude's check + the last 30
            waiting = light_asks_waiting()
            return self.reply(200, {"waiting": waiting, "recent": [a for a in load(LIGHT_ASKS, []) if a["status"] != "waiting"][-30:][::-1]})
        if path == "/api/unusual":
            return self.reply(200, {"items": load(UNUSUAL, [])[-100:], "normals": load(NORMALS, {}).get("made")})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        path = self.path.split("?")[0].rstrip("/")
        try:
            data = self.body()
        except ValueError:
            return self.reply(400, {"error": "bad request"})
        if path == "/api/say":   # 0.8.0: the 10pm round-up, only from Claude Code
            if not from_claude(self.client_address[0]) or data.get("kind") not in ("evening", "remind", "friday", "lrlist"):
                return self.reply(403, {"error": "only Claude Code can send these"})
            return self.reply(200, evening_note(data) if data["kind"] == "evening" else say_items(data))
        m = re.fullmatch(r"/api/light-asks/([0-9a-f]{8})", path)
        if m:   # 0.16.0: only Claude Code says yes or no to a light change
            if not from_claude(self.client_address[0]) or not isinstance(data.get("ok"), bool):
                return self.reply(403, {"error": "only Claude Code can answer these"})
            out = light_verdict(m.group(1), data["ok"], data.get("why", ""))
            return self.reply(200 if out else 404, out or {"error": "not waiting"})
        m = re.fullmatch(r"/api/unusual/([0-9a-f]{8})", path)
        if m:   # 0.7.0: Claude says what an unusual reading was (fine, or a problem to fix), with the reason
            if not from_claude(self.client_address[0]) or data.get("verdict") not in ("fine", "problem"):
                return self.reply(403, {"error": "only Claude Code can answer these"})
            with LOCK:
                items = load(UNUSUAL, [])
                for u in items:
                    if u["key"] == m.group(1):
                        u.update(verdict=data["verdict"], why=str(data.get("why", "")).strip()[:400], checked=stamp())
                        save(UNUSUAL, items)
                        return self.reply(200, u)
            return self.reply(404, {"error": "not found"})
        m = re.fullmatch(r"/api/notes/([0-9a-f]{8})", path)
        if m and data.get("mark") in ("right", "wrong", "clear") and any(c.get("id") == m.group(1) for c in load(WHATIDO, {}).get("cards") or []):
            # 0.16.2: his Right/Wrong on a "What I'd do" card (My Alf sends it the same way as a note mark)
            with LOCK:
                marks = load(WHATIDO_MARKS, {})
                if data["mark"] == "clear":
                    marks.pop(m.group(1), None)
                else:
                    marks[m.group(1)] = {"mark": data["mark"], "at": stamp()}
                save(WHATIDO_MARKS, marks)
            log("whatido_marked", id=m.group(1), mark=data["mark"])
            return self.reply(200, {"id": m.group(1), "michael": marks.get(m.group(1), {}).get("mark")})
        if m and str(data.get("mark") or "").startswith("partly:"):   # My Alf sends 'partly:<his version>' until HA passes "text"
            data["text"], data["mark"] = str(data["mark"])[7:], "partly"
        if m and data.get("mark") == "partly":
            # 0.5.0 (his A, 25 Dec 2026): partly right = the note is kept out (wrong, with his reason) and his own right
            # version is saved as a "You told Alf" note, so the right part is learnt and the wrong part never comes back
            fixed = str(data.get("text") or "").strip()[:600]
            if not fixed:
                return self.reply(400, {"error": "the right version is needed"})
            with LOCK:
                notes = load(NOTES, [])
                for n in notes:
                    if n["id"] == m.group(1):
                        n["status"], n["marked"], n["by"] = "wrong", stamp(), "michael"
                        n["why"] = "Partly right. Michael's right version: " + fixed
                        n["partly"] = True
                        new = dict(new_note(n["area"], fixed, "told", "right"), by="michael", fixes=n["id"])
                        notes.append(new)
                        save(NOTES, notes)
                        log("note_partly", id=n["id"], new=new["id"])
                        threading.Thread(target=MEMORY.sync, daemon=True).start()
                        return self.reply(200, {"old": n, "new": new})
            return self.reply(404, {"error": "no such note"})
        if m and data.get("mark") in ("right", "wrong"):
            with LOCK:
                notes = load(NOTES, [])
                for n in notes:
                    if n["id"] == m.group(1):
                        n["status"], n["marked"] = data["mark"], stamp()
                        n["by"] = "claude" if data.get("by") == "claude" else "michael"
                        why = str(data.get("why") or "").strip()[:400]
                        if why or n["by"] == "michael":   # Michael re-marking clears Claude's reason unless he gives one
                            n["why"] = why or None
                        save(NOTES, notes)
                        log("note_marked", id=n["id"], mark=data["mark"], by=n["by"])
                        threading.Thread(target=MEMORY.sync, daemon=True).start()
                        return self.reply(200, n)
            return self.reply(404, {"error": "no such note"})
        m = re.fullmatch(r"/api/questions/([0-9a-f]{8})", path)
        if m:
            with LOCK:
                questions = load(QUESTIONS, [])
                for q in questions:
                    if q["id"] != m.group(1):
                        continue
                    if data.get("skip"):
                        q["status"], q["answered"] = "skipped", stamp()
                    elif str(data.get("answer", "")).strip():
                        q["status"], q["answered"] = "answered", stamp()
                        q["answer"] = str(data["answer"]).strip()[:1000]
                        q["by"] = "claude" if data.get("by") == "claude" else "michael"
                        who = "Claude answered from Michael's own notes and records" if q["by"] == "claude" else "Michael said"
                        notes = load(NOTES, [])
                        notes.append(dict(new_note(q["area"], f"{q['text']} {who}: {q['answer']}", "told", "right"), by=q["by"]))
                        save(NOTES, notes)
                    else:
                        return self.reply(400, {"error": "answer or skip needed"})
                    save(QUESTIONS, questions)
                    log("question_" + q["status"], id=q["id"])
                    threading.Thread(target=MEMORY.sync, daemon=True).start()
                    return self.reply(200, q)
            return self.reply(404, {"error": "no such question"})
        m = re.fullmatch(r"/api/apps/([a-z0-9_]{1,20})", path)
        if m:
            out = apps_receive(m.group(1), data)
            if out.get("changed"):
                threading.Thread(target=MEMORY.sync, daemon=True).start()
            return self.reply(400 if "error" in out else 200, out)
        if path == "/api/permissions":   # 0.11.0 (his msg 6): only his My Alf app (through HA) or Claude Code; never the chat
            p = load(PERMISSIONS, {})
            if "may_switch" in data:
                p["may_switch"] = bool(data["may_switch"])
            for key in ("never", "allowed_alone"):
                for w in data.get("add_" + key, []) or []:
                    w = str(w).strip()[:80]
                    if w and w not in p.setdefault(key, []):
                        p[key].append(w)
                for w in data.get("remove_" + key, []) or []:
                    p[key] = [x for x in p.get(key, []) if x != str(w).strip()]
            p["changed"], p["by"] = stamp(), ("claude" if from_claude(self.client_address[0]) else "michael")
            with LOCK:
                save(PERMISSIONS, p)
            log("permissions_changed", by=p["by"])
            return self.reply(200, permissions())
        if path == "/api/look-now":
            threading.Thread(target=hourly_look, daemon=True).start()
            return self.reply(202, {"started": "look"})
        if path == "/api/chat":
            return self.reply(200, chat_with_alf(data.get("text")))
        if path == "/api/council":   # 0.16.1: My Alf Chat 4 group rounds, nothing saved or switched
            return self.reply(200, council_answer(data.get("question"), data.get("task")))
        if path == "/api/exam":   # 0.15.0: the weekly Brain test, only from Claude Code
            if not from_claude(self.client_address[0]):
                return self.reply(403, {"error": "only Claude Code can run the test"})
            return self.reply(200, exam_answer(data.get("text")))
        if path == "/api/learn-now":
            threading.Thread(target=night_learning, daemon=True).start()
            return self.reply(202, {"started": "learning"})
        self.reply(404, {"error": "not found"})


def scheduler():
    while True:
        try:
            s = load(STATUS, {})
            now = now_uk()
            last = s.get("last_hourly")
            if not last or now - datetime.fromisoformat(last) >= timedelta(minutes=LOOK_EVERY_MIN):
                hourly_look()
            last_engine = s.get("last_engine")
            if not last_engine or now - datetime.fromisoformat(last_engine) >= timedelta(minutes=10):
                engine_tick()
            night = options().get("night_time", "02:30")
            if now.strftime("%H:%M") >= night and (s.get("last_night") or "")[:10] != now.date().isoformat():
                night_learning()
            if now.strftime("%H:%M") >= HINTS_AT and (s.get("last_hints") or "")[:10] != now.date().isoformat() \
                    and (s.get("last_hints_try") or "") < (now - timedelta(minutes=30)).isoformat():
                set_status(last_hints_try=now.isoformat(timespec="seconds"))
                make_hints()   # his Q2 A; waits for the laptop, tried again every 30 minutes
            last_step = s.get("last_step")
            if not last_step or now - datetime.fromisoformat(last_step) >= timedelta(minutes=step_gap()):
                learning_step()
            made = (load(NORMALS, {}).get("made") or "")
            if not made or now - datetime.fromisoformat(made) >= timedelta(hours=24):
                build_normals()   # once a day (and at the first start of 0.7.0)
            threading.Thread(target=chat_facts, daemon=True).start()   # lines said while the laptop was off are looked at once it is back
        except Exception as e:
            log("scheduler_error", error=str(e)[:200])
        time.sleep(30)


if __name__ == "__main__":
    first_start()
    set_status(started=stamp(), learning_now="Starting up")
    log("started", version=VERSION)
    threading.Thread(target=MEMORY.start, daemon=True).start()
    threading.Thread(target=HOUSE.refresh, daemon=True).start()
    threading.Thread(target=LIBRARY.refresh, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=talk_loop, daemon=True).start()
    threading.Thread(target=idle_loop, daemon=True).start()   # 0.12.0 grounded idle jobs
    ThreadingHTTPServer(("0.0.0.0", 8099), Api).serve_forever()
