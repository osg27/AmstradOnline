// Atari ST Link Play end to end through the real site: an admin publishes an
// Atari ST disk in Link Games, hosts it from the catalogue, a second player
// joins with the room code, both rooms load the disk into their own patched
// Hatari and the two STs exchange serial data over the room's WebRTC channel.
// Uses the ST ping-pong test disk (not a game). Requirements: local-backend.py
// on 8000 with LinkTestA promoted to admin, Vite on 4173.
// Usage: node run-st-link-room.mjs <tokens.json> [outDir]
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchBrowser, sleep } from '../amiga-link/cdp.mjs';

const [tokensPath, outDir = 'st-room-out'] = process.argv.slice(2);
const tokens = JSON.parse(readFileSync(tokensPath, 'utf8'));
const app = process.env.APP_URL || 'http://127.0.0.1:4173';
const api = process.env.API_URL || 'http://127.0.0.1:8000';
const disk = readFileSync(fileURLToPath(new URL('./serial-pingpong-st.st', import.meta.url)));
mkdirSync(outDir, { recursive: true });
const results = [];
const check = (label, ok, detail = '') => { results.push(ok); console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${detail ? ` (${detail})` : ''}`); };
const frameExpr = `document.querySelector('iframe[src*="/atarist/link-launcher.html"]')`;
async function waitFor(peer, expression, label, tries = 240) {
  for (let i = 0; i < tries; i++) { if (await peer.evaluate(expression).catch(() => false)) return true; await sleep(250); }
  throw new Error(`${peer.label}: timed out waiting for ${label}: ${await peer.evaluate('document.body.innerText.slice(0, 600)').catch(() => '')}`);
}
const launcherDiag = (peer) => peer.evaluate(`${frameExpr}?.contentWindow?.getAtariStSerialDiagnostics?.() || null`);

const A = await launchBrowser('A', { width: 1440, height: 950 });
const B = await launchBrowser('B', { width: 1440, height: 950 });
try {
  for (const [peer, name] of [[A, 'LinkTestA'], [B, 'LinkTestB']]) {
    await peer.navigate(`${app}/`);
    await peer.evaluate(`localStorage.setItem('token', ${JSON.stringify(tokens[name])}); ${name === 'LinkTestA' ? "localStorage.setItem('isAdmin', 'true');" : ''} true`);
  }
  // Admin publishes an Atari ST disk through the real upload endpoint.
  const uploaded = await A.evaluate(`(async () => {
    const body = new FormData();
    body.append('title', 'ST serial test disk'); body.append('notes', 'Automated test'); body.append('platform', 'atarist');
    body.append('file', new File([new Uint8Array(${JSON.stringify(Array.from(disk))})], 'serial-pingpong-st.st'));
    const r = await fetch('${api}/auth/link-games', { method: 'POST', body, headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } });
    return { status: r.status, game: await r.json() };
  })()`);
  check('admin can publish an Atari ST disk', uploaded.status === 201 && uploaded.game.platform === 'atarist', `status ${uploaded.status}`);

  // Host from the Link Games catalogue page.
  await A.navigate(`${app}/link-games`);
  await waitFor(A, `[...document.querySelectorAll('.osg-link-game-card')].some((c) => c.innerText.includes('ST serial test disk'))`, 'catalogue card');
  const cardText = await A.evaluate(`[...document.querySelectorAll('.osg-link-game-card')].find((c) => c.innerText.includes('ST serial test disk')).innerText`);
  check('catalogue shows the game as Atari ST (experimental)', /ATARI ST/.test(cardText) && /EXPERIMENTAL/.test(cardText), cardText.split('\n')[0]);
  await A.evaluate(`[...document.querySelectorAll('.osg-link-game-card')].find((c) => c.innerText.includes('ST serial test disk')).querySelector('button').click(); true`);
  await waitFor(A, `/\\/room\\/[A-Z0-9]+/.test(location.pathname)`, 'room navigation');
  const roomCode = await A.evaluate(`location.pathname.split('/').pop()`);
  const room = await A.evaluate(`fetch('${api}/rooms/${roomCode}', { headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } }).then((r) => r.json())`);
  // Repeated runs publish several entries with this title, so check the room's game is an Atari ST entry.
  const shared = room.shared_link_game_id ? await A.evaluate(`fetch('${api}/auth/link-games/${room.shared_link_game_id}', { headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } }).then((r) => r.json())`) : null;
  check('hosting creates an atarist_link multiplayer room with the shared disk', room.system === 'atarist_link' && room.hosting_mode === 'multiplayer' && shared?.platform === 'atarist' && shared?.sha256 === uploaded.game.sha256, `${room.system} ${roomCode}`);

  // Second player joins with only the room code.
  const joined = await B.evaluate(`fetch('${api}/rooms/join', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('token') }, body: JSON.stringify({ room_code: '${roomCode}' }) }).then((r) => r.status)`);
  check('second player can join', joined === 200, `status ${joined}`);
  await B.navigate(`${app}/room/${roomCode}`);

  for (const peer of [A, B]) {
    await waitFor(peer, `Boolean(${frameExpr})`, 'Atari ST Link launcher');
    await waitFor(peer, `(${frameExpr}?.contentWindow?.getAtariStSerialDiagnostics?.()?.frames || 0) > 100`, 'local emulator running', 480);
  }
  for (const peer of [A, B]) {
    const d = await launcherDiag(peer);
    check(`${peer.label}: runs its own patched Hatari with the serial bridge`, d?.bridgeAvailable === true && d?.backgroundHook === true, `frames ${d?.frames}`);
    check(`${peer.label}: room labelled experimental`, await peer.evaluate(`document.body.innerText.includes('Atari ST Link Play (experimental)')`));
  }
  await waitFor(A, `window.__amigaLinkDiagnostics?.().channel === 'open'`, 'serial channel open on host', 240);
  await waitFor(B, `window.__amigaLinkDiagnostics?.().channel === 'open'`, 'serial channel open on guest', 240);
  check('WebRTC serial channel open on both sides', true);
  await waitFor(A, `(${frameExpr}.contentWindow.getAtariStSerialDiagnostics().counters.emuIn || 0) > 30`, 'serial data at host ST', 480);
  await waitFor(B, `(${frameExpr}.contentWindow.getAtariStSerialDiagnostics().counters.emuIn || 0) > 30`, 'serial data at guest ST', 480);
  await sleep(4000);
  const dA = await launcherDiag(A); const dB = await launcherDiag(B);
  for (const [tx, rx, from, to] of [['A', 'B', dA, dB], ['B', 'A', dB, dA]]) {
    const sent = from.streams.uartTx; const got = to.streams.emuIn; const n = Math.min(sent.length, got.length);
    const mismatch = sent.slice(0, n).findIndex((v, i) => v !== got[i]);
    check(`${tx}->${rx} serial over WebRTC word-exact`, n > 30 && mismatch === -1, `${sent.length} sent / ${got.length} received`);
  }
  check('both STs report the USART setup the program chose', dA.usart?.ucr === 0x88 && dB.usart?.ucr === 0x88 && dA.usart?.baud === 9600, `UCR ${dA.usart?.ucr}/${dB.usart?.ucr}`);
  // The serial counters and USART readout live in the game menu's system panel.
  await A.evaluate(`document.querySelector('button[aria-label="Open game menu"]').click(); true`);
  await sleep(600);
  await A.evaluate(`document.querySelector('button.osg-cat[data-cat="system"]')?.click(); true`);
  await sleep(800);
  check('system panel shows the ST USART diagnostics', await A.evaluate(`document.body.innerText.includes('ST USART: UCR $88, 9600 baud')`),
    (await A.evaluate(`document.body.innerText.split('\\n').filter((line) => line.includes('USART') || line.startsWith('Serial:')).join(' | ')`)));
  check('room chat is available', await A.evaluate(`Boolean(document.querySelector('.room-chat'))`));
  for (const peer of [A, B]) writeFileSync(join(outDir, `${peer.label}.png`), await peer.screenshot());
  writeFileSync(join(outDir, 'diagnostics.json'), JSON.stringify({ roomCode, A: { ...dA, log: undefined }, B: { ...dB, log: undefined } }, null, 1));
} finally {
  A.close(); B.close();
}
const failed = results.filter((ok) => !ok).length;
console.log(failed ? `VERDICT: FAIL (${failed} of ${results.length})` : `VERDICT: PASS (${results.length} checks)`);
process.exit(failed ? 1 : 0);
