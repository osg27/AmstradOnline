// Background/focus regression driver for Amiga Link Play.
//
// Opens two-tabs.html?side=A and ?side=B in two separate windows of one HEADED
// Chrome (headless Chrome never reports a page as hidden), wired together over
// a BroadcastChannel. It then hides side A only - by switching A's window to
// another tab, or by minimising A's window - while side B stays visible, and
// samples once per second:
//   - document.visibilityState of both pages,
//   - the emulated CPU cycle counter of both Amigas (does emulation run?),
//   - the launcher serial counters (does serial data flow?).
// Afterwards it checks the ping-pong chain (each reply == received byte + 1)
// and counts $00 kick-off bytes, which the test disk only sends after 1.5 s of
// silence on the line, i.e. whenever the link was broken.
//
// Needs serve.py (with --kickstart) on 8765. Usage:
//   node run-background.mjs <outDir> [phases]
// phases: comma list of visible:S | tab:S | min:S | blur:S, default below.
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const outDir = process.argv[2] || 'background-out';
const phaseSpec = process.argv[3] || 'visible:15,tab:5,visible:10,tab:30,visible:10,tab:60,visible:10,min:30,visible:10,blur:10,visible:10';
const base = process.env.FILES_ORIGIN || 'http://127.0.0.1:8765';
// PAGE_PATH=/__sttest/st-two-tabs.html (with FILES_ORIGIN=http://127.0.0.1:8766) runs the Atari ST version.
const pagePath = process.env.PAGE_PATH || '/__linktest/two-tabs.html';
const chrome = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(outDir, { recursive: true });

const port = 9400 + Math.floor(Math.random() * 500);
const profile = mkdtempSync(join(tmpdir(), 'amiga-link-bg-'));
// Deliberately no --disable-background-timer-throttling / --disable-renderer-backgrounding:
// the point is to see what a normal user's Chrome does.
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, '--no-first-run',
  '--no-default-browser-check', '--autoplay-policy=no-user-gesture-required', '--mute-audio', '--window-size=760,640', 'about:blank'], { stdio: 'ignore' });

let version;
for (let i = 0; i < 80 && !version; i++) { await sleep(250); version = await fetch(`http://127.0.0.1:${port}/json/version`).then((r) => r.json()).catch(() => null); }
const ws = new WebSocket(version.webSocketDebuggerUrl);
let nextId = 0;
const pending = new Map();
const consoleLines = [];
ws.onmessage = ({ data }) => {
  const m = JSON.parse(data);
  if (m.id && pending.has(m.id)) {
    const p = pending.get(m.id); pending.delete(m.id);
    if (m.error) p.reject(new Error(JSON.stringify(m.error))); else p.resolve(m.result);
  } else if (m.method === 'Runtime.consoleAPICalled') {
    consoleLines.push(`[${m.sessionId?.slice(0, 6)}] ` + m.params.args.map((a) => a.value ?? a.description).join(' '));
  } else if (m.method === 'Runtime.exceptionThrown') {
    consoleLines.push(`[${m.sessionId?.slice(0, 6)}] EXCEPTION ${m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text}`);
  }
};
await new Promise((r) => { ws.onopen = r; });
const call = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = ++nextId; pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});
async function attach(targetId) {
  const { sessionId } = await call('Target.attachToTarget', { targetId, flatten: true });
  await call('Runtime.enable', {}, sessionId);
  await call('Page.enable', {}, sessionId);
  return {
    targetId,
    sessionId,
    evaluate: async (expression) => {
      const r = await call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sessionId);
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    },
    screenshot: async () => Buffer.from((await call('Page.captureScreenshot', { format: 'png' }, sessionId)).data, 'base64'),
  };
}

const { targetInfos } = await call('Target.getTargets');
const A = await attach(targetInfos.find((t) => t.type === 'page').targetId);
await call('Page.navigate', { url: `${base}${pagePath}?side=A` }, A.sessionId);
const { targetId: bTarget } = await call('Target.createTarget', { url: `${base}${pagePath}?side=B`, newWindow: true });
const B = await attach(bTarget);
const { windowId: aWindow } = await call('Browser.getWindowForTarget', { targetId: A.targetId });
const { windowId: bWindow } = await call('Browser.getWindowForTarget', { targetId: B.targetId });
await call('Browser.setWindowBounds', { windowId: bWindow, bounds: { left: 780, top: 0, width: 760, height: 640 } }).catch(() => {});
await call('Browser.setWindowBounds', { windowId: aWindow, bounds: { left: 0, top: 0, width: 760, height: 640 } }).catch(() => {});

const probe = `(() => { const d = linkTest.diag(); return {
  vis: document.visibilityState, focus: document.hasFocus(), cpu: linkTest.cpu(),
  c: d?.counters || null, bg: d?.background || null }; })()`;
const samples = [];
const t0 = Date.now();
async function sample(phase) {
  const row = { t: Math.round((Date.now() - t0) / 1000), phase };
  for (const [name, page] of [['A', A], ['B', B]]) row[name] = await page.evaluate(probe).catch((e) => ({ error: String(e.message || e) }));
  samples.push(row);
  console.log(JSON.stringify(row));
}

// Wait for both Amigas to boot and the chain to start.
for (let i = 0; i < 60; i++) {
  await sleep(1000);
  const [a, b] = [await A.evaluate(probe).catch(() => null), await B.evaluate(probe).catch(() => null)];
  if (a?.c?.emuIn > 20 && b?.c?.emuIn > 20) break;
}

const phases = phaseSpec.split(',').map((p) => { const [kind, s] = p.split(':'); return { kind, seconds: Number(s) }; });
const marks = [];
let blankTarget = null;
for (const phase of phases) {
  const label = `${phase.kind}:${phase.seconds}`;
  if (phase.kind === 'tab') {
    await call('Target.activateTarget', { targetId: A.targetId });
    await sleep(200);
    ({ targetId: blankTarget } = await call('Target.createTarget', { url: 'about:blank', windowId: aWindow }).catch(() => call('Target.createTarget', { url: 'about:blank' })));
    await call('Target.activateTarget', { targetId: blankTarget });
  } else if (phase.kind === 'min') {
    await call('Browser.setWindowBounds', { windowId: aWindow, bounds: { windowState: 'minimized' } });
  } else if (phase.kind === 'blur') {
    // Focus moves to B's window; A stays visible (side by side) but loses focus.
    await call('Target.activateTarget', { targetId: B.targetId });
  }
  marks.push({ phase: label, startT: Math.round((Date.now() - t0) / 1000) });
  for (let s = 0; s < phase.seconds; s++) { await sleep(1000); await sample(label); }
  if (phase.kind === 'tab' && blankTarget) {
    await call('Target.activateTarget', { targetId: A.targetId });
    await call('Target.closeTarget', { targetId: blankTarget }).catch(() => {});
    blankTarget = null;
  } else if (phase.kind === 'min') {
    await call('Browser.setWindowBounds', { windowId: aWindow, bounds: { windowState: 'normal' } });
    await call('Browser.setWindowBounds', { windowId: aWindow, bounds: { left: 0, top: 0, width: 760, height: 640 } }).catch(() => {});
  }
}

writeFileSync(join(outDir, 'A-end.png'), await A.screenshot().catch(() => Buffer.alloc(0)));
writeFileSync(join(outDir, 'B-end.png'), await B.screenshot().catch(() => Buffer.alloc(0)));
const full = {};
for (const [name, page] of [['A', A], ['B', B]]) {
  full[name] = await page.evaluate('({ diag: linkTest.diag(), wire: linkTest.wire, visibility: linkTest.visibility })');
}

// ---- Analysis --------------------------------------------------------------
const byPhase = [];
let prev = null;
for (const row of samples) {
  if (prev && !row.A.error && !prev.A.error) {
    let entry = byPhase.at(-1);
    if (!entry || entry.phase !== row.phase || entry.endT !== prev.t) {
      entry = { phase: row.phase, startT: prev.t, endT: row.t, A: { cpu: 0, tx: 0, rx: 0, hidden: 0 }, B: { cpu: 0, tx: 0, rx: 0 } };
      byPhase.push(entry);
    }
    entry.endT = row.t;
    for (const side of ['A', 'B']) {
      entry[side].cpu += (row[side].cpu ?? 0) - (prev[side].cpu ?? 0);
      entry[side].tx += (row[side].c?.uartTx ?? 0) - (prev[side].c?.uartTx ?? 0);
      entry[side].rx += (row[side].c?.emuIn ?? 0) - (prev[side].c?.emuIn ?? 0);
    }
    if (row.A.vis === 'hidden') entry.A.hidden += 1;
  }
  prev = row;
}
function chain(side) {
  const rx = full[side].diag.streams.emuIn.map((w) => w & 0xff);
  const tx = full[side].diag.streams.uartTx.map((w) => w & 0xff);
  // Walk the transmit stream: each word must be the reply to the next received
  // byte (r+1, which legitimately wraps to $00), or a $00 timeout kick-off.
  const expected = rx.map((v) => (v + 1) & 255);
  let j = 0;
  let kickoffs = 0;
  let mismatch = -1;
  for (let i = 0; i < tx.length; i++) {
    if (j < expected.length && tx[i] === expected[j]) j++;
    else if (tx[i] === 0) kickoffs++;
    else { mismatch = i; break; }
  }
  return { received: rx.length, sent: tx.length, kickoffs, firstMismatch: mismatch };
}
const wordExact = (from, to) => {
  const sent = full[from].diag.streams.uartTx; const got = full[to].diag.streams.emuIn;
  const n = Math.min(sent.length, got.length);
  return { sent: sent.length, delivered: got.length, firstMismatch: sent.slice(0, n).findIndex((v, i) => v !== got[i]) };
};
const report = {
  phases: byPhase.map((p) => ({ ...p, seconds: p.endT - p.startT })),
  chain: { A: chain('A'), B: chain('B') },
  delivery: { 'A->B': wordExact('A', 'B'), 'B->A': wordExact('B', 'A') },
  background: { A: full.A.diag.background || null, B: full.B.diag.background || null },
};
console.log('\n==== per phase (cpu = emulated CPU cycles, tx/rx = serial words) ====');
for (const p of report.phases) {
  console.log(`${p.phase.padEnd(11)} ${String(p.seconds).padStart(3)}s  A hidden ${String(p.A.hidden).padStart(3)}s  A cpu ${String(p.A.cpu).padStart(11)} tx ${String(p.A.tx).padStart(5)} rx ${String(p.A.rx).padStart(5)} | B cpu ${String(p.B.cpu).padStart(11)} tx ${String(p.B.tx).padStart(5)} rx ${String(p.B.rx).padStart(5)}`);
}
console.log('chain', JSON.stringify(report.chain));
console.log('delivery', JSON.stringify(report.delivery));
console.log('background', JSON.stringify(report.background));
writeFileSync(join(outDir, 'diagnostics.json'), JSON.stringify({ phaseSpec, marks, samples, report, full }, null, 1));
writeFileSync(join(outDir, 'console.log'), consoleLines.join('\n'));
ws.close();
proc.kill();
