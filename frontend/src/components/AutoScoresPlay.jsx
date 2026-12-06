import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import { createAutoScoreBridge } from '../features/autoScores/bridge';

const BOARD_REFRESH_MS = 5000;

const STATE_TEXT = {
  disabled: 'Automatic scoreboards are only used in solo play.',
  identifying: 'Checking whether this game has an automatic scoreboard…',
  unsupported: 'This game has no automatic scoreboard yet. Nothing changes for it.',
  supported: 'Automatic scoreboard ready. Start a new game and your score is recorded for you.',
  waiting: 'Automatic scoreboard ready. Start a new game and your score is recorded for you.',
  running: 'Tracking this game. Your final score is submitted automatically at game over.',
  ended: 'Game over detected.',
};

// Mounted for NES, SNES, Mega Drive and Master System rooms. Talks to the emulator
// iframe (which does the RAM reading) and to the API using the player's own login.
export default function AutoScoresPlay({ system, frameRef, frameLoadCount, solo, onStatus, onBoard, gameTitle }) {
  const [status, setStatus] = useState({ state: 'identifying' });
  const [board, setBoard] = useState([]);
  const [message, setMessage] = useState('');
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;
  const definitionRef = useRef(null);
  const titleRef = useRef(gameTitle);
  titleRef.current = gameTitle;
  const onBoardRef = useRef(onBoard);
  onBoardRef.current = onBoard;
  useEffect(() => { onBoardRef.current?.(board); }, [board]);

  const loadBoard = useCallback(async (definitionId) => {
    if (!definitionId) { setBoard([]); return; }
    try { setBoard(await apiFetch(`/scores/auto/leaderboards/${encodeURIComponent(definitionId)}`)); }
    catch { setBoard([]); }
  }, []);

  useEffect(() => {
    const frame = frameRef.current;
    let active = true;
    const send = (payload) => frame?.contentWindow?.postMessage(payload, location.origin);
    const bridge = createAutoScoreBridge({
      system, apiFetch, send, getTitle: () => titleRef.current,
      onSubmitted: (definitionId) => loadBoard(definitionId),
      onStatus: (update) => {
        if (!active) return;
        if (update.submitResult) {
          setMessage(update.submitResult === 'new-best' ? `New personal best saved: ${update.score.toLocaleString()}`
            : update.submitResult === 'not-better' ? `Score ${update.score.toLocaleString()} recorded; your best is ${update.personalBest.toLocaleString()}`
              : `Score not saved: ${update.message}`);
          return;
        }
        setStatus(update);
        onStatusRef.current?.(update);
        if (update.definitionId && update.definitionId !== definitionRef.current) {
          definitionRef.current = update.definitionId;
          loadBoard(update.definitionId);
        }
        if (!update.definitionId) { definitionRef.current = null; setBoard([]); }
      },
    });
    const configure = () => { send({ type: 'osg_autoscore_configure', enabled: Boolean(solo) }); send({ type: 'osg_autoscore_probe' }); };
    const onMessage = (event) => {
      if (event.origin !== location.origin || event.source !== frame?.contentWindow) return;
      if (event.data?.type === 'osg_autoscore_ready') send({ type: 'osg_autoscore_configure', enabled: Boolean(solo) });
      bridge.handle(event.data);
    };
    window.addEventListener('message', onMessage);
    setStatus({ state: solo ? 'identifying' : 'disabled' });
    setMessage('');
    configure();
    return () => {
      active = false;
      window.removeEventListener('message', onMessage);
      send({ type: 'osg_autoscore_configure', enabled: false });
    };
  }, [system, frameRef, frameLoadCount, solo, loadBoard]);

  const recheckedTitle = useRef('');
  useEffect(() => {
    // The first lookup can run before the room knows the game's name; ask again once it does.
    if (!solo || !gameTitle || status.state !== 'unsupported' || recheckedTitle.current === gameTitle) return;
    recheckedTitle.current = gameTitle;
    frameRef.current?.contentWindow?.postMessage({ type: 'osg_autoscore_recheck' }, location.origin);
  }, [solo, gameTitle, status.state, frameRef]);

  // Other players' scores appear on this board within a few seconds of them being saved.
  const liveDefinitionId = solo && !['unsupported', 'disabled', 'identifying'].includes(status.state) ? status.definitionId : null;
  useEffect(() => {
    if (!liveDefinitionId) return undefined;
    const timer = setInterval(() => { if (!document.hidden) loadBoard(liveDefinitionId); }, BOARD_REFRESH_MS);
    return () => clearInterval(timer);
  }, [liveDefinitionId, loadBoard]);

  const supported = !['unsupported', 'disabled', 'identifying'].includes(status.state);
  return (
    <div className="auto-scores">
      <p>{status.state === 'waiting' && status.reason && status.reason !== 'Waiting for a new game' ? status.reason : (STATE_TEXT[status.state] || '')}</p>
      {supported && status.title ? <p><strong>{status.title}</strong>{status.state === 'running' ? <> · score <span className="num">{Number(status.score || 0).toLocaleString()}</span></> : null}</p> : null}
      {message ? <p role="status">{message}</p> : null}
      {supported && board.length ? (
        <ol className="auto-scores-board">
          {board.map((row) => (
            <li key={row.rank}><span>{row.username}</span> <span className="num">{row.score.toLocaleString()}</span></li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}
