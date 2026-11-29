/*
 * my180 (Michael 29 Nov 2026, app notes plan A): Settings > Alf Ai notes. A full page like the ideas list, showing only
 * Alf Ai's lines from the shared App Notes list in Home Assistant. Add at the top; tap a note to Change or Remove
 * (Remove asks with a second tap). No pop-ups. The server does the writing (server/lib/appnotes.js).
 */
import { mk, wsSend } from './util.js';

const panel = mk('div', 'haai-ideas hidden');
const head = mk('div', 'haai-ideas-head');
const close = mk('button', 'haai-ideas-btn', 'Close'); close.type = 'button';
head.append(mk('div', 'haai-ideas-title', 'Alf Ai notes'), close);
const formBox = mk('div', 'haai-ideas-form');
const listBox = mk('div', 'haai-ideas-list');
panel.append(head, formBox, listBox);
document.body.append(panel);

let items = [];
let openId = '';
let askId = '';
let note = '';

function form(id, t) {
  formBox.textContent = '';
  formBox.append(mk('div', 'haai-ideas-sub', id ? 'Change note' : 'New note'));
  const ti = mk('textarea', 'haai-ideas-input'); ti.placeholder = 'Something Alf Ai should always know'; ti.rows = 4; ti.value = t;
  const row = mk('div', 'haai-ideas-row');
  const save = mk('button', 'haai-ideas-btn on', 'Save'); save.type = 'button';
  const cancel = mk('button', 'haai-ideas-btn', 'Cancel'); cancel.type = 'button';
  row.append(save, cancel);
  formBox.append(ti, row);
  save.onclick = () => {
    if (!ti.value.trim()) { note = 'Please write the note first.'; draw(); return; }
    wsSend({ type: 'appnotes_op', op: id ? 'edit' : 'add', id, text: ti.value.trim() });
    formBox.textContent = ''; openId = ''; note = 'Saving…'; draw();
  };
  cancel.onclick = () => { formBox.textContent = ''; };
  ti.focus();
}

function draw() {
  listBox.textContent = '';
  const add = mk('button', 'haai-ideas-btn on wide', '+ Add a note'); add.type = 'button';
  add.onclick = () => form('', '');
  listBox.append(add);
  if (note) listBox.append(mk('div', 'haai-ideas-note', note));
  if (!items.length && !note) listBox.append(mk('div', 'haai-ideas-t', 'No notes yet.'));
  for (const it of items) {
    const card = mk('div', 'haai-ideas-card');
    const t = mk('div', 'haai-ideas-t', it.text);
    t.onclick = () => { openId = openId === it.id ? '' : it.id; askId = ''; draw(); };
    card.append(t);
    if (openId === it.id) {
      const row = mk('div', 'haai-ideas-row');
      const e = mk('button', 'haai-ideas-btn', 'Change'); e.type = 'button';
      const r = mk('button', 'haai-ideas-btn' + (askId === it.id ? ' bad' : ''), askId === it.id ? 'Remove? tap again' : 'Remove'); r.type = 'button';
      e.onclick = () => form(it.id, it.text);
      r.onclick = () => { if (askId === it.id) { askId = ''; openId = ''; wsSend({ type: 'appnotes_op', op: 'remove', id: it.id }); } else { askId = it.id; draw(); } };
      row.append(e, r);
      card.append(row);
    }
    listBox.append(card);
  }
}

export function onAppNotes(msg) {
  items = msg.items || [];
  note = msg.error ? 'That did not work: ' + msg.error : '';
  if (!panel.classList.contains('hidden')) draw();
}

function openPanel() {
  document.getElementById('settings-panel')?.classList.add('hidden');
  panel.classList.remove('hidden'); openId = ''; askId = ''; note = 'Loading…'; formBox.textContent = ''; draw();
  wsSend({ type: 'appnotes_get' });
}
close.onclick = () => panel.classList.add('hidden');
document.getElementById('appnotes-open')?.addEventListener('click', openPanel);
