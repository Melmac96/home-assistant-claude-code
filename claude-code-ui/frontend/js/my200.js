/*
 * my200 (Michael 11 Dec 2026, Q1 B + Q2 A): a message from his Claude app runs at once in its own separate
 * "Claude app" chat (server my79.js). The screen stays where he is; an orange "Claude app" button at the top right
 * lights up while that chat is working, has a question for him or has a reply he has not seen. Tap it to see that chat
 * on its own; there the button reads "My chat" and takes him back. The two chats are never shown mixed together.
 */
import { S } from './state.js';
import { mk, every, wsSend } from './util.js';
import { viewChat } from './multichat.js';

const css = mk('style');
css.textContent = `
#ca-btn{position:fixed;right:12px;z-index:60;display:none;align-items:center;gap:6px;height:30px;padding:0 12px;border-radius:15px;
  background:var(--surface,#101418);border:1px solid #d97757;color:#9c9d9e;font:600 13px system-ui,sans-serif;cursor:pointer}
#ca-btn.on{display:inline-flex}#ca-btn:focus-visible{outline:none;border-color:#46bb68}
#ca-btn .ca-dot{width:8px;height:8px;border-radius:50%;background:#d97757;display:none}
#ca-btn.lit{color:#d97757;box-shadow:0 0 10px rgba(217,119,87,.55);animation:ca-glow 2s ease-in-out infinite}
#ca-btn.lit .ca-dot{display:inline-block}
@keyframes ca-glow{50%{box-shadow:0 0 3px rgba(217,119,87,.25)}}
.tv-view #ca-btn{display:none!important}`;
document.head.append(css);

const btn = mk('button'); btn.type = 'button'; btn.id = 'ca-btn';
const dot = mk('span', 'ca-dot');
const txt = mk('span');
btn.append(dot, txt);
document.body.append(btn);

const STATE = { working: 'Working', needs: 'Needs you', finished: 'New reply' };
const app = () => (S.chatList || []).find((c) => c.app) || null;
const mine = () => (S.chatList || []).find((c) => !c.app) || null;

function place() {   // under the header; to the left of the Other chat button when that shows
  const h = document.querySelector('.header');
  const b = h ? Math.round(h.getBoundingClientRect().bottom) : 56;
  const oc = document.getElementById('oc-btn');
  const ocw = oc && oc.classList.contains('on') ? Math.round(oc.getBoundingClientRect().width) + 8 : 0;
  btn.style.top = `${b + 8}px`; btn.style.right = `${12 + ocw}px`;
}
let cleared = '';
function refresh() {
  const a = app();
  btn.classList.toggle('on', !!a);
  if (!a) { btn.classList.remove('lit'); return; }
  const onApp = S.chat === a.id;
  if (onApp) {
    txt.textContent = 'My chat';
    btn.classList.remove('lit');
    btn.setAttribute('aria-label', 'Back to my chat');
    // he is looking at it: a finished reply counts as seen
    if (a.status === 'finished' && cleared !== a.id + a.status && S.isConnected) { cleared = a.id + a.status; wsSend({ type: 'chat_target', id: a.id }); }
  } else {
    cleared = '';
    const st = STATE[a.status] || '';
    txt.textContent = st ? `Claude app · ${st}` : 'Claude app';
    btn.classList.toggle('lit', !!st);
    btn.setAttribute('aria-label', `Open the Claude app chat${st ? ` (${st})` : ''}`);
  }
  place();
}

btn.onclick = () => {
  const a = app();
  if (!a || !S.isConnected) return;
  if (S.chat === a.id) { const m = mine(); if (m) viewChat(m.id); }
  else viewChat(a.id);
  refresh();
};

every(1000, refresh);
