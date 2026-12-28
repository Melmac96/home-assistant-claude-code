/*
 * my122 (Michael 2026-11-15, REPLACES the 95% hold below): 75% is only a WARNING, never a stop. Alf Ai still moves a chat between the
 * paid accounts by itself, but always to the one that keeps all saved accounts as equal as possible (5-hour AND 7-day left, and when each
 * resets). When EVERY account is at 75% or more it never moves or holds: it shows a red warning (cycle_warn) with all the figures
 * and a recommendation of which account to go over 75% on. No carry on / stop any more.
 * my90 (Michael 2026-11-13): all saved Claude Pro accounts (four since 2026-11-21) take turns by themselves.
 *  - The account whose 5-HOUR allowance resets soonest is used first (an account with no 5 hours running counts last).
 *  - my95 (Michael 2026-11-13): a reply is never stopped part-way just to move. Before each reply Alf Ai checks whether
 *    the account would go past 95% during it (estimate = the most any of the last 5 replies used, at least 3%);
 *    if so the reply starts on the next soonest account instead. 95% is only the safety net while a reply runs.
 *  - If no account has room for the next reply, Alf Ai STOPS and tells him; he picks Carry on or Wait.
 *  - Carry on lets the others go up to their limit, but the MAIN account never goes past 95% of its 5 hours.
 *  - Only the 5-hour allowance counts for this (his Q3 B); the weekly one is shown and forecast, not used to skip.
 *  - A pick in the Accounts menu is used first while it is under its limit.
 * Also keeps a small per-account usage history (/data/haai-usage-history.jsonl) for the weekly forecast
 * on the Accounts page ("at your current rate ... by Thursday at 5pm").
 * This file only decides; accounts.js and run-query.js act on it.
 */
import { appendFileSync, readFileSync, renameSync, statSync, writeFileSync } from 'fs';
import path from 'path';
import { DATA_DIR } from './config.js';
import { log } from './log.js';
import { getSleep } from './sleep-state.js';   // my188

export const WARN_AT = 75;   // my122: the warning level (was a 95% hold)
export const SWITCH_AT = WARN_AT;
export const MAIN_CAP = 50;   // my188 (Michael 5 Dec 2026): Main never past 50% of its 7 days (was 75%)
export const BALANCE_GAP = 25;   // cache-opt phase 2 (Michael 2026-11-20, was 10): a chat only moves for balance when another account is this many points less used (a move = cold cache)
export const BIG_CHAT_TOKENS = 45000;   // cache-opt phase 2: above this a chat never hops accounts before a reply (re-reading it on a cold cache costs too much)
export const HARD_STOP_AT = 95;
const MAIN_DEFAULT = 'thereades@gmail.com';
const STATE = path.join(DATA_DIR, 'haai-cycle.json');
const QUOTA = path.join(DATA_DIR, 'haai-quota.json');
const HIST = path.join(DATA_DIR, 'haai-usage-history.jsonl');
const readJson = (p) => { try { return JSON.parse(readFileSync(p, 'utf8')); } catch { return null; } };
const saveJson = (p, v) => { writeFileSync(p + '.tmp', JSON.stringify(v)); renameSync(p + '.tmp', p); };
const lc = (e) => String(e || '').toLowerCase();
/** my99: Claude always sends usage as a fraction (0.86 = 86%, 1.04 = 104%). The old "<= 1 ? x100 : as is" read 104% as 1.04%. */
export const pctOf = (u) => Number(u) * 100;
export const STALE_MS = 10 * 60 * 1000;   // my99: a figure older than this is never trusted for a move
export const MOVE_COST_DEFAULT = 20;      // my99: moving a long chat re-reads it all on the new account (86% -> 104% on 14 Nov)

// ── state: { carryOn, manual: {email, at}, stopped: {at, text}, costs: [% of 5 hours per reply] } ─────────────
export const cycleState = () => readJson(STATE) || {};
function setState(patch) {
  const s = { ...cycleState(), ...patch };
  try { saveJson(STATE, s); } catch (e) { log('WARN', `my90: state save failed: ${e?.message || e}`); }
  return s;
}
// ── my102 (Michael 2026-11-15): REST an account for a length of time. { "<email>": untilEpochMs } in /data/haai-rest.json.
// A rested account is never picked for a new reply (a reply already running finishes first). It ends by itself at the time; no setting beats it.
const REST = path.join(DATA_DIR, 'haai-rest.json');
export function restedMap() {
  const m = readJson(REST) || {}, now = Date.now(), out = {};
  for (const [e, t] of Object.entries(m)) if (Number(t) > now) out[lc(e)] = Number(t);
  return out;
}
export const isRested = (email) => !!restedMap()[lc(email)];
// Hold buttons (Michael 23 Nov 2026, Q2 A): a hold from the Accounts page lasts until he taps it off.
export const HOLD_FOREVER = 8.64e15;
export function setRest(email, untilMs) {
  const m = restedMap();
  if (untilMs) m[lc(email)] = untilMs; else delete m[lc(email)];
  saveJson(REST, m);
  log('INFO', `my102: ${email} ${untilMs ? 'rested until ' + new Date(untilMs).toISOString() : 'rest cleared'}`);
  return m;
}
/** my188: asleep = Sleep as Android on (his rule: he only sleeps in bed with it on). Unknown = awake (then he is asked). */
export const asleepNow = () => getSleep()?.state === 'on';
/** my188: the words when the other 4 are out (and Main can't or mustn't be used). */
export function outText(saved, onMain = false) {
  const why = onMain ? 'Main has reached 50%, its most, and your other Claude accounts have run out' : 'Your other Claude accounts have run out and Main is at 50% or on hold';   // my210
  return `${why}, so I stopped. ${backText(saved)} ${asleepNow() ? 'I\'ll wait for it.' : 'Send your message again when that account is back.'}`;
}
export const mainEmail = () => lc(readJson('/data/haai-prefs.json')?.mainAccount || MAIN_DEFAULT);
export const isMain = (email) => lc(email) === mainEmail();
// ── my143 (Michael 2026-11-23): per-account limits and the 4th account's turn ─────────────────────────────
// Main: never past 75% of its 5 hours OR its 7 days (he uses it in the Claude app on his phone too), used last.
// 4th (readerufus, week resets Tuesday 22:00 UK): NEVER used from its weekly reset until 1 minute after the later of the
// 2nd and 3rd accounts' weekly resets (Sunday afternoon); from then until 1 minute before its own reset it is used all the
// time it has room, and a chat goes straight back to it as soon as its 5 hours reset. The others may go up to 95%.
// Otherwise "use it before it resets": the account whose week resets soonest comes first.
const FOURTH_DEFAULT = 'readerufus@gmail.com';
export const fourthEmail = () => lc(readJson('/data/haai-prefs.json')?.fourthAccount || FOURTH_DEFAULT);
const WEEK_MS = 7 * 86400000;
/** my143: the highest 5-hour and 7-day % an account may reach. */
export const MAIN_CAP5 = 50;   // my188 (Michael 5 Dec 2026): Main never past 50% of its 5 hours either (was 90%, my172)
export const LAST_BIT_AT = 100;   // my188: when all 4 others are at 95%, each may use its last 5% just to finish what is running
export const capFor = (email, which = 'week') => (isMain(email) ? (which === 'five' ? MAIN_CAP5 : MAIN_CAP) : HARD_STOP_AT);
/** my143: the next weekly reset (ms), rolled on by whole weeks when the saved one has passed; null when unknown. */
function nextWeekReset(email, q) {
  let t = (q[lc(email)]?.seven_day?.resetsAt || 0) * 1000;
  if (!t) return null;
  while (t <= Date.now()) t += WEEK_MS;
  return t;
}
/** my143: the 4th account's turn { open, close, on } (ms), or null when its weekly reset time is not known yet. */
export function fourthWindow(saved, q = readJson(QUOTA) || {}) {
  const e4 = fourthEmail(), reset = nextWeekReset(e4, q);
  if (!reset) return null;
  const start = reset - WEEK_MS;
  let open = start;
  for (const a of saved || []) {
    const e = lc(a.email);
    if (e === e4 || isMain(e) || e === 'rufusreade1969@gmail.com') continue;   // 5th (23 Nov): the 4th's turn still opens after the 2nd and 3rd only
    let t = nextWeekReset(e, q);
    if (!t) continue;
    while (t >= reset) t -= WEEK_MS;
    while (t < start) t += WEEK_MS;
    open = Math.max(open, t);
  }
  open += 60000;
  const close = reset - 60000, now = Date.now();
  return { open, close, on: now >= open && now < close };
}

/** 5-hour figures for an account: { used, resetsAt } (used 0 and resetsAt null once the 5 hours have run out). */
export function five(email, q = readJson(QUOTA) || {}) {
  const w = q[lc(email)]?.five_hour;
  if (!w || w.used == null) return { used: null, resetsAt: null };
  if (w.resetsAt && w.resetsAt * 1000 <= Date.now()) return { used: 0, resetsAt: null };
  return { used: Number(w.used), resetsAt: w.resetsAt || null };
}

/** my122: 7-day figures for an account: { used, resetsAt } (0 once the week has reset). */
export function week(email, q = readJson(QUOTA) || {}) {
  const w = q[lc(email)]?.seven_day;
  if (!w || w.used == null) return { used: null, resetsAt: null };
  if (w.resetsAt && w.resetsAt * 1000 <= Date.now()) return { used: 0, resetsAt: null };
  return { used: Number(w.used), resetsAt: w.resetsAt || null };
}
/** my122: how loaded an account is (the week counts a little more than the 5 hours; no week figure = the 5 hours alone). */
export const loadOf = (f, w) => (w.used == null ? (f.used ?? 0) : 0.6 * w.used + 0.4 * (f.used ?? 0));
/** my122: is this account at the warning level (5 hours or 7 days at 75% or more)? */
export const isHit = (email, q = readJson(QUOTA) || {}) => (five(email, q).used ?? 0) >= capFor(email, 'five') || (week(email, q).used ?? 0) >= capFor(email);   // my143: own limit; my172 5 hours and 7 days each their own

/** my95: how much of the 5 hours the next reply may use: the most of the last 5 replies, at least 3%, at most 20%. */
export function nextReplyCost(st = cycleState()) {
  const c = (st.costs || []).slice(-5);
  return Math.min(20, Math.max(3, ...c));
}
/** my95: a reply finished; remember how much of the 5 hours it used. my99: a reply that was the first one after a move counts separately. */
export function recordReplyCost(pct, moved = false) {
  if (!(pct >= 0) || pct > 60) return;
  const st = cycleState();
  const v = Math.round(pct * 10) / 10;
  if (moved) setState({ moveCosts: [...(st.moveCosts || []), v].slice(-10) });
  else setState({ costs: [...(st.costs || []), v].slice(-10) });
}
/** my99: how much the FIRST reply after moving the chat to another account may use: the most of the last 5 moves, at least 20%, at most 40%. */
export function moveCost(st = cycleState()) {
  const c = (st.moveCosts || []).slice(-5);
  return Math.min(40, Math.max(MOVE_COST_DEFAULT, ...c));
}
/** my99: is this account's saved figure recent enough to decide on? */
export function isFresh(email, q = readJson(QUOTA) || {}) {
  const r = q[lc(email)];
  return !!(r && r.at && Date.now() - r.at < STALE_MS && r.five_hour && r.five_hour.used != null);
}

/** my122: the level an account is warned at (never a stop). */
export const limitFor = () => WARN_AT;

// ── my188 (Michael 5 Dec 2026, his words): "Try & spread the use onto the 2 accounts that run out of there 7 day limit the soonest
// as we have 2 that reset on a tuesday & 2 on a sunday ... u can use the other 2 if the limit us reached on the 2 in use but go straight
// back the the other 2 when they reset." Main: "dont use the main account at all unless u have no choice", never past 50% of 5 hours or
// 7 days; it may still be the sign-in Alf Ai sits on while it waits. Every other account moves on at 95%; when all 4 are at 95% each may use
// its last 5% just to finish. All out: awake = stop and tell him which account is back next and when (he decides; picking Main on the
// Accounts page is his yes); asleep = finish a reply that is part-way on Main, then wait for a reset (run-query.js, accounts.js).
const ukWeekday = (ms) => new Date(ms).toLocaleDateString('en-GB', { timeZone: 'Europe/London', weekday: 'short' });
/** my188: the pairs (accounts whose weeks reset on the same UK weekday) and the emails of the pair whose turn it is now. */
export function pairTurn(saved, q = readJson(QUOTA) || {}) {
  const groups = {};
  for (const a of saved || []) {
    if (isMain(a.email)) continue;
    const t = nextWeekReset(a.email, q);
    if (!t) continue;
    (groups[ukWeekday(t)] = groups[ukWeekday(t)] || []).push({ e: lc(a.email), t });
  }
  // A pair's time = when its later member resets; but once one of the two has already reset this week (more than 3.5 days apart)
  // the pair is half way through resetting, so its time is the one still to come (as the old 4th-account turn did).
  let best = null;
  for (const [day, g] of Object.entries(groups)) {
    const ts = g.map((x) => x.t), lo = Math.min(...ts), hi = Math.max(...ts);
    const split = hi - lo > 3.5 * 86400000, at = split ? lo : hi;
    // my195 (Michael 6 Dec 2026, Q3 A, 'why did u switch to rf.mike when u should use the 2 that reset on tuesday'): in a split pair only the
    // member(s) that reset soon count as 'next'; the other one (a week away) waits behind the other pair like any account resetting later.
    const next = split ? g.filter((x) => x.t - lo <= 3.5 * 86400000) : g;
    if (!best || at < best.at) best = { day, at, emails: new Set(next.map((x) => x.e)) };
  }
  return best;
}
/** my193: within a pair, a week that resets more than PAIR_GAP before the other one is used first, even part-way through a chat. */
const PAIR_GAP = 6 * 3600000;
const sooner = (e1, e2) => { const q = readJson(QUOTA) || {}; const t1 = nextWeekReset(e1, q) || Infinity, t2 = nextWeekReset(e2, q) || Infinity; return t2 - t1 > PAIR_GAP; };
/** my188: 0 = in the pair whose turn it is, 1 = the other pair (or reset unknown), 2 = Main. */
export function rankOf(email, turn) {
  if (isMain(email)) return 2;
  return turn && turn.emails.has(lc(email)) ? 0 : 1;
}

/**
 * Which saved account to use, or null when none can be used. my188: Main is never chosen here unless `allowMain`
 * (a reply part-way while he sleeps) or he picked it himself on the Accounts page; it never goes past 50%.
 * The pair whose week resets soonest first (between those two a chat stays put; else the week that resets soonest),
 * then the other pair. Each up to 95%; when none is under 95% each may use its last 5% (LAST_BIT_AT) just to finish.
 * `exclude` = emails busy in other chats.
 */
export function chooseAccount(saved, exclude = new Set(), current = null, opts = {}) {
  const st = cycleState(), q = readJson(QUOTA) || {}, est = nextReplyCost(st), mv = Math.max(est, moveCost(st));
  const need = (a) => (current && lc(a.email) === lc(current) ? est : mv);
  const rested = restedMap();
  const turn = pairTurn(saved, q);
  const usable = saved.filter((a) => !exclude.has(a.email) && !rested[lc(a.email)]);
  const mainOk = (a) => (five(a.email, q).used ?? 0) < MAIN_CAP5 && (week(a.email, q).used ?? 0) < MAIN_CAP;
  // his own pick on the Accounts page comes first while it can be used (Main too: picking it is his yes)
  if (st.manual?.email) {
    const m = usable.find((a) => lc(a.email) === lc(st.manual.email));
    if (m && (isMain(m.email) ? mainOk(m) : (five(m.email, q).used ?? 0) < LAST_BIT_AT && (week(m.email, q).used ?? 0) < LAST_BIT_AT)) return m;
  }
  const pickFrom = (cap) => {
    const rows = usable.filter((a) => !isMain(a.email))
      .map((a) => ({ a, f: five(a.email, q), w: week(a.email, q), rank: rankOf(a.email, turn), reset: nextWeekReset(a.email, q) || Infinity }))
      .filter((x) => (x.f.used ?? 0) < cap && (x.w.used ?? 0) < cap);
    const roomy = rows.filter((x) => (x.f.used ?? 0) + need(x.a) < cap);
    return roomy.length ? roomy : rows;
  };
  let open = pickFrom(HARD_STOP_AT);
  if (!open.length) open = pickFrom(LAST_BIT_AT);   // all 4 at 95%: the last 5% of each, just to finish
  if (!open.length) {
    if (!opts.allowMain) return null;
    const m = usable.find((a) => isMain(a.email) && mainOk(a));
    return m || null;
  }
  open.sort((x, y) => x.rank - y.rank || x.reset - y.reset || (x.f.resetsAt || Infinity) - (y.f.resetsAt || Infinity));
  const cur = current && open.find((x) => lc(x.a.email) === lc(current));
  // my193 (Michael 5 Dec 2026, 'The 3rd account resets tomoro at 2am so why isnt that being used the most'): within the same pair a chat
  // stays put (a move = a long re-read) ONLY while its week resets within PAIR_GAP of the one that resets soonest; else it moves to that one.
  if (cur && cur.rank === open[0].rank && cur.reset - open[0].reset <= PAIR_GAP) return cur.a;
  return open[0].a;
}

const SHORT_NAME = { 'rf.mike1969@gmail.com': '2nd', 'thereades.uk@gmail.com': 'thereades.uk', 'readerufus@gmail.com': 'readerufus', 'rufusreade1969@gmail.com': 'rufusreade1969' };   // my209   // as on the Accounts page
/** my188: when the first of the other 4 accounts can be used again: { email, at (ms) }, or null when unknown. */
export function soonestBack(saved, q = readJson(QUOTA) || {}) {
  const rested = restedMap(), now = Date.now();
  let best = null;
  for (const a of saved || []) {
    if (isMain(a.email) || rested[lc(a.email)]) continue;
    const f = q[lc(a.email)]?.five_hour, w = q[lc(a.email)]?.seven_day;
    let at = now;
    if (w && Number(w.used) >= LAST_BIT_AT && w.resetsAt) at = Math.max(at, w.resetsAt * 1000);
    if (f && Number(f.used) >= LAST_BIT_AT && f.resetsAt) at = Math.max(at, f.resetsAt * 1000);
    if (!best || at < best.at) best = { email: a.email, at };
  }
  return best;
}
/** my188: the plain words for "the other 4 are out": which account is back next and when (UK time). */
export function backText(saved) {
  const b = soonestBack(saved);
  if (!b) return 'I could not tell when the next one is back.';
  const n = SHORT_NAME[lc(b.email)];
  return `The first one back is ${n ? `your ${n} account (${b.email})` : b.email}, ${b.at <= Date.now() + 60000 ? 'about now' : ukDay(b.at)} (UK time).`;
}

// ── my188: what Main was used for while he slept, told to him in the morning ─────────────────────────────
/** A usage figure for Main arrived while he was asleep: remember the first and the latest figures of the night. */
export function noteMainNight(fiveUsed, weekUsed) {
  const st = cycleState(), n = st.mainNight || {};
  const v = (x) => (x == null ? null : Math.round(Number(x)));
  setState({ mainNight: { first5: n.first5 ?? v(fiveUsed), firstW: n.firstW ?? v(weekUsed), last5: v(fiveUsed) ?? n.last5 ?? null, lastW: v(weekUsed) ?? n.lastW ?? null, since: n.since || Date.now(), at: Date.now(), jobs: n.jobs || 0 } });
}
export function countMainJob() { const n = cycleState().mainNight; if (n) setState({ mainNight: { ...n, jobs: (n.jobs || 0) + 1 } }); }
/** Take the night's Main use (and forget it). null when Main was not used. */
export function takeMainNight() {
  const n = cycleState().mainNight;
  if (!n) return null;
  setState({ mainNight: null });
  return n;
}

/**
 * cache-opt phase 2 (Michael 2026-11-20): a chat bigger than BIG_CHAT_TOKENS stays on its account for balance, unless that account has reached
 * the 95% hard stop (5 hours or 7 days). His own Accounts-menu pick (manual / pending) still wins. A refused reply still moves on (checkRun).
 */
export function holdBigChat(email, tokens, saved = null) {
  if (!email || !(tokens > BIG_CHAT_TOKENS)) return false;
  if (isRested(email)) return false;   // my141 (Michael 2026-11-23): a rested (held) account is never kept, even for a big chat
  const st = cycleState();
  if (st.manual?.email || st.pending?.email) return false;
  const q = readJson(QUOTA) || {};
  const f = five(email, q), w = week(email, q);
  if (f.used == null && w.used == null) return false;
  if ((f.used ?? 0) >= capFor(email, 'five') || (w.used ?? 0) >= capFor(email)) return false;   // my143: own limit (my172 Main: 90% 5 hours, 75% 7 days)
  if (saved) {
    const best = chooseAccount(saved, new Set(), email), turn = pairTurn(saved);   // my188: back to the pair whose turn it is, and off Main, always win
    if (best && lc(best.email) !== lc(email) && (rankOf(best.email, turn) < rankOf(email, turn) || isMain(email))) return false;
    if (best && lc(best.email) !== lc(email) && rankOf(best.email, turn) === rankOf(email, turn) && sooner(best.email, email)) return false;   // my193
    if (!best && isMain(email)) return false;
  }
  return true;
}

/** my123 (Michael 2026-11-15): he picked an account while Alf Ai was busy: the switch happens right after the current turn. { id, email, at } */
export const getPending = () => cycleState().pending || null;
export const setPending = (p) => setState({ pending: p ? { id: p.id, email: p.email, at: Date.now() } : null });

/** He picked an account in the Accounts menu. */
export const setManual = (email) => setState({ manual: email ? { email, at: Date.now() } : null });

/** my122: Carry on / Wait no longer exist (there is no stop). Kept so an old page that still sends it does nothing. */
export function setCarryOn(on) {
  log('INFO', `my122: carry on ${on ? 'ON' : 'off'} ignored (75% is a warning only)`);
  return cycleState();
}

/** Called after every usage figure: forget an old Carry on / stop and a manual pick that has reached the warning level. */
export function tidyState(saved) {
  const st = cycleState(), q = readJson(QUOTA) || {};
  const patch = {};
  if (st.carryOn || st.stopped) { patch.carryOn = false; patch.stopped = null; }
  if (st.manual?.email && isHit(st.manual.email, q)) patch.manual = null;
  if (Object.keys(patch).length) setState(patch);
}

/**
 * A usage figure arrived for the account a running chat is on. my122: a reply is NEVER stopped part-way for a percentage.
 * Only when Claude itself refused the reply (the account is full) does the chat carry on with an account that is under 75%.
 * Returns null (carry on) or { move: account }.
 */
export function checkRun(email, used, saved, busy = new Set(), rejected = false) {
  const q = readJson(QUOTA) || {};
  const mainOver = isMain(email) && ((used ?? 0) >= capFor(email, 'five') || (week(email, q).used ?? 0) >= MAIN_CAP);   // my143; my172: Main never past 90% of 5 hours or 75% of 7 days
  if (!rejected && !mainOver) return null;
  const next = chooseAccount(saved, new Set([...busy, email])) || chooseAccount(saved.filter((a) => a.email !== email), new Set([email]));
  if (next) return { move: next };
  // my188: the other 4 are out. Asleep: finish this reply on Main (under 50%). Awake: stop and tell him (he decides).
  if (!isMain(email)) {   // my210 (Michael 28 Dec 2026, his A): awake or asleep, Main carries on (up to 50%); no waiting afterwards
    const m = chooseAccount(saved.filter((a) => isMain(a.email)), new Set(busy), null, { allowMain: true });
    if (m) return { move: m };
  }
  return { stop: outText(saved, isMain(email)) };
}

/**
 * my122: when EVERY account is at 75% or more (5 hours or 7 days) this returns what the red warning shows:
 * { accounts: [{ name, email, five, fiveText, week, weekText }], recommend: index, why }, else null.
 * Nothing is ever moved because of it. Unknown figures never count as "at 75%".
 */
export function warnState(saved) {
  const q = readJson(QUOTA) || {};
  if (!saved || !saved.length) return null;
  const rows = saved.map((a, i) => ({ a, i, f: five(a.email, q), w: week(a.email, q) }));
  if (rows.some((r) => r.f.used == null && r.w.used == null)) return null;
  if (chooseAccount(saved)) return null;   // my143: an account is still usable under its own limit
  const room = (r) => Math.min(100 - (r.f.used ?? 0), 100 - (r.w.used ?? 0));
  const best = [...rows].sort((x, y) => room(y) - room(x) || (x.f.resetsAt || Infinity) - (y.f.resetsAt || Infinity))[0];
  const r0 = (n) => (n == null ? 'unknown' : `${Math.round(n)}%`);
  return {
    accounts: rows.map((r) => ({ name: `Claude Pro Account ${r.i + 1}`, email: r.a.email, five: r.f.used, week: r.w.used,
      fiveText: r.f.resetsAt ? ukDay(r.f.resetsAt * 1000) : 'no 5 hours running', weekText: r.w.resetsAt ? ukDay(r.w.resetsAt * 1000) : 'unknown' })),
    recommend: best.i,
    why: `Claude Pro Account ${best.i + 1} has the most left (5 hours ${r0(best.f.used)} used, 7 days ${r0(best.w.used)} used).`,
  };
}
/** my122: the warning, but only once every 30 minutes (so it never nags); null when there is nothing to warn about or it was shown recently. */
export function takeWarning(saved, force = false) {
  const w = warnState(saved);
  if (!w) { if (cycleState().warnedAt) setState({ warnedAt: 0 }); return null; }   // under 75% again: the next time it shows at once
  const st = cycleState();
  if (!force && st.warnedAt && Date.now() - st.warnedAt < 30 * 60 * 1000) return null;
  setState({ warnedAt: Date.now() });
  return w;
}

// ── usage history and the weekly forecast ────────────────────────────────────
const lastRec = {};
export function recordUsage(email, fiveW, weekW) {
  if (!email || (!fiveW && !weekW)) return;
  if (Date.now() - (lastRec[lc(email)] || 0) < 120000) return;   // one reading every 2 minutes per account is plenty
  lastRec[lc(email)] = Date.now();
  try {
    try { if (statSync(HIST).size > 600000) trimHistory(); } catch { /* new file */ }
    appendFileSync(HIST, JSON.stringify({ t: Date.now(), e: lc(email), f: fiveW?.used ?? null, w: weekW?.used ?? null, wr: weekW?.resetsAt ?? null }) + '\n');
  } catch { /* not important */ }
}
function trimHistory() {
  const keep = Date.now() - 9 * 86400000;
  const lines = readFileSync(HIST, 'utf8').split('\n').filter((l) => { try { return JSON.parse(l).t >= keep; } catch { return false; } });
  writeFileSync(HIST, lines.join('\n') + (lines.length ? '\n' : ''));
}
const ukDay = (ms) => {
  const d = new Date(ms);
  const day = d.toLocaleDateString('en-GB', { timeZone: 'Europe/London', weekday: 'long' });
  const h = Number(d.toLocaleString('en-GB', { timeZone: 'Europe/London', hour: 'numeric', hour12: false }));
  const m = d.toLocaleString('en-GB', { timeZone: 'Europe/London', minute: '2-digit' }).padStart(2, '0');
  const time = `${h % 12 || 12}${m !== '00' ? ':' + m : ''}${h < 12 ? 'am' : 'pm'}`;
  const today = new Date().toLocaleDateString('en-GB', { timeZone: 'Europe/London' });
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString('en-GB', { timeZone: 'Europe/London' });
  const which = d.toLocaleDateString('en-GB', { timeZone: 'Europe/London' });
  return `${which === today ? 'today' : which === tomorrow ? 'tomorrow' : day} at ${time}`;
};

/** One plain sentence per account: when this week's allowance runs out at the rate of the last 3 days. */
export function forecasts() {
  let lines = [];
  try { lines = readFileSync(HIST, 'utf8').split('\n'); } catch { return {}; }
  const by = {};
  for (const l of lines) { try { const r = JSON.parse(l); if (r.w != null && r.wr) (by[r.e] = by[r.e] || []).push(r); } catch { /* skip */ } }
  const out = {}, now = Date.now();
  for (const [e, rows] of Object.entries(by)) {
    const last = rows[rows.length - 1];
    const reset = last.wr * 1000;
    if (reset <= now) continue;
    const win = rows.filter((r) => r.wr === last.wr && r.t >= now - 3 * 86400000);
    const first = win[0];
    const hours = first ? (last.t - first.t) / 3600000 : 0;   // my171: no reading in the last 3 days crashed this and blanked every figure
    if (!first || hours < 12) { out[e] = 'Forecast: still collecting readings for this account (needs about half a day of use).'; continue; }
    const rate = (last.w - first.w) / (last.t - first.t);   // % per ms
    if (last.w >= 100) { out[e] = `This week's allowance is used up. It resets ${ukDay(reset)} (UK time).`; continue; }
    if (rate <= 0) { out[e] = `Forecast: no weekly use over the last ${Math.round(hours / 24) || 1} day(s), so it will not run out before it resets ${ukDay(reset)}.`; continue; }
    const full = last.t + (100 - last.w) / rate;
    const span = hours >= 48 ? 'few days' : hours >= 24 ? 'day or so' : 'hours';
    out[e] = full < reset
      ? `At your current rate of use over the last ${span} on this account, I predict you will use up all of this week's allowance by ${ukDay(full)} (UK time), before it resets ${ukDay(reset)}.`
      : `At your current rate of use over the last ${span}, this account will not run out this week: about ${Math.min(99, Math.round(last.w + rate * (reset - last.t)))}% used when it resets ${ukDay(reset)} (UK time).`;
  }
  return out;
}
