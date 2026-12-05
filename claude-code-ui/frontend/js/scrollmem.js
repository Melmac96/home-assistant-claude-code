/*
 * my73: the chat opens where Michael left it, on every device. When HE scrolls (finger, wheel
 * or keys, not a reply arriving) the place is sent to the server: which message is at the top
 * of the screen and how far into it, or "at the bottom". When a chat is shown, the server's
 * place is used if ANOTHER device saved it, or if this page has just been opened.
 */
import { S } from './state.js';
import { wsSend } from './util.js';   // my115: shared helpers
import { messagesEl } from './dom.js';

const DEV = localStorage.getItem('haai-dev') || (() => {
  const d = Math.random().toString(36).slice(2, 12);
  localStorage.setItem('haai-dev', d);
  return d;
})();

let sid = null;
let firstRender = true;
let userAt = 0;        // last time his finger, wheel or keys moved the chat
let timer = null;

const bubbles = () => messagesEl.querySelectorAll('.bubble');

function here() {
  const top = messagesEl.getBoundingClientRect().top;
  const list = bubbles();
  for (let i = 0; i < list.length; i++) {
    const r = list[i].getBoundingClientRect();
    if (r.bottom > top + 1) return { idx: i, frac: r.height > 0 ? Math.max(0, Math.min(1, (top - r.top) / r.height)) : 0 };
  }
  return { idx: Math.max(0, list.length - 1), frac: 0 };
}

function save() {
  const cur = sid || S.activeSessionId;   // a brand-new chat gets its id after it was drawn
  if (!cur) return;
  // my82: message numbers count from the very first one. my115: the older part that is not drawn yet is COUNTED
  // (connection.js S.olderBubbles) instead of being drawn, so scrolling up a little no longer redraws the whole chat
  const p = S.stickToBottom ? { idx: 0, frac: 0 } : here();
  if (!S.stickToBottom && S.olderBubbles) p.idx += S.olderBubbles;
  wsSend({ type: 'scrollpos_set', sid: cur, bottom: !!S.stickToBottom, idx: p.idx, frac: p.frac, dev: DEV });
}

const mark = () => { userAt = Date.now(); };
['touchstart', 'touchmove', 'wheel', 'keydown', 'pointerdown'].forEach((e) => messagesEl.addEventListener(e, mark, { passive: true }));
messagesEl.addEventListener('scroll', () => {
  if (S.suppressAutoScroll || Date.now() - userAt > 1500) return;
  clearTimeout(timer);
  timer = setTimeout(save, 700);
});
window.addEventListener('pagehide', () => { if (timer) { clearTimeout(timer); save(); } });

function goTo(pos) {
  if (pos.bottom) {
    S.stickToBottom = true;
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return;
  }
  const list = bubbles();
  if (!list.length) return;
  const b = list[Math.min(pos.idx, list.length - 1)];
  const off = b.getBoundingClientRect().top - messagesEl.getBoundingClientRect().top + messagesEl.scrollTop;
  S.stickToBottom = false;
  messagesEl.scrollTop = Math.max(0, off + (pos.frac || 0) * b.offsetHeight);
}

// my189 (Michael 5 Dec 2026): when a chat has something new since this device last showed it (a new reply, or a
// chat this device has never shown, like one Alf Ai moved to), it always opens at the END of the newest reply,
// never at a place saved earlier or on the other device.
const SEEN_N = 'haai-seen-n';
const seenN = () => { try { return JSON.parse(localStorage.getItem(SEEN_N) || '{}') || {}; } catch { return {}; } };
const countOf = (msg) => (msg && msg.sid && Array.isArray(msg.items) ? msg.items.length : 0);
function isNew(msg) { const n = countOf(msg); return n > 0 && !(seenN()[msg.sid] >= n); }
function markSeen(msg) {
  const n = countOf(msg);
  if (!n) return;
  const m = seenN();
  delete m[msg.sid]; m[msg.sid] = n;
  const k = Object.keys(m);
  for (const x of k.slice(0, Math.max(0, k.length - 50))) delete m[x];
  try { localStorage.setItem(SEEN_N, JSON.stringify(m)); } catch { /* full */ }
}

// my82: will this chat end up at the bottom once drawn? (only then may the older part wait)
export function endsAtBottom(msg) {
  const pos = msg.scrollPos;
  if (isNew(msg)) return true;   // my189
  const use = pos && (firstRender || msg.sid !== sid || pos.dev !== DEV);
  return use ? !!pos.bottom : !!S.stickToBottom;
}

// Called by connection.js straight after a chat has been drawn.
export function afterHistory(msg) {
  const changed = msg.sid !== sid;
  sid = msg.sid || null;
  const pos = msg.scrollPos;
  const fresh = isNew(msg);   // my189
  markSeen(msg);
  const use = pos && (firstRender || changed || pos.dev !== DEV);
  firstRender = false;
  if (fresh) {
    goTo({ bottom: true });
    setTimeout(() => { if (Date.now() - userAt > 1500) goTo({ bottom: true }); }, 400);
    return;
  }
  if (!use) return;
  goTo(pos);
  // Pictures and long code can grow after drawing: settle once more.
  setTimeout(() => { if (Date.now() - userAt > 1500) goTo(pos); }, 400);
}
