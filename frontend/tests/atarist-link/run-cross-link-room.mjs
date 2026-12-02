// Cross Platform Link Play end to end through the real site: an Amiga player
// hosts a Link Game that also exists for the Atari ST, the guest is asked which
// computer to use and picks Atari ST, each loads their own computer's disk, and
// the vAmiga and Hatari emulators exchange serial data over WebRTC.
// Uses the two ping-pong test disks (Amiga ADF and ST), published under the
// same title so the catalogue pairs them. Each test program replies to every
// byte with byte+1, so a correct reply proves the other CPU read the byte.
// Requirements: local-backend.py on 8000 (LinkTestA promoted to admin), Vite on
// 4173, amiga-link/serve.py --kickstart on 8765 (Amiga Kickstart 1.3 source).
// Usage: node run-cross-link-room.mjs <tokens.json> [outDir]
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchBrowser, sleep } from '../amiga-link/cdp.mjs';

const [tokensPath, outDir = 'cross-room-out'] = process.argv.slice(2);
const tokens = JSON.parse(readFileSync(tokensPath, 'utf8'));
const app = process.env.APP_URL || 'http://127.0.0.1:4173';
const api = process.env.API_URL || 'http://127.0.0.1:8000';
const kickUrl = process.env.KICKSTART_URL || 'http://127.0.0.1:8765/__linktest/kick.rom';
const adf = readFileSync(fileURLToPath(new URL('../amiga-link/serial-pingpong.adf', import.meta.url)));
const st = readFileSync(fileURLToPath(new URL('./serial-pingpong-st.st', import.meta.url)));
const title = `Cross test disk ${Date.now() % 100000}`;
mkdirSync(outDir, { recursive: true });
const results = [];
const check = (label, ok, detail = '') => { results.push(ok); console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${detail ? ` (${detail})` : ''}`); };
const amigaFrame = `document.querySelector('iframe[src*="/amiga/launcher.html"]')`;
const stFrame = `document.querySelector('iframe[src*="/atarist/link-launcher.html"]')`;
async function waitFor(peer, expression, label, tries = 480) {
  for (let i = 0; i < tries; i++) { if (await peer.evaluate(expression).catch(() => false)) return; await sleep(250); }
  throw new Error(`${peer.label}: timed out waiting for ${label}: ${await peer.evaluate('document.body.innerText.slice(0, 500)').catch(() => '')}`);
}
const publish = (peer, bytes, fileName, platform, gameTitle) => peer.evaluate(`(async () => {
  const body = new FormData();
  body.append('title', ${JSON.stringify(gameTitle)}); body.append('platform', '${platform}');
  body.append('file', new File([new Uint8Array(${JSON.stringify(Array.from(bytes))})], '${fileName}'));
  const r = await fetch('${api}/auth/link-games', { method: 'POST', body, headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } });
  return { status: r.status, game: await r.json() };
})()`);

const A = await launchBrowser('A', { width: 1440, height: 950 });
const B = await launchBrowser('B', { width: 1440, height: 950 });
try {
  for (const [peer, name] of [[A, 'LinkTestA'], [B, 'LinkTestB']]) {
    await peer.navigate(`${app}/`);
    await peer.evaluate(`localStorage.setItem('token', ${JSON.stringify(tokens[name])}); localStorage.setItem('amiga-kickstart-source-url', ${JSON.stringify(kickUrl)}); ${name === 'LinkTestA' ? "localStorage.setItem('isAdmin', 'true');" : ''} true`);
  }
  const amigaGame = await publish(A, adf, 'serial-pingpong.adf', 'amiga', title);
  const stGame = await publish(A, st, 'serial-pingpong-st.st', 'atarist', `${title} (Atari ST)`);
  check('Amiga and Atari ST versions published and paired', amigaGame.status === 201 && stGame.status === 201 && stGame.game.platform === 'atarist');

  await A.navigate(`${app}/link-games`);
  const card = `[...document.querySelectorAll('.osg-link-game-card')].find((c) => c.innerText.includes(${JSON.stringify(title)}) && c.innerText.includes('AMIGA'))`;
  await waitFor(A, `Boolean(${card})`, 'Amiga card');
  check('catalogue marks the game as Cross Platform Link Play', await A.evaluate(`${card}.innerText.includes('Cross Platform Link Play') && ${card}.innerText.includes('Atari ST')`));
  await A.evaluate(`${card}.querySelector('button').click(); true`);
  await waitFor(A, `/\\/room\\/[A-Z0-9]+/.test(location.pathname)`, 'room navigation');
  const roomCode = await A.evaluate(`location.pathname.split('/').pop()`);

  const joined = await B.evaluate(`fetch('${api}/rooms/join', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('token') }, body: JSON.stringify({ room_code: '${roomCode}' }) }).then((r) => r.status)`);
  check('guest joins with the room code', joined === 200);
  await B.navigate(`${app}/room/${roomCode}`);
  await waitFor(B, `[...document.querySelectorAll('button')].some((b) => /Play on Atari ST/.test(b.textContent))`, 'computer chooser');
  check('guest is asked which computer to play on', await B.evaluate(`[...document.querySelectorAll('button')].some((b) => /Play on Amiga/.test(b.textContent))`));
  await B.evaluate(`[...document.querySelectorAll('button')].find((b) => /Play on Atari ST/.test(b.textContent)).click(); true`);

  await waitFor(A, `(${amigaFrame}?.contentWindow?.getAmigaSerialDiagnostics?.()?.hooked) === true`, 'host Amiga emulator');
  await waitFor(B, `(${stFrame}?.contentWindow?.getAtariStSerialDiagnostics?.()?.frames || 0) > 100`, 'guest Atari ST emulator');
  check('host runs vAmiga and guest runs the patched Hatari', true);
  await waitFor(A, `window.__amigaLinkDiagnostics?.().channel === 'open'`, 'serial channel (host)');
  await waitFor(B, `window.__amigaLinkDiagnostics?.().channel === 'open'`, 'serial channel (guest)');
  await waitFor(A, `window.__amigaLinkDiagnostics?.().crossPlatform?.remote === 'atarist'`, 'host learns the guest is an ST');
  await waitFor(B, `window.__amigaLinkDiagnostics?.().crossPlatform?.remote === 'amiga'`, 'guest learns the host is an Amiga');
  check('each side knows the other computer', true);
  check('rooms are labelled Cross Platform Link Play', await A.evaluate(`document.body.innerText.includes('Cross Platform Link Play (Amiga)')`) && await B.evaluate(`document.body.innerText.includes('Cross Platform Link Play (Atari ST)')`));

  await waitFor(A, `(${amigaFrame}.contentWindow.getAmigaSerialDiagnostics().counters.emuIn || 0) > 40`, 'serial data into the Amiga');
  await waitFor(B, `(${stFrame}.contentWindow.getAtariStSerialDiagnostics().counters.emuIn || 0) > 40`, 'serial data into the ST');
  await sleep(4000);
  const amiga = await A.evaluate(`${amigaFrame}.contentWindow.getAmigaSerialDiagnostics()`);
  const atari = await B.evaluate(`${stFrame}.contentWindow.getAtariStSerialDiagnostics()`);
  const linkA = await A.evaluate('window.__amigaLinkDiagnostics().crossPlatform');
  // Bytes: Amiga words carry data in bits 0-7.
  const amigaTx = amiga.streams.uartTx.map((w) => w & 0xff); const amigaRx = amiga.streams.emuIn;
  const stTx = atari.streams.uartTx; const stRx = atari.streams.emuIn;
  const n1 = Math.min(amigaTx.length, stRx.length); const n2 = Math.min(stTx.length, amigaRx.length);
  check('Amiga -> ST bytes delivered exactly', n1 > 40 && amigaTx.slice(0, n1).every((v, i) => v === stRx[i]), `${amigaTx.length} sent / ${stRx.length} received`);
  check('ST -> Amiga bytes delivered exactly', n2 > 40 && stTx.slice(0, n2).every((v, i) => v === (amigaRx[i] & 0xff)), `${stTx.length} sent / ${amigaRx.length} received`);
  check('Amiga received ST bytes as 8N1 SERDAT words (learned from the Amiga program)', amigaRx.slice(0, n2).every((w) => (w & 0x300) === 0x100) && linkA.amigaFraming.bits === 8 && linkA.amigaFraming.source === 'amiga', JSON.stringify(linkA.amigaFraming));
  const replies = (rx, tx) => { const expected = rx.map((v) => ((v & 0xff) + 1) & 255); let j = 0; for (const v of tx) { if (j < expected.length && v === expected[j]) j++; else if (v !== 0) return -1; } return j; };
  const amigaReplies = replies(amigaRx, amigaTx); const stReplies = replies(stRx, stTx);
  check('the Amiga CPU read and answered the ST bytes', amigaReplies > 30, `${amigaReplies} correct replies`);
  check('the ST CPU read and answered the Amiga bytes', stReplies > 30, `${stReplies} correct replies`);
  check('room chat is available', await A.evaluate(`Boolean(document.querySelector('.room-chat'))`));
  for (const peer of [A, B]) writeFileSync(join(outDir, `${peer.label}.png`), await peer.screenshot());
  writeFileSync(join(outDir, 'diagnostics.json'), JSON.stringify({ roomCode, linkA, amiga: { counters: amiga.counters }, atari: { counters: atari.counters, usart: atari.usart } }, null, 1));
} finally {
  A.close(); B.close();
}
const failed = results.filter((ok) => !ok).length;
console.log(failed ? `VERDICT: FAIL (${failed} of ${results.length})` : `VERDICT: PASS (${results.length} checks)`);
process.exit(failed ? 1 : 0);
