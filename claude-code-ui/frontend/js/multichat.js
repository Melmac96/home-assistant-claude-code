/*
 * my58: SEVERAL CHATS AT ONCE. my77 (Michael 2026-11-11, three-chats plan, Way 1, colours A):
 *  - up to THREE chats; each keeps its own account; tabs under the top bar show name, state, account and cost so far;
 *  - ALL-IN-ONE window: the chats stay separate behind the scenes, but every chat's messages are shown together,
 *    each in its own colour box (Purple, Gold, Teal; a free-account chat is grey);
 *  - colour buttons above the typing box choose which chat the next message goes to; tap the chosen one again to
 *    see only that chat; All shows everything again. Answer buttons inside a colour box go to that box's chat;
 *  - the New chat icon opens a small list: New chat here, Open a 2nd chat, Open a 3rd chat, Open a chat on a free account.
 * With only one chat everything looks exactly as before.
 *
 * How: the page keeps ONE message list. While a message for chat X is drawn, the few values the drawing code keeps
 * (the reply being written, the tool group, the Working… line, running or not) are swapped to chat X's own copy,
 * then swapped back. Every top-level item in the list is tagged with its chat (data-chat) and time (data-t).
 */
import { S } from './state.js';
import { mk, wsSend } from './util.js';   // my115: shared helpers
import { messagesEl, newSessionBtn, promptInput } from './dom.js';
import { renderHistory, toolCallEls, appendInfoLine } from './transcript.js';
import { showThinking } from './thinking.js';
import { updateSendBtn } from './composer.js';
import { refreshBgTasksStrip } from './banners.js';
import { openNewChat } from './quick.js';
import { shortName } from './accounts.js';   // my78

const send = wsSend;   // my115: shared helper (util.js)
const toast = (text) => { const t = mk('div', 'guard-toast', text); t.onclick = () => t.remove(); document.body.append(t); setTimeout(() => t.remove(), 7000); };

S.chat = S.chat || null;      // the chat the next message goes to
S.chatList = [];
S.chatsMax = 3;
let winOffShown = false;   // my171
S.multiOff = false;   // my170: separate chats switched off for now (from the server)
S.chatsWorking = 0;
S.only = null;                // a chat shown by itself, or null = all chats together
S.renderChat = null;          // the chat whose drawing values are in S right now

// ── my161 (Michael 2026-11-27): Alf Ai, Alf Ai 2 and Alf Ai 3 are three whole apps, each a "window" fixed to its own chat ──
// The app says which window it is (HaAiNative.win()); ?win=N does the same in a browser for tests. 0 = an ordinary page (all as before).
// Tabs stay at the top; tapping another chat's tab opens that chat's own app. Windows 2 and 3 run on the account he picks by hand.
export const WIN = (() => {
  try {
    const q = Number(new URLSearchParams(location.search).get('win'));
    if ([1, 2, 3].includes(q)) return q;
    const n = window.HaAiNative && window.HaAiNative.win ? Number(window.HaAiNative.win()) : 0;
    return [1, 2, 3].includes(n) ? n : 0;
  } catch { return 0; }
})();
if (WIN) document.body.classList.add('win-mode', `win-${WIN}`);
const APPNAME = (w) => (w === 1 ? 'Alf Ai' : `Alf Ai ${w}`);
const mine = () => (WIN ? S.chatList.find((c) => (c.win || 1) === WIN) : null);
/** Opens another window's app. false = that app is not on this device (or this is not the app). */
function openWin(w) { try { return !!(window.HaAiNative && window.HaAiNative.openWin && window.HaAiNative.openWin(w)); } catch { return false; } }

// Messages that belong to ONE chat. Everything else (usage, accounts, settings...) is for every screen.
const PER_CHAT = new Set(['history', 'background_tasks', 'task_notice', 'agent_report', 'cleared', 'user', 'text', 'tool_use', 'tool_result',
  'permission_request', 'permission_resolved', 'result', 'run_idle', 'context_usage', 'compacted', 'user_dialog', 'user_dialog_cancelled',
  'error', 'aborted', 'session', 'model']);

export const merged = () => S.chatList.filter((c) => !c.app).length > 1;   // my200: the Claude app chat is never shown mixed in
const byId = (id) => S.chatList.find((c) => c.id === id);
const label = (c) => (c ? (c.app ? 'the Claude app chat' : `Chat ${c.n}${c.colourName ? ` (${c.colourName})` : ''}`) : 'this chat');   // my200

/** True when this message is about another chat and must not touch the screen (only while there is ONE chat listed). */
export function isOtherChat(msg) {
  if (merged()) return false;
  if (msg.type === 'error') return false;   // my115: an error is always shown, whichever chat it is about
  if (S.chatList.length && !byId(S.chat)) return false;   // my115: this page's chat is out of date (it moved): show it
  return !!(msg.chat && S.chat && msg.chat !== S.chat && PER_CHAT.has(msg.type));
}

// ── each chat's own drawing values ───────────────────────────────────────────
const FIELDS = ['lastAssistantBubble', 'currentToolGroup', 'thinkingEl', 'isRunning', 'backgroundTasks', 'usage', 'ctxUsage', 'limitOffer'];
const fresh = () => ({ lastAssistantBubble: null, currentToolGroup: null, thinkingEl: null, isRunning: false, backgroundTasks: [],
  usage: { messages: 0, turns: 0, cost: 0, inputTokens: 0, outputTokens: 0, cacheReadTokens: 0, cacheWriteTokens: 0 }, ctxUsage: null, limitOffer: null });
const ctx = {};
function swapTo(id) {
  if (!id || id === S.renderChat) return;
  if (S.renderChat) { const cur = ctx[S.renderChat] || (ctx[S.renderChat] = {}); for (const f of FIELDS) cur[f] = S[f]; }
  const nx = ctx[id] || fresh();
  for (const f of FIELDS) S[f] = nx[f];
  S.renderChat = id;
}

/** Tag every untagged top-level item with its chat and time. inherit = history (take the time of the item before). */
function sweep(id, inherit = false) {
  if (!id) return;
  // my115: with one chat on screen only the new items at the end are tagged (it walked the whole chat for every
  // streamed piece of a reply before)
  if (!inherit && !merged()) {
    for (let n = messagesEl.lastElementChild; n; n = n.previousElementSibling) {
      if (n.id === 'quick-tiles') continue;
      if (n.dataset.chat && n.dataset.t) break;
      if (!n.dataset.chat) n.dataset.chat = id;
      if (!n.dataset.t) n.dataset.t = String(Date.now());
    }
    return;
  }
  let lastT = 0;
  for (const n of messagesEl.children) {
    if (n.id === 'quick-tiles') continue;
    if (!n.dataset.chat) n.dataset.chat = id;
    if (!n.dataset.t) n.dataset.t = String(inherit && n.dataset.chat === id && lastT ? lastT : Date.now());
    if (n.dataset.chat === id) lastT = Number(n.dataset.t) || lastT;
  }
  if (merged()) markFirsts();
}

/** The small "Chat 2 · Gold" name above the first item of each run of one chat's items. */
function markFirsts() {
  let prev = null;
  for (const n of messagesEl.children) {
    if (n.id === 'quick-tiles' || n.classList.contains('thinking')) { if (n.classList.contains('thinking')) n.dataset.mclabel = label(byId(n.dataset.chat)); continue; }
    const c = n.dataset.chat;
    const first = c !== prev;
    n.classList.toggle('mc-first', first);
    if (first) n.dataset.mclabel = label(byId(c));
    prev = c;
  }
}

/** Put the items of all chats in time order (each chat's own order is kept). Working… lines go last. */
function reorder() {
  const items = [...messagesEl.children].filter((n) => n.id !== 'quick-tiles' && !n.classList.contains('thinking'));
  const thinking = [...messagesEl.children].filter((n) => n.classList.contains('thinking'));
  const groups = {};
  for (const n of items) (groups[n.dataset.chat || '?'] = groups[n.dataset.chat || '?'] || []).push(n);
  const queues = Object.values(groups);
  const out = [];
  while (queues.some((q) => q.length)) {
    let best = null;
    for (const q of queues) if (q.length && (!best || Number(q[0].dataset.t) < Number(best[0].dataset.t))) best = q;
    out.push(best.shift());
  }
  for (const n of [...out, ...thinking]) messagesEl.appendChild(n);
  if (out.length) document.getElementById('quick-tiles')?.remove();
  markFirsts();
}

// ── drawing a message for the right chat ─────────────────────────────────────
/** Called by connection.js for every server message that is not about the chat list. */
export function dispatch(msg, handleOne) {
  if (!merged()) {
    handleOne(msg);
    try { sweep(S.chat, msg.type === 'history'); } catch (e) { console.warn('chat tagging failed', e); }
    return;
  }
  const id = (PER_CHAT.has(msg.type) && (msg.chat || S.chat)) || null;
  if (!id) { handleOne(msg); return; }
  if (msg.type === 'permission_request' && !msg.clash && msg.title && !msg.title.startsWith('Chat ')) msg = { ...msg, title: `${label(byId(id))}: ${msg.title}` };
  if (msg.type === 'history') { historyFor(id, msg, handleOne); return; }
  if (msg.type === 'cleared') { clearedFor(id); return; }
  const back = S.chat;
  swapTo(id);
  try { handleOne(msg); }
  finally {
    try { sweep(id, false); } catch { /* tagging is only a help */ }
    swapTo(back);
    if (id !== back) { updateSendBtn(); refreshBgTasksStrip(); }
  }
  if (msg.type === 'result' || msg.type === 'text') applyOnly();
}

const loaded = new Set();
const justOpened = new Set();   // chats opened from the New chat list on this screen
function historyFor(id, msg, handleOne) {
  loaded.add(id);
  const keepTools = [...toolCallEls].filter(([, el]) => { const c = el.closest && el.closest('[data-chat]'); return c && c.dataset.chat !== id; });
  const others = [...messagesEl.children].filter((n) => n.id !== 'quick-tiles' && n.dataset.chat && n.dataset.chat !== id);
  for (const n of others) n.remove();
  const back = S.chat;
  swapTo(id);
  try {
    if (id === back) handleOne(msg);   // the chat being sent to: the full way (scroll place, What's new, costs...)
    else {
      renderHistory(msg.items || []);
      S.isRunning = !!msg.running;
      if (S.isRunning) showThinking();
    }
    sweep(id, true);
    if (justOpened.has(id) && !(msg.items || []).length && !S.isRunning) {
      justOpened.delete(id);
      const oc = byId(id);   // my161: in Alf Ai 2 / 3 there are no colour buttons: the window is the chat
      appendInfoLine(WIN && oc ? `${APPNAME(oc.win || WIN)} is open${oc.free ? ' on a free account' : oc.pin ? ` on the ${shortName(oc.pin)} account` : ''}. Type your first message.` : `${label(oc)} is open. Choose its colour button below, then type your first message.`);
      sweep(id, false);
    }
  } finally {
    swapTo(back);
    for (const n of others) messagesEl.appendChild(n);
    for (const [k, el] of keepTools) toolCallEls.set(k, el);
    reorder();
    applyOnly();
    updateSendBtn(); refreshBgTasksStrip();
    if (S.stickToBottom) messagesEl.scrollTop = messagesEl.scrollHeight;
  }
}

function clearedFor(id) {
  for (const n of [...messagesEl.querySelectorAll(':scope > [data-chat]')]) if (n.dataset.chat === id) n.remove();
  if (id === S.renderChat) { const f = fresh(); for (const k of FIELDS) S[k] = f[k]; } else ctx[id] = fresh();
  updateSendBtn(); refreshBgTasksStrip(); markFirsts();
}

// ── colours and "only this chat" ─────────────────────────────────────────────
const styleEl = mk('style'); styleEl.id = 'mc-style'; document.head.append(styleEl);
function paintStyle() {
  let css = '';
  for (const c of S.chatList) if (c.hex) css += `#messages.mc-on > [data-chat="${c.id}"]{--mc:${c.hex}}\n`;
  if (S.only) css += `#messages.mc-on > [data-chat]:not([data-chat="${S.only}"]){display:none !important}\n#messages.mc-on > [data-chat="${S.only}"]::before{display:none !important}\n`;
  styleEl.textContent = css;
}
function applyOnly() {
  messagesEl.classList.toggle('mc-on', merged()); messagesEl.classList.toggle('mc-only', !!S.only); paintStyle();
  if ((messagesEl.dataset.only || '') !== (S.only || '')) {
    if (S.only) messagesEl.dataset.only = S.only; else delete messagesEl.dataset.only;
    window.dispatchEvent(new Event('mc-view'));   // the A / B / C chips redraw for what is shown
  }
}

// my167: an answer card's Send asks for its own chat first (answers.js), so his answer reaches the chat that asked
window.addEventListener('haai-target', (e) => setTarget(e.detail));

/** my200: show ONE other chat on its own (his chat or the Claude app chat): its messages replace the screen. */
export function viewChat(id) {
  if (!id || id === S.chat || !byId(id) || merged()) return;
  swapTo(id);
  S.chat = id; S.only = null;
  send({ type: 'chat_view', id });
  updateSendBtn(); refreshBgTasksStrip();
  renderBars();
}

/** Choose which chat the next message goes to (the screen is not reloaded). */
export function setTarget(id) {   // my115: every message also names its chat, so an offline switch can no longer misroute it
  if (!id || id === S.chat || !byId(id)) return;
  swapTo(id);
  S.chat = id;
  send({ type: 'chat_target', id });
  updateSendBtn(); refreshBgTasksStrip();
  renderBars();
}

// ── tabs under the top bar ───────────────────────────────────────────────────
/** my132 (Michael 2026-11-18): End this chat = save its notes, then close it. A working chat closes once its reply is finished. */
function endButton(c, cls, text) {
  const x = mk('span', cls, c.ending ? 'Ending…' : 'End');   // my138 (Michael 21 Nov): just 'End', small
  x.setAttribute('role', 'button'); x.setAttribute('aria-label', `End ${label(c)}: save its notes, then close it`);
  x.onclick = (e) => {
    e.stopPropagation();
    if (c.ending) return;
    confirmEnd(c, () => endNow(c, x));   // my133 (Michael 2026-11-18): an 'Are you sure?' box in the middle first
  };
  return x;
}
/** my133: the 'Are you sure?' box in the middle of the screen. Tapping outside it, or No, keeps the chat. */
function confirmEnd(c, yes) {
  document.querySelector('.mc-confirm')?.remove();
  const bg = mk('div', 'mc-confirm'); bg.setAttribute('role', 'dialog'); bg.setAttribute('aria-modal', 'true');
  const box = mk('div', 'mc-cbox');
  box.append(mk('div', 'mc-ct', 'Are you sure?'),
    mk('div', 'mc-cm', `End ${label(c)}? Its notes are saved first, then it closes.` + (c.status === 'working' ? ' It finishes the reply it is writing before it closes.' : '')));
  const btns = mk('div', 'mc-cb');
  const no = mk('button', 'mc-cno', 'No, keep it'); no.type = 'button';
  const ok = mk('button', 'mc-cyes', 'Yes, end it'); ok.type = 'button';
  const close = () => { bg.remove(); document.removeEventListener('keydown', key, true); };
  const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
  no.onclick = (e) => { e.stopPropagation(); close(); };
  ok.onclick = (e) => { e.stopPropagation(); close(); yes(); };
  bg.onclick = (e) => { if (e.target === bg) close(); };
  btns.append(no, ok); box.append(btns); bg.append(box);
  document.body.append(bg); document.addEventListener('keydown', key, true);
  no.focus();
}
function endNow(c, x) {
  {
    if (c.status !== 'working' && merged()) {   // my200: one chat on screen: the server moves the screen itself
      if (c.id === S.chat) { const other = S.chatList.find((o) => o.id !== c.id); if (other) setTarget(other.id); }
      if (S.only === c.id) S.only = null;
    }
    x.textContent = c.status === 'working' ? 'Ending…' : 'Saving…';
    send({ type: 'end_chat', id: c.id });
  }
}

const LABEL = { working: 'Working', needs: 'Needs you', finished: 'Finished', idle: 'Ready' };
const COLOUR = { working: '#8aa4b5', needs: '#bd847d', finished: '#46bb68', idle: '#78808a' };
const tabs = mk('div', 'mc-tabs hidden'); tabs.id = 'mc-tabs';
(document.getElementById('usage-panel') || document.querySelector('.header')).after(tabs);
const row = mk('div', 'mc-send hidden'); row.id = 'mc-send';
// my133 (Michael 2026-11-18): one chat open = End this chat at the TOP LEFT of the chat window (was bottom right above the typing box)
const topEnd = mk('div', 'mc-topend hidden'); topEnd.id = 'mc-topend'; tabs.after(topEnd);
document.querySelector('#input-form .composer').before(row);

const shortAcct = (a) => (a === 'Free' ? 'Free' : a ? shortName(a) : 'Main');   // my78: Main / 2nd, not the start of the email
// my78: which service a chat runs on, shown in its typing box
const service = (c) => (c.free ? (c.service || 'Free') : `Claude${(c.pin || c.account) ? ' ' + shortName(c.pin || c.account) : ''}`);   // my161: his pick first

function renderBars() {
  const on = merged();
  tabs.classList.toggle('hidden', !on); row.classList.toggle('hidden', !on);
  topEnd.classList.toggle('hidden', on || !byId(S.chat));   // my133: one chat = End this chat top left; my200 also beside the Claude app chat
  document.body.classList.toggle('mc-many', on);
  applyOnly();
  const target = byId(S.chat);
  if (on && target) { if (promptInput.dataset.basePh == null) promptInput.dataset.basePh = promptInput.placeholder; promptInput.placeholder = `Message ${label(target)} · ${service(target)}…`; }
  else if (promptInput.dataset.basePh != null) { promptInput.placeholder = promptInput.dataset.basePh; delete promptInput.dataset.basePh; }
  document.getElementById('input-form').style.setProperty('--mc-target', on && target ? target.hex : 'transparent');
  // tabs
  tabs.textContent = '';
  if (on) {
    const all = mk('button', 'mc-tab mc-all' + (!S.only ? ' sel' : ''), 'All'); all.type = 'button';
    all.onclick = () => { S.only = null; renderBars(); };
    if (!WIN) tabs.append(all);   // my161: each app shows only its own chat
    for (const c of S.chatList) {
      const t = mk('button', 'mc-tab' + (S.only === c.id ? ' sel' : '') + (c.id === S.chat ? ' target' : '') + (c.free ? ' free' : '')); t.type = 'button';
      t.style.setProperty('--mc', c.hex || '#78808a');
      const top = mk('span', 'mc-t1'); top.append(mk('b', 'mc-n', String(c.n)), mk('span', 'mc-name', c.name || 'New chat'));
      const st = mk('span', 'mc-t2');
      const s = mk('span', 'mc-st', LABEL[c.status] || ''); s.style.color = COLOUR[c.status] || ''; st.append(s);
      const ac = mk('span', 'mc-acct', c.free ? 'Free' : shortAcct(c.pin || c.account) + (c.shared ? ' · shared' : ''));   // my161: his pick, and 'shared' when two windows use one account
      if (WIN > 1 && c.win === WIN && !c.free) { ac.classList.add('win-acct'); ac.setAttribute('role', 'button'); ac.setAttribute('aria-label', 'Change the account for this window');
        ac.onclick = (e) => { e.stopPropagation(); showPick('change'); }; }
      st.append(ac);
      if (!c.free) st.append(mk('span', 'mc-cost', `${c.cost || 0}%`));
      t.append(top, st);
      t.append(endButton(c, 'mc-end'));   // my132: End chat on every tab (was the my78 x, finished chats only)
      t.title = `${label(c)}: ${LABEL[c.status] || ''}`;
      t.onclick = () => {
        if (WIN) {   // my161: another chat's tab opens that chat's own app
          const w = c.win || 1;
          if (w === WIN) { messagesEl.scrollTop = messagesEl.scrollHeight; return; }
          if (!openWin(w)) toast(`${APPNAME(w)} is not on this device yet.`);
          return;
        }
        setTarget(c.id); S.only = c.id; renderBars(); messagesEl.scrollTop = messagesEl.scrollHeight;
      };
      if (WIN) t.classList.toggle('win-own', (c.win || 1) === WIN);
      tabs.append(t);
    }
  }
  // colour buttons above the typing box
  row.textContent = '';
  if (WIN) row.classList.add('hidden');   // my161: each app sends only to its own chat
  if (on && !WIN) {
    row.append(mk('span', 'mc-to', 'Send to'));
    for (const c of S.chatList) {
      const b = mk('button', 'mc-btn' + (c.id === S.chat ? ' sel' : '') + (S.only === c.id ? ' only' : '')); b.type = 'button';
      b.style.setProperty('--mc', c.hex || '#78808a');
      b.append(mk('b', null, String(c.n)), mk('span', null, c.free ? 'Free' : c.colourName || ''));
      b.setAttribute('aria-label', `Send to ${label(c)}${c.id === S.chat ? ' (tap again to see only this chat)' : ''}`);
      b.onclick = () => {
        if (c.id !== S.chat) setTarget(c.id);
        else S.only = S.only === c.id ? null : c.id;   // tapped twice: only this chat (again: all)
        renderBars();
        if (S.only) messagesEl.scrollTop = messagesEl.scrollHeight;
      };
      row.append(b);
    }
    const a = mk('button', 'mc-btn mc-allbtn' + (!S.only ? ' sel-all' : ''), 'All'); a.type = 'button';
    a.onclick = () => { S.only = null; renderBars(); };
    row.append(a);
  }
  topEnd.textContent = '';
  if (!on && byId(S.chat)) topEnd.append(endButton(byId(S.chat), 'mc-end mc-endone', 'End this chat'));   // my133: one chat open, top left; my200 the chat on screen
  // my78: the pinned "needs your answer" line was removed at Michael's request (the tab shows Needs you)
}

// An answer button (or any button) inside a colour box goes to that box's chat.
messagesEl.addEventListener('click', (e) => {
  if (!merged()) return;
  const b = e.target.closest && e.target.closest('button, .answer-card, [role="button"], .h2-btn');
  if (!b) return;
  const box = b.closest(':scope > [data-chat]') || b.closest('[data-chat]');
  if (box && box.dataset.chat !== S.chat) setTarget(box.dataset.chat);
}, true);

// ── New chat list ────────────────────────────────────────────────────────────
const menu = mk('div', 'sessions-panel mc-menu hidden'); menu.id = 'mc-menu';
document.getElementById('app').append(menu);
let menuInfo = null;
const ORD = ['', '', '2nd', '3rd'];
function renderMenu() {
  menu.textContent = '';
  menu.append(mk('div', 'sessions-head', 'New chat'));
  const count = S.chatList.length || 1;
  const max = S.chatsMax || 3;
  const item = (title, sub, ok, why, fn, cls = '') => {
    const b = mk('button', 'mc-item' + (ok ? '' : ' off') + (cls ? ' ' + cls : '')); b.type = 'button'; b.disabled = !ok;
    const t = mk('span', 'mc-it'); t.append(mk('span', null, title));
    if (cls === 'free') t.append(mk('em', 'mc-free', 'Free'));
    b.append(t, mk('span', 'mc-sub', ok ? sub : why));
    b.onclick = () => { menu.classList.add('hidden'); fn(); };
    menu.append(b);
  };
  item('New chat here', 'Starts this chat again. The old one is kept in Previous chats.', true, '', () => openNewChat());
  if (S.multiOff) return;   // my170, my171: nothing else in the list while multi chat is out
  if (WIN) {   // my161: the 2nd and 3rd chats are the Alf Ai 2 and Alf Ai 3 apps
    for (const w of [1, 2, 3]) if (w !== WIN) item(`Open ${APPNAME(w)}`, S.chatList.some((c) => (c.win || 1) === w) ? 'Its chat is open there.' : 'Opens that app. It asks which account to use.', true, '',
      () => { if (!openWin(w)) toast(`${APPNAME(w)} is not on this device yet.`); });
    menu.append(mk('div', 'chat-note', 'Several chats at once use your allowance faster.'));
    return;
  }
  for (const k of [2, 3]) {
    const ok = count === k - 1 && count < max;
    item(`Open a ${ORD[k]} chat`, 'Runs alongside, on the account with the most allowance left.', ok,
      count >= k ? `A ${ORD[k]} chat is already open.` : `Open a ${ORD[k - 1]} chat first.`,
      () => send({ type: 'new_session', mode: 'extra' }));
  }
  const fi = menuInfo;
  const hasFree = S.chatList.some((c) => c.free) || (fi && fi.hasFree);
  const freeOk = !!(fi && fi.freeOk) && !hasFree && count < max;
  const why = !fi ? 'Checking the free models…' : hasFree ? 'A free chat is already open.' : count >= max ? `You already have ${max} chats open.` : (fi.freeWhy || 'No free model is ready.');
  item('Open a chat on a free account', 'Grey chat. No health, home security, money or passwords: those stay on Claude.', freeOk, why,
    () => send({ type: 'new_session', mode: 'extra_free' }), 'free');
  menu.append(mk('div', 'chat-note', 'Several chats at once use your allowance faster.'));
}
newSessionBtn.onclick = (e) => {
  e.stopPropagation();
  if (S.multiOff) { menu.classList.add('hidden'); openNewChat(); return; }   // my171 (Michael 29 Nov): multi chat taken out; New chat starts a new chat straight away
  if (!menu.classList.contains('hidden')) { menu.classList.add('hidden'); return; }
  menuInfo = null; renderMenu(); menu.classList.remove('hidden');
  send({ type: 'new_chat_menu' });
};
document.addEventListener('click', (e) => { if (!menu.contains(e.target) && !newSessionBtn.contains(e.target)) menu.classList.add('hidden'); });

// ── my161: each window keeps to its own chat; a window with no chat yet asks which account to use ──
function lockWin() {
  const m = mine();
  if (m) {
    if (S.chat !== m.id && !byId(S.chat)?.app) { swapTo(m.id); S.chat = m.id; send({ type: 'chat_target', id: m.id }); }   // my200: looking at the Claude app chat is allowed
    S.only = merged() ? m.id : null;
    document.body.classList.remove('win-empty');
    if (pickOpen === 'open') hidePick();
  } else {
    document.body.classList.add('win-empty');
    if (pickOpen !== 'open') showPick('open');
  }
}
const pick = mk('div', 'sessions-panel mc-menu win-pick hidden'); pick.id = 'win-pick';
document.getElementById('app').append(pick);
let pickOpen = null;   // 'open' = this window has no chat yet, 'change' = changing its account
const RANK = ['Main', '2nd', 'thereades.uk', 'readerufus', 'rufusreade1969', 'rf.mike'];   // my209
const rankOf = (e) => { const i = RANK.indexOf(shortName(e)); return i < 0 ? 9 : i; };
const pct = (v) => (v == null ? 'not known' : `${v}%`);
function hidePick() { pick.classList.add('hidden'); pickOpen = null; }
function showPick(kind) {
  pickOpen = kind;
  pick.textContent = '';
  const m = mine();
  if (WIN === 1) {   // the main window follows the account turns: only a fresh chat to start
    pick.append(mk('div', 'sessions-head', 'Alf Ai'));
    const b = mk('button', 'mc-item'); b.type = 'button';
    b.append(mk('span', 'mc-it', 'Start a chat here'), mk('span', 'mc-sub', 'It uses your account turns, as always.'));
    b.onclick = () => { hidePick(); send({ type: 'new_session', mode: 'extra', win: 1 }); };
    pick.append(b); pick.classList.remove('hidden');
    return;
  }
  pick.append(mk('div', 'sessions-head', kind === 'open' ? `${APPNAME(WIN)}: which account?` : `${APPNAME(WIN)}: change the account`));
  pick.append(mk('div', 'chat-note', 'This window stays on the account you pick. If it runs out, it moves to the next free one by itself and keeps the chat.'));
  const accts = (S.winAccts || []).slice().sort((x, y) => rankOf(x.email) - rankOf(y.email));
  const busy = new Set(S.chatList.filter((c) => (c.win || 1) !== WIN && !c.free).map((c) => String(c.pin || c.account).toLowerCase()));
  for (const a of accts) {
    const ok = !a.why;
    const b = mk('button', 'mc-item' + (ok ? '' : ' off') + (m && String(m.pin).toLowerCase() === a.email.toLowerCase() ? ' win-on' : '')); b.type = 'button'; b.disabled = !ok;
    const t = mk('span', 'mc-it'); t.append(mk('span', null, shortName(a.email)));
    if (busy.has(a.email.toLowerCase())) t.append(mk('em', 'mc-free', 'In use'));
    b.append(t, mk('span', 'mc-sub', ok ? `5 hours ${pct(a.five)} · week ${pct(a.week)}` : a.why));
    b.onclick = () => {
      hidePick();
      if (kind === 'open') send({ type: 'new_session', mode: 'extra', win: WIN, pin: a.email });
      else if (m) send({ type: 'chat_pin', id: m.id, email: a.email });
    };
    pick.append(b);
  }
  if (kind === 'open') {   // his 27 Nov addition: a free account can be picked too
    const fi = menuInfo, hasFree = S.chatList.some((c) => c.free);
    const ok = !!(fi && fi.freeOk) && !hasFree;
    const b = mk('button', 'mc-item' + (ok ? '' : ' off')); b.type = 'button'; b.disabled = !ok;
    const t = mk('span', 'mc-it'); t.append(mk('span', null, 'Free account'), mk('em', 'mc-free', 'Free'));
    b.append(t, mk('span', 'mc-sub', ok ? 'No health, home security, money or passwords: those stay on Claude.' : !fi ? 'Checking the free models…' : hasFree ? 'A free chat is already open.' : (fi.freeWhy || 'No free model is ready.')));
    b.onclick = () => { hidePick(); send({ type: 'new_session', mode: 'extra_free', win: WIN }); };
    pick.append(b);
    if (!fi) send({ type: 'new_chat_menu' });
  } else {
    const c = mk('button', 'mc-item'); c.type = 'button'; c.append(mk('span', 'mc-it', 'Keep it as it is'));
    c.onclick = hidePick; pick.append(c);
  }
  pick.classList.remove('hidden');
}
if (WIN) document.addEventListener('click', (e) => { if (pickOpen === 'change' && !pick.contains(e.target) && !e.target.closest('.win-acct')) hidePick(); });

/** Server messages about chats. Returns true when it handled the message. */
export function onChatsMessage(msg) {
  switch (msg.type) {
    case 'chats': {
      const wasMerged = merged();
      S.chatList = msg.list || []; S.chatsMax = msg.max || 3; S.multiOff = !!msg.multiOff; S.chatsWorking = msg.working || 0;
      if (msg.accts) S.winAccts = msg.accts;   // my161
      if (msg.viewing) S.chat = msg.viewing;
      else if (!S.chat && S.chatList.length) S.chat = (S.chatList.find((c) => !c.app) || S.chatList[0]).id;   // my200: his own chat first
      if (S.chat && !byId(S.chat) && S.chatList.length) { const n = (S.chatList.find((c) => !c.app) || S.chatList[0]).id; swapTo(n); S.chat = n; send({ type: merged() ? 'chat_target' : 'chat_view', id: n }); }   // my200: a single chat needs its messages
      if (!S.renderChat && S.chat) S.renderChat = S.chat;
      if (S.only && !byId(S.only)) S.only = null;
      // a chat that folded away: take its items off the screen
      const ids = new Set(S.chatList.map((c) => c.id));
      if (merged() || wasMerged) for (const n of [...messagesEl.querySelectorAll(':scope > [data-chat]')]) if (!ids.has(n.dataset.chat)) n.remove();
      for (const k of Object.keys(ctx)) if (!ids.has(k) && k !== S.renderChat) delete ctx[k];
      if (S.chat) loaded.add(S.chat);
      const missing = S.chatList.filter((c) => !loaded.has(c.id)).map((c) => c.id);
      if (merged() && missing.length) { for (const m of missing) loaded.add(m); send({ type: 'chat_histories', ids: missing }); }
      if (!merged()) { S.only = null; for (const k of [...loaded]) if (!ids.has(k)) loaded.delete(k); }
      if (WIN > 1 && S.multiOff && !winOffShown) { winOffShown = true; appendInfoLine(`${APPNAME(WIN)} is switched off for now. Please use Alf Ai instead.`); }   // my171
      if (WIN) lockWin();   // my161
      renderBars();
      if (merged() !== wasMerged) markFirsts();
      if (!menu.classList.contains('hidden')) renderMenu();
      return true;
    }
    case 'chat_opened':
      swapTo(msg.id); S.chat = msg.id; S.only = null; loaded.add(msg.id); justOpened.add(msg.id);
      if (!merged() && byId(msg.id) && !byId(msg.id).app && S.chatList.some((c) => c.app)) send({ type: 'chat_view', id: msg.id });   // my200: back on his chat after the Claude app chat ended
      return true;
    case 'chat_limit': toast(msg.text); return true;
    case 'chat_overlap': toast(`Two chats are changing the same thing (${String(msg.what).split('/').pop()}): ${label(byId(msg.chat))} and ${label(byId(msg.with))}. Check they do not undo each other.`); return true;
    case 'new_chat_ask': askNewChat().then((mode) => { if (mode) send({ type: 'new_session', save: true, mode }); }); return true;
    case 'new_chat_menu': menuInfo = msg; if (!menu.classList.contains('hidden')) renderMenu(); if (pickOpen) showPick(pickOpen); return true;
    default: return false;
  }
}

/** New chat while this chat is working: ask each time (user's choice B). Resolves 'alongside', 'stop' or null. */
export function askNewChat() {
  return new Promise((resolve) => {
    const wrap = mk('div', 'permission-overlay chat-ask'); const card = mk('div', 'permission-card confirm-card');
    const head = mk('div', 'card-head'); head.append(mk('h3', 'perm-title', 'This chat is still working')); card.append(head);
    card.append(mk('p', 'confirm-body', S.multiOff ? 'Separate chats are switched off for now. You can stop this one and start a new chat.' : S.chatsWorking >= S.chatsMax
      ? `${S.chatsMax} chats are already working, so another cannot run alongside. You can stop this one and start a new chat.`
      : 'Start the new chat alongside it, so this one keeps working? (Several chats at once use your allowance faster.)'));
    const row2 = mk('div', 'perm-buttons');
    const done = (v) => { wrap.remove(); resolve(v); };
    const c = mk('button', 'btn btn-deny', 'Cancel'); c.type = 'button'; c.onclick = () => done(null); row2.append(c);
    const b = mk('button', 'btn btn-danger', 'Stop it, then new chat'); b.type = 'button'; b.onclick = () => done('stop'); row2.append(b);
    if (!S.multiOff && S.chatsWorking < S.chatsMax && S.chatList.length < S.chatsMax) { const a = mk('button', 'btn btn-allow', 'Run alongside'); a.type = 'button'; a.onclick = () => done('alongside'); row2.append(a); }
    card.append(row2); wrap.append(card); wrap.onclick = (e) => { if (e.target === wrap) done(null); };
    document.body.append(wrap);
  });
}

// Updating Alf Ai restarts it and stops every chat: warn first (the Update button is a link, so a second tap within 8 s goes ahead).
const upd = document.getElementById('update-btn');
let warnedAt = 0;
if (upd) upd.addEventListener('click', (e) => {
  if (S.chatsWorking > 0 && Date.now() - warnedAt > 8000) {
    e.preventDefault(); warnedAt = Date.now();
    toast(`${S.chatsWorking} chat${S.chatsWorking > 1 ? 's are' : ' is'} still working. Updating restarts Alf Ai and stops them. Tap Update again to go ahead anyway.`);
  }
}, true);
