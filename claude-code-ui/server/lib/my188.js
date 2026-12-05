/*
 * my188 (Michael 5 Dec 2026, his Q2 A): "tell me what you used on main every morning when I'm up so I can keep a close eye on it all week".
 * When he gets up in the morning (Sleep as Android goes off between 4am and 2pm UK time) and Alf Ai used the Main account while he slept,
 * one quiet message goes to his phone and tablet with what was used. Nothing is sent on mornings Main was not used.
 * The figures are collected in my90.js (noteMainNight / countMainJob) from the usage Claude reports while Alf Ai runs on Main.
 */
import { SUPERVISOR_URL } from './config.js';
import { log } from './log.js';
import { fetchT } from './util.js';
import { onSleep } from './sleep-state.js';
import { takeMainNight } from './my90.js';

const DEVICES = ['mobile_app_pixel_tablet', 'mobile_app_pixel_10_pro_xl'];
const TAG = 'haai_main_night';
const TITLE = 'Main account while you slept';
let last = null;

const ukHour = () => Number(new Date().toLocaleString('en-GB', { timeZone: 'Europe/London', hour: 'numeric', hour12: false }));

/** The plain words for the message, or null when there is nothing to tell. */
export function mainNightText(n) {
  if (!n || (n.last5 == null && n.lastW == null && !n.jobs)) return null;
  const parts = [];
  parts.push(n.jobs ? `I used Main to finish ${n.jobs === 1 ? '1 job' : n.jobs + ' jobs'} that ${n.jobs === 1 ? 'was' : 'were'} part-way when your other 4 accounts ran out.` : 'I used Main a little while you slept.');
  if (n.lastW != null) parts.push(`7 days: ${n.firstW != null && n.firstW !== n.lastW ? `${n.firstW}% to ${n.lastW}%` : `${n.lastW}%`} used.`);
  if (n.last5 != null) parts.push(`5 hours: ${n.last5}% at the end.`);
  parts.push('It never goes past 50%.');
  return parts.join(' ');
}

async function send(message) {
  const action = `READ_IT|${TAG}|${TITLE}`;
  for (const svc of DEVICES) {
    try {
      const res = await fetchT(`${SUPERVISOR_URL}/core/api/services/notify/${svc}`, {
        method: 'POST', headers: { Authorization: `Bearer ${process.env.SUPERVISOR_TOKEN}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: TITLE, message, data: { tag: TAG, channel: 'Claude page links', actions: [{ action, title: 'Read it' }] } }),
      }, 10000);
      if (!res.ok) log('WARN', `my188: morning Main message to ${svc} returned ${res.status}`);
    } catch (e) { log('WARN', `my188: morning Main message to ${svc} failed: ${e?.message || e}`); }
  }
}

function tick(st) {
  const s = st && st.state;
  if (!s) return;
  const was = last; last = s;
  if (!(was === 'on' && s === 'off')) return;   // only the moment he gets up
  const h = ukHour();
  if (h < 4 || h >= 14) return;                 // a nap: the night's figures wait for the morning
  const text = mainNightText(takeMainNight());
  if (!text) { log('INFO', 'my188: up this morning; Main was not used while asleep, nothing sent'); return; }
  log('INFO', `my188: up this morning; telling him what Main was used for: ${text}`);
  send(text);
}

export function startMainNight() { onSleep(tick); }
