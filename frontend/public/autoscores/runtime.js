(() => {
  // src/features/retroachievements/memory.js
  function readMegaDriveMemory(core, address, length) {
    if (!core || !Number.isInteger(address) || !Number.isInteger(length) || address < 0 || length < 1 || address + length > 131072) return null;
    const ram = core._ra_get_work_ram?.() || 0;
    const save = core._ra_get_save_ram?.() || 0;
    if (!ram) return null;
    const result = new Uint8Array(length);
    for (let index = 0; index < length; index++) {
      const offset = address + index;
      if (offset < 65536) result[index] = core.HEAPU8[ram + offset];
      else if (save) result[index] = core.HEAPU8[save + offset - 65536];
      else return index ? result.subarray(0, index) : null;
    }
    return result;
  }
  function readMasterSystemMemory(core, address, length) {
    if (!core || !Number.isInteger(address) || !Number.isInteger(length) || address < 0 || length < 1 || address + length > 40960) return null;
    const ram = core._ra_get_work_ram?.() || 0;
    const save = core._ra_get_save_ram?.() || 0;
    if (!ram) return null;
    const result = new Uint8Array(length);
    for (let index = 0; index < length; index++) {
      const offset = address + index;
      if (offset < 8192) result[index] = core.HEAPU8[ram + offset];
      else if (save) result[index] = core.HEAPU8[save + offset - 8192];
      else return index ? result.subarray(0, index) : null;
    }
    return result;
  }
  function readSnesMemory(core, address, length) {
    if (!core?.HEAPU8 || !core._ra_memory_data || !core._ra_memory_size || !Number.isInteger(address) || !Number.isInteger(length) || address < 0 || length < 1 || address + length > 655360) return null;
    const ram = core._ra_memory_data(2), ramSize = core._ra_memory_size(2);
    if (!ram || ramSize !== 131072 || ram + ramSize > core.HEAPU8.length) return null;
    const save = core._ra_memory_data(0), saveSize = core._ra_memory_size(0);
    const result = new Uint8Array(length);
    for (let i = 0; i < length; i++) {
      const at = address + i;
      if (at < 131072) result[i] = core.HEAPU8[ram + at];
      else if (save > 0 && saveSize > 0 && at - 131072 < saveSize && save + saveSize <= core.HEAPU8.length) result[i] = core.HEAPU8[save + at - 131072];
      else return i ? result.subarray(0, i) : null;
    }
    return result;
  }
  function readNesMemory(core, address, length) {
    const heap = core?.HEAPU8;
    if (!heap || !core._ra_memory_data || !core._ra_memory_size || !core._ra_nes_pages || !core._ra_nes_unmapped || !Number.isInteger(address) || !Number.isInteger(length) || address < 0 || length < 1 || address + length > 65536) return null;
    const ram = core._ra_memory_data(2), size = core._ra_memory_size(2);
    const pages = core._ra_nes_pages(), unmapped = core._ra_nes_unmapped();
    if (!ram || size !== 2048 || ram + size > heap.length || pages <= 0 || pages + 128 > heap.length || unmapped <= 0 || unmapped + 8192 > heap.length) return null;
    const view = new DataView(heap.buffer, heap.byteOffset, heap.byteLength);
    const result = new Uint8Array(length);
    for (let i = 0; i < length; i++) {
      const at = address + i;
      if (at < 8192) {
        result[i] = heap[ram + (at & 2047)];
        continue;
      }
      if (at >= 16416) {
        const base = view.getUint32(pages + (at >>> 11) * 4, true);
        const pointer = base + at >>> 0;
        if (base && pointer < heap.length && !(pointer >= unmapped && pointer < unmapped + 8192)) {
          result[i] = heap[pointer];
          continue;
        }
      }
      return i ? result.subarray(0, i) : null;
    }
    return result;
  }

  // src/features/autoScores/codec.js
  function decodeVariable(bytes, variable) {
    const { kind, size, endian } = variable;
    if (!bytes || bytes.length !== size) return null;
    const ordered = endian === "<" ? Array.from(bytes).reverse() : Array.from(bytes);
    if (kind === "u" || kind === "i") {
      let value2 = 0;
      for (const byte of ordered) value2 = value2 * 256 + byte;
      if (kind === "i" && value2 >= 2 ** (8 * size - 1)) value2 -= 2 ** (8 * size);
      return value2;
    }
    let value = 0;
    if (kind === "d") {
      for (const byte of ordered) {
        const high = byte >> 4, low = byte & 15;
        if (high > 9 || low > 9) return null;
        value = value * 100 + high * 10 + low;
      }
      return value;
    }
    if (kind === "n") {
      for (const byte of ordered) {
        const digit = byte & 15;
        if (digit > 9) return null;
        value = value * 10 + digit;
      }
      return value;
    }
    return null;
  }
  var OPERATORS = {
    nonzero: (value) => value !== 0,
    zero: (value) => value === 0,
    positive: (value) => value > 0,
    negative: (value) => value < 0,
    equal: (value, reference) => value === reference,
    "not-equal": (value, reference) => value !== reference,
    "less-than": (value, reference) => value < reference,
    "greater-than": (value, reference) => value > reference,
    "less-or-equal": (value, reference) => value <= reference,
    "greater-or-equal": (value, reference) => value >= reference
  };
  function applyOperator(op, value, reference = 0) {
    const operator = OPERATORS[op];
    return operator ? operator(value, reference) : null;
  }
  function evaluateGameOver(gameover, readValue) {
    const results = [];
    for (const check of gameover.checks) {
      const value = readValue(check.variable);
      if (value === null || value === void 0) return null;
      const result = applyOperator(check.op, value, check.reference);
      if (result === null) return null;
      results.push(result);
    }
    if (!results.length) return null;
    return gameover.condition === "all" ? results.every(Boolean) : results.some(Boolean);
  }

  // src/features/autoScores/tracker.js
  var SAMPLE_INTERVAL_FRAMES = 6;
  var DONE_CONFIRMATIONS = 2;
  var STABLE_SAMPLES = 20;
  var CHECKPOINT_FRAMES = 360;
  var MIN_CHECKPOINT_FRAMES = 600;
  var AutoScoreTracker = class {
    constructor({ definition, readBytes, submit, onChange, sampleInterval = SAMPLE_INTERVAL_FRAMES, stableSamples = STABLE_SAMPLES }) {
      this.definition = definition;
      this.readBytes = readBytes;
      this.submitScore = submit;
      this.onChange = onChange || (() => {
      });
      this.sampleInterval = sampleInterval;
      this.stableSamples = stableSamples;
      this.locked = false;
      this.frames = 0;
      this.submitted = 0;
      this.#waiting("Waiting for a new game");
    }
    #readValue(variable) {
      return decodeVariable(this.readBytes(variable), variable);
    }
    #emit() {
      this.onChange({ state: this.state, reason: this.reason, score: this.last, submitted: this.submitted });
    }
    #waiting(reason) {
      this.state = "waiting";
      this.reason = reason;
      this.last = 0;
      this.runFrames = 0;
      this.lastCheckpoint = 0;
      this.doneCount = 0;
      this.finalScore = 0;
      this.stable = 0;
      this.#emit();
    }
    // Ends the current run without submitting (state loads, rewind, cheats, decreases).
    invalidate(reason, { permanent = false } = {}) {
      if (permanent) this.locked = true;
      this.#waiting(this.locked ? "Disabled: cheats or save states were used" : reason);
    }
    // Emulator reset or game closing: keep a legitimately finished score, drop anything else.
    reset(reason = "Waiting for a new game") {
      this.#flush();
      this.#waiting(reason);
    }
    #flush() {
      if (this.state === "ended" && this.finalScore > this.submitted) this.#send(this.finalScore);
    }
    #send(score) {
      this.submitted = Math.max(this.submitted, score);
      this.submitScore({ score, started_at_zero: true, run_frames: this.runFrames });
      this.#emit();
    }
    frame() {
      this.frames += 1;
      if (this.frames % this.sampleInterval === 0) this.sample();
    }
    sample() {
      const { definition } = this;
      const rawScore = this.#readValue(definition.score);
      const score = rawScore === null ? null : rawScore * (definition.multiplier || 1);
      const done = evaluateGameOver(definition.gameover, (variable) => this.#readValue(variable));
      if (score === null || done === null) return;
      if (this.state === "waiting") {
        if (!this.locked && score === 0 && !done) {
          this.state = "running";
          this.reason = "Tracking this game";
          this.last = 0;
          this.submitted = 0;
          this.runFrames = 0;
          this.lastCheckpoint = 0;
          this.doneCount = 0;
          this.#emit();
        }
        return;
      }
      this.runFrames += this.sampleInterval;
      if (score > definition.max_score || score < 0) return this.invalidate("Score read out of range");
      if (this.state === "running") {
        if (score < this.last) return this.invalidate("Score went down: run discarded");
        const changed = score !== this.last;
        this.last = score;
        this.doneCount = done ? this.doneCount + 1 : 0;
        if (this.doneCount >= DONE_CONFIRMATIONS && this.last > 0) {
          this.state = "ended";
          this.reason = "Game over";
          this.finalScore = this.last;
          this.stable = 0;
          this.#emit();
        } else {
          if (this.last > this.submitted && this.runFrames >= MIN_CHECKPOINT_FRAMES && this.runFrames - this.lastCheckpoint >= CHECKPOINT_FRAMES) {
            this.lastCheckpoint = this.runFrames;
            this.#send(this.last);
          } else if (changed) this.#emit();
        }
        return;
      }
      if (score < this.finalScore) {
        if (score === 0) {
          this.#flush();
          return this.#waiting("Waiting for a new game");
        }
        return this.invalidate("Score went down: run discarded");
      }
      if (score > this.finalScore) {
        this.finalScore = score;
        this.stable = 0;
        this.last = score;
        this.#emit();
      } else this.stable += 1;
      if (!done) {
        this.#flush();
        this.state = "running";
        this.reason = "Tracking this game";
        this.doneCount = 0;
        this.#emit();
      } else if (this.stable >= this.stableSamples) this.#flush();
    }
  };

  // src/features/autoScores/translate.js
  var WINDOWS = {
    nes: { base: 0, size: 2048, swapPairs: false },
    snes: { base: 8257536, size: 131072, swapPairs: false },
    megadrive: { base: 16711680, size: 65536, swapPairs: true },
    mastersystem: { base: 49152, size: 8192, swapPairs: false }
  };
  function translateRange(system, address, size) {
    const window2 = WINDOWS[system];
    if (!window2 || !Number.isInteger(address) || !Number.isInteger(size) || size < 1) return null;
    const offset = address - window2.base;
    if (offset < 0 || offset + size > window2.size) return null;
    return { offset, size, swapPairs: window2.swapPairs };
  }
  function readBusBytes(system, rawRead, address, size) {
    const range = translateRange(system, address, size);
    if (!range) return null;
    if (!range.swapPairs) {
      const raw2 = rawRead(range.offset, range.size);
      return raw2 && raw2.length === range.size ? raw2 : null;
    }
    const start = range.offset & ~1;
    const end = (range.offset + range.size - 1 | 1) + 1;
    const raw = rawRead(start, end - start);
    if (!raw || raw.length !== end - start) return null;
    const bytes = new Uint8Array(range.size);
    for (let index = 0; index < range.size; index++) bytes[index] = raw[(range.offset + index ^ 1) - start];
    return bytes;
  }

  // src/features/autoScores/sha1.js
  function sha1Fallback(bytes) {
    const words = new Uint32Array(80);
    let h0 = 1732584193, h1 = 4023233417, h2 = 2562383102, h3 = 271733878, h4 = 3285377520;
    const total = bytes.length;
    const padded = new Uint8Array(total + 9 + 63 >> 6 << 6);
    padded.set(bytes);
    padded[total] = 128;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 8, Math.floor(total / 536870912));
    view.setUint32(padded.length - 4, total << 3 >>> 0);
    const rotl = (value, bits) => (value << bits | value >>> 32 - bits) >>> 0;
    for (let block = 0; block < padded.length; block += 64) {
      for (let i = 0; i < 16; i++) words[i] = view.getUint32(block + i * 4);
      for (let i = 16; i < 80; i++) words[i] = rotl(words[i - 3] ^ words[i - 8] ^ words[i - 14] ^ words[i - 16], 1);
      let a = h0, b = h1, c = h2, d = h3, e = h4;
      for (let i = 0; i < 80; i++) {
        let f, k;
        if (i < 20) {
          f = b & c | ~b & d;
          k = 1518500249;
        } else if (i < 40) {
          f = b ^ c ^ d;
          k = 1859775393;
        } else if (i < 60) {
          f = b & c | b & d | c & d;
          k = 2400959708;
        } else {
          f = b ^ c ^ d;
          k = 3395469782;
        }
        const temp = rotl(a, 5) + (f >>> 0) + e + k + words[i] >>> 0;
        e = d;
        d = c;
        c = rotl(b, 30);
        b = a;
        a = temp;
      }
      h0 = h0 + a >>> 0;
      h1 = h1 + b >>> 0;
      h2 = h2 + c >>> 0;
      h3 = h3 + d >>> 0;
      h4 = h4 + e >>> 0;
    }
    return [h0, h1, h2, h3, h4].map((value) => value.toString(16).padStart(8, "0")).join("");
  }
  async function sha1Hex(bytes) {
    const subtle = globalThis.crypto?.subtle;
    if (subtle) {
      try {
        const digest = await subtle.digest("SHA-1", bytes);
        return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
      } catch {
      }
    }
    return sha1Fallback(bytes);
  }
  async function romSha1Candidates(system, input) {
    const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
    const variants = [];
    if (system === "nes" && bytes.length > 16 && bytes[0] === 78 && bytes[1] === 69 && bytes[2] === 83 && bytes[3] === 26) {
      variants.push(bytes.subarray(16));
    }
    variants.push(bytes);
    if (system === "snes" && bytes.length % 1024 === 512) variants.push(bytes.subarray(512));
    const hashes = [];
    for (const variant of variants) {
      const hash = await sha1Hex(variant);
      if (!hashes.includes(hash)) hashes.push(hash);
    }
    return hashes;
  }

  // src/features/autoScores/lifecycle.js
  function combineTrackers(...parts) {
    const targets = parts.filter(Boolean);
    const forward = (name) => (...args) => targets.forEach((target) => target[name]?.(...args));
    return {
      romLoaded: forward("romLoaded"),
      started: forward("started"),
      reset: forward("reset"),
      stop: forward("stop"),
      frame: forward("frame"),
      tainted: forward("tainted")
    };
  }
  function watchEmulatorJs(gameManager, autoScores) {
    const functions = gameManager?.functions;
    if (!functions || !autoScores) return false;
    const guard = (name, when = () => true) => {
      const original = functions[name];
      if (typeof original !== "function" || original.osgGuarded) return;
      const wrapped = (...args) => {
        if (when(...args)) autoScores.tainted(`${name} used`);
        return original(...args);
      };
      wrapped.osgGuarded = true;
      functions[name] = wrapped;
    };
    guard("loadState");
    guard("setCheat", (index, enabled) => Boolean(enabled));
    guard("toggleRewind", (value) => Boolean(value));
    return true;
  }

  // src/features/autoScores/runtime.js
  var READERS = {
    megadrive: readMegaDriveMemory,
    mastersystem: readMasterSystemMemory,
    snes: readSnesMemory,
    nes: readNesMemory
  };
  function createAutoScores({ getCore, system }) {
    const read = READERS[system];
    if (!read) throw new Error("Unsupported automatic scoreboard system");
    const post = (message) => window.parent.postMessage({ source: "osg-autoscores", system, ...message }, location.origin);
    let enabled = false;
    let tracker = null;
    let definition = null;
    let matchedSha1 = null;
    let matchedBy = null;
    let candidates = null;
    let sessionId = null;
    let generation = 0;
    let running = false;
    const status = (state, extra = {}) => post({
      type: "osg_autoscore_status",
      state,
      definitionId: definition?.id || null,
      title: definition?.title || null,
      ...extra
    });
    function dropTracker(reason) {
      tracker?.reset(reason);
      tracker = null;
    }
    function buildTracker() {
      tracker = new AutoScoreTracker({
        definition,
        readBytes: (variable) => readBusBytes(system, (offset, length) => read(getCore(), offset, length), variable.address, variable.size),
        submit: (run) => post({
          type: "osg_autoscore_submit",
          definitionId: definition.id,
          romSha1: matchedSha1,
          titleMatch: matchedBy === "title",
          sessionId,
          ...run
        }),
        onChange: (state) => status(state.state, { reason: state.reason, score: state.score, submitted: state.submitted })
      });
    }
    async function lookup() {
      if (!enabled || !candidates) return;
      const attempt = generation;
      const hashes = await candidates;
      if (attempt !== generation || !enabled) return;
      post({ type: "osg_autoscore_resolve", sha1s: hashes, generation: attempt });
    }
    window.addEventListener("message", (event) => {
      if (event.origin !== location.origin || event.source !== window.parent) return;
      const message = event.data || {};
      if (message.type === "osg_autoscore_configure") {
        const next = Boolean(message.enabled);
        if (next === enabled) return;
        enabled = next;
        if (!enabled) {
          dropTracker("Automatic scoreboard is only available in solo play");
          definition = null;
          status("disabled");
        } else lookup();
      } else if (message.type === "osg_autoscore_recheck") {
        if (enabled && !definition && candidates) lookup();
      } else if (message.type === "osg_autoscore_probe") {
        post({ type: "osg_autoscore_ready" });
      } else if (message.type === "osg_autoscore_definition" && message.generation === generation && enabled) {
        if (!message.definition) {
          definition = null;
          status("unsupported");
          return;
        }
        definition = message.definition;
        matchedSha1 = message.matchedSha1;
        matchedBy = message.matchedBy;
        status("supported");
        if (running) buildTracker();
      }
    });
    post({ type: "osg_autoscore_ready" });
    return {
      romLoaded(bytes) {
        generation += 1;
        dropTracker("Game changed");
        definition = null;
        matchedSha1 = null;
        sessionId = crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`;
        running = false;
        candidates = romSha1Candidates(system, bytes).catch(() => []);
        status("identifying");
        lookup();
      },
      started() {
        running = true;
        if (definition && enabled) buildTracker();
      },
      reset() {
        tracker?.reset();
      },
      stop() {
        running = false;
        dropTracker("Game stopped");
      },
      frame() {
        if (tracker) tracker.frame();
      },
      // Save states, rewinds and cheats make a run untrustworthy for the rest of the session.
      tainted(reason) {
        tracker?.invalidate(reason, { permanent: true });
      }
    };
  }
  window.OSGAutoScores = { create: createAutoScores, combine: combineTrackers, watchEmulatorJs };
})();
