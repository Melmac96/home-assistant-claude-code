/*
 * my198 (Michael 8 Dec 2026, his Q2 C + A): after Claude moves a job to a new chat, a small "Other chat" button
 * shows at the top right of the chat window. While Claude is working the old chat opens LOOK ONLY on top (a real
 * swap would stop Claude's job); once Claude has finished, the button swaps fully so he can type in either chat.
 * Tap again to swap back. The pairs come from the server (my198.js), so a phone that was asleep still knows them.
 */
import { S } from './state.js';
import { mk, wsSend, every } from './util.js';

let pairs = [];
const css = mk('style');
css.textContent = `
#oc-btn{position:fixed;right:12px;z-index:60;display:none;align-items:center;gap:6px;height:30px;padding:0 12px;border-radius:15px;
  background:var(--surface,#101418);border:1px solid #596a75;color:#9c9d9e;font:600 13px system-ui,sans-serif;cursor:pointer}
#oc-btn.on{display:inline-flex}#oc-btn:focus-visible{outline:none;border-color:#46bb68}
#oc-view{position:fixed;left:0;right:0;bottom:0;z-index:70;display:none;flex-direction:column;background:var(--bg,#0a0c0e)}
#oc-view.on{display:flex}
#oc-top{display:flex;align-items:center;gap:10px;padding:10px 12px;border-bottom:1px solid var(--border,#202830);background:var(--surface,#101418)}
#oc-top .oc-t{flex:1;min-width:0;color:#9c9d9e;font:600 14px system-ui,sans-serif;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#oc-top .oc-s{color:var(--text-muted,#78808a);font:400 12px system-ui,sans-serif}
#oc-back{height:30px;padding:0 12px;border-radius:15px;background:var(--surface-2,#171c21);border:1px solid #46bb68;color:#9c9d9e;font:600 13px system-ui,sans-serif;cursor:pointer}
#oc-list{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
#oc-list .bubble{max-width:100%;color:var(--text,#989da1);overflow-wrap:anywhere}
#oc-list .bubble-user{align-self:flex-end;max-width:88%;white-space:pre-wrap}
#oc-list .oc-none{color:var(--text-muted,#78808a);text-align:center;padding:24px 0;font:400 14px system-ui,sans-serif}
.tv-view #oc-btn,.tv-view #oc-view{display:none!important}`;
document.head.append(css);

const btn = mk('button'); btn.type = 'button'; btn.id = 'oc-btn'; btn.setAttribute('aria-label', 'Other chat');
btn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4L3 8l4 4"/><path d="M3 8h14"/><path d="M17 12l4 4-4 4"/><path d="M21 16H7"/></svg><span>Other chat</span>';
const view = mk('div'); view.id = 'oc-view';
const top = mk('div'); top.id = 'oc-top';
const ttl = mk('div', 'oc-t');
const back = mk('button', '', 'Back'); back.type = 'button'; back.id = 'oc-back';
top.append(ttl, back);
const list = mk('div'); list.id = 'oc-list';
view.append(top, list);
document.body.append(btn, view);

/** The other chat of the pair the screen is on now, or null. */
function other() {
  const id = S.activeSessionId;
  if (!id) return null;
  for (let i = pairs.length - 1; i >= 0; i--) {
    if (pairs[i].to === id) return pairs[i].from;
    if (pairs[i].from === id) return pairs[i].to;
  }
  return null;
}
function place() {   // just under the header, whatever its height on this screen
  const h = document.querySelector('.header');
  const b = h ? Math.round(h.getBoundingClientRect().bottom) : 56;
  btn.style.top = `${b + 8}px`; view.style.top = `${b}px`;
}
function refresh() {
  const o = other();
  btn.classList.toggle('on', !!o);
  if (!o) close();
  place();
}
function close() { view.classList.remove('on'); list.textContent = ''; }

// his words and Claude's replies, without the hidden card lines (⟦...⟧) and with hard words as plain words
const clean = (t) => String(t).replace(/⟦\?([^|⟧]+)\|[^⟧]*⟧/g, '$1').replace(/^.*⟦[^⟧]*⟧.*$/gm, '').replace(/\n{3,}/g, '\n\n').trim();
function draw(msg) {
  ttl.innerHTML = '';
  ttl.append(document.createTextNode(msg.title || 'Old chat'), mk('div', 'oc-s', 'Look only while Claude is working'));
  list.textContent = '';
  const items = (msg.items || []).filter((it) => clean(it.text));
  if (!items.length) list.append(mk('div', 'oc-none', 'Nothing to show in that chat.'));
  for (const it of items) {
    const b = mk('div', `bubble bubble-${it.kind === 'user' ? 'user' : 'assistant'}`);
    const c = mk('div', 'bubble-content');
    if (it.kind === 'user' || !window.marked) c.textContent = clean(it.text);
    else {
      c.innerHTML = window.marked.parse(clean(it.text));
      c.querySelectorAll('a').forEach((a) => { a.target = '_blank'; a.rel = 'noopener'; });
      c.querySelectorAll('script,iframe,object,embed').forEach((n) => n.remove());
    }
    b.append(c); list.append(b);
  }
  view.classList.add('on');
  requestAnimationFrame(() => { list.scrollTop = list.scrollHeight; });   // opens at the end, like a chat
}

btn.onclick = () => {
  const o = other();
  if (!o || !S.isConnected) return;
  if (S.isRunning) { place(); wsSend({ type: 'session_peek', id: o }); return; }   // Claude is working: look only
  close();
  wsSend({ type: 'session_switch', id: o });                                      // Claude has finished: full swap
};
back.onclick = close;

window.addEventListener('haai-my198', (e) => {
  const msg = e.detail || {};
  if (msg.type === 'moved') { pairs = Array.isArray(msg.pairs) ? msg.pairs : []; refresh(); }
  else if (msg.type === 'peek' && msg.id === other()) draw(msg);
});
let asked = false, lastId = null;
every(1000, () => {
  if (S.activeSessionId !== lastId) { lastId = S.activeSessionId; if (lastId && !other()) asked = false; }   // a new chat: ask again
  if (S.isConnected && !asked) { asked = wsSend({ type: 'moved_get' }); }
  if (!S.isConnected) asked = false;   // ask again after every reconnect
  refresh();
});
