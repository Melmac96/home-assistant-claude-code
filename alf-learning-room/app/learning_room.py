"""Alf's Learning Room (Michael's home).

READ-ONLY by design: the only Home Assistant call in this file is a GET of one
entity's state (ReadOnlyHA.get_state). Nothing here can switch or change the house.

Data lives in /data (the add-on's own folder, inside Home Assistant backups):
  ladder.json      what Alf may look at, with last checked
  readings.jsonl   hourly readings (never for locked areas)
  notes.json       Alf's notes about Michael and the home (new / right / wrong)
  questions.json   Alf's questions for Michael (at most 100 waiting)
  status.json      what Alf is doing now, last hourly look, last night's learning
"""
import json
import os
import re
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
DATA = "/data"
OPTIONS = os.path.join(DATA, "options.json")
LADDER = os.path.join(DATA, "ladder.json")
READINGS = os.path.join(DATA, "readings.jsonl")
NOTES = os.path.join(DATA, "notes.json")
QUESTIONS = os.path.join(DATA, "questions.json")
STATUS = os.path.join(DATA, "status.json")
LOG = os.path.join(DATA, "learn-log.jsonl")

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
NOTES_FOR_FULL_METER = 25      # right notes in an area that fill its "Knows you" bar
READINGS_KEEP_DAYS = 60
INGRESS_IP = "172.30.32.2"     # only Home Assistant's ingress may talk to the API

LOCK = threading.Lock()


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


def new_note(area, text, source, status="new"):
    return {"id": uuid.uuid4().hex[:8], "area": area, "text": text, "source": source,
            "status": status, "created": stamp(), "marked": stamp() if status != "new" else None}


def read_value(state, how):
    if how == "state":
        return state.get("state")
    if how.startswith("attr:"):
        return (state.get("attributes") or {}).get(how[5:])
    return None


def hourly_look():
    set_status(learning_now="Looking round the home")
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
    set_status(last_hourly=stamp(), learning_now="Resting until the next look")
    log("hourly_look", kept=len(rows))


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


def day_summary():
    """Plain lines describing the last 24 hours of readings, for Alf to learn from."""
    ladder = {i["id"]: i for i in load(LADDER, [])}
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
            lines.append(f"- {item['name']}: " + ", ".join(f"{v} {n} hours" for v, n in counts.items())
                         + "; changes at " + ", ".join(changes[:12]))
    return lines


def norm(text):
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


def ask_alf(prompt):
    opts = options()
    body = json.dumps({
        "model": opts.get("model", "qwen3.5:4b"),
        "messages": [{"role": "user", "content": prompt}],
        "stream": False, "format": "json", "think": False,
        "options": {"temperature": 0.4}, "keep_alive": "5m",
    }).encode()
    req = urllib.request.Request(opts.get("ollama_url", "http://76e18fb5-ollama:11434").rstrip("/") + "/api/chat",
                                 data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.loads(json.load(r)["message"]["content"])


def night_learning():
    set_status(learning_now="Thinking about today and writing notes")
    started = time.time()
    locked = locked_areas()
    open_areas = {k: v for k, v in AREAS.items() if k not in locked}
    notes = load(NOTES, [])
    questions = load(QUESTIONS, [])
    waiting = [q for q in questions if q["status"] == "waiting"]
    known = [n["text"] for n in notes if n["status"] == "right"][-40:]
    unsure = [n["text"] for n in notes if n["status"] == "new"][-20:]
    summary = day_summary()
    hours = len({r["t"][:13] for r in readings_since(24)})
    if hours < 6:  # too little to learn from yet (e.g. the first day)
        set_status(last_night=stamp(), learning_now="Resting until the next look",
                   last_night_result=f"Skipped: only {hours} hours of readings so far")
        log("night_skipped", hours=hours)
        return {"ok": True, "skipped": hours}
    room = MAX_WAITING_QUESTIONS - len(waiting)
    prompt = (
        "You are Alf, learning about Michael and his flat in the UK so you can help him. "
        "Write in plain, short, friendly UK English.\n\n"
        "What you already know (Michael said these are right):\n" + "\n".join("- " + t for t in known) + "\n\n"
        "Notes you wrote that Michael has not checked yet:\n" + ("\n".join("- " + t for t in unsure) or "- none") + "\n\n"
        "Questions already waiting for Michael:\n" + ("\n".join("- " + q["text"] for q in waiting[-30:]) or "- none") + "\n\n"
        "Readings from his home in the last 24 hours (UK time):\n" + ("\n".join(summary) or "- none yet") + "\n\n"
        "Task: write up to 5 NEW notes you can learn from these readings (patterns, not single numbers), and up to "
        f"{min(5, max(room, 0))} NEW short questions for Michael that would help you know him and his home better. "
        "Never repeat a note or question above. Never guess facts you cannot see. "
        "Only use these areas: " + ", ".join(f"{k} ({v})" for k, v in open_areas.items()) + ". "
        "Never write about his health or money. "
        'Answer only with JSON: {"notes":[{"area":"home","text":"..."}],"questions":[{"area":"day","text":"..."}]}'
    )
    try:
        answer = ask_alf(prompt)
    except Exception as e:
        set_status(learning_now="Resting (last night's learning failed, will try again tomorrow)")
        log("night_failed", error=str(e)[:200])
        return {"ok": False, "error": str(e)[:200]}
    seen = {norm(n["text"]) for n in notes} | {norm(q["text"]) for q in questions}
    added_notes, added_questions = 0, 0
    for item in (answer.get("notes") or [])[:5]:
        area, text = str(item.get("area", "")), str(item.get("text", "")).strip()
        if area in open_areas and 8 <= len(text) <= 300 and norm(text) not in seen:
            notes.append(new_note(area, text, "alf"))
            seen.add(norm(text))
            added_notes += 1
    for item in (answer.get("questions") or [])[:5]:
        area, text = str(item.get("area", "")), str(item.get("text", "")).strip()
        if room <= 0:
            break
        if area in open_areas and 8 <= len(text) <= 300 and norm(text) not in seen:
            questions.append({"id": uuid.uuid4().hex[:8], "area": area, "text": text, "created": stamp(),
                              "status": "waiting", "answer": None, "answered": None})
            seen.add(norm(text))
            added_questions += 1
            room -= 1
    with LOCK:
        save(NOTES, notes)
        save(QUESTIONS, questions)
    secs = round(time.time() - started)
    set_status(last_night=stamp(), learning_now="Resting until the next look",
               last_night_result=f"{added_notes} notes and {added_questions} questions in {secs} seconds")
    log("night_learning", notes=added_notes, questions=added_questions, seconds=secs)
    trim_readings()
    return {"ok": True, "notes": added_notes, "questions": added_questions, "seconds": secs}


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
            "questions_waiting": sum(1 for q in questions if q["status"] == "waiting"),
            "things_alf_can_see": len(ladder),
        },
        "read_only": True,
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
        if self.client_address[0] != INGRESS_IP:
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
        if path == "/api/notes":
            return self.reply(200, load(NOTES, []))
        if path == "/api/questions":
            return self.reply(200, load(QUESTIONS, []))
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        path = self.path.split("?")[0].rstrip("/")
        try:
            data = self.body()
        except ValueError:
            return self.reply(400, {"error": "bad request"})
        m = re.fullmatch(r"/api/notes/([0-9a-f]{8})", path)
        if m and data.get("mark") in ("right", "wrong"):
            with LOCK:
                notes = load(NOTES, [])
                for n in notes:
                    if n["id"] == m.group(1):
                        n["status"], n["marked"] = data["mark"], stamp()
                        save(NOTES, notes)
                        log("note_marked", id=n["id"], mark=data["mark"])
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
                        notes = load(NOTES, [])
                        notes.append(new_note(q["area"], f"{q['text']} Michael said: {q['answer']}", "told", "right"))
                        save(NOTES, notes)
                    else:
                        return self.reply(400, {"error": "answer or skip needed"})
                    save(QUESTIONS, questions)
                    log("question_" + q["status"], id=q["id"])
                    return self.reply(200, q)
            return self.reply(404, {"error": "no such question"})
        if path == "/api/look-now":
            threading.Thread(target=hourly_look, daemon=True).start()
            return self.reply(202, {"started": "look"})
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
            if not last or now - datetime.fromisoformat(last) >= timedelta(minutes=60):
                hourly_look()
            night = options().get("night_time", "02:30")
            if now.strftime("%H:%M") >= night and (s.get("last_night") or "")[:10] != now.date().isoformat():
                night_learning()
        except Exception as e:
            log("scheduler_error", error=str(e)[:200])
        time.sleep(30)


if __name__ == "__main__":
    first_start()
    set_status(started=stamp(), learning_now="Starting up")
    log("started", version=env("BUILD_VERSION"))
    threading.Thread(target=scheduler, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), Api).serve_forever()
