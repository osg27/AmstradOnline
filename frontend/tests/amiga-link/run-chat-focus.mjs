// Link Play chat + keyboard focus regression, through the real RoomPage,
// signaling chat, WebRTC serial channel and real vAmiga (ping-pong disk).
//
// A runs wide (chat beside the game), B runs narrow (chat inside the menu).
// For each side it checks:
//   - chat is shown in the Link Play room and messages arrive at the other side,
//   - a key held in the game is released when the chat box takes focus,
//   - typing in chat sends no Amiga keystrokes,
//   - one click on the game screen hands keyboard input back to the Amiga,
//   - serial traffic keeps flowing and the ping-pong chain stays intact.
// Usage: node run-chat-focus.mjs <tokens.json>   (serve.py on 8765 with --kickstart,
//        local-backend.py on 8000, Vite on 4173)
import { readFileSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { launchBrowser, sleep } from './cdp.mjs';

const tokens = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const app = process.env.APP_URL || 'http://127.0.0.1:4173';
const api = process.env.API_URL || 'http://127.0.0.1:8000';
const files = process.env.FILES_URL || 'http://127.0.0.1:8765/__linktest';
const diskPath = fileURLToPath(new URL('./serial-pingpong.adf', import.meta.url));
const frameExpr = `document.querySelector('iframe[src*="/amiga/launcher.html"]')`;
const results = [];
const check = (label, ok, detail = '') => { results.push({ label, ok }); console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${detail ? ` (${detail})` : ''}`); };

async function waitFor(peer, expression, label, tries = 120) {
  for (let i = 0; i < tries; i++) { if (await peer.evaluate(expression).catch(() => false)) return true; await sleep(250); }
  throw new Error(`${peer.label}: timed out waiting for ${label}`);
}
async function centre(peer, selector) {
  return peer.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); el?.scrollIntoView({ block: 'center' }); const r = el?.getBoundingClientRect(); return r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null; })()`);
}
async function click(peer, selector) {
  // The harness boots the Amigas directly, so the room keeps a start prompt over
  // the centre of the screen; click the game canvas near its corner instead and
  // make sure the canvas itself is what receives the click.
  const point = selector === 'canvas.video'
    ? await peer.evaluate(`(() => { const r = document.querySelector('canvas.video').getBoundingClientRect(); for (let fy = 0.1; fy < 0.95; fy += 0.08) for (let fx = 0.1; fx < 0.95; fx += 0.08) { const p = { x: r.left + r.width * fx, y: r.top + r.height * fy }; if (document.elementFromPoint(p.x, p.y)?.matches('canvas.video')) return p; } return { error: 'no uncovered point on the game canvas' }; })()`)
    : await centre(peer, selector);
  assert.ok(point && !point.error, `${peer.label}: ${selector} not clickable (${point?.error})`);
  assert.ok(point, `${peer.label}: ${selector} not found`);
  for (const type of ['mousePressed', 'mouseReleased']) await peer.call('Input.dispatchMouseEvent', { type, x: point.x, y: point.y, button: 'left', clickCount: 1 });
  await sleep(250);
  // Headless Chrome may grant pointer lock to the game canvas on click; a
  // player leaves it with Esc before clicking chat.
  await peer.evaluate('document.exitPointerLock?.(); true');
}
const key = (peer, type, code, text) => peer.call('Input.dispatchKeyEvent', { type, code, key: text, text: type === 'keyDown' ? text : undefined, windowsVirtualKeyCode: text.toUpperCase().charCodeAt(0) });
const kb = (peer) => peer.evaluate(`window.__kbLog.slice()`);
const active = (peer) => peer.evaluate(`(document.activeElement?.tagName || '') + (document.activeElement?.closest?.('.room-chat') ? ':chat' : '')`);
const counters = (peer) => peer.evaluate(`${frameExpr}.contentWindow.getAmigaSerialDiagnostics().counters`);

const A = await launchBrowser('A', { width: 1440, height: 950 });
const B = await launchBrowser('B', { width: 1000, height: 900 });
try {
  for (const [peer, name] of [[A, 'LinkTestA'], [B, 'LinkTestB']]) {
    await peer.navigate(`${app}/`);
    await peer.evaluate(`localStorage.setItem('token', ${JSON.stringify(tokens[name])}); true`);
    // The room fetches each player's own Kickstart from their configured source URL.
    await peer.evaluate(`localStorage.setItem('amiga-kickstart-source-url', '${files}/kick.rom'); true`);
  }
  const room = await A.evaluate(`fetch('${api}/rooms/create', {method:'POST', headers:{'Content-Type':'application/json', Authorization:'Bearer ' + localStorage.getItem('token')}, body: JSON.stringify({system:'amiga_link', hosting_mode:'multiplayer', party_max_players:2})}).then(r => r.json())`);
  console.log('room', room.room_code, room.system, room.hosting_mode);
  await B.evaluate(`fetch('${api}/rooms/join', {method:'POST', headers:{'Content-Type':'application/json', Authorization:'Bearer ' + localStorage.getItem('token')}, body: JSON.stringify({room_code:${JSON.stringify(room.room_code)}})}).then(r => r.status)`);
  for (const peer of [A, B]) await peer.navigate(`${app}/room/${room.room_code}`);

  for (const peer of [A, B]) {
    await waitFor(peer, `Boolean(${frameExpr}?.contentWindow?.getAmigaSerialDiagnostics)`, 'launcher');
    await waitFor(peer, `[...document.querySelectorAll('button')].some(x => /Start local Amiga/i.test(x.textContent) && !x.disabled)`, 'start button');
    await peer.evaluate(`[...document.querySelectorAll('button')].find(x => /Start local Amiga/i.test(x.textContent)).click(); true`);
  }
  for (const peer of [A, B]) await waitFor(peer, `![...document.querySelectorAll('button')].some(x => /Start local Amiga/i.test(x.textContent))`, 'room started (start prompt gone)');
  await sleep(4000);
  for (const peer of [A, B]) {
    // Load the disk through the room's own file input (real load path; for the
    // guest this is the "Choose matching game file" route), which also clears
    // the room's start prompt from the game screen.
    const { root } = await peer.call('DOM.getDocument', { depth: 0 });
    const { nodeId } = await peer.call('DOM.querySelector', { nodeId: root.nodeId, selector: 'input[type=file][data-mode="load"]' });
    await peer.call('DOM.setFileInputFiles', { nodeId, files: [diskPath] });
    // Record every keyboard / joystick message the room page forwards to the emulator.
    await peer.evaluate(`(() => { window.__kbLog = []; window.__joyLog = []; ${frameExpr}.contentWindow.addEventListener('message', (e) => { if (e.data?.type === 'amiga_keyboard') window.__kbLog.push(e.data.action + ':' + e.data.code); if (e.data?.type === 'amstrad_remote_joystick') window.__joyLog.push(e.data.mask); }); return true; })()`);
    // A virtual standard gamepad whose buttons the test can press.
    await peer.evaluate(`(() => { const buttons = Array.from({ length: 17 }, () => ({ pressed: false, value: 0 })); window.__pad = { id: 'Test pad', index: 0, connected: true, mapping: 'standard', axes: [0, 0, 0, 0], buttons, timestamp: 0 };
      window.__polls = 0; Object.defineProperty(Navigator.prototype, 'getGamepads', { configurable: true, value: () => { window.__polls += 1; return [window.__pad, null, null, null]; } }); window.__press = (i, on) => { buttons[i] = { pressed: on, value: on ? 1 : 0 }; window.__pad.timestamp += 1; }; return true; })()`);
  }
  if (process.env.DEBUG_SHOTS) {
    await sleep(15000);
    for (const peer of [A, B]) {
      writeFileSync(`${process.env.DEBUG_SHOTS}/${peer.label}.png`, await peer.screenshot());
      console.log(peer.label, JSON.stringify(await peer.evaluate(`${frameExpr}.contentWindow.getAmigaSerialDiagnostics().counters`)), await peer.evaluate(`document.querySelector('.osg-room')?.innerText.slice(0, 600)`));
    }
  }
  await waitFor(A, `${frameExpr}.contentWindow.getAmigaSerialDiagnostics().counters.emuIn > 50`, 'serial traffic on A', 720);
  await waitFor(B, `${frameExpr}.contentWindow.getAmigaSerialDiagnostics().counters.emuIn > 50`, 'serial traffic on B', 720);
  const serialStart = { A: await counters(A), B: await counters(B) };

  // ---- Issue 3: chat shown in Link Play, no RetroAchievements panel ----
  check('A (wide): chat panel beside the game', await A.evaluate(`Boolean(document.querySelector('.room-chat'))`));
  check('A: top-bar chat button present', await A.evaluate(`Boolean(document.querySelector('button[aria-label^="Room chat"]'))`));
  check('A: no achievements panel in Link Play', !(await A.evaluate(`/Achievements/i.test(document.querySelector('.osg-room')?.innerText || '')`)));
  check('B (narrow): top-bar chat button present', await B.evaluate(`Boolean(document.querySelector('button[aria-label^="Room chat"]'))`));

  // ---- Issue 2 on A (side chat) ----
  await click(A, 'canvas.video');
  await A.evaluate('window.__joyLog.length = 0; window.__press(12, true); true');
  await sleep(400);
  await A.evaluate('window.__press(12, false); true');
  await sleep(300);
  check('A: controller controls the game (baseline, no chat)', (await A.evaluate('window.__joyLog.slice()')).some((m) => m & 1), `hint=${await A.evaluate("/Click the screen or press Capture/.test(document.body.innerText)")} polls=${await A.evaluate('window.__polls')} masks=${JSON.stringify(await A.evaluate('window.__joyLog.slice()'))}`);
  await key(A, 'keyDown', 'KeyW', 'w');
  await sleep(200);
  check('A: key on game screen reaches the Amiga', (await kb(A)).includes('down:KeyW'));
  await click(A, '.room-chat-form input');
  check('A: chat box has focus', (await active(A)) === 'INPUT:chat');
  check('A: held key released when chat takes focus', (await kb(A)).includes('up:KeyW'));
  await key(A, 'keyUp', 'KeyW', 'w');
  const beforeTyping = (await kb(A)).length;
  for (const ch of 'hello from a') {
    await key(A, 'keyDown', ch === ' ' ? 'Space' : `Key${ch.toUpperCase()}`, ch);
    await key(A, 'keyUp', ch === ' ' ? 'Space' : `Key${ch.toUpperCase()}`, ch);
  }
  check('A: typing in chat sends no Amiga keys', (await kb(A)).length === beforeTyping, `${(await kb(A)).length - beforeTyping} extra`);
  // Controller keeps driving the game while the chat box has focus.
  await A.evaluate('window.__joyLog.length = 0; window.__press(12, true); true'); // d-pad up
  await sleep(400);
  const joyWhileTyping = await A.evaluate('window.__joyLog.slice()');
  await A.evaluate('window.__press(12, false); true');
  await sleep(300);
  const joyAfter = await A.evaluate('window.__joyLog.slice()');
  check('A: controller still controls the game while typing in chat', (await active(A)) === 'INPUT:chat' && joyWhileTyping.some((m) => m & 1) && joyAfter.at(-1) === 0, `masks ${JSON.stringify(joyAfter)}`);
  await A.call('Input.dispatchKeyEvent', { type: 'keyDown', code: 'Enter', key: 'Enter', windowsVirtualKeyCode: 13, text: '\r' });
  await A.call('Input.dispatchKeyEvent', { type: 'keyUp', code: 'Enter', key: 'Enter', windowsVirtualKeyCode: 13 });
  await click(A, 'canvas.video');
  check('A: clicking the game screen takes focus out of chat', (await active(A)) !== 'INPUT:chat', await active(A));
  await key(A, 'keyDown', 'KeyJ', 'j'); await key(A, 'keyUp', 'KeyJ', 'j'); await sleep(200);
  check('A: game receives keys again after one click', (await kb(A)).includes('down:KeyJ') && (await kb(A)).includes('up:KeyJ'));

  // ---- Issue 2 on B (chat inside the menu) ----
  await click(B, 'button[aria-label^="Room chat"]');
  await waitFor(B, `Boolean(document.querySelector('.room-chat-form input'))`, 'menu chat');
  await sleep(800); // let the menu finish opening
  await waitFor(B, `[...document.querySelectorAll('.room-chat-message')].some(m => m.innerText.includes('hello from a'))`, 'A message at B', 60);
  check('B: received chat from A', true);
  await click(B, '.room-chat-form input');
  const beforeB = (await kb(B)).length;
  for (const ch of 'hi a') {
    await key(B, 'keyDown', ch === ' ' ? 'Space' : `Key${ch.toUpperCase()}`, ch);
    await key(B, 'keyUp', ch === ' ' ? 'Space' : `Key${ch.toUpperCase()}`, ch);
  }
  await B.call('Input.dispatchKeyEvent', { type: 'keyDown', code: 'Enter', key: 'Enter', windowsVirtualKeyCode: 13, text: '\r' });
  await B.call('Input.dispatchKeyEvent', { type: 'keyUp', code: 'Enter', key: 'Enter', windowsVirtualKeyCode: 13 });
  await sleep(300);
  check('B: message shown as sent in menu chat', await B.evaluate(`[...document.querySelectorAll('.room-chat-message.mine')].some(m => m.innerText.includes('hi a'))`),
    `active=${await active(B)} input="${await B.evaluate(`document.querySelector('.room-chat-form input')?.value`)}"`);
  check('B: typing in menu chat sends no Amiga keys', (await kb(B)).length === beforeB);
  await B.evaluate(`[...document.querySelectorAll('button')].find(b => /Back to game|Resume game/.test(b.textContent))?.click(); true`);
  await sleep(400);
  await key(B, 'keyDown', 'KeyJ', 'j'); await key(B, 'keyUp', 'KeyJ', 'j'); await sleep(200);
  check('B: game receives keys after closing menu and clicking game', (await kb(B)).includes('down:KeyJ'));
  await waitFor(A, `[...document.querySelectorAll('.room-chat-message')].some(m => m.innerText.includes('hi a'))`, 'B message at A', 60);
  check('A: received chat from B', true);

  // ---- Emulation + serial kept running throughout ----
  await sleep(2000);
  for (const [peer, name] of [[A, 'A'], [B, 'B']]) {
    const now = await counters(peer);
    check(`${name}: serial kept flowing during chat`, now.emuIn - serialStart[name].emuIn > 50 && now.uartTx - serialStart[name].uartTx > 50, `+${now.emuIn - serialStart[name].emuIn} in / +${now.uartTx - serialStart[name].uartTx} out`);
  }
  const streams = {};
  for (const [peer, name] of [[A, 'A'], [B, 'B']]) streams[name] = await peer.evaluate(`${frameExpr}.contentWindow.getAmigaSerialDiagnostics().streams`);
  for (const [tx, rx] of [['A', 'B'], ['B', 'A']]) {
    const sent = streams[tx].uartTx; const got = streams[rx].emuIn; const n = Math.min(sent.length, got.length);
    check(`${tx}->${rx} serial word-exact`, sent.slice(0, n).every((v, i) => v === got[i]), `${n} words`);
  }
} finally {
  A.close(); B.close();
}
const failed = results.filter((r) => !r.ok).length;
console.log(failed ? `VERDICT: FAIL (${failed} of ${results.length})` : `VERDICT: PASS (${results.length} checks)`);
process.exit(failed ? 1 : 0);
