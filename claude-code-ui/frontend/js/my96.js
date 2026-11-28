/*
 * my96 (Michael 2026-11-14): U decide / I'm back.
 *  Menu row 'U decide' (and the quick card button): he is going away; Claude works on agreed jobs by itself.
 *  While away, a blue I'm back bar sits above the typing box on every device (only then).
 */
import { S } from './state.js';
import { mk, wsSend } from './util.js';   // my115: shared helpers
import { inputForm } from './dom.js';
import { sendText } from './quick.js';
import { appendInfoLine } from './transcript.js';   // my115

const css = mk('style');
css.textContent = `
.h96-back{display:flex;align-items:center;gap:10px;margin:6px 10px;padding:10px 12px;border:1px solid #8aa4b5;border-radius:14px;background:#202830;color:#8aa4b5;font-size:13.5px}
.h96-back.hidden{display:none}
.h96-back span{flex:1;min-width:0}
.h96-back button{flex:none;background:#8aa4b5;color:#0a0c0e;border:0;border-radius:11px;padding:9px 16px;font:700 15px system-ui,sans-serif;cursor:pointer}
.tv-view .h96-back{display:none!important}`;
document.head.append(css);

let away = false, since = 0;
const bar = mk('div', 'h96-back hidden');
const txt = mk('span');
const back = mk('button', null, "👋 I'm back"); back.type = 'button';
bar.append(txt, back);
inputForm.before(bar);

const hm = (ms) => new Date(ms).toLocaleTimeString('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' });
function draw() {
  window.dispatchEvent(new Event('haai-away'));   // my115: the Lots to send row follows without polling
  bar.classList.toggle('hidden', !away);
  txt.textContent = since ? `You're away since ${hm(since)}. I'm getting on with jobs you already agreed, plus checks and tidy-ups.` : "You're away. I'm getting on with jobs you already agreed.";
}

export function goAway() {
  if (away) return;
  if (!S.isConnected) { appendInfoLine('No connection, so U decide was not sent. Try again when Alf Ai is back.'); return; }   // my115
  away = true; since = Date.now(); draw();
  wsSend({ type: 'away_set', on: true });
  sendText("U decide: I'm going away from Alf Ai for a while. Get on by yourself with jobs I have already said yes to, plus checks and tidy-ups (back up first). Anything new waits for me: list it in the I'm back report.");
}
back.onclick = () => {
  if (!S.isConnected) { appendInfoLine("No connection, so I'm back was not sent. Try again when Alf Ai is back."); return; }   // my115
  away = false; draw();
  wsSend({ type: 'away_set', on: false });
  sendText("I'm back. Finish the step you are on, then tell me what you did while I was away, what is waiting for me, and that you are ready for me.");
};

// hidden button the menu row clicks (tidy.js 'go' pattern)
const btn = mk('button'); btn.id = 'udecide-btn'; btn.type = 'button'; btn.style.display = 'none';
btn.onclick = goAway;
document.body.append(btn);

export function onMy96Message(msg) {
  if (msg.type === 'away_state') { away = !!msg.away; since = msg.since || 0; draw(); }
}
export const isAway = () => away;
