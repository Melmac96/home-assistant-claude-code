/*
 * my198 (Michael 8 Dec 2026, his Q2 C + A): after Claude moves a job to a new chat (my87 request or my91 150k move),
 * a small "Other chat" button shows at the top right of the chat window. While Claude works in the new chat the old
 * chat can only be LOOKED at (a real swap would stop Claude's job); once Claude has finished it swaps fully.
 * Each move is kept here as { from, chat, to, at } so every screen (and a phone that was asleep) knows the pair.
 */
import { saveJson, cachedJson } from './util.js';
import { broadcast } from './broadcast.js';
import { chats } from './chats.js';
import { parseSession, sessionTitle, listSessions } from './sessions.js';

const FILE = '/data/haai-moved.json';
const KEEP_MS = 24 * 3600 * 1000;   // a pair is offered for 1 day (Michael 11 Dec 2026, his Q3 B; was 3 days)
const read = () => { const j = cachedJson(FILE, null); return Array.isArray(j) ? j : []; };

/** Called by my87 when a chat moves: from = the old chat's id, chat = the window (slot) it moved in. */
export function recordMove(chat, from) {
  if (!from) return;
  const list = read().filter((p) => Date.now() - p.at < KEEP_MS && p.from !== from).slice(-9);
  list.push({ from, chat, to: null, at: Date.now() });
  saveJson(FILE, list, true);
}

/** Called by my87 once the new chat has started: fills in the new chat's id. */
export function recordStarted(chat, to) {
  if (!to) return;
  const list = read();
  const p = [...list].reverse().find((x) => x.chat === chat && !x.to && x.from !== to);
  if (!p) return;
  p.to = to;
  saveJson(FILE, list, true);
  broadcast({ type: 'moved', pairs: pairs() });
}

/** The pairs still on offer (both chats still saved). A pair whose new id was missed is filled from its window. */
export function pairs() {
  const have = new Set(listSessions().map((s) => s.id));
  let changed = false;
  const list = read();
  for (const p of list) {
    if (p.to) continue;
    const sid = chats.get(p.chat)?.sessionId;
    if (sid && sid !== p.from) { p.to = sid; changed = true; }
  }
  if (changed) saveJson(FILE, list, true);
  return list.filter((p) => p.to && Date.now() - p.at < KEEP_MS && have.has(p.from) && have.has(p.to))
    .map(({ from, to, at }) => ({ from, to, at }));
}

/** Look only: the old chat's messages (his and Claude's words, newest 150), never touching the running chat. */
export function peek(id) {
  let items = [];
  try { items = parseSession(id) || []; } catch { items = []; }
  const out = items.filter((it) => (it.kind === 'user' || it.kind === 'text') && it.text && String(it.text).trim())
    .map((it) => ({ kind: it.kind, text: String(it.text).slice(0, 20000), ts: it.ts || 0 }));
  return { type: 'peek', id, title: (sessionTitle(id) || 'Chat').replace(/^Continue this job:\s*/, '').slice(0, 80), items: out.slice(-150) };
}
