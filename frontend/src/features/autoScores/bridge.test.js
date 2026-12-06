import { describe, expect, it, vi } from 'vitest';
import { createAutoScoreBridge } from './bridge';

const SHA = 'a'.repeat(40);

function setup(apiFetch) {
  const send = vi.fn();
  const onStatus = vi.fn();
  const onSubmitted = vi.fn();
  const bridge = createAutoScoreBridge({ system: 'nes', apiFetch, send, onStatus, onSubmitted });
  return { bridge, send, onStatus, onSubmitted };
}
const msg = (extra) => ({ source: 'osg-autoscores', system: 'nes', ...extra });

describe('automatic scoreboard bridge', () => {
  it('resolves a definition by ROM hash and replies to the emulator frame', async () => {
    const apiFetch = vi.fn().mockResolvedValue({ matched_sha1: SHA, definition: { id: 'nes:Test' } });
    const { bridge, send } = setup(apiFetch);
    await bridge.handle(msg({ type: 'osg_autoscore_resolve', sha1s: [SHA, 'b'.repeat(40)], generation: 3 }));
    expect(apiFetch).toHaveBeenCalledWith(`/scores/auto/definition?system=nes&sha1=${SHA},${'b'.repeat(40)}`);
    expect(send).toHaveBeenCalledWith({ type: 'osg_autoscore_definition', generation: 3, definition: { id: 'nes:Test' }, matchedSha1: SHA });
  });

  it('leaves unsupported or failing lookups on existing behaviour', async () => {
    const { bridge, send } = setup(vi.fn().mockRejectedValue(new Error('No automatic scoreboard for this game')));
    await bridge.handle(msg({ type: 'osg_autoscore_resolve', sha1s: [SHA], generation: 1 }));
    expect(send).toHaveBeenCalledWith({ type: 'osg_autoscore_definition', generation: 1, definition: null, matchedSha1: null });
  });

  it('never sends malformed hashes to the API', async () => {
    const apiFetch = vi.fn();
    const { bridge, send } = setup(apiFetch);
    await bridge.handle(msg({ type: 'osg_autoscore_resolve', sha1s: ['nothex', "x'; drop"], generation: 2 }));
    expect(apiFetch).not.toHaveBeenCalled();
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ definition: null }));
  });

  it('submits a finished run under the logged-in player and reports the result', async () => {
    const apiFetch = vi.fn().mockResolvedValue({ status: 'ok', improved: true, personal_best: 1234 });
    const { bridge, onStatus, onSubmitted } = setup(apiFetch);
    await bridge.handle(msg({
      type: 'osg_autoscore_submit', definitionId: 'nes:Test', romSha1: SHA, score: 1234, sessionId: 's1',
      started_at_zero: true, run_frames: 900.7,
    }));
    const [path, options] = apiFetch.mock.calls[0];
    expect(path).toBe('/scores/auto/submit');
    expect(options.method).toBe('POST');
    expect(JSON.parse(options.body)).toEqual({
      definition_id: 'nes:Test', rom_sha1: SHA, score: 1234, session_id: 's1', started_at_zero: true, title_match: false, run_frames: 900,
    });
    expect(onStatus).toHaveBeenCalledWith({ submitResult: 'new-best', score: 1234, personalBest: 1234 });
    expect(onSubmitted).toHaveBeenCalledWith('nes:Test');
  });

  it('reports non-improving and rejected submissions without refreshing the board', async () => {
    const notBetter = setup(vi.fn().mockResolvedValue({ improved: false, personal_best: 5000 }));
    await notBetter.bridge.handle(msg({ type: 'osg_autoscore_submit', definitionId: 'nes:Test', romSha1: SHA, score: 10, sessionId: 's', started_at_zero: true, run_frames: 700 }));
    expect(notBetter.onStatus).toHaveBeenCalledWith(expect.objectContaining({ submitResult: 'not-better', personalBest: 5000 }));

    const rejected = setup(vi.fn().mockRejectedValue(new Error('Run was too short')));
    await rejected.bridge.handle(msg({ type: 'osg_autoscore_submit', definitionId: 'nes:Test', romSha1: SHA, score: 10, sessionId: 's', started_at_zero: true, run_frames: 1 }));
    expect(rejected.onStatus).toHaveBeenCalledWith({ submitResult: 'error', message: 'Run was too short' });
    expect(rejected.onSubmitted).not.toHaveBeenCalled();
  });

  it('never claims a run began at zero unless the emulator said so', async () => {
    const apiFetch = vi.fn().mockResolvedValue({ improved: true, personal_best: 1 });
    const { bridge } = setup(apiFetch);
    await bridge.handle(msg({ type: 'osg_autoscore_submit', definitionId: 'nes:Test', romSha1: SHA, score: 1, sessionId: 's', run_frames: 900 }));
    expect(JSON.parse(apiFetch.mock.calls[0][1].body).started_at_zero).toBe(false);
  });

  it('ignores messages from other systems or sources', async () => {
    const apiFetch = vi.fn();
    const { bridge, send, onStatus } = setup(apiFetch);
    await bridge.handle({ source: 'osg-autoscores', system: 'snes', type: 'osg_autoscore_submit' });
    await bridge.handle({ source: 'something-else', system: 'nes', type: 'osg_autoscore_submit' });
    await bridge.handle(null);
    expect(apiFetch).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
    expect(onStatus).not.toHaveBeenCalled();
  });

  it('relays status changes for the room indicator', async () => {
    const { bridge, onStatus } = setup(vi.fn());
    await bridge.handle(msg({ type: 'osg_autoscore_status', state: 'running', reason: 'Tracking this game', score: 40, submitted: 0, definitionId: 'nes:Test', title: 'Test' }));
    expect(onStatus).toHaveBeenCalledWith({ state: 'running', reason: 'Tracking this game', score: 40, submitted: 0, definitionId: 'nes:Test', title: 'Test' });
  });
});
