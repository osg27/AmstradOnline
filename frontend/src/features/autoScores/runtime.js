import { readMegaDriveMemory, readMasterSystemMemory, readSnesMemory, readNesMemory } from '../retroachievements/memory';
import { AutoScoreTracker } from './tracker';
import { readBusBytes } from './translate';
import { romSha1Candidates } from './sha1';
import { combineTrackers, watchEmulatorJs } from './lifecycle';

const READERS = {
  megadrive: readMegaDriveMemory,
  mastersystem: readMasterSystemMemory,
  snes: readSnesMemory,
  nes: readNesMemory,
};

// Runs inside an emulator iframe. The room page (parent) owns network access and the
// user's login; this module only identifies the ROM, reads RAM and decides when a run
// is a valid scoreboard entry. It never reads or writes anything except through the
// existing RetroAchievements-era memory readers, and does not use any RA service.
export function createAutoScores({ getCore, system }) {
  const read = READERS[system];
  if (!read) throw new Error('Unsupported automatic scoreboard system');
  const post = (message) => window.parent.postMessage({ source: 'osg-autoscores', system, ...message }, location.origin);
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
    type: 'osg_autoscore_status', state,
    definitionId: definition?.id || null, title: definition?.title || null, ...extra,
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
        type: 'osg_autoscore_submit', definitionId: definition.id, romSha1: matchedSha1, titleMatch: matchedBy === 'title', sessionId, ...run,
      }),
      onChange: (state) => status(state.state, { reason: state.reason, score: state.score, submitted: state.submitted }),
    });
  }

  async function lookup() {
    if (!enabled || !candidates) return;
    const attempt = generation;
    const hashes = await candidates;
    if (attempt !== generation || !enabled) return;
    post({ type: 'osg_autoscore_resolve', sha1s: hashes, generation: attempt });
  }

  window.addEventListener('message', (event) => {
    if (event.origin !== location.origin || event.source !== window.parent) return;
    const message = event.data || {};
    if (message.type === 'osg_autoscore_configure') {
      const next = Boolean(message.enabled);
      if (next === enabled) return;
      enabled = next;
      if (!enabled) { dropTracker('Automatic scoreboard is only available in solo play'); definition = null; status('disabled'); }
      else lookup();
    } else if (message.type === 'osg_autoscore_recheck') {
      // The room learned the game's name after the first lookup: try the title fallback.
      if (enabled && !definition && candidates) lookup();
    } else if (message.type === 'osg_autoscore_probe') {
      post({ type: 'osg_autoscore_ready' });
    } else if (message.type === 'osg_autoscore_definition' && message.generation === generation && enabled) {
      if (!message.definition) { definition = null; status('unsupported'); return; }
      definition = message.definition;
      matchedSha1 = message.matchedSha1;
      matchedBy = message.matchedBy;
      status('supported');
      if (running) buildTracker();
    }
  });
  post({ type: 'osg_autoscore_ready' });

  return {
    romLoaded(bytes) {
      generation += 1;
      dropTracker('Game changed');
      definition = null;
      matchedSha1 = null;
      sessionId = crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`;
      running = false;
      candidates = romSha1Candidates(system, bytes).catch(() => []);
      status('identifying');
      lookup();
    },
    started() {
      running = true;
      if (definition && enabled) buildTracker();
    },
    reset() { tracker?.reset(); },
    stop() { running = false; dropTracker('Game stopped'); },
    frame() { if (tracker) tracker.frame(); },
    // Save states, rewinds and cheats make a run untrustworthy for the rest of the session.
    tainted(reason) { tracker?.invalidate(reason, { permanent: true }); },
  };
}

window.OSGAutoScores = { create: createAutoScores, combine: combineTrackers, watchEmulatorJs };
