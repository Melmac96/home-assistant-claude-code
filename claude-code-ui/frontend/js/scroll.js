/*
 * Scrolling. Auto-scroll only when the user is already pinned to the bottom: if
 * they have scrolled up to read something, an incoming response must not yank them
 * back down.
 */
import { S } from './state.js';
import { messagesEl } from './dom.js';
import { markProgrammaticScroll, onMessagesScroll } from './promptnav.js';

export const SCROLL_STICK_PX = 80;   // within this many px of the bottom counts as "at bottom"

// Set while the transcript is being rebuilt wholesale (renderHistory), so the
// dozens of appends that rebuild does don't each drag the viewport around.

// Auto-hide the header on small screens: collapse it when scrolling down through
// a long chat (to reclaim space), slide it back in on any upward scroll (so the
// user doesn't have to scroll all the way to the top to reach settings). CSS
// keeps the header pinned on large screens.
export const headerEl = document.querySelector('.header');
export let lastScrollTop = 0;
export let headerLockTimer = null;

// Toggling the header changes the messages viewport height, which makes the
// browser re-clamp scrollTop and fire more scroll events — near the bottom that
// feeds back and oscillates the header. So after each toggle we ignore scroll
// events until the collapse/expand animation settles, then re-baseline.
export function setHeaderHidden(hidden) {
  if (window.ccuiPinching) return;   // my39: the chat reflowing under a pinch must not slide the top bar
  if (headerEl.classList.contains('header-hidden') === hidden) return;
  headerEl.classList.toggle('header-hidden', hidden);
  if (headerLockTimer) clearTimeout(headerLockTimer);
  headerLockTimer = setTimeout(() => {
    headerLockTimer = null;
    lastScrollTop = messagesEl.scrollTop;
  }, 350);
}

messagesEl.addEventListener('scroll', () => {
  onMessagesScroll();
  const st = messagesEl.scrollTop;
  const dist = messagesEl.scrollHeight - st - messagesEl.clientHeight;
  S.stickToBottom = dist <= SCROLL_STICK_PX;
  if (S.stickToBottom) held = false;   // my201: back at the bottom = follow as usual

  // Auto-hide is a small-screen affordance; CSS pins the header on wide screens.
  if (window.innerWidth >= 700) { lastScrollTop = st; return; }
  if (headerLockTimer) return;   // let a toggle settle before reacting again

  const delta = st - lastScrollTop;
  if (st < 40) setHeaderHidden(false);            // near the top → always show
  else if (dist < 90) { /* near the bottom → leave as-is (avoids clamp feedback) */ }
  else if (delta > 10) setHeaderHidden(true);     // clear downward move → hide
  else if (delta < -10) setHeaderHidden(false);   // clear upward move → reveal
  lastScrollTop = st;
});

// my201 (Michael 11 Dec 2026, Q1 B, Q2 A): a reply being written is followed only until its purple line (the top
// of the newest reply box) reaches the top of the screen; it then holds there while the rest fills in below. Only
// a reply that comes AFTER his last message counts. His finger, wheel or keys let go of the hold. Opening a chat
// with a new reply still goes to its end (my189, his choice).
const TOP_GAP = 8;   // px left above the purple line so it stays in sight
let held = false;
['touchstart', 'touchmove', 'wheel', 'keydown', 'pointerdown'].forEach((e) =>
  messagesEl.addEventListener(e, () => { held = false; }, { passive: true }));

function newestReplyTop() {
  for (let n = messagesEl.lastElementChild; n; n = n.previousElementSibling) {
    if (!n.classList.contains('bubble') || n.offsetParent === null) continue;   // tool rows, info lines, hidden chats
    if (n.classList.contains('bubble-user')) return null;
    if (n.classList.contains('bubble-assistant')) {
      return n.getBoundingClientRect().top - messagesEl.getBoundingClientRect().top + messagesEl.scrollTop - TOP_GAP;
    }
  }
  return null;
}

export function scrollBottom(force) {
  if (force) { S.stickToBottom = true; held = false; }
  if (S.suppressAutoScroll) return;
  if (S.stickToBottom || held) {
    markProgrammaticScroll();
    const end = messagesEl.scrollHeight - messagesEl.clientHeight;
    const top = force ? null : newestReplyTop();
    if (top != null && top < end) { held = true; messagesEl.scrollTop = Math.max(0, top); }
    else messagesEl.scrollTop = messagesEl.scrollHeight;
  }
}
