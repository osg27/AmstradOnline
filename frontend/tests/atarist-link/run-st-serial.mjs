// Drives st-host.html in headless Chrome and reports emulator + serial evidence.
// Usage: node run-st-serial.mjs <outDir> <query> [seconds] [steps.json]
//   query e.g. "disk=pingpong&peer=echo" or "disk=game&peer=none"
// steps: [{wait, joy, key, mouse:{dx,dy}|'click', shot}] sent as the room page does.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { launchBrowser, sleep } from '../amiga-link/cdp.mjs';

const [outDir = 'st-out', query = 'disk=pingpong&peer=echo', secondsArg = '25', stepsPath] = process.argv.slice(2);
const base = process.env.ST_ORIGIN || 'http://127.0.0.1:8766';
const steps = stepsPath ? JSON.parse(readFileSync(stepsPath, 'utf8')) : [];
mkdirSync(outDir, { recursive: true });
const b = await launchBrowser('st', { width: 820, height: 640 });
try {
  await b.navigate(`${base}/__sttest/st-host.html?${query}`);
  for (let i = 0; i < 60 && !(await b.evaluate('stTest.frames() > 50')); i++) await sleep(500);
  const post = (msg) => b.evaluate(`stTest.post(${JSON.stringify(msg)}); true`);
  const frames0 = await b.evaluate('stTest.frames()');
  const t0 = Date.now();
  for (const step of steps) {
    if (step.wait) await sleep(step.wait);
    if (step.joy !== undefined) { await post({ type: 'amstrad_remote_joystick', mask: step.joy, player: step.player || 1 }); await sleep(step.ms || 200); await post({ type: 'amstrad_remote_joystick', mask: 0, player: step.player || 1 }); }
    if (step.key) for (const action of ['down', 'up']) { await post({ type: 'amstrad_remote_control', key: step.key, code: step.code || step.key, action, player: 1 }); await sleep(step.ms || 150); }
    if (step.mouse === 'click') { await post({ type: 'amiga_mouse_button', button: 1, action: 'down' }); await sleep(150); await post({ type: 'amiga_mouse_button', button: 1, action: 'up' }); }
    else if (step.mouse) await post({ type: 'amiga_mouse_move', movementX: step.mouse.dx, movementY: step.mouse.dy });
    if (step.shot) writeFileSync(join(outDir, `${step.shot}.png`), await b.screenshot());
  }
  const remaining = Number(secondsArg) * 1000 - (Date.now() - t0);
  if (remaining > 0) await sleep(remaining);
  const result = await b.evaluate(`({ frames: stTest.frames(), hasBridge: stTest.hasBridge(), stat: stTest.stat(), st: stTest.st })`);
  result.fps = ((result.frames - frames0) / ((Date.now() - t0) / 1000)).toFixed(1);
  writeFileSync(join(outDir, 'end.png'), await b.screenshot());
  // Ping-pong check: after each ST byte b the peer pushed b+1, so the ST's
  // next byte must be b+2 (or $00 if the ST timed out and kicked off again).
  const tx = result.st.tx;
  let chained = 0; let kickoffs = 0; let broken = -1;
  for (let i = 1; i < tx.length; i++) {
    if (tx[i] === ((tx[i - 1] + 2) & 255)) chained++;
    else if (tx[i] === 0) kickoffs++;
    else { broken = i; break; }
  }
  result.chain = { stBytes: tx.length, pushedBytes: result.st.pushed.length, chained, kickoffs, firstBreak: broken };
  console.log(JSON.stringify({ fps: result.fps, hasBridge: result.hasBridge, stat: result.stat, ucrLog: result.st.ucrLog, chain: result.chain, audioPeak: result.st.audioPeak, firstTx: tx.slice(0, 12) }, null, 1));
  writeFileSync(join(outDir, 'result.json'), JSON.stringify(result, null, 1));
  writeFileSync(join(outDir, 'console.log'), b.consoleLines.join('\n'));
} finally {
  b.close();
}
