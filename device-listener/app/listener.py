#!/usr/bin/env python3
"""Device Listener (Michael 25 Dec 2026: "build a new app that listen all the time & notes everything we need for each
device etc so it just runs in the background all the time collecting this data", and "see what the communication with the
devices does ... over time we will learn what communications are sent & what they are for & we can try to duplicate that").

READ ONLY. It never blocks, redirects or changes anything on the router, a device or Home Assistant.
- Every 5 minutes one short router login: makes sure the recordings run (tcpdump on the router, new file every 5 minutes),
  copies the finished files here and deletes them there, and reads which address belongs to which device.
- Each file is read with tshark: per device, every outside place, port, size and time; readable (not locked) messages kept.
- Home Assistant state changes are watched, so a message that comes at the same moment as a change gets linked to it.
- Every 30 minutes the learner works out check-in patterns and links, and writes /config/summary.json.
- One page (ingress) with a box for each device.
"""
import os, re, json, time, glob, sqlite3, shlex, bisect, subprocess, threading, statistics, collections, ssl
import urllib.request, http.cookiejar, html
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

UK = ZoneInfo("Europe/London")
OPTS = json.load(open("/data/options.json")) if os.path.exists("/data/options.json") else {}
RAW = "/data/raw"
DB_PATH = "/data/listener.db"
SUMMARY = "/config/summary.json"
LINKS_FILE = "/config/links.json"        # optional hand-made device links: {"aa:bb:..": "HA device id"}
FETCH_EVERY = 300
LEARN_EVERY = 1800
RAW_KEEP_DAYS = 2
RAW_MAX_MB = 3000
BURSTS_KEEP_DAYS = 14
EVENTS_KEEP_DAYS = 14
BURST_GAP = 2.0                          # packets closer than this (seconds) belong to one burst
LINK_BEFORE, LINK_AFTER = 3.0, 6.0       # a burst this close to a Home Assistant change is counted as linked to it
LOCKED_PORTS = {443, 8883, 853, 5223, 8443}
ALLOWED_IPS = {"172.30.32.2", "172.30.32.1"}   # only Home Assistant (ingress) may open the page
ROUTER = OPTS.get("router_host", "192.168.1.254")
HOME = "192.168.1.168"                   # the Mini PC itself is left out
LIGHT = [ip for ip in OPTS.get("light_ips", []) if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip)]

STATE = {"started": time.time(), "last_fetch": None, "last_fetch_ok": None, "last_learn": None, "router": "not tried yet",
         "capture": "?", "files_read": 0, "ha_link": "not connected", "last_error": ""}
DBLOCK = threading.Lock()


def env(name):
    """Add-on settings from Home Assistant; under s6 they may only be in its env folder (same as Alf Learning Room)."""
    v = os.environ.get(name, "")
    if not v:
        try:
            with open("/run/s6/container_environment/" + name) as f:
                v = f.read().strip()
        except OSError:
            pass
    return v


def now_uk():
    return datetime.now(UK)


def uk(t):
    return datetime.fromtimestamp(t, UK).strftime("%d %b %H:%M") if t else "never"


def log(msg):
    print(f"{now_uk():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def db():
    c = sqlite3.connect(DB_PATH, timeout=60)
    c.execute("PRAGMA journal_mode=WAL")
    return c


def setup_db():
    with DBLOCK, db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS devices(mac TEXT PRIMARY KEY, ip TEXT, name TEXT, ha_device TEXT, first_seen REAL, last_seen REAL);
        CREATE TABLE IF NOT EXISTS remotes(ip TEXT PRIMARY KEY, name TEXT, t REAL);
        CREATE TABLE IF NOT EXISTS flows(mac TEXT, rip TEXT, proto TEXT, port INTEGER, day TEXT, pk_up INTEGER, pk_down INTEGER,
            b_up INTEGER, b_down INTEGER, first REAL, last REAL, locked INTEGER, PRIMARY KEY(mac, rip, proto, port, day));
        CREATE TABLE IF NOT EXISTS bursts(mac TEXT, rip TEXT, proto TEXT, port INTEGER, t0 REAL, t1 REAL, n INTEGER,
            b_up INTEGER, b_down INTEGER, starter TEXT);
        CREATE INDEX IF NOT EXISTS bursts_mac_t ON bursts(mac, t0);
        CREATE TABLE IF NOT EXISTS readable(mac TEXT, rip TEXT, proto TEXT, port INTEGER, kind TEXT, key TEXT, count INTEGER,
            first REAL, last REAL, example TEXT, PRIMARY KEY(mac, kind, key));
        CREATE TABLE IF NOT EXISTS ha_events(t REAL, entity_id TEXT, device_id TEXT, old TEXT, new TEXT);
        CREATE INDEX IF NOT EXISTS ha_events_t ON ha_events(t);
        CREATE TABLE IF NOT EXISTS learned(mac TEXT PRIMARY KEY, data TEXT, t REAL);
        CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY, t REAL, packets INTEGER);
        """)


# ---------------------------------------------------------------- router
def router(cmd, timeout=120, binary=False):
    """One short router login (tried 3 times, 20 s apart: the router refuses logins that come close together)."""
    env = dict(os.environ, SSHPASS=OPTS.get("router_password", ""))
    ssh = ["sshpass", "-e", "ssh", "-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=/data/known_hosts",
           "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", f"{OPTS.get('router_user', 'root')}@{ROUTER}", cmd]
    last = ""
    for i in range(3):
        try:
            p = subprocess.run(ssh, env=env, capture_output=True, timeout=timeout)
            if p.returncode == 0:
                return p.stdout if binary else p.stdout.decode("utf8", "replace")
            last = f"login code {p.returncode}: {p.stderr.decode('utf8', 'replace').strip()[:120]}"
        except subprocess.TimeoutExpired:
            last = "router took too long"
        time.sleep(20)
    raise RuntimeError(last)


def bpf():
    outside = ("not host %s and not (src net 192.168.0.0/16 and dst net 192.168.0.0/16) "
               "and not (src net 10.0.0.0/8 or dst net 10.0.0.0/8 or dst net 224.0.0.0/4 or dst host 255.255.255.255)") % HOME
    light = " or ".join(f"host {ip}" for ip in LIGHT)
    full = outside + (f" and not ({light})" if light else "")
    # name look-ups go to the router itself (house side), so they are added on their own: they tell which name each address is
    full = f"(udp port 53 and not host {HOME}) or ({full})"
    # big streamers: only name look-ups, connection starts and TLS hellos (who and when, not every video packet)
    starts = ("(port 53 or (tcp[tcpflags] & tcp-syn != 0 and tcp[tcpflags] & tcp-ack = 0) "
              "or (tcp and tcp[((tcp[12]&0xf0)>>2)] = 0x16) or (udp and not port 443))")
    lightf = f"{outside} and ({light}) and {starts}" if light else ""
    return full, lightf


def ensure_capture_cmd():
    full, lightf = bpf()
    parts = ["mkdir -p /tmp/dlcap"]
    for name, flt, snap in (("full", full, 1600), ("light", lightf, 700)):
        if not flt:
            continue
        run = (f"echo $$ > /tmp/dlcap/{name}.pid; exec timeout 21600 tcpdump -Z root -i br0 -U -n -s {snap} -G 300 "
               f"-w /tmp/dlcap/{name}-%Y%m%d-%H%M%S.pcap {shlex.quote(flt)} 2>>/tmp/dlcap/err.txt")
        parts.append(f"(kill -0 $(cat /tmp/dlcap/{name}.pid 2>/dev/null) 2>/dev/null || setsid -f sh -c {shlex.quote(run)} </dev/null >/dev/null 2>&1)")
    parts.append("sleep 1; for n in full light; do [ -f /tmp/dlcap/$n.pid ] && (kill -0 $(cat /tmp/dlcap/$n.pid) 2>/dev/null && echo $n:running || echo $n:STOPPED); done")
    return "; ".join(parts)


FETCH_CMD = r"""cd /tmp/dlcap 2>/dev/null || exit 0
ip neigh show dev br0 > arp.txt 2>/dev/null
keep=""
for n in full light; do kill -0 $(cat $n.pid 2>/dev/null) 2>/dev/null && keep="$keep $(ls $n-*.pcap 2>/dev/null | sort | tail -1)"; done
f=""
for x in $(ls *.pcap 2>/dev/null); do case " $keep " in *" $x "*) ;; *) f="$f $x";; esac; done
tar cf - arp.txt $f && rm -f $f"""


def fetch_round():
    STATE["last_fetch"] = time.time()
    try:
        out = router(ensure_capture_cmd(), timeout=60)
        STATE["capture"] = " ".join(out.split()) or "?"
        data = router(FETCH_CMD, timeout=600, binary=True)
        os.makedirs(RAW, exist_ok=True)
        tmp = RAW + "/.fetch.tar"
        open(tmp, "wb").write(data)
        subprocess.run(["tar", "xf", tmp, "-C", RAW], capture_output=True)
        os.remove(tmp)
        STATE["router"] = "ok"
        STATE["last_fetch_ok"] = time.time()
        read_arp()
    except Exception as e:
        STATE["router"] = f"login failed ({e})"[:200]
        log(f"router: {e}")
    process_new_files()
    prune_raw()


def read_arp():
    p = RAW + "/arp.txt"
    if not os.path.exists(p):
        return
    with DBLOCK, db() as c:
        for line in open(p):
            m = re.match(r"^(\d+\.\d+\.\d+\.\d+) .*lladdr ([0-9a-f:]{17})", line)
            if m and m.group(1).startswith("192.168."):
                c.execute("UPDATE devices SET ip=? WHERE mac=?", (m.group(1), m.group(2)))


# ---------------------------------------------------------------- reading the recordings
FIELDS = ["frame.time_epoch", "eth.src", "eth.dst", "ip.src", "ip.dst", "tcp.srcport", "tcp.dstport", "udp.srcport",
          "udp.dstport", "frame.len", "tcp.flags.syn", "tcp.flags.ack", "dns.qry.name", "dns.flags.response", "dns.a",
          "tls.handshake.extensions_server_name", "http.host", "http.request.method", "http.request.uri",
          "http.response.code", "http.file_data", "mqtt.topic", "mqtt.msg", "data.data", "tls.record.content_type"]


def private(ip):
    return ip.startswith(("192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.", "127."))


def printable(raw):
    if not raw:
        return ""
    try:
        b = bytes.fromhex(raw.replace(":", ""))
    except ValueError:
        return raw[:600]
    if not b:
        return ""
    good = sum(1 for x in b if 32 <= x < 127 or x in (9, 10, 13))
    return b.decode("latin1")[:600] if good / len(b) > 0.85 else ""


def process_file(path):
    cmd = ["tshark", "-r", path, "-T", "fields", "-E", "separator=\t", "-E", "occurrence=f", "-E", "aggregator=,"]
    for f in FIELDS:
        cmd += ["-e", f]
    # dns.a needs every answer, not only the first
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=1800)
    names, pk, flows, readable, seen = {}, collections.defaultdict(list), {}, {}, {}
    n = 0
    for line in p.stdout.splitlines():
        v = (line.split("\t") + [""] * len(FIELDS))[:len(FIELDS)]
        (t, esrc, edst, src, dst, tsp, tdp, usp, udp_, flen, syn, ack, q, resp, ans, sni, host, meth, uri, code, body,
         topic, mmsg, data, ctype) = v
        if not src or not dst:
            continue
        n += 1
        t = float(t or 0)
        if q:   # a name look-up (to the router or outside): which names a device asks for
            if resp in ("0", "False", "") and private(src) and src != HOME:
                readable_add(readable, esrc.lower(), dst, "udp", 53, "looks up", q, t, q)
                seen.setdefault(esrc.lower(), src)
            continue
        if private(src) and not private(dst):
            mac, dev_ip, rip, up = esrc.lower(), src, dst, True
            port = int(tdp or udp_ or 0)
        elif private(dst) and not private(src):
            mac, dev_ip, rip, up = edst.lower(), dst, src, False
            port = int(tsp or usp or 0)
        else:
            continue
        if dev_ip == HOME:
            continue
        proto = "tcp" if (tsp or tdp) else "udp"
        seen[mac] = dev_ip
        if sni:
            names[rip] = sni
        if host and up:
            names.setdefault(rip, host)
        locked = 1 if port in LOCKED_PORTS or ctype else 0
        size = int(flen or 0)
        key = (mac, rip, proto, port)
        f = flows.setdefault(key, [0, 0, 0, 0, t, t, locked])
        if up:
            f[0] += 1; f[2] += size
        else:
            f[1] += 1; f[3] += size
        f[4] = min(f[4], t); f[5] = max(f[5], t); f[6] = max(f[6], locked)
        pk[key].append((t, size, up))
        # readable (not locked) messages, kept word for word
        if meth and up:
            readable_add(readable, mac, rip, proto, port, "web request", f"{meth} {host}{(uri or '')[:80]}", t,
                         f"{meth} http://{host}{uri}\n{printable(body) or body[:600]}")
        elif code and not up:
            readable_add(readable, mac, rip, proto, port, "web answer", f"{code} from {names.get(rip, rip)}", t,
                         f"{code}\n{printable(body) or body[:600]}")
        elif topic:
            readable_add(readable, mac, rip, proto, port, "mqtt " + ("sent" if up else "received"), topic, t,
                         f"{topic}\n{printable(mmsg) or mmsg[:600]}")
        elif data and port not in LOCKED_PORTS:
            txt = printable(data)
            if txt.strip():
                readable_add(readable, mac, rip, proto, port, "plain " + ("sent" if up else "received"),
                             f"{proto}/{port} {txt[:40]}", t, txt)
    # DNS answers: tshark gives the first only with occurrence=f, so read them again in full
    q = subprocess.run(["tshark", "-r", path, "-Y", "dns.flags.response==1 && dns.a", "-T", "fields", "-E", "separator=\t",
                        "-E", "occurrence=a", "-E", "aggregator=,", "-e", "dns.qry.name", "-e", "dns.a"],
                       capture_output=True, text=True, errors="replace", timeout=900)
    for line in q.stdout.splitlines():
        a = line.split("\t")
        if len(a) == 2 and a[0]:
            for ip in a[1].split(","):
                names.setdefault(ip, a[0].split(",")[0])
    bursts = []
    for (mac, rip, proto, port), lst in pk.items():
        lst.sort()
        cur = None
        for t, size, up in lst:
            if cur and t - cur[1] <= BURST_GAP:
                cur[1] = t; cur[2] += 1
                if up: cur[3] += size
                else: cur[4] += size
            else:
                if cur: bursts.append((mac, rip, proto, port, *cur))
                cur = [t, t, 1, size if up else 0, 0 if up else size, "device" if up else "cloud"]
        if cur: bursts.append((mac, rip, proto, port, *cur))
    with DBLOCK, db() as c:
        for ip, nm in names.items():
            c.execute("INSERT INTO remotes VALUES(?,?,?) ON CONFLICT(ip) DO UPDATE SET name=excluded.name, t=excluded.t",
                      (ip, nm, time.time()))
        for mac, ip in seen.items():
            c.execute("INSERT INTO devices(mac, ip, first_seen, last_seen) VALUES(?,?,?,?) ON CONFLICT(mac) DO UPDATE SET "
                      "ip=excluded.ip, last_seen=excluded.last_seen", (mac, ip, time.time(), time.time()))
        for (mac, rip, proto, port), f in flows.items():
            day = datetime.fromtimestamp(f[4], UK).strftime("%Y-%m-%d")
            c.execute("""INSERT INTO flows VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(mac, rip, proto, port, day) DO UPDATE SET
                pk_up=pk_up+excluded.pk_up, pk_down=pk_down+excluded.pk_down, b_up=b_up+excluded.b_up, b_down=b_down+excluded.b_down,
                first=min(first, excluded.first), last=max(last, excluded.last), locked=max(locked, excluded.locked)""",
                      (mac, rip, proto, port, day, *f))
            c.execute("UPDATE devices SET last_seen=max(coalesce(last_seen,0), ?) WHERE mac=?", (f[5], mac))
        c.executemany("INSERT INTO bursts VALUES(?,?,?,?,?,?,?,?,?,?)", bursts)
        for (mac, kind, key), r in readable.items():
            c.execute("""INSERT INTO readable VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(mac, kind, key) DO UPDATE SET
                count=count+excluded.count, last=excluded.last, example=excluded.example""",
                      (mac, r["rip"], r["proto"], r["port"], kind, key, r["count"], r["first"], r["last"], r["example"]))
        c.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (os.path.basename(path), time.time(), n))
    return n


def readable_add(store, mac, rip, proto, port, kind, key, t, example):
    r = store.setdefault((mac, kind, key[:200]), {"rip": rip, "proto": proto, "port": port, "count": 0, "first": t, "last": t,
                                                  "example": ""})
    r["count"] += 1
    r["last"] = max(r["last"], t)
    r["example"] = example[:1500]


def process_new_files():
    with DBLOCK, db() as c:
        done = {r[0] for r in c.execute("SELECT name FROM files")}
    for path in sorted(glob.glob(RAW + "/*.pcap")):
        if os.path.basename(path) in done:
            continue
        try:
            n = process_file(path)
            STATE["files_read"] += 1
            log(f"read {os.path.basename(path)}: {n} packets")
        except Exception as e:
            STATE["last_error"] = f"reading {os.path.basename(path)}: {e}"[:200]
            log(STATE["last_error"])


def prune_raw():
    files = sorted(glob.glob(RAW + "/*.pcap"), key=os.path.getmtime)
    cut = time.time() - RAW_KEEP_DAYS * 86400
    total = sum(os.path.getsize(f) for f in files)
    for f in files:
        if os.path.getmtime(f) < cut or total > RAW_MAX_MB * 1e6:
            total -= os.path.getsize(f)
            os.remove(f)


# ---------------------------------------------------------------- Home Assistant (read only)
HA = {"entity_device": {}, "devices": {}, "mac_device": {}}


def ha_ws_call(ws, msg_id, payload):
    payload["id"] = msg_id
    ws.send(json.dumps(payload))
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == msg_id and r.get("type") == "result":
            return r.get("result")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def refresh_registry(ws, base_id):
    devs = ha_ws_call(ws, base_id, {"type": "config/device_registry/list"}) or []
    ents = ha_ws_call(ws, base_id + 1, {"type": "config/entity_registry/list"}) or []
    HA["devices"] = {d["id"]: (d.get("name_by_user") or d.get("name") or "") for d in devs}
    HA["entity_device"] = {e["entity_id"]: e.get("device_id") for e in ents if e.get("device_id")}
    macs = {}
    for d in devs:
        for kind, val in d.get("connections") or []:
            if kind == "mac":
                macs[val.lower()] = d["id"]
    HA["mac_device"] = macs
    link_devices()


def link_devices():
    """Which Home Assistant device is which network device: its own MAC first, then a hand-made link, then the same name."""
    hand = json.load(open(LINKS_FILE)) if os.path.exists(LINKS_FILE) else {}
    by_name = {norm(n): i for i, n in HA["devices"].items() if n}
    with DBLOCK, db() as c:
        for mac, name in c.execute("SELECT mac, name FROM devices").fetchall():
            dev = hand.get(mac) or HA["mac_device"].get(mac) or by_name.get(norm(name))
            if not dev and name:
                # router names look like "Lamp - Bedroom - Govee"; HA names often drop the maker
                short = norm(" - ".join(name.split(" - ")[:2]))
                dev = by_name.get(short)
            c.execute("UPDATE devices SET ha_device=? WHERE mac=?", (dev, mac))


def ha_watch():
    import websocket
    while True:
        try:
            ws = websocket.create_connection("ws://supervisor/core/websocket", timeout=60)
            ws.recv()
            ws.send(json.dumps({"type": "auth", "access_token": env("SUPERVISOR_TOKEN")}))
            ans = json.loads(ws.recv())
            if ans.get("type") != "auth_ok":
                tok = env("SUPERVISOR_TOKEN")
                raise RuntimeError(f"Home Assistant sign-in refused ({ans.get('type')} {ans.get('message', '')}; token {'present' if tok else 'missing'})")
            refresh_registry(ws, 1)
            ws.send(json.dumps({"id": 10, "type": "subscribe_events", "event_type": "state_changed"}))
            STATE["ha_link"] = "connected"
            ws.settimeout(3600)
            batch, last_reg, last_flush = [], time.time(), time.time()
            with DBLOCK, db() as c:
                linked = {r[0] for r in c.execute("SELECT ha_device FROM devices WHERE ha_device IS NOT NULL")}
            while True:
                m = json.loads(ws.recv())
                if m.get("type") == "event":
                    d = m["event"]["data"]
                    dev = HA["entity_device"].get(d.get("entity_id"))
                    if dev in linked:
                        old = (d.get("old_state") or {}).get("state")
                        new = (d.get("new_state") or {}).get("state")
                        if old != new:
                            t = datetime.fromisoformat(m["event"]["time_fired"]).timestamp()
                            batch.append((t, d["entity_id"], dev, old, new))
                if len(batch) >= 50 or (batch and time.time() - last_flush > 60):
                    with DBLOCK, db() as c:
                        c.executemany("INSERT INTO ha_events VALUES(?,?,?,?,?)", batch)
                    batch, last_flush = [], time.time()
                if time.time() - last_reg > 3600:
                    break   # reconnect hourly so new devices and names are picked up
        except Exception as e:
            STATE["ha_link"] = f"not connected ({e})"[:120]
            log(f"home assistant: {e}")
            time.sleep(30)
        try:
            ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------- router names (UniFi, read only)
def unifi_names():
    if not OPTS.get("unifi_password"):
        return
    try:
        ctx = ssl._create_unverified_context()
        op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        r = op.open(urllib.request.Request(f"https://{ROUTER}/api/auth/login", data=json.dumps(
            {"username": OPTS.get("unifi_user", "homeassistant"), "password": OPTS["unifi_password"]}).encode(),
            headers={"Content-Type": "application/json"}), timeout=15)
        tok = r.headers.get("x-csrf-token") or ""
        got = {}
        for path in ("rest/user", "stat/sta"):
            req = urllib.request.Request(f"https://{ROUTER}/proxy/network/api/s/default/{path}",
                                         headers={"x-csrf-token": tok})
            for cl in json.load(op.open(req, timeout=20)).get("data", []):
                nm = cl.get("name") or cl.get("hostname") or cl.get("oui")
                if cl.get("mac") and nm:
                    old = got.get(cl["mac"].lower())
                    got[cl["mac"].lower()] = (old[0] if old else nm, cl.get("ip") or cl.get("fixed_ip") or (old[1] if old else None))
        with DBLOCK, db() as c:
            for mac, (nm, ip) in got.items():
                c.execute("INSERT INTO devices(mac, ip, name) VALUES(?,?,?) ON CONFLICT(mac) DO UPDATE SET name=excluded.name, "
                          "ip=coalesce(excluded.ip, ip)", (mac, ip, nm))
        log(f"router names: {len(got)}")
    except Exception as e:
        log(f"router names not read: {e}")


# ---------------------------------------------------------------- learning
def change_kind(old, new):
    if new in ("unavailable", "unknown") or old in ("unavailable", "unknown"):
        return f"{old} → {new}"
    try:
        float(old); float(new)
        return "reading changed"
    except (TypeError, ValueError):
        return f"{old} → {new}" if len(str(old)) < 20 and len(str(new)) < 20 else "changed"


def learn():
    now = time.time()
    with DBLOCK, db() as c:
        c.execute("DELETE FROM bursts WHERE t0 < ?", (now - BURSTS_KEEP_DAYS * 86400,))
        c.execute("DELETE FROM ha_events WHERE t < ?", (now - EVENTS_KEEP_DAYS * 86400,))
        devices = c.execute("SELECT mac, ip, name, ha_device, first_seen, last_seen FROM devices WHERE last_seen IS NOT NULL").fetchall()
        rnames = dict(c.execute("SELECT ip, name FROM remotes").fetchall())
    out = {}
    for mac, ip, name, ha_dev, first, last in devices:
        with DBLOCK, db() as c:
            places = c.execute("""SELECT rip, proto, port, sum(pk_up), sum(pk_down), sum(b_up), sum(b_down), max(last), max(locked),
                count(DISTINCT day) FROM flows WHERE mac=? GROUP BY rip, proto, port ORDER BY sum(b_up)+sum(b_down) DESC""", (mac,)).fetchall()
            bursts = c.execute("SELECT rip, proto, port, t0, t1, n, b_up, b_down, starter FROM bursts WHERE mac=? AND t0>? ORDER BY t0",
                               (mac, now - 2 * 86400)).fetchall()
            events = c.execute("SELECT t, entity_id, old, new FROM ha_events WHERE device_id=? AND t>?",
                               (ha_dev, now - EVENTS_KEEP_DAYS * 86400)).fetchall() if ha_dev else []
            allb = c.execute("SELECT t0, rip, port, starter FROM bursts WHERE mac=? AND t0>?",
                             (mac, now - EVENTS_KEEP_DAYS * 86400)).fetchall() if events else []
            readable = c.execute("SELECT kind, key, count, last, example, rip, port FROM readable WHERE mac=? ORDER BY last DESC LIMIT 40",
                                 (mac,)).fetchall()
        # where it talks to (merged by site name)
        sites = {}
        for rip, proto, port, pu, pd, bu, bd, lt, lk, days in places:
            nm = rnames.get(rip) or rip
            s = sites.setdefault((nm, proto, port), {"site": nm, "port": f"{proto}/{port}", "locked": bool(lk), "sent": 0,
                                                    "received": 0, "last": 0, "days": 0, "addresses": 0})
            s["sent"] += bu or 0; s["received"] += bd or 0; s["last"] = max(s["last"], lt or 0)
            s["days"] = max(s["days"], days); s["addresses"] += 1
        # check-in patterns
        groups = collections.defaultdict(list)
        for rip, proto, port, t0, t1, n, bu, bd, st in bursts:
            groups[(rnames.get(rip) or rip, f"{proto}/{port}")].append((t0, n, (bu or 0) + (bd or 0)))
        patterns = []
        for (site, port), lst in groups.items():
            if len(lst) < 8:
                continue
            gaps = [b[0] - a[0] for a, b in zip(lst, lst[1:]) if b[0] - a[0] > 1]
            if len(gaps) < 6:
                continue
            med = statistics.median(gaps)
            close = sum(1 for g in gaps if abs(g - med) <= max(3, med * 0.2)) / len(gaps)
            size = statistics.median(x[2] for x in lst)
            if close >= 0.6:
                patterns.append({"site": site, "port": port, "every_s": round(med), "size": round(size), "regular": round(close * 100),
                                 "text": f"Checks in with {site} about every {nice_secs(med)} (about {nice_bytes(size)} each time)"})
        # links to Home Assistant changes
        links = collections.defaultdict(lambda: collections.Counter())
        delays = collections.defaultdict(list)
        totals = collections.Counter()
        times = sorted(allb)
        tlist = [b[0] for b in times]
        for t, ent, old, new in events:
            kind = (ent, change_kind(old, new))
            totals[kind] += 1
            i = bisect.bisect_left(tlist, t - LINK_BEFORE)
            hit = set()
            while i < len(times) and times[i][0] <= t + LINK_AFTER:
                h = (rnames.get(times[i][1]) or times[i][1], times[i][2], times[i][3])
                if h not in hit:
                    delays[(kind, h)].append(t - times[i][0])
                hit.add(h)
                i += 1
            for h in hit:
                links[kind][h] += 1
        linked = []
        for kind, cnt in links.items():
            for (site, port, starter), k in cnt.most_common(2):
                tot = totals[kind]
                if tot >= 3 and k / tot >= 0.6:
                    who = "the cloud sends first" if starter == "cloud" else "the device sends first"
                    d = statistics.median(delays[(kind, (site, port, starter))] or [0])
                    when = (f"the change shows {abs(d):.1f} s after the message" if d >= 0
                            else f"the message comes {abs(d):.1f} s after the change")
                    linked.append({"entity": kind[0], "change": kind[1], "site": site, "port": port, "hits": k, "total": tot,
                                   "starter": starter, "delay_s": round(d, 1),
                                   "text": f"{kind[0]} {kind[1]}: talks to {site} {k} of {tot} times ({who}; {when})"})
        out[mac] = {"mac": mac, "ip": ip, "name": name or ip or mac, "ha_device": HA["devices"].get(ha_dev) if ha_dev else None,
                    "first_seen": first, "last_seen": last, "sites": sorted(sites.values(), key=lambda s: -(s["sent"] + s["received"])),
                    "patterns": sorted(patterns, key=lambda p: p["every_s"]), "links": linked,
                    "events_seen": len(events),
                    "readable": [{"kind": k, "key": key, "count": n, "last": lt, "example": ex, "site": rnames.get(rip) or rip,
                                  "port": port} for k, key, n, lt, ex, rip, port in readable]}
    with DBLOCK, db() as c:
        for mac, d in out.items():
            c.execute("INSERT OR REPLACE INTO learned VALUES(?,?,?)", (mac, json.dumps(d), now))
    tmp = SUMMARY + ".tmp"
    json.dump({"made": now_uk().isoformat(), "state": STATE, "devices": out}, open(tmp, "w"), indent=1, default=str)
    os.replace(tmp, SUMMARY)
    STATE["last_learn"] = now
    log(f"learned: {len(out)} devices")


def nice_secs(s):
    s = round(s)
    if s < 120:
        return f"{s} seconds"
    if s < 7200:
        return f"{round(s / 60)} minutes"
    return f"{round(s / 3600, 1)} hours"


def nice_bytes(b):
    b = int(b or 0)
    if b < 1024:
        return f"{b} bytes"
    if b < 1024 ** 2:
        return f"{b / 1024:.1f} KB"
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f} MB"
    return f"{b / 1024 ** 3:.2f} GB"


# ---------------------------------------------------------------- the page
CSS = """
*{box-sizing:border-box}
body{margin:0;padding:16px;background:#000;color:#9c9d9e;font:16px/1.45 Roboto,Arial,sans-serif}
h1{margin:0 0 4px;font-size:22px;font-weight:600;color:#9c9d9e}
.top{margin:0 0 16px;color:#7d7e80;font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px;align-items:stretch}
details{background:#111;border:1px solid #222;border-radius:12px;height:100%}
summary{height:100%}
details[open]{grid-column:1/-1}
summary{list-style:none;cursor:pointer;padding:16px;border-radius:12px;outline:none}
summary::-webkit-details-marker{display:none}
summary:focus-visible,summary:hover{box-shadow:0 0 0 1px #46bb68}
.name{font-weight:600;font-size:17px;margin:0 0 8px}
.line{font-size:14px;margin:0 0 4px}
.ok{color:#46bb68}
.dim{color:#6f7072}
.body{padding:0 16px 16px}
.sec{font-weight:600;margin:16px 0 8px}
.row{font-size:14px;padding:8px 0;border-top:1px solid #1c1c1c}
pre{white-space:pre-wrap;word-break:break-all;background:#0a0a0a;border:1px solid #1c1c1c;border-radius:8px;padding:8px;margin:8px 0 0;
    font-size:13px;max-height:240px;overflow:auto;color:#9c9d9e}
"""


def page():
    with DBLOCK, db() as c:
        rows = [json.loads(r[0]) for r in c.execute("SELECT data FROM learned")]
    rows.sort(key=lambda d: ((d["ha_device"] if re.match(r"^[\d.]+$", d["name"] or "") else d["name"]) or "").lower())
    e = html.escape
    boxes = []
    for d in rows:
        if not d["sites"]:
            continue
        lookups = [r for r in d["readable"] if r["kind"] == "looks up"]
        readable_list = [r for r in d["readable"] if r["kind"] != "looks up"]
        readable_n = len(readable_list)
        lines = [f'<div class="line">Talks to {len(d["sites"])} place{"s" if len(d["sites"]) != 1 else ""} · last {uk(d["last_seen"])} UK</div>']
        unlocked = [s for s in d["sites"] if not s["locked"]]
        if readable_n:
            lines.append(f'<div class="line ok">Readable messages: {readable_n} kind{"s" if readable_n != 1 else ""}</div>')
        elif unlocked:
            lines.append('<div class="line">Some messages not locked, nothing readable yet</div>')
        else:
            lines.append('<div class="line dim">All messages locked</div>')
        if d["patterns"]:
            lines.append(f'<div class="line">{e(d["patterns"][0]["text"])}</div>')
        if d["links"]:
            lines.append(f'<div class="line ok">Linked to Home Assistant: {len(d["links"])} change{"s" if len(d["links"]) != 1 else ""}</div>')
        elif d["ha_device"]:
            lines.append(f'<div class="line dim">In Home Assistant as {e(d["ha_device"])}; no links learned yet</div>')
        else:
            lines.append('<div class="line dim">Not matched to a Home Assistant device yet</div>')
        body = ['<div class="sec">Where it talks to</div>']
        for s in d["sites"][:30]:
            body.append(f'<div class="row">{e(s["site"])} · {e(s["port"])} · {"locked" if s["locked"] else "<span class=ok>not locked</span>"} · '
                        f'sent {nice_bytes(s["sent"])}, received {nice_bytes(s["received"])} · seen on {s["days"]} day{"s" if s["days"] != 1 else ""}'
                        f' · last {uk(s["last"])}</div>')
        if d["patterns"]:
            body.append('<div class="sec">Regular check-ins</div>')
            body += [f'<div class="row">{e(p["text"])} · {p["regular"]}% on time</div>' for p in d["patterns"]]
        body.append('<div class="sec">What its messages are for (learned from Home Assistant)</div>')
        if d["links"]:
            body += [f'<div class="row">{e(x["text"])}</div>' for x in d["links"]]
        else:
            body.append(f'<div class="row dim">Nothing yet ({d["events_seen"]} Home Assistant changes seen so far)</div>')
        if lookups:
            body.append('<div class="sec">Names it looks up</div>')
            body += [f'<div class="row">{e(r["key"])} · {r["count"]} times · last {uk(r["last"])}</div>' for r in lookups[:20]]
        if readable_list:
            body.append('<div class="sec">Readable messages (word for word, newest first)</div>')
            for r in readable_list[:20]:
                body.append(f'<div class="row">{e(r["kind"])} · {e(r["site"])} port {r["port"]} · {r["count"]} times · last {uk(r["last"])}'
                            f'<pre>{e(r["example"])}</pre></div>')
        title = d["name"] if not re.match(r"^[\d.]+$|^[0-9a-f:]{17}$", d["name"] or "") else (d["ha_device"] or d["name"])
        boxes.append(f'<details><summary><div class="name">{e(title)}</div>{"".join(lines)}</summary>'
                     f'<div class="body">{"".join(body)}</div></details>')
    top = (f'Listening since {uk(STATE["started"])} UK · router: {e(STATE["router"])} · recording: {e(STATE["capture"])} · '
           f'last checked {uk(STATE["last_fetch_ok"])} UK · last learned {uk(STATE["last_learn"])} UK · '
           f'Home Assistant: {e(STATE["ha_link"])} · {len(boxes)} devices')
    empty = '<div class="line">Nothing learned yet. The first results show about 30 minutes after it starts.</div>' if not boxes else ""
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Device Listener</title><style>{CSS}</style></head><body><h1>Device Listener</h1><div class="top">{top}</div>'
            f'{empty}<div class="grid">{"".join(boxes)}</div></body></html>')


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] not in ALLOWED_IPS:
            self.send_error(403)
            return
        if self.path.rstrip("/").endswith("summary.json"):
            body, kind = open(SUMMARY, "rb").read() if os.path.exists(SUMMARY) else b"{}", "application/json"
        else:
            body, kind = page().encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


# ---------------------------------------------------------------- main
def main():
    os.makedirs(RAW, exist_ok=True)
    setup_db()
    threading.Thread(target=lambda: ThreadingHTTPServer(("0.0.0.0", 8099), Page).serve_forever(), daemon=True).start()
    log(f"started; light (connection starts only): {len(LIGHT)} addresses")
    unifi_names()
    threading.Thread(target=ha_watch, daemon=True).start()
    last_names, last_learn = time.time(), 0
    while True:
        t0 = time.time()
        fetch_round()
        if time.time() - last_names > 6 * 3600:
            unifi_names(); last_names = time.time()
        if time.time() - last_learn > LEARN_EVERY:
            try:
                link_devices()
                learn()
            except Exception as e:
                STATE["last_error"] = f"learning: {e}"[:200]
                log(STATE["last_error"])
            last_learn = time.time()
        time.sleep(max(10, FETCH_EVERY - (time.time() - t0)))


if __name__ == "__main__":
    main()
