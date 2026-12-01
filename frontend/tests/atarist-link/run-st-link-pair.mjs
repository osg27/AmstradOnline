// Two Atari ST Link Play launchers on one page (two-st-link.html), each running
// the ST ping-pong disk, cross-wired like the room page. Verifies serial data
// flows both ways through the patched Hatari cores and that each ST's replies
// are its received bytes + 1 (the ST CPU really read them).
// Needs serve-st.py on 8766 (no core override needed: link-launcher.html uses
// the committed Link Play cores). Usage: node run-st-link-pair.mjs <outDir> [seconds]
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { launchBrowser, sleep } from '../amiga-link/cdp.mjs';

const [outDir = 'st-pair-out', secondsArg = '30'] = process.argv.slice(2);
const base = process.env.ST_ORIGIN || 'http://127.0.0.1:8766';
mkdirSync(outDir, { recursive: true });
const b = await launchBrowser('stpair', { width: 1320, height: 560 });
try {
  await b.navigate(`${base}/__sttest/two-st-link.html`);
  const samples = [];
  for (let s = 5; s <= Number(secondsArg); s += 5) {
    await sleep(5000);
    const row = await b.evaluate(`(() => { const d = linkTest.diag(); const pick = (x) => x && { frames: x.frames, counters: x.counters, usart: x.usart && { ucr: x.usart.ucr, baud: x.usart.baud, rxLost: x.usart.rxLost, txLost: x.usart.txLost } }; return { A: pick(d.A), B: pick(d.B) }; })()`);
    samples.push({ t: s, ...row });
    console.log(`t=${s}s`, JSON.stringify(row));
  }
  const full = await b.evaluate('linkTest.diag()');
  writeFileSync(join(outDir, 'screen.png'), await b.screenshot());
  let ok = true;
  for (const [tx, rx] of [['A', 'B'], ['B', 'A']]) {
    const sent = full[tx].streams.uartTx; const got = full[rx].streams.emuIn;
    const n = Math.min(sent.length, got.length);
    const mismatch = sent.slice(0, n).findIndex((v, i) => v !== got[i]);
    console.log(`${tx}->${rx}: ${tx} sent ${sent.length}, ${rx} received ${got.length}, first mismatch ${mismatch}`);
    if (mismatch !== -1 || got.length < 20) ok = false;
  }
  for (const side of ['A', 'B']) {
    const rxs = full[side].streams.emuIn; const txs = full[side].streams.uartTx;
    const expected = rxs.map((v) => (v + 1) & 255);
    let j = 0; let kick = 0; let bad = -1;
    for (let i = 0; i < txs.length; i++) {
      if (j < expected.length && txs[i] === expected[j]) j++;
      else if (txs[i] === 0) kick++;
      else { bad = i; break; }
    }
    console.log(`${side}: replies matched ${j}, kick-offs ${kick}, first bad reply ${bad}, UCR ${full[side].usart?.ucr}, baud ${full[side].usart?.baud}, background ${JSON.stringify(full[side].background)}`);
    if (bad !== -1 || j < 20) ok = false;
  }
  writeFileSync(join(outDir, 'diagnostics.json'), JSON.stringify({ samples, full }, null, 1));
  writeFileSync(join(outDir, 'console.log'), b.consoleLines.join('\n'));
  console.log(ok ? 'VERDICT: PASS - two patched Hatari instances exchanged serial data both ways' : 'VERDICT: FAIL');
  process.exitCode = ok ? 0 : 1;
} finally {
  b.close();
}
