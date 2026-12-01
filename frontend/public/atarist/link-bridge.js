// Atari ST Link Play (experimental): serial bridge + background execution for
// the serial-patched Hatari core. Loaded only by link-launcher.html.
//
// Serial: the room page sends {type:"amiga_serial_in", words} (the same
// message the Amiga Link launcher uses, so the room's WebRTC serial channel is
// reused unchanged). Each byte goes into the ST's USART through
// Module._hatari_serial_push. Bytes the ST writes to its UDR are drained with
// _hatari_serial_pop every tick and posted up as {type:"amiga_serial_out", words}.
//
// Background: EmulatorJS runs Hatari from requestAnimationFrame, which browsers
// stop for hidden or covered pages (measured: 0 frames). A dedicated worker's
// timers keep firing, so when rAF has been quiet for 50 ms each 20 ms tick runs
// one main-loop iteration through Emscripten's own MainLoop.runIter (exposed by
// the Link Play core build). It never steps while the loop is paused or an
// Asyncify suspension is in progress, and it only runs when rAF is not, so no
// iteration is executed twice. Gaps over 1 s (page frozen by the browser) are
// reported to the room as stalls.
(function () {
  "use strict";

  const TICK_MS = 20;
  const RAF_STALE_MS = 50;
  const STALL_REPORT_MS = 1000;
  const MAX_CATCH_UP = 3;
  const LOG_LIMIT = 2000;
  const STREAM_LIMIT = 65536;
  const USART_NAMES = ["ucr", "baud", "rxQueued", "txQueued", "rxTotal", "txTotal", "rxLost", "txLost", "rsr", "tsr", "enabled", "ucrWrites", "timerDControl", "timerDData"];

  const diag = {
    counters: { uartTx: 0, toRoom: 0, fromRoom: 0, emuIn: 0, notReady: 0, rejected: 0 },
    hooked: false,
    inputPath: "none",
    log: [],
    streams: { uartTx: [], fromRoom: [], emuIn: [] },
    ucrLog: [],
  };
  const runner = {
    mode: "off",
    worker: null,
    timer: 0,
    lastRafAt: 0,
    lastTickAt: 0,
    lastProgressAt: 0,
    steppedTicks: 0,
    steppedIterations: 0,
    skippedBusy: 0,
    maxTickGapMs: 0,
    stalls: [],
  };
  let enabledModule = null;
  let lastUcr = -2;

  function module() {
    return window.EJS_emulator?.Module || window.EJS_emulator?.gameManager?.Module || null;
  }

  function hex(values) {
    return Array.from(values, (value) => value.toString(16).padStart(2, "0")).join(" ");
  }

  function record(stage, values) {
    diag.counters[stage] = (diag.counters[stage] || 0) + values.length;
    const stream = diag.streams[stage];
    if (stream && stream.length < STREAM_LIMIT) for (const value of values) stream.push(value);
    diag.log.push({ t: Math.round(performance.now()), stage, n: values.length, hex: hex(values) });
    if (diag.log.length > LOG_LIMIT) diag.log.splice(0, diag.log.length - LOG_LIMIT);
  }

  // The bridge must be enabled once per core instance (EmulatorJS can restart it).
  function bridgeModule() {
    const M = module();
    if (!M || typeof M._hatari_serial_push !== "function") return null;
    if (enabledModule !== M) {
      M._hatari_serial_enable(1);
      enabledModule = M;
      diag.hooked = true;
      diag.inputPath = "hatari-bridge";
    }
    return M;
  }

  function usart(M) {
    if (!M || typeof M._hatari_serial_get !== "function") return null;
    return Object.fromEntries(USART_NAMES.map((name, index) => [name, M._hatari_serial_get(index)]));
  }

  function writeSerialToEmulator(values) {
    const bytes = Array.from(values || [], (value) => Number(value) & 0xff);
    if (!bytes.length) return;
    record("fromRoom", bytes);
    const M = bridgeModule();
    if (!M) {
      // Emulator not started yet: like a cable plugged into a powered-off ST.
      diag.counters.notReady += bytes.length;
      diag.inputPath = "not-ready";
      return;
    }
    const accepted = [];
    for (const byte of bytes) {
      if (M._hatari_serial_push(byte)) accepted.push(byte);
      else diag.counters.rejected += 1;
    }
    if (accepted.length) record("emuIn", accepted);
  }

  function drainSerialOut(M) {
    const out = [];
    for (let byte = M._hatari_serial_pop(); byte >= 0; byte = M._hatari_serial_pop()) out.push(byte);
    if (!out.length) return;
    record("uartTx", out);
    record("toRoom", out);
    window.parent.postMessage({ type: "amiga_serial_out", words: out }, window.location.origin);
  }

  function noteUcr(M) {
    const ucr = M._hatari_serial_get(0);
    if (ucr === lastUcr) return;
    lastUcr = ucr;
    diag.ucrLog.push({ t: Math.round(performance.now()), ucr, baud: M._hatari_serial_get(1) });
    if (diag.ucrLog.length > 100) diag.ucrLog.shift();
  }

  function noteProgress(now, source) {
    const gap = runner.lastProgressAt ? now - runner.lastProgressAt : 0;
    runner.lastProgressAt = now;
    if (gap < STALL_REPORT_MS) return;
    const stall = { at: Math.round(now), ms: Math.round(gap), hidden: document.visibilityState === "hidden", source };
    runner.stalls.push(stall);
    if (runner.stalls.length > 50) runner.stalls.shift();
    window.parent.postMessage({ type: "amiga_link_stall", ...stall }, window.location.origin);
  }

  function mainLoopRunning(M) {
    const loop = M?.OSG_MainLoop;
    // MainLoop.pause() (EmulatorJS pause / toggleMainLoop(0)) clears the scheduler.
    return Boolean(loop && loop.func && loop.scheduler);
  }

  function trackRaf() {
    const onFrame = () => {
      runner.lastRafAt = performance.now();
      if (mainLoopRunning(module())) noteProgress(runner.lastRafAt, "raf");
      else runner.lastProgressAt = 0;
      requestAnimationFrame(onFrame);
    };
    requestAnimationFrame(onFrame);
  }

  function tick() {
    const now = performance.now();
    const gap = runner.lastTickAt ? now - runner.lastTickAt : TICK_MS;
    if (runner.lastTickAt) runner.maxTickGapMs = Math.max(runner.maxTickGapMs, Math.round(gap));
    runner.lastTickAt = now;

    const M = bridgeModule();
    if (!M) return;
    noteUcr(M);
    drainSerialOut(M);

    if (!mainLoopRunning(M)) {
      runner.lastProgressAt = 0;
      return;
    }
    if (now - runner.lastRafAt < RAF_STALE_MS) return; // rAF is driving the emulator

    const asyncify = M.OSG_Asyncify;
    if (asyncify && asyncify.state !== 0) {
      runner.skippedBusy += 1;
      return;
    }
    noteProgress(now, "worker");
    runner.steppedTicks += 1;
    const iterations = Math.min(MAX_CATCH_UP, Math.max(1, Math.round(gap / TICK_MS)));
    const loop = M.OSG_MainLoop;
    for (let i = 0; i < iterations; i += 1) {
      if (asyncify && asyncify.state !== 0) break;
      loop.runIter(loop.func);
      runner.steppedIterations += 1;
    }
    // Bytes produced by the iterations just run go out without waiting a tick.
    drainSerialOut(M);
  }

  function safeTick() {
    try {
      tick();
    } catch (error) {
      console.error("Atari ST Link Play tick failed", error);
    }
  }

  function startRunner() {
    if (runner.worker || runner.timer) return;
    try {
      const source = "let t=0;onmessage=(e)=>{clearInterval(t);if(e.data>0)t=setInterval(()=>postMessage(0),e.data);};";
      const url = URL.createObjectURL(new Blob([source], { type: "text/javascript" }));
      runner.worker = new Worker(url);
      URL.revokeObjectURL(url);
      runner.worker.onmessage = safeTick;
      runner.worker.postMessage(TICK_MS);
      runner.mode = "worker";
    } catch (error) {
      // Page timers are throttled in hidden tabs, so background play degrades.
      console.warn("Atari ST Link Play background worker unavailable", error);
      runner.timer = window.setInterval(safeTick, TICK_MS);
      runner.mode = "timer";
    }
  }

  function stopRunner() {
    runner.worker?.terminate();
    runner.worker = null;
    if (runner.timer) window.clearInterval(runner.timer);
    runner.timer = 0;
    runner.mode = "off";
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== window.location.origin) return;
    const data = event.data;
    if (data?.type === "amiga_serial_in") writeSerialToEmulator(data.words || data.bytes || [data.value]);
  });
  window.addEventListener("pagehide", stopRunner);
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) startRunner();
  });

  function snapshot() {
    const M = module();
    return {
      platform: "atarist",
      // false once the emulator runs means the serial-patched core did not load.
      bridgeAvailable: Boolean(M && typeof M._hatari_serial_push === "function"),
      backgroundHook: Boolean(M?.OSG_MainLoop),
      counters: { ...diag.counters },
      hooked: diag.hooked,
      inputPath: diag.inputPath,
      usart: usart(M),
      ucrLog: diag.ucrLog.slice(),
      frames: (() => { try { return window.EJS_emulator?.gameManager?.getFrameNum?.() ?? null; } catch { return null; } })(),
      background: {
        mode: runner.mode,
        steppedTicks: runner.steppedTicks,
        steppedIterations: runner.steppedIterations,
        skippedBusy: runner.skippedBusy,
        maxTickGapMs: runner.maxTickGapMs,
        stalls: runner.stalls.slice(),
      },
      log: diag.log.slice(),
      streams: Object.fromEntries(Object.entries(diag.streams).map(([stage, values]) => [stage, values.slice()])),
    };
  }
  // Same name as the Amiga Link launcher, so the room's diagnostics and
  // "Serial log" download work unchanged.
  window.getAmigaSerialDiagnostics = snapshot;
  window.getAtariStSerialDiagnostics = snapshot;

  trackRaf();
  startRunner();
})();
