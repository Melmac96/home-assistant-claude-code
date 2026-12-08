/*
 * The WebSocket: connecting, reconnecting, authentication, and the dispatch of
 * every message the server sends.
 */
import { onQuickMessage } from './quick.js';   // my28
import { onHomeHealth } from './homehealth.js';   // my34
import { onBgJobs } from './batch2.js';   // my162
import { onKeepMessage } from './keep.js';   // my35
import { onExtrasMessage } from './extras.js';   // my40
import { onSearchResults } from './sessions.js';   // my28
import { S } from './state.js';
import { isOtherChat, onChatsMessage, dispatch } from './multichat.js';   // my58, my77
import { updateUsage, noteReply } from './usage.js';   // my45
import { showAccounts, showAccountResult, showStats } from './accounts.js';
import { showAccountDetails } from './accpage.js';   // my148
import { showPairCode, showDevices } from './devices.js';
import { appendLimitNotice, hideAcBanner, refreshBgTasksStrip, showAcBanner } from './banners.js';
import { clearScreen } from './commands.js';
import { setStatus, updateSendBtn } from './composer.js';
import { closePermission, dropDialog, showPermissionPrompt, showUserDialog } from './dialogs.js';
import { messagesEl, promptInput, dialogOverlay, permOverlay } from './dom.js';   // my82, my85, my115
import { attachments } from './attachments.js';   // my115
import { keepItems } from './keep.js';   // my115
import { autoContinueToggle, loginBtn, loginCodeForm, loginCodeInput, loginDesc, loginScreen, loginTitle, loginUrlEl, loginUrlSect, loginWaiting, modelSelect, permModeSelect, sessionsPanel, wsUrl } from './dom.js';
import { relinkRenderedBubbles } from './links.js';
import { announcePresence, applyNotifyState, attentionCue, showNotifyTestResult } from './notify.js';
import { applyModelCatalog, ensureModelOption, updateCtxHint } from './model.js';
import { renderSessions } from './sessions.js';
import { setAutoContinueSupported } from './settings.js';
import { hideThinking, showThinking } from './thinking.js';
import { appendAgentReport, appendAssistantText, appendCompactedDivider, appendErrorBubble, appendInfoLine, appendResultLine, appendTaskNotice, appendToolResult, appendToolUse, appendUserBubble, endToolGroup, renderHistory, countBubbles } from './transcript.js';   // my115 countBubbles
import { afterHistory, endsAtBottom } from './scrollmem.js';   // my73, my82
import { afterHistory74, onMy74Message, flushOutbox } from './my74.js';   // my74, my115 flushOutbox
import { promptAcked, runStateAnswer, linkDropped } from './send.js';   // my115
import { afterHistory79, onMy79Message } from './my79.js';   // my79
import { onMy93Message } from './my93.js';   // my93
import { onMy96Message } from './my96.js';   // my96
import { onMy97Message } from './my97.js';   // my97

// ── my82: long chats ─────────────────────────────────────────────────────
// A long chat first draws only its newest part (about the last 120 items, starting at one of his
// messages). The rest is drawn the moment he scrolls up or taps the line, and his place is kept.
// Only for one chat on screen, and only when the chat will be shown at the bottom.
const TAIL = 120;
let olderItems = null;
let fingerAt = 0;
const olderLine = document.createElement('button');
olderLine.type = 'button';
olderLine.className = 'older-line';
olderLine.textContent = 'Earlier messages: scroll up or tap here';
olderLine.onclick = () => expandOlder();

function drawHistory(msg) {
  const items = msg.items || [];
  olderItems = null;
  S.olderBubbles = 0;
  olderLine.remove();
  let cut = 0;
  if (items.length > TAIL + 30 && !messagesEl.classList.contains('mc-on') && !(S.chatList && S.chatList.length > 1) && endsAtBottom(msg)) {
    for (let i = items.length - TAIL; i < items.length; i++) if (items[i].kind === 'user') { cut = i; break; }
  }
  if (!cut) { renderHistory(items); return; }
  renderHistory(items.slice(cut), items.slice(0, cut));
  olderItems = items;
  S.olderBubbles = countBubbles(items.slice(0, cut));   // my115: counted, not drawn
  messagesEl.prepend(olderLine);
}

function expandOlder() {
  const items = olderItems;
  olderItems = null;
  S.olderBubbles = 0;
  const shown = olderLine.isConnected;
  olderLine.remove();
  if (!items || !shown || messagesEl.classList.contains('mc-on')) return;
  const fromBottom = messagesEl.scrollHeight - messagesEl.scrollTop;
  S.stickToBottom = false;
  renderHistory(items);
  afterHistory74();
  afterHistory79();
  messagesEl.scrollTop = messagesEl.scrollHeight - fromBottom;
}
S.expandOlder = () => { if (olderItems) expandOlder(); };
['touchstart', 'touchmove', 'wheel', 'keydown', 'pointerdown'].forEach((e) => messagesEl.addEventListener(e, () => { fingerAt = Date.now(); }, { passive: true }));
messagesEl.addEventListener('scroll', () => {
  if (olderItems && Date.now() - fingerAt < 1500 && messagesEl.scrollTop < messagesEl.clientHeight) expandOlder();
}, { passive: true });

// ── WebSocket ─────────────────────────────────────────────────────────────

// my12 (2026-11-01): one reconnect timer, fast first retry, and a check when the page comes back to the front.
// A phone that slept leaves a dead socket that can still look open, so after 5 s away the socket is replaced at once.
let reconnectTimer = null;
let reconnectTries = 0;
let hiddenAt = 0;

function scheduleReconnect() {
  if (reconnectTimer) return;
  const wait = reconnectTries === 0 ? 300 : Math.min(3000, 600 * reconnectTries);
  reconnectTries++;
  reconnectTimer = setTimeout(() => { reconnectTimer = null; connect(); }, wait);
}

export function connect() {
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  if (S.ws && (S.ws.readyState === WebSocket.OPEN || S.ws.readyState === WebSocket.CONNECTING)) return;
  // my88: an open page says what it already has, so the server sends only what is new (one chat on screen only)
  const h = S.hist;
  const one = !messagesEl.classList.contains('mc-on') && !(S.chatList && S.chatList.length > 1);
  const ws = new WebSocket(h && one && h.items.length ? `${wsUrl}?sid=${encodeURIComponent(h.sid)}&n=${h.items.length}&h=${encodeURIComponent(h.h || '')}` : wsUrl);
  S.ws = ws;

  // my115: a link that hangs while connecting is given 10 s, then closed and tried again (it could stay red for ever)
  const openTimer = setTimeout(() => { if (S.ws === ws && ws.readyState === WebSocket.CONNECTING) { try { ws.close(); } catch { /* below */ } if (S.ws === ws) { S.ws = null; scheduleReconnect(); } } }, 10000);
  ws.onopen    = () => { clearTimeout(openTimer); if (S.ws !== ws) return; reconnectTries = 0; lastHeard = Date.now(); S.isConnected = true;  setStatus('connected'); announcePresence(); };
  ws.onclose   = () => { clearTimeout(openTimer); if (S.ws !== ws) return; S.isConnected = false; S.isRunning = false; setStatus('disconnected'); updateSendBtn(); linkDropped(); scheduleReconnect(); };
  ws.onerror   = () => ws.close();
  ws.onmessage = (e) => {
    if (S.ws !== ws) return;
    lastHeard = Date.now();
    let msg;
    try { msg = JSON.parse(e.data); } catch { console.warn('Alf Ai sent something this page could not read'); return; }   // my115
    try { handleServerMessage(msg); } catch (err) { console.error(`showing a ${msg && msg.type} message failed`, err); }   // my115: one bad message never stops the rest
  };
}

function replaceSocket() {
  const old = S.ws;
  S.ws = null;
  try { old.onclose = null; old.onerror = null; old.onmessage = null; old.close(); } catch { /* ignore */ }
  S.isConnected = false; setStatus('disconnected'); connect();
}

function pageBack() {
  const away = hiddenAt ? Date.now() - hiddenAt : 0;
  hiddenAt = 0;
  if (!S.ws || S.ws.readyState === WebSocket.CLOSED || S.ws.readyState === WebSocket.CLOSING) { connect(); return; }
  if (S.ws.readyState === WebSocket.OPEN && away > 5000) replaceSocket();
}

// my88: the Alf Ai phone app calls this when it comes back to the front, instead of reloading the whole page.
window.haaiReconnect = (awayMs) => { hiddenAt = Date.now() - (Number(awayMs) || 10000); pageBack(); };

// my88: heartbeat. Every 30 s while Alf Ai is on screen the page asks the server for a sign of life. If nothing at
// all has come back 10 s later, the link is dead (it can still look open after Wi-Fi changes), so it is replaced.
let lastHeard = 0;
setInterval(() => {
  if (document.hidden || !S.ws || S.ws.readyState !== WebSocket.OPEN) return;
  const asked = Date.now();
  try { S.ws.send(JSON.stringify({ type: 'ping', t: asked })); } catch { /* replaced below */ }
  setTimeout(() => {
    if (!document.hidden && S.ws && S.ws.readyState === WebSocket.OPEN && lastHeard < asked) replaceSocket();
  }, 10000);
}, 30000);
document.addEventListener('visibilitychange', () => { if (document.hidden) hiddenAt = Date.now(); else pageBack(); });
window.addEventListener('pageshow', () => pageBack());
window.addEventListener('online', () => pageBack());

export function setAuthenticated(authenticated) {
  if (authenticated) {
    loginScreen.classList.add('hidden');
  } else {
    loginScreen.classList.remove('hidden');
    // Default (first-time / signed-out) copy; showReauth() overrides for expiry.
    loginTitle.textContent = 'Connect to Anthropic';
    loginDesc.textContent = 'Sign in to your Anthropic account to use Claude.';
    loginBtn.classList.remove('hidden');
    loginUrlSect.classList.add('hidden');
    loginCodeForm.classList.add('hidden');
    loginWaiting.classList.add('hidden');
    loginBtn.disabled = false;
    loginBtn.textContent = 'Sign in with Anthropic';
  }
}

// Credentials expired (or were rejected) mid-use — surface the login screen with
// a re-auth message so there's a clear button to sign in again.
export function showReauth(subscription) {
  setAuthenticated(false);
  if (subscription === false) {
    // API-key auth: a device-flow login won't help, so point at the option.
    loginTitle.textContent = 'Authentication failed';
    loginDesc.textContent = 'Your Anthropic API key was rejected — check it in the app options.';
    loginBtn.classList.add('hidden');
  } else {
    loginTitle.textContent = 'Session expired';
    loginDesc.textContent = 'Your Claude sign-in has expired. Sign in again to continue.';
  }
}

loginBtn.onclick = () => {
  loginBtn.disabled = true;
  loginBtn.textContent = 'Opening…';
  S.ws.send(JSON.stringify({ type: 'auth_login' }));
};

loginCodeForm.onsubmit = (e) => {
  e.preventDefault();
  const code = loginCodeInput.value.trim();
  if (!code) return;
  S.ws.send(JSON.stringify({ type: 'auth_code', code }));
  loginCodeForm.classList.add('hidden');
  loginWaiting.classList.remove('hidden');
};

export function handleServerMessage(msg) {
  if (onChatsMessage(msg)) return;   // my58: chat list, New chat question, limits
  if (isOtherChat(msg)) return;   // my58: this message is about a chat you are not looking at
  dispatch(msg, handleOne);   // my77: drawn for its own chat (all chats together in one window)
}

// my85: after a Alf Ai update an open page only reconnected and kept running its OLD code (Michael did not see
// the my84 progress box). On every (re)connect, ask for the page again; if it now points at a different
// v/<fingerprint>/, reload as soon as nothing is running and the typing box is empty (checked every 5 s).
const MY_VER = (import.meta.url.match(/\/v\/([0-9a-f]{10})\//) || [])[1];
let newPageTimer = null;
function checkNewPage() {
  if (!MY_VER || newPageTimer) return;
  fetch(location.pathname.replace(/[^/]*$/, ''), { cache: 'no-store' }).then(r => r.ok ? r.text() : '')
    .then(html => {
      if (!html || !/\bv\/[0-9a-f]{10}\//.test(html) || html.includes(`v/${MY_VER}/`)) return;
      const tryReload = () => {
        // my115: never while photos, kept items, a pop-up or a question card are waiting on screen (they were lost)
        if (S.isRunning || promptInput.value.trim() || document.querySelector('.answer-own textarea:focus, textarea:focus')) return;
        if (attachments.length || keepItems.length || document.querySelector('.start-check, .h74-wait')) return;
        if (!dialogOverlay.classList.contains('hidden') || !permOverlay.classList.contains('hidden')) return;
        clearInterval(newPageTimer);
        location.reload();
      };
      newPageTimer = setInterval(tryReload, 5000);
      tryReload();
    }).catch(() => {});
}

function handleOne(msg) {
  switch (msg.type) {
    case 'connected': checkNewPage(); break;   // my85
    case 'session':   break;

    case 'config':
      // Server-provided default permission mode for new chats. The user's own
      // saved choice (localStorage) always wins.
      if (!localStorage.getItem('permMode') && msg.defaultPermMode) {
        permModeSelect.value = msg.defaultPermMode;
      }
      // Auto-continue state is server-owned (persisted in /data), so the server
      // is the source of truth — just reflect it.
      if (msg.autoContinue != null) autoContinueToggle.checked = !!msg.autoContinue;
      setAutoContinueSupported(msg.autoContinueSupported !== false);
      break;

    case 'notify_state':
      applyNotifyState(msg);
      break;

    case 'notify_test':
      showNotifyTestResult(msg);
      break;

    case 'auth_status':
      setAuthenticated(msg.authenticated);
      break;

    case 'auth_expired':
      showReauth(msg.subscription);
      break;

    case 'slash_commands':
      S.pluginCommands = Array.isArray(msg.commands) ? msg.commands : [];
      break;

    case 'models':
      // The SDK's own model catalog — account-filtered, same list the CLI's
      // /model picker uses. Rebuilds the dropdown; the static options in
      // index.html are only the fallback shown before the first turn.
      applyModelCatalog(msg.models);
      break;

    case 'ha_links': {
      // Entity/automation link targets. These usually land just after the
      // history replay, so re-render already-rendered bubbles to pick up links.
      const had = S.haEntities.size;
      S.haEntities = new Set(Array.isArray(msg.entities) ? msg.entities : []);
      S.haAutomationIds = msg.automations || {};
      if (!had && S.haEntities.size) relinkRenderedBubbles();
      break;
    }

    case 'model':
      // The model actually in use, reported by the SDK init event
      if (msg.model) {
        S.realModel = msg.model; S.realEffort = msg.effort || '';   // my108: what the chat is really on
        queueMicrotask(() => window.dispatchEvent(new Event('haai-real-model')));
        ensureModelOption(msg.model);
        if (!localStorage.getItem('model')) modelSelect.value = msg.model;
      }
      break;

    case 'sessions':
      S.sessions = Array.isArray(msg.sessions) ? msg.sessions : [];
      if (!msg.chat || !S.chat || msg.chat === S.chat) S.activeSessionId = msg.activeId || null;   // my58
      if (!sessionsPanel.classList.contains('hidden')) renderSessions();
      break;

    case 'pong': break;   // my88: heartbeat answer (lastHeard is set for every message)
    case 'prompt_ack': promptAcked(msg.cid); break;   // my115: the server has his message
    case 'run_state': runStateAnswer(msg); break;     // my115: is that chat really still working?
    case 'draft_back':                                // my115: a message that could not go comes back into the box
      if (msg.text && !promptInput.value.includes(msg.text)) {
        promptInput.value = promptInput.value.trim() ? `${promptInput.value.trim()}\n\n${msg.text}` : msg.text;
        try { localStorage.setItem('draft', promptInput.value); } catch { /* storage full: the box still has it */ }
        appendInfoLine('Your message did not go, so it is back in the typing box. Send it again when you are ready.');
      }
      break;

    case 'history':
      // my88: only what is new since the page last had the chat. Nothing new = the page stays exactly as it is.
      if (msg.delta) {
        const h = S.hist;
        if (!h || h.sid !== msg.sid || h.items.length !== msg.from) {
          if (S.ws && S.isConnected) S.ws.send(JSON.stringify({ type: 'history_full' }));
          break;
        }
        if (!(msg.items || []).length) {
          h.h = msg.h;
          S.isRunning = !!msg.running;
          if (S.isRunning) showThinking(); else hideThinking();
          if (!msg.background) { S.backgroundTasks = []; refreshBgTasksStrip(); }
          updateSendBtn();
          flushOutbox();   // my115: messages waiting to send go now (they sat there when nothing new came back)
          break;
        }
        msg = { ...msg, items: h.items.concat(msg.items) };
      }
      drawHistory(msg);   // my82: a long chat draws its newest part first
      if (!msg.merge && msg.sid && Number.isInteger(msg.n) && (msg.items || []).length === msg.n) S.hist = { sid: msg.sid, items: msg.items, h: msg.h };   // my88
      afterHistory(msg);   // my73: open where he left it, on any device
      afterHistory74();   // my74: What's new card, job costs, messages waiting to send
      afterHistory79();   // my79: timed job cards, Checks for today card
      S.isRunning = !!msg.running;
      if (S.isRunning) showThinking();
      // The task list itself follows right behind, in the same greeting burst
      // (see ws-protocol.js's greet()) — this just avoids a flash of "nothing
      // running" in between for a run that is backgrounded.
      if (!msg.background) { S.backgroundTasks = []; refreshBgTasksStrip(); }
      updateSendBtn();
      break;

    case 'background_tasks':
      S.backgroundTasks = msg.tasks || [];
      refreshBgTasksStrip();
      break;

    case 'task_notice':
      appendTaskNotice(msg);
      break;

    case 'agent_report':
      appendAgentReport(msg);
      break;

    case 'cleared':
      clearScreen();
      S.isRunning = false;
      S.backgroundTasks = [];
      refreshBgTasksStrip();
      updateSendBtn();
      break;

    case 'user':
      // A prompt sent from another connected client/tab
      appendUserBubble(msg.text);
      // my109 (Michael 15 Nov, TV): a message sent on another device starts my work here too, so the working bar,
      // steps and 'Working…' show on every screen watching (the TV never sends, so it never knew before)
      if (!S.isRunning) { S.isRunning = true; showThinking(); updateSendBtn(); }
      break;

    case 'auth_url':
      // A login is in progress — make sure the login screen is up (it may be a
      // replay after a mid-login reconnect) and show the URL + code box.
      loginScreen.classList.remove('hidden');
      loginBtn.disabled = true;
      loginBtn.textContent = 'Waiting for sign-in…';
      loginUrlSect.classList.remove('hidden');
      loginUrlEl.href = msg.url;
      loginUrlEl.textContent = msg.url;
      loginCodeForm.classList.remove('hidden');
      loginCodeInput.focus();
      break;

    case 'text':
      hideThinking();
      appendAssistantText(msg.text, undefined, true);   // my115: drawn once per screen refresh
      break;

    case 'tool_use':
      hideThinking();
      S.lastAssistantBubble = null;
      appendToolUse(msg.id, msg.name, msg.input);
      S.lastTool = { name: msg.name, input: msg.input || {}, at: Date.now() };   // my84 progress box
      if ((msg.name === 'Agent' || msg.name === 'Task') && (/sonnet/i.test(String((msg.input || {}).model || '')) || /^\[Sonnet\]/i.test(String((msg.input || {}).description || '')))) S.sonnetHelper = { desc: String(msg.input.description || '').replace(/^\[Sonnet\]\s*/i, ''), at: Date.now() };   // my177
      break;

    case 'tool_result':
      appendToolResult(msg.id, msg.output, msg.isError, msg.answered);
      // Still running → Claude is deciding its next step
      if (S.isRunning) showThinking();
      break;

    case 'permission_request':
      hideThinking();
      attentionCue('Claude needs permission', msg.title || `Allow ${msg.toolName}?`);
      showPermissionPrompt(msg);
      break;

    case 'permission_resolved':
      // The server resolved this prompt without this tab's input: the mode was
      // switched to Bypass/Accept edits mid-run, it was answered on another
      // tab, or the run itself ended. closePermission() drops it from the
      // queue whether or not it was the one currently on screen — a prompt
      // queued behind another, resolved before its turn ever came, must not
      // pop up stale once it would have been shown.
      closePermission(msg.id);
      break;

    case 'result':
      noteReply();   // my45: counts replies for the allowance forecast
      hideThinking();
      S.lastAssistantBubble = null;
      appendResultLine(msg);
      S.usage.turns       += msg.turns       || 0;
      S.usage.cost        += msg.cost        || 0;
      S.usage.inputTokens  += msg.inputTokens  || 0;
      S.usage.outputTokens += msg.outputTokens || 0;
      S.usage.cacheReadTokens  += msg.cacheReadTokens  || 0;
      S.usage.cacheWriteTokens += msg.cacheWriteTokens || 0;
      if (msg.more) { showThinking(); break; }   // my26: an added message is still being answered
      S.isRunning = false;
      updateSendBtn();
      if (!msg.background) attentionCue('Claude finished', 'Your reply is ready.');
      break;

    case 'run_idle':   // my26: the added message was already answered inside the last turn
      hideThinking();
      S.isRunning = false;
      updateSendBtn();
      attentionCue('Claude finished', 'Your reply is ready.');
      break;

    case 'context_usage':
      S.ctxUsage = {
        totalTokens: msg.totalTokens || 0,
        maxTokens: msg.maxTokens || 0,
        autoCompactThreshold: msg.autoCompactThreshold || 0,
        autoCompactEnabled: !!msg.autoCompactEnabled,
      };
      updateCtxHint();
      break;

    case 'compacted':
      appendCompactedDivider(msg);
      break;

    case 'user_dialog':
      hideThinking();
      attentionCue('Claude has a question', msg.payload?.questions?.[0]?.question || 'Waiting for your answer');
      showUserDialog(msg);
      break;

    case 'user_dialog_cancelled':
      // Answered on another tab, or the turn was stopped — either way there's
      // nothing left to answer here.
      dropDialog(msg.id);
      break;

    case 'error':
      hideThinking();
      S.lastAssistantBubble = null;
      appendErrorBubble(msg.message);
      S.isRunning = false;
      updateSendBtn();
      break;

    case 'aborted':
      hideThinking();
      S.lastAssistantBubble = null;
      endToolGroup();
      S.isRunning = false;
      S.backgroundTasks = [];
      refreshBgTasksStrip();
      updateSendBtn();
      break;

    case 'auto_continue_state':
      autoContinueToggle.checked = !!msg.enabled;
      if (msg.supported != null) setAutoContinueSupported(!!msg.supported);
      if (!msg.enabled) hideAcBanner();
      break;

    case 'auto_continue_pending':
      S.limitOffer = null;
      showAcBanner(msg.resetsAt, msg.rateLimitType, msg.attempts);
      break;

    case 'auto_continue_cancelled':
      hideAcBanner();
      break;

    case 'limit_notice':
      appendLimitNotice(msg);
      break;

    case 'limit_offer':
      // A S.usage limit stopped the run and nothing is scheduled. Say when it
      // lifts, and offer to have the chat pick itself up then.
      S.limitOffer = { resetsAt: msg.resetsAt, supported: msg.supported !== false };
      showAcBanner(msg.resetsAt, msg.rateLimitType, 0, true);
      break;

    case 'limit_offer_cleared':
      S.limitOffer = null;
      hideAcBanner();
      break;

    case 'auto_continue_resuming':
      hideAcBanner();
      appendInfoLine('⏳ Usage limit reset — continuing automatically…');
      S.isRunning = true;
      updateSendBtn();
      showThinking();
      break;

    case 'auto_continue_gaveup':
      hideAcBanner();
      appendErrorBubble('Auto-continue stopped — still rate-limited after several attempts. Try again later.');
      S.isRunning = false;
      updateSendBtn();
      break;

    case 'quick': case 'waiting': case 'handover_status': case 'handover_ready': case 'self_update':   // my28, my33
      onQuickMessage(msg);
      break;

    case 'keep': case 'keep_error':   // my35
      onKeepMessage(msg);
      break;

    case 'stars': case 'prefs': case 'advisor': case 'refresh_result': case 'app_latest': case 'quota': case 'reminders': case 'brief': case 'screen_shot': case 'overnight': case 'quiet': case 'tv_pip': case 'ideas': case 'appnotes':   // my40, my45, my46 (brief was missing), my47, my48; my119: + tv_pip (mini TV) and ideas, never passed on before
      onExtrasMessage(msg);
      break;

    case 'cycle_moved': case 'cycle_stop': case 'cycle_warn':   // my90; my122: cycle_warn
      window.dispatchEvent(new CustomEvent('haai-cycle', { detail: msg }));
      break;

    case 'jobcost': case 'whatsnew': case 'turncost':   // my74, my111
      onMy74Message(msg);
      break;

    case 'timed': case 'dated_checks': case 'draft':   // my79
      onMy79Message(msg);
      break;

    case 'now_tv': case 'messages_list': case 'messages_new':   // my93
      onMy93Message(msg);
      break;

    case 'away_state':   // my96
      onMy96Message(msg);
      break;

    case 'lots_state':   // my97
      onMy97Message(msg);
      break;

    case 'moved': case 'peek':   // my198: Other chat button
      window.dispatchEvent(new CustomEvent('haai-my198', { detail: msg }));
      break;

    case 'home_health':   // my34
      onHomeHealth(msg);
      break;

    case 'stepup': S.stepUp = msg.stepup || null; break;   // my177
    case 'bg_jobs':   // my162: jobs running by themselves, live on the bar
      onBgJobs(msg);
      break;

    case 'search_results':   // my28
      onSearchResults(msg);
      break;

    case 'accounts':
      showAccounts(msg);
      break;

    case 'provider_stats':
      showStats(msg);
      break;

    case 'pair_code':
      showPairCode(msg);
      break;

    case 'devices':
      showDevices(msg);
      break;

    case 'account_result':
      showAccountResult(msg);
      break;

    case 'account_details':   // my148: one account's own page
      showAccountDetails(msg);
      break;

    case 'rate_limit':
      // Live usage telemetry: drives the two bars under the header.
      updateUsage(msg);
      break;
  }
}
