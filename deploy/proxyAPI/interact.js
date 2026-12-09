const urlParams = new URLSearchParams(window.location.search);
const gwId = urlParams.get('gwId');

let pollingStarted = false;
let ivrMenus = {};
let webrtcDomains = {};
let roomNameInfo = {};
// The room screen shows only a group of the listed platforms: 0 # leads to all of them.
let ivrWiden = false;
let browsingName = '';
let menuOptions = [];
let menuDisplayed = false;
const POLL_MS = 2000;
// Signature of the screen implied by the gateway state. Redrawing on every
// poll would clear a half-typed conference id and reset the scroll position,
// so the page only rebuilds when this value changes.
let lastScreen = null;
let currentLang = 'en';

// The branding may replace texts of a language, key by key.
if (typeof BRAND !== 'undefined' && BRAND.texts) {
  for (const [lang, texts] of Object.entries(BRAND.texts)) {
    if (TEXTS[lang]) Object.assign(TEXTS[lang], texts);
  }
}

let dark = localStorage.getItem('theme')
  ? localStorage.getItem('theme') === 'dark'
  : window.matchMedia('(prefers-color-scheme: dark)').matches;

const $ = (id) => document.getElementById(id);

const ICON_DOWNLOAD = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16l-5-5h3V4h4v7h3l-5 5zM5 18h14v2H5z"/></svg>';
const ICON_EXPAND = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h7v2H6v5H4V4zm9 0h7v7h-2V6h-5V4zM4 13h2v5h5v2H4v-7zm14 0h2v7h-7v-2h5v-5z"/></svg>';
const ICON_SHRINK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4v5H4V7h3V4h2zm6 0h2v3h3v2h-5V4zM4 15h5v5H7v-3H4v-2zm11 0h5v2h-3v3h-2v-5z"/></svg>';
const ICON_CAPTURE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3h6v2H5v4H3V3zm12 0h6v6h-2V5h-4V3zM3 15h2v4h4v2H3v-6zm16 0h2v6h-6v-2h4v-4zM12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6z"/></svg>';
const ICON_TRASH = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 7h12l-1 13H7L6 7zm3-3h6l1 2H8l1-2z"/></svg>';


// Messages are worth reading once — a gateway out of reach, a call that has
// ended — and then they are in the way. They fade on their own rather than
// sitting under the controls for the rest of the session.
let sayTimer = null;
function say(text) {
  const el = $('status');
  el.textContent = text || '';
  clearTimeout(sayTimer);
  if (text) sayTimer = setTimeout(() => { el.textContent = ''; }, 6000);
}

// A tooltip is centred on its element, which puts it off the page when the
// element sits near an edge - and where it sits depends on the text beside it.
// The side is therefore chosen as the pointer arrives, not written into the
// markup.
document.addEventListener('mouseover', (e) => {
  const el = e.target.closest('[data-tip]');
  if (!el) return;
  const box = el.getBoundingClientRect();
  const half = 0.5 * Math.min(window.innerWidth, 320);   // a tooltip's worst case
  delete el.dataset.tipAlign;
  if (box.left + box.width / 2 < half) el.dataset.tipAlign = 'left';
  else if (window.innerWidth - box.right + box.width / 2 < half) el.dataset.tipAlign = 'right';
}, true);

// defined early so the startup callback below can call it
function updateSlideControlsVisibility() {
  const ctrl = $('slide-controls');
  if (!ctrl) return;
  // Only in the meeting: the two connection screens have nothing to capture.
  ctrl.style.display = menuDisplayed ? 'flex' : 'none';
}

// The connector of a platform: its "browsing" field, or the key itself. Menus,
// room name hints and logos belong to the connector, so that several instances
// of one platform share them.
function browsingModule(key) {
  const val = webrtcDomains[key] || {};
  return val.browsing || key;
}

function getRoomNamePlaceholder() {
  const captureEl = $('key-capture');
  if (!captureEl) return '';
  const selectedInfo = browsingName && roomNameInfo[browsingModule(browsingName)] ? roomNameInfo[browsingModule(browsingName)] : null;
  const lang = currentLang;
  const fallback = TEXTS[lang].meetingFallback;
  return selectedInfo?.placeholder?.[lang] || selectedInfo?.placeholder?.en || fallback;
}

function updateRoomNameInputUi() {
  const captureEl = $('key-capture');
  const hintEl = $('room-name-hint');
  if (!captureEl) return;

  const selectedInfo = browsingName && roomNameInfo[browsingModule(browsingName)] ? roomNameInfo[browsingModule(browsingName)] : null;
  const lang = currentLang;
  const placeholder = getRoomNamePlaceholder();
  // {domain} in a hint is the host of the platform chosen.
  const domain = (webrtcDomains[browsingName] && webrtcDomains[browsingName].domain) || '';
  const hint = (selectedInfo?.hint?.[lang] || selectedInfo?.hint?.en || '').replaceAll('{domain}', domain);

  const labelEl = $('meeting-label');
  if (labelEl) labelEl.textContent = selectedInfo?.label?.[lang] || selectedInfo?.label?.en || TEXTS[currentLang].meetingLabel;

  captureEl.placeholder = captureEl.value ? '' : placeholder;
  if (hintEl) {
    hintEl.textContent = hint;
    hintEl.style.display = hint ? 'block' : 'none';
  }
}

// Redraws everything the language or the theme changes. The two connection
// screens are plain text; the in-meeting keys are relabelled where they exist.
function renderLangSwitch() {
  const t = TEXTS[currentLang];

  document.documentElement.lang = currentLang;
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';

  showLanguage(currentLang, TEXTS);

  const toggle = $('theme-toggle');
  toggle.textContent = dark ? '\u2600' : '\u263e';
  toggle.setAttribute('aria-pressed', String(dark));
  toggle.setAttribute('aria-label', dark ? t.themeToLight : t.themeToDark);

  $('title-text').textContent = t.title;
  $('platforms-subtitle').textContent = t.pickPlatform;
  $('waiting').textContent = t.waiting;
  $('name-edit').dataset.tip = t.editName;
  $('name-edit').setAttribute('aria-label', t.editName);
  $('name-save').textContent = t.save;
  $('name-cancel').textContent = t.cancel;
  $('room-name-label').textContent = t.roomName;
  $('room-uri-label').textContent = t.roomUri;
  $('btn-enter-label').textContent = t.join;

  const endBtn = $('btn-endcall');
  if (endBtn) {
    endBtn.textContent = t.hangUp;
    endBtn.dataset.tip = t.hangUpTitle;
  }
  $('confirm-title').textContent = t.confirmTitle;
  $('confirm-body').textContent = t.confirmBody;
  $('confirm-no').textContent = t.confirmNo;
  // Only while closed: with the dialog open the label is the question's own.
  if ($('confirm').hidden) $('confirm-yes').textContent = t.confirmYes;
  $('confirm-close').setAttribute('aria-label', t.close);

  // The button only does anything while content is being shared, which the
  // old one-word label gave no hint of.
  $('slide-title').textContent = t.slideTitle;
  // Icon and word: the icon catches the eye, the word settles what it means.
  $('slide-download').innerHTML = ICON_DOWNLOAD + '<span></span>';
  $('slide-download').lastChild.textContent = t.slideDownload;
  $('slide-discard').innerHTML = ICON_TRASH + '<span></span>';
  $('slide-discard').lastChild.textContent = t.slideDiscard;
  $('slide-close').setAttribute('aria-label', t.close);
  $('slide-close').dataset.tip = t.close;

  const ss = $('btn-slideShot');
  if (ss) {
    ss.innerHTML = ICON_CAPTURE + '<span></span>';
    ss.lastChild.textContent = t.capture;
  }
  paintCapture();

  updateRoomNameInputUi();
  showRoom();

  // The command labels come from config.json and are set when drawn: without
  // this they would stay in whichever language the screen was built in.
  if (menuDisplayed) renderMenuOptions();
  if (!$('screen-token').hidden) paintToken();
}

// Which of the two connection screens is up, or neither once in the meeting.
// Which of the three screens is up. The title, the room block, the hang-up
// button and the message line belong to the frame and stay put: which room is
// being driven, and the way out of it, matter on every screen.
function showScreen(name) {
  $('screen-platforms').hidden = (name !== 'platforms');
  $('screen-meeting').hidden = (name !== 'meeting');
  $('screen-token').hidden = (name !== 'token');
  $('screen-controls').hidden = (name !== null);

  // Renaming stops at the door of the conference: displayName goes into the
  // connector's URL when the browser starts, so changing it afterwards moves
  // nothing. This is where the page learns it is in — showRoom runs before
  // menuDisplayed turns true, so it cannot tell.
  if (name === null) {
    stopEditName();
    $('name-edit').hidden = true;
  }
}

// The room this page drives. Both values come from the same status poll that
// drives the screens, and read as pending until the call is up.
let roomName = '';
let roomUri = '';

// The gateway kind and the physical room it controls, both read from /status.
// A browser gateway has no SIP peer, so `known` in showRoom() leans on gwType
// instead of the peer fields, and the room line shows the physical name.
let gwType = '';
let physicalRoom = '';

// The name the conference shows. It starts out as the endpoint's own — which
// is why the two usually match — but it is a separate value, and the only one
// of the pair the room may change.
let displayName = null;

// Set once a hang-up has been asked for. The status poll clears room and
// browsing before gw_state turns to stopped, so without this the page would
// drop back to the platform list for a poll or two on its way out.
let leaving = false;

async function fetchDisplayName() {
  if (!gwId) return;
  try {
    const res = await fetch(apiUrl('/command'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ gw_id: gwId, payload: { command: 'displayName' } }),
    });
    if (!res.ok) return;
    const json = await res.json();
    displayName = json?.data?.displayName || json?.data?.displayname || '';
    showRoom();
  } catch (e) {
    // Left as null: the line then falls back to the endpoint's own name.
  }
}

async function sendDisplayName(name) {
  if (!gwId) return;
  await sendCommand('displayName', name, {
    startPolling: false,
  });
  displayName = name;
  showRoom();
}

function startEditName() {
  $('name-input').value = displayName || roomName || '';
  ['room-name', 'name-edit'].forEach((id) => { $(id).hidden = true; });
  ['name-input', 'name-save', 'name-cancel'].forEach((id) => { $(id).hidden = false; });
  $('name-input').focus();
  $('name-input').select();
}

function stopEditName() {
  ['name-input', 'name-save', 'name-cancel'].forEach((id) => { $(id).hidden = true; });
  $('room-name').hidden = false;
  // Left to showRoom and showScreen to decide: this only closes the field.
}

function showRoom() {
  const t = TEXTS[currentLang];
  const isBrowser = gwType === 'browser';
  // A browser gateway IS the endpoint: there is nothing to wait for, so the room
  // is "known" as soon as the gateway is up, not when a SIP peer calls in.
  const known = !!(roomName || roomUri) || isBrowser;
  $('room').classList.toggle('room--pending', !known);
  // In browser mode the line shows the physical room (the room the gateway
  // controls) — a static value, independent of the name the conference shows.
  $('room-name').textContent = isBrowser
    ? (physicalRoom || t.defaultRoom)
    : (displayName || roomName || t.connecting);
  $('room-uri').textContent = roomUri || t.connecting;
  // No SIP address to show in browser mode: the browser is the endpoint.
  $('room-uri-line').hidden = isBrowser;

  // Until an endpoint has called in there is nothing on the other end: a
  // platform key would go nowhere, and there is no call to hang up. The
  // screen stays readable, it just does not act yet.
  $('platforms').classList.toggle('is-waiting', !known);
  $('platforms').querySelectorAll('button').forEach((b) => { b.disabled = !known; });
  $('btn-endcall').disabled = !known;
  $('waiting').hidden = known;
  // Nothing to rename until an endpoint is on the line.
  if (!known) stopEditName();
  // Only before the conference is joined: displayName goes into the connector's
  // URL when the browser starts, so changing it afterwards would move nothing.
  // Reaching into the platform's own interface, the way the mic and chat
  // commands do, would take a route of its own in the connector.
  $('name-edit').hidden = !known || menuDisplayed || !$('name-input').hidden;

  showInCall(known);
}

// Which conference, on which platform. Drawn from here rather than with the
// commands: the commands are redrawn only when the screen changes, while this
// has to follow the poll — platform, room and endpoint arrive over several
// turns, and a line built once would show whichever of them had landed first.
function showInCall(roomKnown) {
  const line = $('in-call');
  const val = webrtcDomains[browsingName] || {};
  const platform = (val.name || browsingName || '').replace(/\s*\(.*\)$/, '').trim();

  // Nothing about the conference until the room itself is known: a page that
  // cannot say which room it drives has no business naming what that room
  // joined.
  line.hidden = !menuDisplayed || !platform || !roomKnown;
  if (line.hidden) return;

  $('in-call-name').textContent = platform;
  $('in-call-room').textContent = currentRoom || '';
  $('in-call-room').hidden = !currentRoom;

  const icon = $('in-call-icon');
  const src = `${apiUrl('/logo')}/${encodeURIComponent(browsingModule(browsingName))}?gw_id=${encodeURIComponent(gwId)}`;
  if (icon.getAttribute('src') !== src) {
    icon.hidden = true;
    icon.onload = () => { icon.hidden = false; };
    icon.onerror = () => { icon.hidden = true; };
    icon.src = src;
  }
}

const capture = $('key-capture');
updateRoomNameInputUi();

// The id stays in the field until the meeting screen replaces it: cleared at
// once, it read as lost while the gateway was still joining.
async function joinRoom() {
  if (!capture.value || $('btn-enter').disabled) return;
  let room = capture.value.trim();
  // An invitation link gives the room, and the meeting token for a meetings-only room.
  const link = invitationLink(room);
  if (link) {
    const domain = ((webrtcDomains[browsingName] || {}).domain || '').toLowerCase();
    if (domain && link.host !== domain) {
      const hint = $('room-name-hint');
      hint.textContent = TEXTS[currentLang].linkOtherPlatform(link.host);
      hint.classList.add('field__hint--error');
      hint.style.display = 'block';
      return;
    }
    room = link.room;
    pendingToken = link.token;
  }
  $('spinner').hidden = false;
  $('btn-enter').disabled = true;
  await sendRoomName(room);
  setTimeout(() => sendKey('#'), 450);
}

function invitationLink(value) {
  let url;
  try { url = new URL(value); } catch (e) { return null; }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
  const path = url.pathname.split('/').filter(Boolean);
  if (path.length !== 1) return null;
  return { host: url.host.toLowerCase(), room: decodeURIComponent(path[0]),
           token: tokenFromInput(url.searchParams.get('meetingToken') || '') };
}

// A meeting token as typed, or taken from a pasted invitation link.
function tokenFromInput(value) {
  const text = String(value || '').trim();
  const marker = text.indexOf('meetingToken=');
  const raw = marker >= 0 ? text.slice(marker + 'meetingToken='.length).split('&')[0] : text;
  const token = raw.toUpperCase();
  return /^[A-Z0-9]{1,64}$/.test(token) ? token : '';
}

let pendingToken = '';
let tokenReason = null;
let tokenRefusal = 'required';
let tokenFlow = false;
let tokenTimes = {};

const meetingClosed = (reason) => reason === 'early' || reason === 'over';

function atTime(ms) {
  if (!Number.isFinite(ms)) return '';
  try {
    return new Intl.DateTimeFormat(currentLang, { dateStyle: 'medium', timeStyle: 'short' }).format(ms);
  } catch (e) {
    return new Date(ms).toLocaleString();
  }
}

function showTokenScreen(reason, ui) {
  const first = $('screen-token').hidden;
  tokenFlow = true;
  tokenReason = reason;
  if (reason !== 'checking') tokenRefusal = reason;
  if (meetingClosed(reason)) tokenTimes = { startsAt: ui && ui.startsAt, endsAt: ui && ui.endsAt };
  showScreen('token');
  const val = webrtcDomains[browsingName] || {};
  $('token-platform').textContent = (val.name || browsingName || '').replace(/\s*\(.*\)$/, '').trim();
  $('token-room').textContent = currentRoom || '';
  if (reason === 'required' && pendingToken) {
    const token = pendingToken;
    pendingToken = '';
    submitToken(token);
    return;
  }
  paintToken();
  if (first && !meetingClosed(reason)) $('token-input').focus();
}

function paintToken() {
  const t = TEXTS[currentLang];
  $('token-label').textContent = t.tokenLabel;
  $('token-hint').textContent = t.tokenHint;
  $('btn-token-label').textContent = t.join;
  const closed = meetingClosed(tokenRefusal);
  $('token-message').textContent = tokenRefusal === 'early' ? t.meetingEarly(atTime(tokenTimes.startsAt))
    : tokenRefusal === 'over' ? t.meetingOver(atTime(tokenTimes.endsAt))
      : tokenRefusal === 'invalid' ? t.tokenInvalid : t.tokenRequired;
  $('token-input').parentElement.hidden = closed;
  $('btn-token').hidden = closed;
  const checking = tokenReason === 'checking';
  $('token-spinner').hidden = !checking;
  $('token-input').disabled = checking;
  $('btn-token').disabled = checking || !tokenFromInput($('token-input').value);
}

function submitToken(token) {
  if (!token) return;
  tokenReason = 'checking';
  paintToken();
  sendCommand('meetingToken', token, { startPolling: false });
}

$('token-input').addEventListener('input', paintToken);
$('token-input').addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  if (!$('btn-token').disabled) submitToken(tokenFromInput($('token-input').value));
});
$('btn-token').onclick = () => submitToken(tokenFromInput($('token-input').value));


capture.addEventListener('input', function() {
  this.placeholder = this.value ? '' : getRoomNamePlaceholder();
  if ($('room-name-hint').classList.contains('field__hint--error')) {
    $('room-name-hint').classList.remove('field__hint--error');
    updateRoomNameInputUi();
  }
});
capture.addEventListener('keydown', async function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    joinRoom();
  }
});

function apiUrl(path) {
  const url = `${window.location.protocol}//${window.location.hostname}${window.location.port ? ':' + window.location.port : ''}`;
  return `${url.replace(/\/$/, '')}${path}`;
}

async function sendEndCall() {
  // startPolling: the page leaves once the gateway reports the call over.
  return sendCommand('endCall', undefined, { startPolling: true });
}

// One request shape for every command. They differ only in what they send and
// whether the reply should start the status poll — sendKey and roomName only
// arm it on a submit key, since the gateway has nothing new to report until the
// entry is confirmed.
async function sendCommand(command, param1, { startPolling, param2 }) {
  const payload = { gw_id: gwId, payload: param2 === undefined ? { command, param1 } : { command, param1, param2 } };
  try {
    await fetch(apiUrl('/command'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    if (startPolling && !pollingStarted) { pollingStarted = true; setTimeout(checkGwStatus, 1000); }
  } catch (e) {
    // Nothing to announce: the switches are read back from the connector
    // either way, and the console has the detail.
    console.error('command failed:', command, e);
  }
}

// A submit key confirms an entry: only then is there something new to poll for.
const isSubmitKey = k => k === '#' || k === 'Enter';

async function sendKey(param1) {
  return sendCommand('sendKey', param1, {
    startPolling: isSubmitKey(param1),
  });
}

// The language of this page goes with the room: the meeting on the room screen opens in it.
async function sendRoomName(param1) {
  return sendCommand('roomName', param1, {
    startPolling: isSubmitKey(param1),
    param2: currentLang,
  });
}

async function sendChat(message) {
  return sendCommand('sendChat', message, {
    startPolling: true,
  });
}


async function fetchIvrConfigAndRestoreState() {
  if (!gwId) return;
  const reveal = () => { $('wrap').style.visibility = 'visible'; };
  // Whatever happens — a screen drawn, an error, a gateway that never answers —
  // the page becomes visible. A safety net rather than a delay: 1.5s is well
  // past a normal load.
  const net = setTimeout(reveal, 1500);
  try {
    const res = await fetch(apiUrl('/ivrConfig') + `?gw_id=${encodeURIComponent(gwId)}`);
    const data = await res.json();
    ivrMenus = data.menus || {};
    webrtcDomains = data.webrtc_domains || {};
    roomNameInfo = data.room_name_info || {};
    ivrWiden = data.widen === true;
    renderLangSwitch();
    const statusRes = await fetch(apiUrl('/status') + `?gw_id=${encodeURIComponent(gwId)}`);
    if (!statusRes.ok) { renderDomainButtons(); return; }
    const statusData = await statusRes.json();

    // The same response carries who is on the line. Reading it here rather than
    // waiting for the first poll is what keeps a reload from building itself in
    // stages: room, then conference, then logo, two seconds apart.
    roomName = statusData.data.peer_name || '';
    roomUri = statusData.data.peer_uri || '';
    gwType = statusData.data.gw_type || '';
    physicalRoom = statusData.data.physical_room || '';
    // Awaited: it answers in about half a second, and it changes the name on
    // screen. Left to resolve on its own it would rewrite the line after the
    // page had been shown, which reads as one more step. In browser mode the
    // peer fields are empty, so the condition also opens on the gateway kind.
    if (roomName || roomUri || gwType === 'browser') await fetchDisplayName();

    let bn = statusData.data.browsing;
    let rn = statusData.data.room;
    lastScreen = `${bn || ''}|${rn || ''}`;
    if (rn && bn) {
      menuOptions = (ivrMenus[browsingModule(bn)] && ivrMenus[browsingModule(bn)].options) ? ivrMenus[browsingModule(bn)].options : [];
      currentRoom = rn;
      browsingName = bn;
      // Awaited: it reads the connector's state before drawing, so leaving it
      // to run on its own would reveal the page mid-build.
      await renderMenuOptions();
    } else {
      bn ? showInputAndPrepareMenu(bn) : renderDomainButtons();
    }
  } catch(e) {
    say(TEXTS[currentLang].configError);
  } finally {
    clearTimeout(net);
    reveal();
  }
}

function renderDomainButtons() {
  const list = $('platforms');
  const domains = Object.entries(webrtcDomains);
  if (!domains.length) return;

  menuDisplayed = false;
  updateSlideControlsVisibility();
  showScreen('platforms');

  list.innerHTML = '';
  domains.forEach(([key, val], idx) => {
    // Still the key the gateway expects, even though the card no longer shows
    // it: a finger on the card replaces a digit on the keypad.
    const digit = String(idx + 1);

    // The name may carry its host in parentheses when no domain field is set.
    const rawName = val.name || key;
    const name = rawName.replace(/\s*\(.*\)$/, '').trim();
    const host = val.domain || (rawName.match(/\(([^)]+)\)\s*$/) || [])[1] || '';

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'platform';
    btn.setAttribute('aria-label', name);

    const icon = document.createElement('img');
    icon.className = 'platform__icon';
    icon.alt = '';
    icon.src = `${apiUrl('/logo')}/${encodeURIComponent(browsingModule(key))}?gw_id=${encodeURIComponent(gwId)}`;
    // A connector with no logo shipped simply shows none: the previous fallback
    // pointed at a relative path that stopped resolving once the page moved to
    // the proxy, so it only ever produced a second 404.
    icon.addEventListener('error', () => { icon.remove(); });

    const text = document.createElement('span');
    text.className = 'platform__text';
    const nameEl = document.createElement('span');
    nameEl.className = 'platform__name';
    nameEl.textContent = name;
    text.appendChild(nameEl);
    if (host) {
      const hostEl = document.createElement('span');
      hostEl.className = 'platform__host';
      hostEl.textContent = host;
      text.appendChild(hostEl);
    }

    btn.append(icon, text);
    btn.onclick = async () => {
      // Past nine platforms the gateway adds digits up: clear any typed on the room's keypad.
      if (domains.length > 9) {
        for (let i = 0; i < String(domains.length).length; i++) await sendKey('*');
      }
      for (const d of digit) await sendKey(d);
      await sendKey('#');
      showInputAndPrepareMenu(key);
    };
    list.appendChild(btn);
  });

  if (ivrWiden) list.appendChild(allPlatformsButton(domains.length));

  showRoom();     // a card built now takes the current waiting state
}

function allPlatformsName() {
  return (typeof BRAND !== 'undefined' && BRAND.allPlatforms) || TEXTS[currentLang].allPlatforms;
}

// 0 # on the room screen: the full list of the platforms, which the phone then reads again.
async function showAllPlatforms(clearCount) {
  for (let i = 0; i < clearCount; i++) await sendKey('*');
  await sendKey('0');
  await sendKey('#');
  if (await reloadIvrConfig()) {
    lastScreen = null;
    renderDomainButtons();
  }
}

function allPlatformsButton(count) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'platform platform--all';
  const text = document.createElement('span');
  text.className = 'platform__text';
  const nameEl = document.createElement('span');
  nameEl.className = 'platform__name';
  nameEl.textContent = allPlatformsName();
  const hostEl = document.createElement('span');
  hostEl.className = 'platform__host';
  hostEl.textContent = TEXTS[currentLang].allPlatformsHost;
  text.append(nameEl, hostEl);
  btn.append(text);
  btn.setAttribute('aria-label', allPlatformsName());
  // Past nine platforms the gateway adds digits up: clear any typed on the room's keypad.
  btn.onclick = () => showAllPlatforms(count > 9 ? String(count).length : 0);
  return btn;
}

function showInputAndPrepareMenu(selectedDomainKey) {
  browsingName = selectedDomainKey;
  menuOptions = [];
  menuDisplayed = false;
  showScreen('meeting');

  // The platform is recalled at the top: there is no way back to the list, the
  // gateway cannot return to its menu once a platform has been chosen.
  const val = webrtcDomains[selectedDomainKey] || {};
  const name = (val.name || selectedDomainKey).replace(/\s*\(.*\)$/, '').trim();
  $('chosen-name').textContent = name;
  const icon = $('chosen-icon');
  icon.alt = '';
  icon.hidden = true;
  icon.onload = () => { icon.hidden = false; };
  icon.onerror = () => { icon.hidden = true; };
  icon.src = `${apiUrl('/logo')}/${encodeURIComponent(browsingModule(selectedDomainKey))}?gw_id=${encodeURIComponent(gwId)}`;

  const capture = $('key-capture');
  capture.disabled = false;
  updateRoomNameInputUi();
  refreshJoin();

  // Back to the choice of the platform, among all of them (0 # on the room step).
  let all = $('btn-all');
  if (!all) {
    all = document.createElement('button');
    all.type = 'button';
    all.id = 'btn-all';
    all.className = 'link-button';
    all.onclick = async () => {
      await sendRoomName('0');
      if (await reloadIvrConfig()) {
        lastScreen = null;
        renderDomainButtons();
      }
    };
    $('btn-enter').insertAdjacentElement('afterend', all);
  }
  all.textContent = allPlatformsName();
  all.hidden = !ivrWiden;

  if (!document.activeElement || document.activeElement === document.body) {
    capture.focus();
  }

  updateSlideControlsVisibility();
}

// Nothing to send until something is typed.
function refreshJoin() {
  const capture = $('key-capture');
  $('btn-enter').disabled = !capture || !capture.value.trim();
}

// stopped, deleted, or dropped by the proxy: nothing left to drive from here.
function endOfCall() {
  say(TEXTS[currentLang].callEnded);
  // a beat so the message is seen, then back to the pairing page
  setTimeout(() => { window.location.href = apiUrl('/pairing'); }, 800);
}

let goneCount = 0;

const IVR_CONFIG_TIMEOUT_MS = 3000;
async function reloadIvrConfig() {
  try {
    const opts = (typeof AbortSignal !== 'undefined' && AbortSignal.timeout)
      ? { signal: AbortSignal.timeout(IVR_CONFIG_TIMEOUT_MS) } : {};
    const res = await fetch(apiUrl('/ivrConfig') + `?gw_id=${encodeURIComponent(gwId)}`, opts);
    if (!res.ok) return false;
    const data = await res.json();
    const domains = data.webrtc_domains || {};
    if (!Object.keys(domains).length) return false;
    ivrMenus = data.menus || {};
    webrtcDomains = domains;
    roomNameInfo = data.room_name_info || {};
    ivrWiden = data.widen === true;
    renderLangSwitch();
    return true;
  } catch (e) {
    return false;
  }
}

async function checkGwStatus() {
  if (!gwId) return setTimeout(checkGwStatus, POLL_MS);
  try {
    const statusRes = await fetch(apiUrl('/status') + `?gw_id=${encodeURIComponent(gwId)}`);
    // A 404 twice running: the proxy has dropped the gateway, and the next one
    // comes back under another id.
    if (statusRes.status === 404) {
      if (++goneCount >= 2) return endOfCall();
      return setTimeout(checkGwStatus, POLL_MS);
    }
    // A transient failure must not silence the page for good: it keeps
    // polling, more slowly, so a passing outage is recovered from.
    if (!statusRes.ok) {
      say(TEXTS[currentLang].unreachable(statusRes.status));
      return setTimeout(checkGwStatus, POLL_MS * 5);
    }
    goneCount = 0;
    const statusData = await statusRes.json();
    // Refresh the gateway kind and the physical room name each poll: they are
    // static, but the first /status can predate the monitor's on-demand write.
    // Redraw the room line when either lands or changes, so a name that
    // reaches Redis after the first render replaces the default on the next
    // poll instead of waiting for a page reload.
    const prevGwType = gwType;
    const prevPhysicalRoom = physicalRoom;
    gwType = statusData.data?.gw_type || '';
    physicalRoom = statusData.data?.physical_room || '';
    if (gwType !== prevGwType || physicalRoom !== prevPhysicalRoom) showRoom();
    // Nothing to draw without the list: ask for it again, and once it is
    // there, draw the screen the gateway is on (lastScreen reset so the
    // comparison below does not skip it).
    if (!Object.keys(webrtcDomains).length && await reloadIvrConfig()) lastScreen = null;
    // stopped: the container exited, the call is over. deleted: the VM is gone.
    // Either way there is nothing left to drive from here. The page used to
    // watch for "down", a value the proxy stopped writing when the states were
    // renamed.
    const state = statusData.data?.gw_state;
    if (state === "stopped" || state === "deleted") return endOfCall();
    // The room this page drives, shown in the header.
    const peerName = statusData.data.peer_name || '';
    const peerUri = statusData.data.peer_uri || '';
    if (peerName !== roomName || peerUri !== roomUri) {
      const first = !roomName && !roomUri;
      roomName = peerName;
      roomUri = peerUri;
      showRoom();
      // Read once, when the endpoint first appears: the name it announced is
      // the starting point, whatever it had been set to before.
      if (first && (peerName || peerUri)) fetchDisplayName();
    }

    let bn = statusData.data.browsing;
    let rn = statusData.data.room;

    // The gateway is the source of truth: the platform and the conference id
    // can be entered on the endpoint keypad just as well as here, so the
    // screen follows the reported state instead of what this page last did.
    const screen = `${bn || ''}|${rn || ''}`;
    if (!leaving && screen !== lastScreen) {
      lastScreen = screen;
      if (rn && bn) {
        menuOptions = (ivrMenus[browsingModule(bn)] && ivrMenus[browsingModule(bn)].options) ? ivrMenus[browsingModule(bn)].options : [];
        currentRoom = rn;
        browsingName = bn;
        renderMenuOptions();
      } else if (bn) {
        showInputAndPrepareMenu(bn);
      } else {
        menuOptions = [];
        menuDisplayed = false;
        // 0 # on the room screen may have widened the list: read it again first.
        reloadIvrConfig().then(() => renderDomainButtons());
      }
    }
  } catch(e) {
    say(TEXTS[currentLang].statusError);
    return setTimeout(checkGwStatus, POLL_MS * 5);
  }
  // A control touched on the room tablet moves the same state as one touched
  // here, so the switches are read back on the poll rather than only after the
  // page's own commands.
  if (menuDisplayed) syncCtrlState();

  // Polling used to stop for good once the menu was drawn. The page then sat
  // on a call that had already ended, and never saw a platform picked from
  // the room keypad.
  setTimeout(checkGwStatus, POLL_MS);
}

// Which uiState field a command reflects, keyed on its icon: the digit and the
// label differ from one platform to the next, the icon does not. A command
// absent from here has no state to show and stays a button.
// The shapes the six known commands draw, and the words they say in either
// state. config.json gives one label per command — "Muet / Actif" — which names
// the action rather than the state: a switch needs to say what is, not what
// pressing it would do. A command not listed here keeps its config label and
// the icon the gateway serves.
const CTRL_SHAPE = {
  microphone_icon:   'M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11h-2z',
  camera_icon:       'M17 10.5V7a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-3.5l4 4v-11l-4 4z',
  chat_icon:         'M20 2H4a2 2 0 0 0-2 2v18l4-4h14a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2z',
  hand_icon:         'M18 11V6a2 2 0 0 0-4 0V4a2 2 0 0 0-4 0v1a2 2 0 0 0-4 0v8l-1.6-1.6A2 2 0 0 0 1.6 14L6 20a5 5 0 0 0 4 2h6a5 5 0 0 0 5-5v-6a2 2 0 0 0-3 0z',
  participants_icon: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm0 1.8c-3 0-6 1.5-6 3.4V19h12v-2.8c0-1.9-3-3.4-6-3.4zM17.5 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm0 1.6c-.7 0-1.4.1-2 .3 1.3.9 2 2 2 3.3V19h5v-2.5c0-1.7-2.4-3-5-3z',
  info_icon:         'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z',
  // No state to report, but drawn here all the same: served as PNGs they kept
  // their own darker grey next to the six above.
  mosaic_icon:       'M3 3h8v8H3zm10 0h8v8h-8zM3 13h8v8H3zm10 0h8v8h-8z',
  lobby_icon:        'M12 2a5 5 0 0 0-5 5v3H5v12h14V10h-2V7a5 5 0 0 0-5-5zm0 2a3 3 0 0 1 3 3v3H9V7a3 3 0 0 1 3-3zm0 10a2 2 0 0 1 1 3.7V19h-2v-1.3A2 2 0 0 1 12 14z',
  muteall_icon:      'M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11h-2zM3 1.6 22.4 21l-1.4 1.4L1.6 3z',
  accept_icon:       'M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z',
  dual_screen_icon:  'M2 5h9v13H2zm11 0h9v13h-9z',
};

// A slash says "nothing is going out" — it belongs on the microphone and the
// camera. A hidden panel is not a forbidden one, so chat, participants, info
// and the hand carry none: grey against green, with the words beside them,
// says enough.
const CTRL_SLASHED = ['microphone_icon', 'camera_icon'];

// Writes a row's state into it: the class, the icon and the two lines. Called
// when the row is built and again on every read-back.
function paintCtrlRow(row, icon, on, fallbackLabel) {
  if (!row) return;
  row.classList.toggle('ctrl--on', on);
  row.querySelector('.ctrl__icon').innerHTML = ctrlIcon(icon, on);

  const words = (CTRL_WORDS[currentLang] || {})[icon];
  const state = row.querySelector('.ctrl__state');
  const hint = row.querySelector('.ctrl__hint');
  if (words) {
    state.textContent = words[on ? 1 : 0][0];
    hint.textContent = words[on ? 1 : 0][1];
  } else if (fallbackLabel !== undefined) {
    state.textContent = fallbackLabel;
  }
}

function ctrlIcon(icon, on) {
  const shape = CTRL_SHAPE[icon];
  if (!shape) return getIcon(icon);          // a command we do not know: the gateway's own
  // Two strokes: one in the page's background colour to carve a gap out of the
  // shape, the slash itself on top. On a solid icon a bare line would vanish
  // into it.
  const slash = !on && CTRL_SLASHED.includes(icon)
    ? '<path d="M3 1.6 22.4 21l-1.4 1.4L1.6 3z" class="ctrl__cut"/>' +
      '<path d="M3.6 2.3 21.7 20.4l-1.3 1.3L2.3 3.6z"/>' : '';
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${'<path d="' + shape + '"/>'}${slash}</svg>`;
}

const CTRL_STATE = {
  microphone_icon:   (ui) => ui.media && ui.media.microphone,
  camera_icon:       (ui) => ui.media && ui.media.camera,
  chat_icon:         (ui) => ui.panels && ui.panels.chat,
  hand_icon:         (ui) => ui.panels && ui.panels.handRaised,
  participants_icon: (ui) => ui.panels && ui.panels.participants,
  info_icon:         (ui) => ui.panels && ui.panels.info,
  dual_screen_icon:  (ui) => ui.dualScreen,
};

// States only some gateways report: drawn as a switch where the field is
// present, as a plain button otherwise (a gateway older than the field).
const CTRL_OPTIONAL = ['dual_screen_icon'];

// The five every connector offers. What comes after is its own, and is drawn
// as plain buttons below the chat row.
const CTRL_COMMON = Object.keys(CTRL_STATE).filter((icon) => !CTRL_OPTIONAL.includes(icon));

const REACTION_GLYPHS = {
  'thumbs-up': '\u{1F44D}',
  'clapping-hands': '\u{1F44F}',
  'red-heart': '\u2764\uFE0F',
  'party-popper': '\u{1F389}',
  'face-with-tears-of-joy': '\u{1F602}',
};

// The same four the room tablet offers, out of the eight the connector knows,
// unless the connector names its own in its state (uiState.reactions).
const REACTIONS = ['thumbs-up', 'clapping-hands', 'red-heart', 'face-with-tears-of-joy'];

// The conference the gateway has joined, as the status poll reports it.
let currentRoom = '';

// Last state read from the connector, or null on one that reports none.
let ctrlState = null;
// Until this time the poll leaves the switches alone: a command was just sent and
// its effect is being waited for (see syncCtrlStateExpecting).
let ctrlHoldUntil = 0;

// Set once a read has come back empty on a gateway that is started. The second
// such read is taken at face value: this connector does not report its state,
// and its commands are drawn as buttons.
let ctrlOnceBlind = false;

async function fetchCtrlState() {
  if (!gwId) return null;
  try {
    const res = await fetch(apiUrl('/command'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ gw_id: gwId, payload: { command: 'uiState', param1: '' } }),
    });
    if (!res.ok) return null;
    const json = await res.json();
    return json?.data?.uiState || null;
  } catch (e) {
    return null;
  }
}

// Reads the connector's state and moves the switches onto it. Called after
// every command, since most of them toggle on the far side: without the
// read-back a switch would show what it assumed rather than what happened.
// Whether someone is sharing their screen, as the connector reports it: true,
// false, or null for a connector that does not say (only Visio does).
let shareSeen = null;
let captureBusy = false;

// Nothing to capture without a share: the button is greyed and its hint says
// when it will work, rather than a press that answers far down the page. A
// connector that does not report shares keeps the button as it always was.
function paintCapture() {
  const btn = $('btn-slideShot');
  const hint = $('slide-hint');
  const t = TEXTS[currentLang];
  const none = shareSeen === false;
  if (btn) btn.disabled = none || captureBusy;
  if (hint) hint.textContent = none ? t.captureWaiting : t.captureHint;
}

// Same rule for the dual screen switch: it only changes what a share looks like
// in the room, so with nothing shared it is greyed and says when it will work.
function paintDualAvailability() {
  const sw = document.querySelector('.ctrl__switch[data-icon="dual_screen_icon"]');
  if (!sw) return;
  const second = ctrlState && ctrlState.secondScreen;
  // With a list of the videos, the switch works for an extra video without a share too.
  const none = second ? second.count === 0 && !second.wanted : shareSeen === false;
  const row = sw.closest('.ctrl');
  const hint = row.querySelector('.ctrl__hint');
  sw.disabled = none;
  row.classList.toggle('ctrl--waiting', none);
  if (none) hint.textContent = TEXTS[currentLang].dualWaiting;
  else if (second && !second.wanted && ['refused', 'failed'].includes(second.reason)) {
    hint.textContent = TEXTS[currentLang].secondRefused;
  }
  paintSecondNav();
}

// Next and previous of the second screen, under its switch: only while it is on and there is more than
// one video to choose from.
function paintSecondNav() {
  const sw = document.querySelector('.ctrl__switch[data-icon="dual_screen_icon"]');
  let nav = $('second-nav');
  const second = ctrlState && ctrlState.secondScreen;
  const shown = !!(sw && second && second.wanted && second.count > 1);
  if (!shown) {
    if (nav) nav.hidden = true;
    return;
  }
  if (!nav) {
    nav = document.createElement('div');
    nav.id = 'second-nav';
    nav.className = 'second-nav';
    for (const action of ['previous', 'next']) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'second-nav__btn';
      btn.dataset.action = action;
      btn.addEventListener('click', async () => {
        await sendCommand('secondScreen', action, { startPolling: false });
        await syncCtrlState(true);
      });
      nav.appendChild(btn);
    }
    const label = document.createElement('span');
    label.className = 'second-nav__label';
    nav.insertBefore(label, nav.lastChild);
  }
  const row = sw.closest('.ctrl');
  if (row.nextElementSibling !== nav) row.after(nav);
  nav.hidden = false;
  const t = TEXTS[currentLang];
  nav.querySelector('[data-action="previous"]').textContent = '\u25C0 ' + t.secondPrevious;
  nav.querySelector('[data-action="next"]').textContent = t.secondNext + ' \u25B6';
  nav.querySelector('.second-nav__label').textContent = second.index + '/' + second.count + (second.name ? ' ' + second.name : '');
}

// eduMEET's moderator actions, for a room system logged in with the rights of the person holding the
// phone: the same actions, and the same questions, as eduMEET's own buttons. Drawn again only when
// what it shows changes, so a button is not replaced under a finger at every poll.
let moderationPainted = '';

function moderationRow(label, hint, onClick) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'ctrl';
  btn.innerHTML = '<span class="ctrl__text"><span class="ctrl__state"></span><span class="ctrl__hint"></span></span>';
  btn.querySelector('.ctrl__state').textContent = label;
  btn.querySelector('.ctrl__hint').textContent = hint || '';
  btn.onclick = onClick;
  return btn;
}

// Painted again from the state read after the command, also when nothing changed: a switch or a
// button the room system did not follow must not keep showing what was asked.
async function moderate(command, param1) {
  await sendCommand(command, param1 || '', { startPolling: false });
  moderationPainted = '';
  await syncCtrlState(true);
}

function lobbyBlock(lobby, t) {
  const block = document.createElement('div');
  block.className = 'lobby';
  const head = document.createElement('div');
  head.className = 'lobby__head';
  const title = document.createElement('span');
  title.textContent = t.lobby(lobby.length);
  head.appendChild(title);
  if (lobby.length) {
    const all = document.createElement('button');
    all.type = 'button';
    all.className = 'key small';
    all.textContent = t.admitAll;
    all.onclick = () => { all.disabled = true; moderate('lobbyAdmitAll'); };
    head.appendChild(all);
  }
  block.appendChild(head);
  if (!lobby.length) {
    const empty = document.createElement('p');
    empty.className = 'lobby__empty';
    empty.textContent = t.lobbyEmpty;
    block.appendChild(empty);
    return block;
  }
  const list = document.createElement('ul');
  list.className = 'lobby__list';
  for (const peer of lobby) {
    const item = document.createElement('li');
    item.className = 'lobby__item';
    const name = document.createElement('span');
    name.className = 'lobby__name';
    name.textContent = peer.name || t.guest;
    const admit = document.createElement('button');
    admit.type = 'button';
    admit.className = 'key small';
    admit.textContent = t.admit;
    admit.onclick = () => { admit.disabled = true; moderate('lobbyAdmit', peer.id); };
    item.append(name, admit);
    list.appendChild(item);
  }
  block.appendChild(list);
  return block;
}

function lockRow(locked, t) {
  const row = document.createElement('label');
  row.className = 'ctrl' + (locked ? ' ctrl--on' : '');
  row.innerHTML = '<span class="ctrl__text"><span class="ctrl__state"></span><span class="ctrl__hint"></span></span>';
  row.querySelector('.ctrl__state').textContent = locked ? t.roomLocked : t.roomUnlocked;
  row.querySelector('.ctrl__hint').textContent = t.roomLockHint;
  const sw = document.createElement('input');
  sw.type = 'checkbox';
  sw.className = 'ctrl__switch';
  sw.checked = !!locked;
  sw.addEventListener('change', () => moderate('roomLock', sw.checked ? 'on' : 'off'));
  row.appendChild(sw);
  return row;
}

function paintModeration(ui) {
  const box = $('moderation');
  const signIn = ui && ui.signIn;
  // The sign-in page of that eduMEET hands the sign-in to its own SIP gateway, which must be this one.
  const canLogIn = !!(signIn && !signIn.signedIn && signIn.available && signIn.address && signIn.gateway === window.location.origin);
  const signedIn = !!(signIn && signIn.signedIn);
  const mod = signedIn && ui.moderator;
  const shown = canLogIn || signedIn ? JSON.stringify([ currentLang, signIn, mod ]) : '';
  if (shown === moderationPainted) return;
  moderationPainted = shown;
  box.innerHTML = '';
  box.hidden = !shown;
  if (!shown) return;

  const t = TEXTS[currentLang];
  const confirmed = (body, label, command) => (e) => ask(body, label, () => moderate(command), e.currentTarget);
  if (signedIn) {
    box.appendChild(moderationRow(t.signOut, t.signedIn, () => {
      // Also logs this phone out of that eduMEET and of the identity provider, as Log out there does, in a
      // tab that closes itself. Opened in the tap: a browser opens a tab only then.
      if (signIn.address) window.open(`${signIn.address}/sip-login?signout`, 'edumeetSignOut');
      return moderate('signOut');
    }));
  } else {
    box.appendChild(moderationRow(t.signIn, t.signInHint, () => {
      // In the portal's frame (the only one this page may be in), the sign-in page, which refuses frames, takes the window.
      (window.top || window).location.href = `${signIn.address}/sip-login?gw=${encodeURIComponent(gwId)}`;
    }));
  }
  if (!mod) return;
  if (mod.canPromote) box.appendChild(lobbyBlock(Array.isArray(mod.lobby) ? mod.lobby : [], t));
  if (mod.canLock) box.appendChild(lockRow(mod.locked, t));
  if (mod.canModerate) {
    box.appendChild(moderationRow(t.muteAll, '', confirmed(t.muteAllBody, t.muteAll, 'muteAll')));
    box.appendChild(moderationRow(t.stopAllVideo, '', confirmed(t.stopAllVideoBody, t.stopAllVideo, 'stopAllVideo')));
    box.appendChild(moderationRow(t.stopAllScreenshare, '', confirmed(t.stopAllScreenshareBody, t.stopAllScreenshare, 'stopAllScreenshare')));
    box.appendChild(moderationRow(t.closeMeeting, '', confirmed(t.closeMeetingBody, t.closeMeetingYes, 'closeMeeting')));
  }
}

async function syncCtrlState(force = false) {
  if (!force && Date.now() < ctrlHoldUntil) return;
  const ui = await fetchCtrlState();
  // The join page shows switches too: a token refused after they were drawn ends up here.
  if (ui && ui.meetingToken) {
    menuDisplayed = false;
    showTokenScreen(ui.meetingToken, ui);
    setTimeout(renderMenuOptions, POLL_MS);
    return;
  }
  if (ui) {
    shareSeen = typeof ui.screenShare === 'boolean' ? ui.screenShare : null;
    paintCapture();
  }

  // A screen drawn without a state shows buttons; syncing the switches cannot
  // turn one into the other, so it is drawn again instead.
  const wasBlind = !ctrlState;
  ctrlState = ui;
  if (ui && wasBlind && menuDisplayed) return renderMenuOptions();
  if (!ui) return;
  // The switch is not the only thing that says what the state is: the words
  // and the icon say it too, and moving one without the others leaves the row
  // contradicting itself.
  document.querySelectorAll('.ctrl__switch[data-icon]').forEach((sw) => {
    const icon = sw.dataset.icon;
    const probe = CTRL_STATE[icon];
    if (!probe) return;
    const on = probe(ui) === true;
    sw.checked = on;
    paintCtrlRow(sw.closest('.ctrl'), icon, on);
  });
  paintDualAvailability();
  paintModeration(ui);
}

// After a switch is pressed, the far side can take a moment to apply it.
// The state is read until it shows what was asked, for a short while, 
// and only then painted; the poll waits too.
// If it never does, the state read last is painted: the switch then tells the truth.
async function syncCtrlStateExpecting(icon, want, timeoutMs = 3000) {
  const probe = CTRL_STATE[icon];
  ctrlHoldUntil = Date.now() + timeoutMs + 1000;
  try {
    const start = Date.now();
    while (probe && Date.now() - start < timeoutMs) {
      const ui = await fetchCtrlState();
      if (ui && probe(ui) === want) break;
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  } finally {
    ctrlHoldUntil = 0;
  }
  await syncCtrlState(true);
}

async function renderMenuOptions() {
  const list = $('ctrl-list');
  const more = $('ctrl-more');
  list.innerHTML = '';
  more.innerHTML = '';
  // Nothing to draw: leave the screens as they are rather than switching to an
  // empty one, which would show the platform line with no platform behind it.
  if (!menuOptions.length) return;

  // The flag is this function's to set: it says the controls are on screen,
  // and they are not until the state has been read and the screen drawn.
  menuDisplayed = false;

  // Read the state before anything is shown. The proxy turns commands down
  // with a 403 until the gateway is started, a beat after room and browsing
  // appear in its Redis entry, so this read can come back empty — and a screen
  // drawn as buttons, then redrawn as switches, reads as a fault. The
  // connection screen stays up for that beat instead; the poll returns every
  // two seconds. A started gateway that still reports nothing is one whose
  // connector has no uiState: the second empty read is taken as the answer.
  ctrlState = await fetchCtrlState();
  if (ctrlState && ctrlState.meetingToken) {
    showTokenScreen(ctrlState.meetingToken, ctrlState);
    ctrlState = null;
    menuDisplayed = false;
    return setTimeout(renderMenuOptions, POLL_MS);
  }
  // A refused token reloads the meeting page, which reports nothing for that beat.
  if (!ctrlState && tokenFlow) {
    menuDisplayed = false;
    return setTimeout(renderMenuOptions, POLL_MS);
  }
  tokenFlow = false;
  if (ctrlState) shareSeen = typeof ctrlState.screenShare === 'boolean' ? ctrlState.screenShare : null;
  if (!ctrlState && !ctrlOnceBlind) {
    // Nothing is drawn yet, and menuDisplayed is left false so the next poll
    // comes back here rather than deciding the screen is already up. Without
    // that the page would wait for ever on the first empty read.
    ctrlOnceBlind = true;
    menuDisplayed = false;
    return setTimeout(renderMenuOptions, POLL_MS);
  }

  showScreen(null);
  menuDisplayed = true;
  // showRoom may have run just before this, while menuDisplayed was still
  // false, and hidden the line on that basis. Nothing else would bring it back
  // until the room details next change.
  showInCall(!!(roomName || roomUri));

  // Reactions ride on the same command set as the switches: a connector that
  // reports its state is one that implements them. There is no capability list
  // to ask, so their presence follows from that rather than from a guess.
  const reactionRow = $('reactions');
  reactionRow.hidden = !ctrlState;
  if (ctrlState && !reactionRow.childElementCount) {
    const names = Array.isArray(ctrlState.reactions) ? ctrlState.reactions : REACTIONS;
    for (const name of names.filter((n) => REACTION_GLYPHS[n])) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'reaction';
      btn.textContent = REACTION_GLYPHS[name];
      btn.setAttribute('aria-label', name);
      btn.onclick = () => sendCommand('reaction', name, {
        startPolling: false,
      });
      reactionRow.appendChild(btn);
    }
  }

  // Filter out options explicitly disabled via an "enable" block where
  // enable.value !== enable.ref (same rule as in browsing/assets/IVR/menu.js)
  const visibleOptions = menuOptions.filter(o => !(o.enable && o.enable.value !== o.enable.ref));

  let hasChat = false;

  // Render controls in the same order as provided by the menu JSON. This
  // keeps the behaviour generic: no special-case icons required server-side.
  for (const opt of visibleOptions) {
    const icon = String(opt.icon || '');
    const label = opt[currentLang] || opt['en'] || '';
    const probe = CTRL_STATE[icon];
    const common = CTRL_COMMON.includes(icon);
    if (icon.toLowerCase().includes('chat')) hasChat = true;

    const reported = !CTRL_OPTIONAL.includes(icon) || (ctrlState && typeof probe(ctrlState) === 'boolean');
    if (probe && ctrlState && reported) {
      const on = probe(ctrlState) === true;

      const row = document.createElement('label');
      row.className = 'ctrl';
      row.innerHTML = '<span class="ctrl__icon"></span>' +
                      '<span class="ctrl__text"><span class="ctrl__state"></span>' +
                      '<span class="ctrl__hint"></span></span>';
      paintCtrlRow(row, icon, on, label);

      const sw = document.createElement('input');
      sw.type = 'checkbox';
      sw.className = 'ctrl__switch';
      sw.dataset.icon = icon;
      sw.checked = on;
      sw.addEventListener('change', async () => {
        const want = sw.checked;
        ctrlHoldUntil = Date.now() + 5000;
        // The second screen also ends by itself: its key, which toggles, could turn it on again.
        if (icon === 'dual_screen_icon' && ctrlState && ctrlState.secondScreen) {
          await sendCommand('secondScreen', want ? 'on' : 'off', { startPolling: false });
        } else {
          await sendKey(opt.dtmf);
        }
        await syncCtrlStateExpecting(icon, want);
      });

      row.appendChild(sw);
      list.appendChild(row);
    } else {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ctrl';
      btn.innerHTML = `<span class="ctrl__icon">${ctrlIcon(icon, true)}</span>` +
                      '<span class="ctrl__text"><span class="ctrl__state"></span></span>';
      btn.querySelector('.ctrl__state').textContent = label;
      btn.onclick = async () => {
        await sendKey(opt.dtmf);
        await syncCtrlState();
      };
      list.appendChild(btn);
    }
  }
  // The chat row sits under the commands rather than among them: typing a
  // message is a different gesture from pressing a control.
  paintDualAvailability();
  moderationPainted = '';
  paintModeration(ctrlState);
  const chatRow = $('chat-row');
  chatRow.hidden = !hasChat;
  if (hasChat) {
    $('chat-input').placeholder = TEXTS[currentLang].chatPlaceholder;
    $('chat-send').textContent = TEXTS[currentLang].chatSend;
  }

  updateSlideControlsVisibility();
}

function getIcon(icon) {
  if (!icon) return '';
  return `<img src="${apiUrl('/icon')}/${icon}?gw_id=${encodeURIComponent(gwId)}" alt="" style="width:1.5em;height:1.5em;vertical-align:middle;">`;
}

// The script is injected at the end of the body, so the document is already
// parsed by the time it runs and DOMContentLoaded has been and gone. Waiting
// for an event that has already fired would leave the page inert, so the
// state is only checked here, and the callback run straight away if parsing
// is done.
function onReady(fn) {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', fn);
  } else {
    fn();
  }
}

// Language and theme, wired like the pairing page's. The meeting on the room screen follows the
// language; before it is open, the gateway has nothing to switch and the language goes with the room.
let languageTimer = null;
function setLang(value) {
  currentLang = value;
  renderLangSwitch();
  // Arrow keys on the menu change it at every step: only the language kept goes.
  clearTimeout(languageTimer);
  if (gwId) languageTimer = setTimeout(() => sendCommand('language', currentLang, { startPolling: false }), 400);
}

$('theme-toggle').addEventListener('click', () => {
  dark = !dark;
  localStorage.setItem('theme', dark ? 'dark' : 'light');
  renderLangSwitch();
});

onReady(() => {
  currentLang = pageLanguage(TEXTS);
  setUpLanguageMenu(TEXTS, currentLang, setLang);
  renderLangSwitch();
  // Back from the sign-in page of the eduMEET of the call, which the gateway sends here.
  const params = new URLSearchParams(window.location.search);
  const signInResult = params.get('signIn');
  if (signInResult) {
    say(signInResult === 'ok' ? TEXTS[currentLang].signInDone : TEXTS[currentLang].signInFailed);
    params.delete('signIn');
    history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
  }
  fetchIvrConfigAndRestoreState();
  // call after initial render to hide slide-controls when appropriate
  updateSlideControlsVisibility();
  // Polling used to start only once the user had pressed something, so a page
  // opened on an idle gateway never noticed the room joining a conference.
  if (!pollingStarted) { pollingStarted = true; setTimeout(checkGwStatus, POLL_MS); }
});
$('key-capture').addEventListener('input', refreshJoin);

$('btn-enter').onclick = joinRoom;
// One dialog for every question the page asks. The browser's own confirm()
// sits at the top of the window, out of the page and out of its styling, so
// this one carries the text and the action it is asked for.
let confirmAction = null;
let confirmReturnTo = null;

function ask(message, actionLabel, onYes, returnTo) {
  $('confirm-body').textContent = message;
  $('confirm-yes').textContent = actionLabel;
  $('confirm-yes').disabled = false;
  confirmAction = onYes;
  confirmReturnTo = returnTo || null;
  $('confirm').hidden = false;
  $('confirm-no').focus();
}

function closeConfirm() {
  $('confirm').hidden = true;
  confirmAction = null;
  if (confirmReturnTo) confirmReturnTo.focus();
  confirmReturnTo = null;
}

function askToHangUp() {
  const t = TEXTS[currentLang];
  ask(t.confirmBody, t.confirmYes, async () => {
    $('confirm-yes').disabled = true;
    $('btn-endcall').disabled = true;
    leaving = true;
    await sendEndCall();
    setTimeout(() => { window.location.href = apiUrl('/pairing'); }, 250);
  }, $('btn-endcall'));
}

$('chat-send').onclick = async () => {
  const v = $('chat-input').value.trim();
  if (!v) return;
  await sendChat(v);
  $('chat-input').value = '';
  await syncCtrlState();     // sending opens the chat panel on some connectors
};
$('chat-input').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); $('chat-send').click(); }
});

$('name-edit').onclick = startEditName;
$('name-cancel').onclick = stopEditName;
$('name-save').onclick = async () => {
  const value = $('name-input').value.trim();
  stopEditName();
  if (value) await sendDisplayName(value);
};
$('name-input').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); $('name-save').click(); }
  if (e.key === 'Escape') { e.preventDefault(); stopEditName(); }
});

$('btn-endcall').onclick = askToHangUp;
$('confirm-no').onclick = closeConfirm;
$('confirm-close').onclick = closeConfirm;
$('confirm-backdrop').onclick = closeConfirm;
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('confirm').hidden) closeConfirm();
});

// Runs whatever ask() was given, rather than one action written in here: the
// dialog now serves every question the page puts.
$('confirm-yes').onclick = () => {
  const action = confirmAction;
  closeConfirm();
  if (action) action();
};
// slideShot button bindings
$('btn-slideShot').onclick = async () => { await sendSlideShot(); };
$('slide-close').onclick = () => { hideSlidePreview(); };

function showSlidePreview(b64) {
  const panel = $('slide-preview');
  const img = $('slide-img');
  const dl = $('slide-download');
  if (!panel || !img || !dl) return;
  const dataUrl = `data:image/png;base64,${b64}`;
  img.src = dataUrl;
  dl.href = dataUrl;
  dl.download = `slide_${Date.now()}.png`;
  updateFullscreenButtonLabel();
  panel.style.display = 'flex';
  panel.setAttribute('aria-hidden', 'false');
  $('slide-backdrop').style.display = 'block';
  $('slide-backdrop').setAttribute('aria-hidden', 'false');
}

function hideSlidePreview() {
  const panel = $('slide-preview');
  if (!panel) return;
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(()=>{});
  }
   panel.style.display = 'none';
   panel.setAttribute('aria-hidden', 'true');
   $('slide-img').src = '';
   $('slide-backdrop').style.display = 'none';
   $('slide-backdrop').setAttribute('aria-hidden', 'true');
}

// Append a thumbnail to the gallery and wire click -> preview
function addSlideThumbnail(b64) {
  const gallery = $('slide-gallery');
  if (!gallery) return;
  const wrapper = document.createElement('div');
  wrapper.style.display = 'flex';
  wrapper.style.flexDirection = 'column';
  wrapper.style.alignItems = 'flex-start';

  const img = document.createElement('img');
  img.className = 'slide-thumb';
  img.src = `data:image/png;base64,${b64}`;
  img.alt = TEXTS[currentLang].slideTitle;
  img.onclick = () => showSlidePreview(b64);

  const meta = document.createElement('div');
  meta.className = 'slide-thumb-meta';
  const t = new Date().toLocaleTimeString();
  meta.textContent = t;

  wrapper.appendChild(img);
  wrapper.appendChild(meta);
  // insert newest first
  gallery.insertBefore(wrapper, gallery.firstChild);
}

async function sendSlideShot() {
   const payload = { gw_id: gwId, payload: { command: "slideShot" } };
   captureBusy = true;
   paintCapture();
   try {
     const res = await fetch(apiUrl('/command'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
     const json = await res.json();
     if (!res.ok || !json.data || !json.data.slideImg) {
       throw new Error(json.error?.message || 'No image returned');
     }
    // add to gallery and show preview for the new capture
    addSlideThumbnail(json.data.slideImg);
    showSlidePreview(json.data.slideImg);
   } catch (e) {
     // The one failure worth a word is the ordinary one: nothing on screen to
     // capture. Anything else is a fault, and the console has its detail.
     const t = TEXTS[currentLang];
     say(/no image/i.test(e.message) ? t.captureNone : t.captureFail);
     console.error('capture failed:', e);
   } finally {
     captureBusy = false;
     paintCapture();
   }
 }

// toggle fullscreen using Fullscreen API
function updateFullscreenButtonLabel() {
  const fsBtn = $('slide-fullscreen');
  if (!fsBtn) return;
  const isFs = !!document.fullscreenElement;
  const t = TEXTS[currentLang];
  fsBtn.innerHTML = isFs ? ICON_SHRINK : ICON_EXPAND;
  fsBtn.setAttribute('aria-label', isFs ? t.slideShrink : t.slideFullscreen);
  fsBtn.dataset.tip = isFs ? t.slideShrink : t.slideFullscreen;
}

async function toggleFullscreen() {
  const panel = $('slide-preview');
  if (!panel) return;
  try {
    if (!document.fullscreenElement) {
      if (panel.requestFullscreen) await panel.requestFullscreen();
    } else {
      if (document.exitFullscreen) await document.exitFullscreen();
    }
  } catch (e) {
    // ignore fullscreen errors
  }
  updateFullscreenButtonLabel();
}

document.addEventListener('fullscreenchange', updateFullscreenButtonLabel);

// wire fullscreen button
$('slide-fullscreen').onclick = () => { toggleFullscreen(); };

// wire discard button: remove matching thumbnail(s) from gallery then close preview
$('slide-discard').onclick = () => {
  const img = $('slide-img');
  if (!img || !img.src) return;
  const t = TEXTS[currentLang];
  ask(t.discardBody, t.slideDiscard, () => discardSlide(img), $('slide-discard'));
};

function discardSlide(img) {
  const gallery = $('slide-gallery');
  if (gallery) {
    const thumbs = Array.from(gallery.querySelectorAll('img.slide-thumb'));
    thumbs.forEach(t => {
      // compare data URLs exactly (thumbnails are created from same base64)
      if (t.src === img.src) {
        const wrap = t.parentElement;
        if (wrap) wrap.remove();
      }
    });
  }
  hideSlidePreview();
};
