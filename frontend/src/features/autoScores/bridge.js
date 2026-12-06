// Room-page side of the automatic scoreboard. The emulator iframe cannot talk to the
// API itself, so it posts messages and this bridge turns them into authenticated
// requests (using the player's own Old Style Gaming login) and replies.
export function createAutoScoreBridge({ system, apiFetch, send, getTitle, onStatus, onSubmitted }) {
  async function resolve(message) {
    const reply = (definition, matchedSha1, matchedBy) => send({
      type: 'osg_autoscore_definition', generation: message.generation, definition, matchedSha1, matchedBy,
    });
    const hashes = (Array.isArray(message.sha1s) ? message.sha1s : []).filter((item) => /^[0-9a-f]{40}$/.test(item));
    if (!hashes.length) return reply(null, null);
    try {
      const title = String(getTitle?.() || '').slice(0, 200);
      const result = await apiFetch(`/scores/auto/definition?system=${encodeURIComponent(system)}&sha1=${hashes.join(',')}${title ? `&title=${encodeURIComponent(title)}` : ''}`);
      reply(result.definition, result.matched_sha1, result.matched_by);
    } catch {
      // 404 is the normal answer for a game without a definition; other failures also
      // leave the game on its existing behaviour.
      reply(null, null);
    }
  }

  async function submit(message) {
    try {
      const result = await apiFetch('/scores/auto/submit', {
        method: 'POST',
        body: JSON.stringify({
          definition_id: message.definitionId, rom_sha1: message.romSha1, score: message.score,
          session_id: message.sessionId, started_at_zero: message.started_at_zero === true, title_match: message.titleMatch === true,
          run_frames: Math.max(0, Math.floor(Number(message.run_frames) || 0)),
        }),
      });
      onStatus?.({ submitResult: result.improved ? 'new-best' : 'not-better', score: message.score, personalBest: result.personal_best });
      onSubmitted?.(message.definitionId);
    } catch (error) {
      onStatus?.({ submitResult: 'error', message: error.message });
    }
  }

  return {
    async handle(message) {
      if (!message || message.source !== 'osg-autoscores' || message.system !== system) return;
      if (message.type === 'osg_autoscore_resolve') await resolve(message);
      else if (message.type === 'osg_autoscore_submit') await submit(message);
      else if (message.type === 'osg_autoscore_status') {
        onStatus?.({
          state: message.state, reason: message.reason || '', score: message.score ?? null,
          submitted: message.submitted ?? 0, definitionId: message.definitionId, title: message.title,
        });
      }
    },
  };
}
