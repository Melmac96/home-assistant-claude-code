/*
 * my46: Alf Ai batch 2 (user: look A on every part, test page batch2-looks.html, 2026-11-09).
 *  13 job progress strip   14 finished card (It works / Not working)   15 plain-English error card
 *  16 approve-a-change card   19 picture card   20 morning brief   23 "what I told you" card   24 Sunday summary
 * Claude writes hidden lines such as ⟦DONE|a|b|c⟧; prepareCards turns them into placeholders and buildCards into real cards.
 */
import { S } from './state.js';
import { every, mk } from './util.js';   // my115
import { inputForm, messagesEl } from './dom.js';
import { sendText } from './quick.js';
import { undoText, addedCount } from './batch4.js';   // my48, my89
import { costKey, costText, saveJobText } from './my74.js';   // my74
(window.haaiMore = window.haaiMore || []).push((add) => {   // my191: the last finished job's Undo / Save as button
  const d = [...messagesEl.querySelectorAll('.h191-done')].pop();
  if (d) add('Last finished job', [['\u21A9 Undo', () => sendText(undoText(d.dataset.undo))], ['\u{1F4BE} Save as button', () => sendText(saveJobText(d.dataset.what))]]);
});
import { timedCard, clashCard } from './my79.js';   // my79 H17 + H5
import { filedLine } from './my93.js';   // my93 H3
import { drawIcons, drawWorkers, replyStarted, usedThisReply, wgoData } from './wgo.js';   // my138, my207

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const MARK = /⟦(DONE|ERR|ASK|SHOW|MEM|WEEK|RULE|TIMED|CLASH|FILED)\|([^⟧\n]*)⟧/g;
const STEP = /⟦STEP\|([^⟧\n]*)⟧[ \t]*\n?/;
const PARTIAL = /⟦(?:DONE|ERR|ASK|SHOW|MEM|WEEK|RULE|TIMED|CLASH|FILED|STEP|JOB)[^⟧]*$/;
const JOB = /⟦JOB\|([^⟧\n]*)⟧[ \t]*\n?/g;   // my131 (Michael's Look C, job-line-looks.html, 18 Nov): the job in plain words

export function prepareCards(raw) {
  const m = raw.match(STEP);
  const jobs = [...String(raw).matchAll(JOB)].map((x) => x[1].trim()).filter(Boolean);   // my131
  const text = raw.replace(STEP, '').replace(JOB, '').replace(PARTIAL, '')
    .replace(MARK, (_, k, f) => `\n<div class="h2c" data-k="${k}" data-f="${esc(JSON.stringify(f.split('|').map((s) => s.trim())))}"></div>\n`);
  return { text, step: m ? m[1].split('|').map((s) => s.trim()) : null, job: jobs.length ? jobs[jobs.length - 1] : '' };
}
export const stripCards = (t) => String(t || '').replace(STEP, '').replace(JOB, '').replace(PARTIAL, '').replace(MARK, '');

function card(cls, title, titleCls) { const c = mk('div', 'h2-card ' + cls); if (title) c.append(mk('div', 'h2-title ' + (titleCls || ''), title)); return c; }
function line(c, text) { if (text) c.append(mk('div', 'h2-line', text)); }
function btn(label, cls, onTap, card) {
  const b = mk('button', 'h2-btn ' + (cls || ''), label); b.type = 'button';
  b.onclick = (e) => {
    e.stopPropagation();
    card.querySelectorAll('.h2-btn').forEach((x) => { x.disabled = true; });
    b.classList.add('chosen');
    // my115: if nothing could be sent, the card stays usable (it looked chosen while Claude never got it)
    if (onTap() === false) { card.querySelectorAll('.h2-btn').forEach((x) => { x.disabled = false; }); b.classList.remove('chosen'); }
    else if (!card.classList.contains('plain')) markAnswered(card.dataset.ckey, label);
  };
  return b;
}
const row = (...b) => { const r = mk('div', 'h2-row'); r.append(...b); return r; };
const safeUrl = (u) => /^http:\/\/192\.168\.1\.168\/local\/[\w\-./%]+$/.test(u);

export function buildCards(el) {
  el.querySelectorAll('.h2c').forEach((n) => {
    let f = []; try { f = JSON.parse(n.dataset.f); } catch { /* empty */ }
    const k = n.dataset.k; let c;
    if (k === 'DONE') {
      // my71 (his Look A, finished-box-looks.html): slim card, 2 short lines, one row of small buttons; backup name hidden, Undo still uses it
      // my191 (Michael 5 Dec 2026): no Finished box any more; Undo and Save as button are in the 3-dot menu
      c = mk('span', 'h191-done'); c.dataset.what = f[0] || ''; c.dataset.undo = f[2] || '';
    } else if (k === 'DONE_OLD') {
      c = card('good slim');
      const t1 = mk('div', 'h2-slim-t'); t1.append(mk('span', 'green', '✔ Finished, not confirmed yet'));
      if (f[1]) t1.append(document.createTextNode(' · ' + (/^\d+$/.test(f[1]) ? `${f[1]} file${f[1] === '1' ? '' : 's'}` : f[1])));
      c.append(t1);
      const cs = mk('div', 'h2-slim-t h74-cost'); costText(cs, costKey(f)); c.append(cs);   // my74 H6: what the job cost (Look C), own small line
      if (f[0]) { const t2 = mk('div', 'h2-slim-t grey', f[0]); t2.onclick = () => t2.classList.toggle('open'); c.append(t2); }
      c.append(row(btn('✓ It works', 'g sm', () => sendText('It works. Confirmed.'), c), btn('✗ Not working', 'r sm', () => sendText('That is not working. Please look at it again.'), c),
        btn('↩ Undo', 'sm', () => sendText(undoText(f[2])), c), btn('💾 Save as button', 'sm save', () => sendText(saveJobText(f[0])), c)));   // my74 H20
    } else if (k === 'RULE') {   // my74 H4: which rule a reply broke, and the fix
      c = card('bad', 'Broke a rule', 'red');
      if (f[0]) { const l = mk('div', 'h2-line'); l.append(mk('b', '', `Rule: "${f[0]}"`)); c.append(l); }
      line(c, f[1]); if (f[2]) line(c, 'Fix: ' + f[2]);
      c.append(row(btn('Fix it', 'g', () => sendText('Yes, fix it as you suggested.'), c), btn('Not now', '', () => sendText('Not now, leave that rule fix.'), c)));
    } else if (k === 'FILED') {   // my93 H3: Remember this, where it went
      c = filedLine(f);
    } else if (k === 'TIMED') {   // my79 H17
      c = timedCard(f, card, line);
    } else if (k === 'CLASH') {   // my79 H5
      c = clashCard(f, card, line, row, btn);
    } else if (k === 'ERR') {
      c = card('bad', 'Something went wrong', 'red');
      line(c, f[0]);
      c.append(row(btn('Try again', '', () => sendText('Please try that again.'), c), btn('Ask Claude', '', () => sendText('Please explain what went wrong and what we can do about it, in plain words.'), c)));
      if (f[1]) { const d = mk('details', 'h2-details'); d.append(mk('summary', '', 'details'), mk('div', 'h2-line', f[1])); c.append(d); }
    } else if (k === 'ASK') {
      c = card('info', 'Claude wants to change');
      line(c, f[0]);
      if (f[1] || f[2]) { const l = mk('div', 'h2-line'); l.append(mk('span', 'red', f[1] || ''), document.createTextNode(' → '), mk('span', 'green', f[2] || '')); if (f[3]) l.append(document.createTextNode(' ' + f[3])); c.append(l); }
      c.append(row(btn('Yes, do it', 'g', () => sendText('Yes, do it.'), c), btn('Not now', '', () => sendText('Not now.'), c)));
    } else if (k === 'SHOW') {
      c = card('plain');
      if (safeUrl(f[0] || '')) {
        const img = mk('img', 'h2-img'); img.src = f[0]; img.alt = f[1] || 'picture'; img.loading = 'lazy';
        const a = mk('a', 'h2-btn', 'Open it'); a.href = f[0]; a.target = '_blank'; a.rel = 'noopener';
        c.append(img); line(c, f[1]); c.append(row(a));
      } else line(c, f[1] || 'Picture not available');
    } else if (k === 'MEM') {
      c = card('plain', 'Things Claude remembers');
      f.filter(Boolean).forEach((t) => line(c, t));
      c.append(row(btn('Add a note', '', () => { const t = window.prompt('What should Claude remember?'); if (t && t.trim()) sendText('Please remember this: ' + t.trim()); }, c)));
    } else if (k === 'WEEK') {
      c = card('plain', 'This week');
      line(c, f[0] && `${f[0]} jobs done`); line(c, f[1] && `${f[1]} waiting for you`);
      const p = mk('div', 'h2-line green'); p.textContent = f[2] === '0' ? '0 problems found' : `${f[2] || '?'} problems found`; if (f[2] && f[2] !== '0') p.className = 'h2-line red'; c.append(p);
    }
    if (c) {
      // my115: a card he has already answered stays answered when the reply is drawn again (it came back live)
      c.dataset.ckey = `${S.activeSessionId || ''}|${k}|${n.dataset.f || ''}`.slice(0, 300);
      const was = answeredCards()[c.dataset.ckey];
      if (was && k !== 'MEM') {
        c.querySelectorAll('.h2-btn').forEach((x) => { x.disabled = true; if (x.textContent === was) x.classList.add('chosen'); });
      }
      n.replaceWith(c);
    }
  });
}
const CARDS = 'haai-cards-answered';
function answeredCards() { try { const o = JSON.parse(localStorage.getItem(CARDS) || '{}'); return o && typeof o === 'object' ? o : {}; } catch { return {}; } }
function markAnswered(key, label) {
  if (!key) return;
  const o = answeredCards(); delete o[key]; o[key] = label;
  const ks = Object.keys(o); for (const x of ks.slice(0, Math.max(0, ks.length - 200))) delete o[x];
  try { localStorage.setItem(CARDS, JSON.stringify(o)); } catch { /* storage full: only this visit remembers */ }
}

// ── 13. Job progress strip: only while Claude is working ─────────────────────
// my84 (Michael's Look A, progress-looks.html): also a live line - what Claude is doing this second, time so far,
// and (from the 5th STEP field) about how long is left; shows after 5 s of work even without a STEP marker.
const strip = mk('div', 'h2-step hidden');
const bars = mk('div', 'h2-bars'), sNow = mk('div', 'h2-now'), sLive = mk('div', 'h2-live'), sNext = mk('div', 'h2-next');
const sEst = mk('div', 'h2-est');   // my86: Michael's wording, own line
strip.append(bars, sNow, sLive, sEst, sNext);
inputForm.before(strip);
// my89 (Michael's Look C, box-size-looks.html, 13 Nov): ONE slim bar while Claude works - step, what now, time left and
// '+N added'; the full progress box and the 'Added while working' list stay folded away until he taps the bar.
const bar = mk('button', 'h6-bar hidden'); bar.type = 'button';
const bDot = mk('span', 'h6-dot'), bStep = mk('b', ''), bNow = mk('span', 'h6-t'), bEst = mk('span', 'h6-e'), bMore = mk('span', 'h6-o');
// my111 (Michael's Look A, working-bar-tools-looks.html): 2 lines. Line 1 the step and time left; line 2 what Claude
// is doing now and how many tools so far. The separate tool blocks in the chat are hidden; a tap on the bar shows them.
const r1 = mk('span', 'h6-r1'), r2 = mk('span', 'h6-r2'), r2i = mk('span', 'h6-i'), r2t = mk('span', 'h6-t'), r2o = mk('span', 'h6-o');
r1.append(bDot, bStep, bNow, bEst, bMore); r2.append(r2i, r2t, r2o);
// my131 (Michael's Look C, 18 Nov): a small grey bottom line with the job in plain words, only while Claude works.
// From my newest ⟦JOB|..⟧ since his last message; without one, the bold heading of my newest message in this turn.
const r3 = mk('span', 'h6-r3 hidden'), r3i = mk('span', 'h6-i', '📋'), r3t = mk('span', 'h6-t');
r3.append(r3i, r3t);
// my138 (Michael 21 Nov, Look D): the What's going on box, 4 lines, full width. 1 the step, stage bar and stage name;
// 2 time left and how much of the 5 hours this reply used; 3 what I am doing now and the tools; 4 our own icons with counts.
// The job line (r3) moves into the opened box. The opened box (the strip) holds every group under its own icon.
const trk = mk('span', 'h7-trk'), l2 = mk('span', 'h7-l2 hidden'), r4 = mk('span', 'h7-icons hidden');
r1.replaceChildren(bDot, bStep, trk, bNow, bMore);
// my162 (Michael 27 Nov, Q2 A): jobs that carry on by themselves after my reply ends, one line each with their own
// count ("Filing Alfs 12 of 17"), under the tools line, whether I am working or finished. Finished or stopped jobs
// stay for 15 minutes (the server tidies them away); a job that died shows as stopped in red.
const bgRow = mk('span', 'h162-bg hidden');
// my177 (Michael 29 Nov, Q3 A): a small grey line when a Sonnet helper does a side job, or the job was stepped up to Opus on High
const mRow = mk('span', 'h6-r3 h177-m hidden'), mI = mk('span', 'h6-i', '◦'), mT = mk('span', 'h6-t');
mRow.append(mI, mT);
function drawModelLine(on) {
  const h = S.sonnetHelper, su = S.stepUp;
  const t = !on ? '' : h && h.at >= runStart ? `Sonnet 5.5 doing this one${h.desc ? ': ' + h.desc : ''}` : su && su.level ? `Opus 5.5 on ${su.level === 'high' ? 'High' : su.level} for this job` : '';
  if (mT.textContent !== t) mT.textContent = t;
  mRow.classList.toggle('hidden', !t);
}
// my178 (Michael 29 Nov 2026, his Look C + "try 6 lines"): while I work the bar shows up to 6 lines beside Alf: 1 the job,
// 2 the step and what I'm doing, 3 time left, 4 what comes next, 5 tools so far, 6 helper or background jobs (empty ones hide)
const nx = mk('span', 'h6-r2 h178-nx hidden'), nxI = mk('span', 'h6-i', '➜'), nxT = mk('span', 'h6-t');
nx.append(nxI, nxT); r3.classList.add('h178-job');
bar.append(r3, r1, l2, nx, r2, mRow, bgRow, r4);
let bgList = [];
export function onBgJobs(msg) { bgList = Array.isArray(msg.jobs) ? msg.jobs : []; drawBg(); }
const barBg = () => bgList.filter((j) => j.id !== 'alf-now');   // my207: Alf's own line shows only in the tapped panel
function drawBg() {
  const k = JSON.stringify(barBg()); if (bgRow.dataset.k === k) return; bgRow.dataset.k = k;
  bgRow.textContent = '';
  for (const j of barBg().slice(0, 3)) {
    const l = mk('span', `h6-r2 h162-l ${j.state || 'running'}`), i = mk('span', 'h6-i'), t = mk('span', 'h6-t');
    const count = j.total ? ` ${j.n} of ${j.total}` : '';
    const now = j.now ? ` · ${j.now}` : '';
    if (j.state === 'done') { i.textContent = '✓'; t.textContent = `${j.title}: finished${j.total ? `, all ${j.total}` : ''}${now}`; }
    else if (j.state === 'failed' || j.state === 'stopped') { i.textContent = '⚠'; t.textContent = `${j.title} stopped${count ? ' at' + count : ''}${now}`; }
    else { i.textContent = '↻'; t.textContent = `${j.title}${count}${j.now ? ' · Now: ' + j.now : ''}`; }
    l.append(i, t); bgRow.append(l);
  }
  bgRow.classList.toggle('hidden', !barBg().length);
}
strip.classList.add('h7-open');
function drawTrack(n, t) {
  const k = `${n}/${t}`; if (trk.dataset.k === k) return; trk.dataset.k = k; trk.textContent = '';
  for (let i = 1; i <= t && i <= 12; i++) trk.append(mk('i', i < n ? 'd' : i === n ? 'n' : ''));
}
// my178: the clock sits in the same 14px icon column as the other lines, so all 6 lines start at one edge
const setL2 = (t) => { if (l2.dataset.t === t) return; l2.dataset.t = t; const m = /^(⏱) (.*)$/.exec(t);
  l2.replaceChildren(mk('span', 'h6-i', m ? m[1] : ''), mk('span', 'h6-t', m ? m[2] : t)); l2.classList.toggle('hidden', !t); };
document.body.classList.add('h111-tools');   // tool blocks folded into the bar
// my115 (Michael C, 15 Nov): live lists (their length costs nothing) and a cached answer, so the once-a-second bar no
// longer walks the whole chat when nothing has changed (it did, forever, growing with the chat)
const usersLive = messagesEl.getElementsByClassName('bubble-user');
const toolsLive = messagesEl.getElementsByClassName('tool-call-name');
let toolsKey = '', toolsCache = null;
function turnTools() {   // the tools of the last turn: everything after Michael's last message
  const key = `${usersLive.length}:${toolsLive.length}:${messagesEl.childElementCount}`;
  if (toolsCache && key === toolsKey) return toolsCache;
  const lastU = usersLive[usersLive.length - 1];
  const names = [...toolsLive]
    .filter((n) => !lastU || (lastU.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)).map((n) => n.textContent || '');
  const c = { all: names.length, cmd: 0, read: 0, changed: 0 };
  toolsKey = key; toolsCache = c;
  for (const n of names) {
    if (n === 'Bash') c.cmd++;
    else if (n === 'Read' || n === 'Grep' || n === 'Glob') c.read++;
    else if (/^(Edit|MultiEdit|Write|NotebookEdit)$/.test(n)) c.changed++;
  }
  return c;
}
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
function toolsSummary(c) {
  const parts = [c.cmd && plural(c.cmd, 'command', 'commands'), c.read && plural(c.read, 'file read', 'files read'), c.changed && plural(c.changed, 'file changed', 'files changed')].filter(Boolean);
  const other = c.all - c.cmd - c.read - c.changed;
  if (other) parts.push(plural(other, 'other', 'others'));
  return `${plural(c.all, 'tool', 'tools')}${parts.length ? ': ' + parts.join(', ') : ''}`;
}
strip.before(bar);
// my92 (Michael 13 Nov: the boxes took too much room all the time): the full box always starts folded, a tap opens it
// for THIS job only, and it folds itself again when the job ends. The open state is no longer remembered.
S.boxOpen = false; localStorage.removeItem('haai-box-open');
bar.onclick = () => { document.body.classList.toggle('h111-tools');   // my111: a tap shows or hides my tool blocks in the chat
  S.boxOpen = !S.boxOpen; const q = document.querySelector('.h4-queue'); if (q) q.classList.toggle('h6-shut', !S.boxOpen); stepDrawn = ''; drawStep(); };   // my138: opens when finished too
// my111 (Michael 15 Nov): the bar always stays on screen; while Claude is not working it just says Finished
// (with how long the last job took, when known), green dot instead of blue.
let lastTook = 0;
// my111 (Michael 15 Nov): and how much of the 5-hour allowance that last turn used (figure from the server, per chat)
function lastTookMs() {
  const m = turnCosts(); if (!m) return 0;
  const r = S.activeSessionId != null ? m[S.activeSessionId] : null;
  return r && typeof r === 'object' ? Number(r.ms) || 0 : 0;
}
function turnCostText() {
  const m = turnCosts(); if (!m) return '';
  const r = S.activeSessionId != null ? m[S.activeSessionId] : undefined;
  if (r == null) return '';
  const p = typeof r === 'object' ? r.pct : r;   // my112: {pct, ms} from the server (older pages kept a number)
  if (p == null) return '';
  const now = typeof r === 'object' && r.now != null ? ` (5h now ${r.now}% used)` : '';   // my112 (Michael): always the % and the figure
  const tk = typeof r === 'object' && r.tok != null ? ` · ${r.tok >= 1000 ? Math.round(r.tok / 1000) + 'k' : r.tok} tokens` : '';
  return `used ${Math.round(p)}% of 5h${now}${tk}`;
}
// my115: the saved turn costs are read once and kept until they change (they were parsed twice a second)
let costsCache;
function turnCosts() {
  if (costsCache !== undefined) return costsCache;
  try { costsCache = JSON.parse(localStorage.getItem('haai-turncost') || '{}') || {}; } catch { costsCache = null; }
  return costsCache;
}
window.addEventListener('haai-turncost', () => { costsCache = undefined; if (!S.isRunning) drawFinished(); });
function drawFinished() {
  const add = addedCount();
  bar.classList.remove('hidden', 'h190'); bar.classList.add('h6-done');
  bStep.textContent = 'Finished';
  r1.classList.add('h178-off');   // my179 (Michael 29 Nov): the words above Alf already say it, so no 'Finished' beside him
  bNow.textContent = ''; drawTrack(0, 0);
  const took = lastTookMs() || lastTook;   // my112: the server's time for the last turn, else this page's own
  setL2([took ? `⏱ Took ${mmss(took)}` : '', turnCostText()].filter(Boolean).join(' · '));   // my138: line 2
  bMore.textContent = S.boxOpen ? '▴' : '▾';
  void add;
  const c = turnTools();
  r2.classList.toggle('hidden', !c.all);
  r2i.textContent = '✓'; r2t.textContent = toolsSummary(c);
  r2o.textContent = document.body.classList.contains('h111-tools') ? '▾' : '▴';
  r3.classList.add('hidden');   // my131: the job line is only for while Claude works
  nx.classList.add('hidden');   // my178
  drawModelLine(false);   // my177
  drawIcons(r4);   // my138
  if (S.boxOpen) {   // my138: opened after a job: the groups, with how the last reply went
    strip.classList.remove('hidden', 'h6-shut');
    drawWorkers(strip, { who: 'Claude (this chat)', right: 'finished', lines: [{ t: took ? `Took ${mmss(took)}` : 'Finished' }, ...(turnCostText() ? [{ lab: 'Last reply:', t: turnCostText() }] : [])] }, bgList);   // my207
  } else strip.classList.add('h6-shut');
}
function jobText() {   // my131
  if (jobData) return jobData;
  const all = [...messagesEl.querySelectorAll('.bubble-user, .bubble-assistant')];
  for (let i = all.length - 1; i >= 0; i--) {
    if (all[i].classList.contains('bubble-user')) break;
    const h = all[i].querySelector('.bubble-content strong, .bubble-content b');
    const t = h ? (h.textContent || '').trim() : '';
    if (t && t.length <= 90) return t;
  }
  return '';
}
function drawBar(show, hasStep, n, t, now, est, took) {
  const add = addedCount();
  if (!show && !add) { drawFinished(); return; }
  bar.classList.remove('hidden', 'h6-done'); bar.classList.add('h190');   // my190: Look B while working
  bStep.textContent = hasStep ? `Step ${n} of ${t}` : 'Working';
  r1.classList.toggle('h178-off', !hasStep);   // my179: the step line only when there is a real step ('Working' is above Alf)
  bNow.textContent = hasStep ? (stepData[2] || '') : '';   // my111 Look A: line 1 = the step
  drawTrack(hasStep ? n : 0, hasStep ? t : 0);   // my138
  const act = plainAction(S.lastTool), c = turnTools();
  r2.classList.remove('hidden');
  // my190 (Michael 5 Dec 2026, his Look B, alf-bar-looks/full2-1796454839): what I am doing in full, no 'Now:'; while a helper
  // works it says I am waiting for it (the helper line below says what the helper does)
  const lt = S.lastTool, waitH = lt && lt.at >= runStart && (lt.name === 'Agent' || lt.name === 'Task');
  r2i.textContent = '⏳'; r2t.textContent = waitH ? (S.sonnetHelper && S.sonnetHelper.at >= runStart ? 'Waiting for the helper to finish' : `Waiting for the helper: ${(lt.input || {}).description || 'working'}`) : act || now || 'Thinking…';
  r2o.textContent = `${plural(c.all, 'tool', 'tools')} · ${mmss(took)}`;
  drawModelLine(true);   // my177
  const jt = jobText(), nt = hasStep && stepData[3] ? `Next: ${stepData[3]}` : '';   // my178: job line on top, next step on its own line
  if (r3t.textContent !== jt) r3t.textContent = jt; r3.classList.toggle('hidden', !jt);
  if (nxT.textContent !== nt) nxT.textContent = nt; nx.classList.toggle('hidden', !nt);
  const short = est.replace(/^Estimated time before I'll need you: /, '');
  // my138 line 2: time left and how much of the 5 hours this reply has used
  const left = short === 'working it out' || !short ? '' : /^about /.test(short) ? `About ${short.slice(6).replace(' (a guess)', '?')} left` : short.charAt(0).toUpperCase() + short.slice(1).replace(' (a guess)', '?');
  setL2([left ? `⏱ ${left}` : '', usedThisReply()].filter(Boolean).join(' · '));
  bMore.textContent = S.boxOpen ? '▴' : '▾';   // my138: waiting messages are an icon on line 4 now
  void add;
  strip.classList.toggle('h6-shut', !S.boxOpen);
  drawIcons(r4);
}
let stepData = null, stepTimer = null, jobData = '';   // my131: jobData
let estKey = '', estAt = 0;   // my86
export function stepFound(contentEl, fields) { contentEl.dataset.step = JSON.stringify(fields); scanSteps(); }
export function jobFound(contentEl, job) { contentEl.dataset.job = job; scanSteps(); }   // my131
function scanSteps() {
  clearTimeout(stepTimer);
  stepTimer = setTimeout(() => {
    // my84: only a step written since Michael's last message counts (an old job's step is not this job's)
    const all = [...messagesEl.querySelectorAll('.bubble-user, .bubble-assistant .bubble-content[data-step]')];
    const last = all[all.length - 1];
    stepData = null; try { stepData = last && !last.classList.contains('bubble-user') ? JSON.parse(last.dataset.step) : null; } catch { /* my115: a damaged step line is skipped */ }
    // my86: remember when this time-left guess first appeared, so it can count down
    // my131: the newest job line written since Michael's last message
    const allJ = [...messagesEl.querySelectorAll('.bubble-user, .bubble-assistant .bubble-content[data-job]')];
    const lastJ = allJ[allJ.length - 1];
    jobData = lastJ && !lastJ.classList.contains('bubble-user') ? lastJ.dataset.job || '' : '';
    const key = stepData ? JSON.stringify(stepData) : '';
    if (key !== estKey) { estKey = key; estAt = Date.now(); }
    drawStep();
  }, 150);
}
let stepDrawn = '';   // my82: only redraw when the step changed
let runStart = 0;   // my84
function plainAction(t) {
  if (!t || t.at < runStart) return '';
  const i = t.input || {}, base = (p) => String(p || '').split('/').pop();
  switch (t.name) {
    case 'Bash': return i.description || 'Running a command';
    case 'Read': return `Reading ${base(i.file_path)}`;
    case 'Edit': case 'MultiEdit': case 'Write': case 'NotebookEdit': return `Changing ${base(i.file_path || i.notebook_path)}`;
    case 'Grep': case 'Glob': return 'Searching the files';
    case 'WebFetch': return 'Reading a web page';
    case 'WebSearch': return 'Searching the web';
    case 'Agent': case 'Task': return `Helper: ${i.description || 'working'}`;
    case 'Skill': return `Loading my ${i.skill || ''} rules`;
    default: return String(t.name || '').startsWith('mcp__') ? 'Using a connected service' : String(t.name || '');
  }
}
// my86 (Michael 12 Nov): 'Estimated time before I'll need you', counting down from my guess in the 5th STEP field
// ("about 3 min", "2-4 min", "30 sec"); text it cannot read is shown as written; no guess = 'working it out'.
function estText(raw) {
  const lead = "Estimated time before I'll need you: ";
  const g = String(raw || '').replace(/\s*left\s*$/i, '').trim();
  if (!g) return lead + 'working it out';
  const m = g.match(/(\d+(?:\.\d+)?)(?:\s*(?:-|to)\s*(\d+(?:\.\d+)?))?\s*(h|hour|hours|hr|min|mins|minute|minutes|m|s|sec|secs|seconds)\b/i);
  if (!m) return lead + g;
  const u = m[3].toLowerCase(), per = u.startsWith('h') ? 3600 : u.startsWith('s') ? 1 : 60;
  const secs = Number(m[2] || m[1]) * per - (Date.now() - estAt) / 1000;
  if (secs <= 20) return lead + 'any moment now';
  if (secs < 90) return lead + 'about 1 min';
  return lead + `about ${Math.round(secs / 60)} min`;
}
const mmss = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
function hideStrip() { strip.classList.add('hidden'); stepDrawn = ''; drawBar(false, false, 0, 0, '', '', 0); }
let wasRunning = false;   // my92: fold the box again once a job has ended
// my103 (Michael 15 Nov: it always said 'working it out'): with no guess from Claude, guess from how long this chat's last jobs took
// (the middle one of the last 15 runs, 2 min until 3 runs are known) and say it is a guess.
const RT = 'haai-run-times';
const runTimes = () => { try { const l = JSON.parse(localStorage.getItem(RT) || '[]'); return Array.isArray(l) ? l.filter((x) => x > 0) : []; } catch { return []; } };
function noteRunEnd(ms) {
  if (ms < 10000 || ms > 3600000) return;
  try { localStorage.setItem(RT, JSON.stringify([...runTimes(), Math.round(ms)].slice(-15))); } catch { /* storage full: no memory this time */ }
}
function guessText(took) {
  const lead = "Estimated time before I'll need you: ";
  const l = runTimes().sort((a, b) => a - b);
  const typ = l.length >= 3 ? l[Math.floor(l.length / 2)] : 120000;
  const left = typ - took;
  if (left > 90000) return lead + `about ${Math.round(left / 60000)} min (a guess)`;
  if (left > 20000) return lead + 'about 1 min (a guess)';
  return lead + 'a little longer than usual (a guess)';
}
function foldIfEnded() { if (!wasRunning && S.isRunning) document.body.classList.add('h111-tools');   // my112: a new job starts with my tool blocks folded away again, on every device
  if (wasRunning && !S.isRunning && runStart) { noteRunEnd(Date.now() - runStart); lastTook = Date.now() - runStart; } if (wasRunning && !S.isRunning && S.boxOpen) { S.boxOpen = false; const q = document.querySelector('.h4-queue'); if (q) q.classList.add('h6-shut'); } wasRunning = !!S.isRunning; }
function drawStep() {
  foldIfEnded();
  if (!S.isRunning) { runStart = 0; hideStrip(); return; }
  if (!runStart) { runStart = Date.now(); replyStarted(); }   // my138: the 5-hour figure at the start of this reply
  const n = Number(stepData && stepData[0]), t = Number(stepData && stepData[1]);
  const hasStep = !!stepData && t >= 2 && n >= 1;
  const took = Date.now() - runStart;
  if (!hasStep && took < 5000) {   // my111: the bar says Working at once (the full box still waits 5 s)
    strip.classList.add('hidden'); stepDrawn = '';
    drawBar(true, false, 0, 0, plainAction(S.lastTool), '', took); return;
  }
  const act = plainAction(S.lastTool);
  const live = [act ? `Now: ${act}` : '', `${mmss(took)} so far`].filter(Boolean).join(' · ');
  let est = estText(hasStep ? stepData[4] : '');
  if (est.endsWith('working it out')) est = guessText(took);   // my103
  drawBar(true, hasStep, n, t, (hasStep && stepData[2]) || act, est, took);   // my89
  // my207 (his Look C): the opened box = one card for each one working; mine first, with my steps as dots
  strip.classList.remove('hidden');
  const j = jobText(), c = turnTools(), msgs = wgoData().msgs, left = est.replace(/^Estimated time before I'll need you: /, '');
  const lines = [];
  if (j) lines.push({ lab: 'Job:', t: j });
  lines.push(hasStep ? { lab: `Step ${n} of ${t}:`, t: stepData[2] || '' } : { lab: 'Working', t: '' });
  lines.push({ lab: 'Now:', t: [act, `${mmss(took)} so far`, plural(c.all, 'tool', 'tools')].filter(Boolean).join(' · ') });
  if (hasStep && stepData[3]) lines.push({ lab: 'Next:', t: stepData[3] });
  if (msgs) lines.push({ lab: 'Waiting:', t: `${msgs} message${msgs === 1 ? '' : 's'} you sent while I work` });
  void live; void usedThisReply;
  drawWorkers(strip, { who: 'Claude (this chat)', right: /(min|sec|hour|hours)$/.test(left) ? `${left} left` : left, dots: hasStep && t <= 20 ? [n, t] : null, lines }, bgList);
  void wgoData; void bars; void sNow; void sLive; void sEst; void sNext; void stepDrawn;
}
every(1000, drawStep);   // my115: the one shared page timer   // my84: every second, for the ticking time (was 2 s)
new MutationObserver(() => { scanSteps(); }).observe(messagesEl, { childList: true });

// ── 20. Morning brief (my70, his Look E): ONE short grey line inside the chat, first open after waking;
//    it scrolls away with the chat (was a big card above the typing box that only went when he typed) ──
const briefLine = mk('div', 'h2-brief-line');
let briefLive = false, briefTimer = null;
const placeBrief = () => { if (briefLive && !briefLine.isConnected) messagesEl.append(briefLine); };
new MutationObserver(() => {
  if (!briefLive) return;
  if (briefLine.isConnected) {   // he has sent something after it: finished with, never put back after a rebuild
    for (let n = briefLine.nextElementSibling; n; n = n.nextElementSibling) if (n.classList.contains('bubble-user')) { briefLive = false; return; }
  } else { clearTimeout(briefTimer); briefTimer = setTimeout(placeBrief, 600); }   // chat rebuilt: wait until it settles
}).observe(messagesEl, { childList: true });
export function onBriefMessage(msg) {
  const b = msg.brief;
  if (!b) return;
  if (localStorage.getItem('brief-seen') === String(b.wokeAt)) return;
  localStorage.setItem('brief-seen', String(b.wokeAt));
  const hr = new Date().getHours();
  const parts = [hr < 12 ? 'Good morning' : hr < 18 ? 'Good afternoon' : 'Good evening', `Home: ${b.home}`];
  if (b.sleptMin != null) parts.push(`Slept ${Math.floor(b.sleptMin / 60)} h ${String(b.sleptMin % 60).padStart(2, '0')}`);
  parts.push(`Waiting for you: ${b.waiting}`);
  if (b.checks) parts.push(`Checks for today: ${b.checks}`);   // my79 H10
  if (b.expire && b.expire.text) parts.push(`Next to expire: ${b.expire.text}`);   // my79 H11
  if (b.packed) parts.push(`${b.packed} old chat${b.packed === 1 ? '' : 's'} packed`);   // my93 I2
  if (b.overnight) { parts.push(`Overnight jobs started: ${b.overnight}`); if (S.ws && S.isConnected) S.ws.send(JSON.stringify({ type: 'overnight_clear' })); }
  briefLine.textContent = '☀️ ' + parts.join(' · ');
  briefLive = true;
  briefLine.remove();
  placeBrief();
}
