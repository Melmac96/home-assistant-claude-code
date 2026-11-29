/*
 * my177 (Michael 29 Nov 2026): MODEL SWITCHING. The chat runs on Opus on Medium (his default, his A). Claude hands side
 * jobs of a few steps to Sonnet helpers (his Q1 C), never health, money, security, his rules, app builds or house changes
 * (Q2 B). When a job needs more, Claude writes  ⟦LEVEL|high|kind⟧  and the next messages of that job run on Opus at that
 * level, whatever model he picked (Q4 B); ⟦LEVEL|back⟧ or a ⟦DONE|..⟧ card puts it back to his choice. A step-up left
 * behind clears itself after 3 hours. The working bar shows a small grey line for both (Q3 A).
 */
import { readFileSync, writeFileSync, renameSync } from 'fs';
import path from 'path';
import { DATA_DIR } from './config.js';

const FILE = path.join(DATA_DIR, 'haai-stepup.json');
const MAX_MS = 3 * 60 * 60 * 1000;
const ORDER = ['low', 'medium', 'high', 'xhigh', 'max'];
const LEVEL = /⟦LEVEL\|([^⟧\n]*)⟧/;

export function getStepUp() {
  try {
    const j = JSON.parse(readFileSync(FILE, 'utf8'));
    if (!ORDER.includes(j.level) || Date.now() - j.at > MAX_MS) return null;
    return { level: j.level, kind: String(j.kind || '') };
  } catch { return null; }
}
function save(v) { writeFileSync(FILE + '.tmp', JSON.stringify(v)); renameSync(FILE + '.tmp', FILE); }

// Read one reply text block; returns the new state when it changed (for the page), otherwise undefined.
export function noteStepUpText(text) {
  const s = String(text || '');
  const m = s.match(LEVEL);
  if (m) {
    const [lv, kind] = m[1].split('|').map((x) => x.trim());
    if (lv === 'back') { save({ level: null, at: 0 }); return null; }
    if (['high', 'xhigh', 'max'].includes(lv)) { const v = { level: lv, kind: (kind || '').slice(0, 60), at: Date.now() }; save(v); return { level: v.level, kind: v.kind }; }
  }
  if (/⟦DONE\|/.test(s) && getStepUp()) { save({ level: null, at: 0 }); return null; }
  return undefined;
}

// The model and effort this turn really runs on (a Claude account only; free chats are left alone).
export function applyStepUp(model, effort) {
  const su = getStepUp();
  if (!su) return { model, effort };
  const cur = ORDER.indexOf(effort || 'medium');
  return { model: 'opus', effort: ORDER.indexOf(su.level) > cur ? su.level : effort };
}

export function modelPrompt() {
  const su = getStepUp();
  return [
    'MODEL SWITCHING (Alf Ai, Michael 29 Nov): you run on Opus 5.5 on Medium.',
    'SIDE JOBS TO SONNET (his choice): a separate side job of a few steps or more that stands on its own (a search through files, a long check, a tidy-up, filing, a summary of a long output)',
    'goes to a helper: the Agent tool with model "sonnet", its description starting "[Sonnet] ". One-line answers and quick looks stay with you (a helper rereads everything, which costs more).',
    'NEVER give a helper anything about health, money, home security, passwords, his rules, building or changing his apps, or changing the house, or anything you are unsure about: those stay with you on Opus.',
    'STEP UP (his choice): when a job needs more thought than Medium (a long multi-step build, debugging that is not obvious, a risky change, a big design, something that already went wrong once), put this line on its own line directly under your bold heading:',
    '⟦LEVEL|high|kind⟧ (kind = 1-3 plain words). His next messages of that job then run on Opus on High. When that job is finished, put ⟦LEVEL|back⟧ under your heading (a ⟦DONE|..⟧ card also puts it back).',
    su ? `This job is stepped up now: Opus on ${su.level} for ${su.kind || 'this job'}. Remember ⟦LEVEL|back⟧ when it is finished.` : 'Write nothing about the level when it is not needed.',
  ].join(' ');
}
