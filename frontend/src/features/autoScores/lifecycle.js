// Lets a launcher keep its existing `achievements` call sites: every lifecycle call is
// forwarded to both trackers.
export function combineTrackers(...parts) {
  const targets = parts.filter(Boolean);
  const forward = (name) => (...args) => targets.forEach((target) => target[name]?.(...args));
  return {
    romLoaded: forward('romLoaded'), started: forward('started'), reset: forward('reset'),
    stop: forward('stop'), frame: forward('frame'), tainted: forward('tainted'),
  };
}

// EmulatorJS cores (NES, SNES): loading a state, rewinding or applying a cheat can
// change the score outside normal play. The room's EmulatorJS config already hides
// these controls; this guards any other route to the same native calls.
export function watchEmulatorJs(gameManager, autoScores) {
  const functions = gameManager?.functions;
  if (!functions || !autoScores) return false;
  const guard = (name, when = () => true) => {
    const original = functions[name];
    if (typeof original !== 'function' || original.osgGuarded) return;
    const wrapped = (...args) => {
      if (when(...args)) autoScores.tainted(`${name} used`);
      return original(...args);
    };
    wrapped.osgGuarded = true;
    functions[name] = wrapped;
  };
  guard('loadState');
  guard('setCheat', (index, enabled) => Boolean(enabled));
  guard('toggleRewind', (value) => Boolean(value));
  return true;
}

