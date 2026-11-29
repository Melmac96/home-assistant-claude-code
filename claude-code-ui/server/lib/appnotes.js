/*
 * my180 (Michael 29 Nov 2026, app notes plan A): Alf Ai's own notes. Every app's notes live on ONE shared Home Assistant
 * to-do list (todo.app_notes, "App Notes"); each line starts with its app in square brackets, e.g. "[Alf Ai] ...".
 * Alf Ai's Settings shows only the "[Alf Ai]" lines, with Add, Change and Remove. Claude and the Claude app read the same list.
 */
import { SUPERVISOR_URL } from './config.js';
import { log } from './log.js';

const LIST = 'todo.app_notes';
const TAG = '[Alf Ai] ';

async function call(service, data, withAnswer) {
  const res = await fetch(`${SUPERVISOR_URL}/core/api/services/todo/${service}${withAnswer ? '?return_response' : ''}`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${process.env.SUPERVISOR_TOKEN}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ entity_id: LIST, ...data }),
    signal: AbortSignal.timeout(15000),
  });
  if (!res.ok) throw new Error(`Home Assistant said ${res.status}`);
  return withAnswer ? res.json() : null;
}

export async function appNotesList() {
  try {
    const r = await call('get_items', {}, true);
    const all = ((r.service_response || {})[LIST] || {}).items || [];
    return { items: all.filter((x) => (x.summary || '').startsWith(TAG)).map((x) => ({ id: x.uid, text: x.summary.slice(TAG.length) })) };
  } catch (e) {
    log('WARN', `app notes list failed: ${e.message}`);
    return { items: [], error: 'The notes list could not be read just now.' };
  }
}

export async function appNotesOp(msg) {
  const text = String(msg.text || '').trim().slice(0, 600);
  const id = String(msg.id || '').slice(0, 64);
  try {
    if (msg.op === 'add' && text) await call('add_item', { item: TAG + text });
    else if (msg.op === 'edit' && id && text) await call('update_item', { item: id, rename: TAG + text });
    else if (msg.op === 'remove' && id) await call('remove_item', { item: id });
    else return { ...(await appNotesList()), error: 'unknown change' };
  } catch (e) {
    log('WARN', `app notes ${msg.op} failed: ${e.message}`);
    return { ...(await appNotesList()), error: 'Home Assistant did not take that change.' };
  }
  return appNotesList();
}
