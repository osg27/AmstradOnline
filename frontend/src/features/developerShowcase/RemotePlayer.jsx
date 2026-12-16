import React, { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { API_BASE_URL, apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
import './showcase.css';
import { buildRtcConfig } from '../../utils/webrtc';

const endpoint = (id) => `/auth/developers/sessions/${encodeURIComponent(id)}`;
const KEY_CODES = { Backspace: 8, Tab: 9, Enter: 13, Escape: 27, Space: 32,
  ArrowUp: 273, ArrowDown: 274, ArrowRight: 275, ArrowLeft: 276, Insert: 277,
  Delete: 127, Home: 278, End: 279, PageUp: 280, PageDown: 281,
  ShiftLeft: 304, ShiftRight: 303, ControlLeft: 306, ControlRight: 305,
  AltLeft: 308, AltRight: 307, CapsLock: 301,
  Minus: 45, Equal: 61, BracketLeft: 91, BracketRight: 93, Backslash: 92,
  Semicolon: 59, Quote: 39, Backquote: 96, Comma: 44, Period: 46, Slash: 47 };
export function retroKey(code) {
  if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3) + 32;
  if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
  if (/^F(?:[1-9]|1[0-2])$/.test(code)) return 281 + Number(code.slice(1));
  return KEY_CODES[code] || 0;
}
const PAD_MAP = [8, 0, 9, 1, 10, 11, 12, 13, 2, 3, 14, 15, 4, 5, 6, 7];

const LIVE = ['starting', 'connecting', 'waiting', 'playing', 'reconnecting'];
const ENDED = ['closed', 'expired', 'failed'];
const PHASE_TEXT = {
  starting: 'Starting emulator…',
  connecting: 'Connecting to streaming service…',
  waiting: 'Waiting for gameplay…',
  reconnecting: 'Connection interrupted, reconnecting…',
};
const FAIL_TEXT = {
  emulator_failed: 'The emulator could not load this game. Check that the right system is selected.',
  emulator_exited: 'The emulator stopped unexpectedly.',
  emulator_no_video: 'The emulator started but never produced a picture.',
  browser_did_not_connect: 'Your browser could not connect to the streaming service. A firewall or VPN may be blocking it.',
  no_gameplay_frames: 'Connected, but no video arrived. Your demo time was not used.',
  stream_failed: 'The video stream failed.',
  emulator_stalled: 'The emulator stopped responding.',
  media_failed: 'The streaming service stopped responding.',
  connection_lost: 'Your connection to the game was lost.',
  idle: 'The session ended because of inactivity.',
};
export const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

export default function RemotePlayer() {
  const { sessionId } = useParams();
  const stage = useRef(null);
  const video = useRef(null);
  const connection = useRef(null);
  const controls = useRef(null);
  const reliable = useRef(null);
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [captured, setCaptured] = useState(false);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [volume, setVolume] = useState(0.8);
  const [muted, setMuted] = useState(false);
  const [peerInfo, setPeerInfo] = useState({});
  const [fullscreen, setFullscreen] = useState(false);
  const capturedRef = useRef(false);
  const held = useRef(new Set());

  useEffect(() => {
    let disposed = false;
    let stopped = false;
    const poll = async () => {
      try {
        const next = await apiFetch(endpoint(sessionId));
        if (disposed) return;
        setState(next);
        if (ENDED.includes(next.status)) {
          stopped = true;
          connection.current?.close();
          if (video.current) video.current.srcObject = null;
          capturedRef.current = false;
          setCaptured(false);
        }
      } catch (e) {
        if (!disposed) { setError(e.message); stopped = true; connection.current?.close(); }
      }
    };
    poll();
    const timer = setInterval(() => { if (!stopped) poll(); }, 1000);
    return () => {
      disposed = true;
      clearInterval(timer);
      connection.current?.close();
      fetch(API_BASE_URL + endpoint(sessionId), { method: 'DELETE', keepalive: true,
        credentials: 'include', headers: { Authorization: `Bearer ${localStorage.getItem('token') || ''}` } }).catch(() => {});
    };
  }, [sessionId]);

  // Start the browser connection only once the emulator is producing frames, so
  // the stream never negotiates against an emulator that failed to start.
  useEffect(() => {
    if (state && !connection.current && ['connecting', 'waiting', 'playing'].includes(state.status)) connect();
  }, [state?.status]);

  useEffect(() => {
    if (video.current) { video.current.volume = volume; video.current.muted = muted; }
  }, [volume, muted]);

  useEffect(() => {
    const change = () => setFullscreen(document.fullscreenElement === stage.current);
    document.addEventListener('fullscreenchange', change);
    return () => document.removeEventListener('fullscreenchange', change);
  }, []);

  // Browser-side receive statistics, shown to administrators for diagnosis.
  useEffect(() => {
    const timer = setInterval(async () => {
      const peer = connection.current;
      if (!peer) return;
      const info = { connection: peer.connectionState, ice: peer.iceConnectionState };
      try {
        (await peer.getStats()).forEach(report => {
          if (report.type === 'inbound-rtp' && report.kind === 'video') {
            info.videoBytes = report.bytesReceived; info.videoFrames = report.framesDecoded; info.fps = report.framesPerSecond;
          }
          if (report.type === 'inbound-rtp' && report.kind === 'audio') info.audioBytes = report.bytesReceived;
        });
      } catch { /* closed */ }
      setPeerInfo(info);
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const send = (message, ordered = false) => {
    const channel = ordered ? reliable.current : controls.current;
    if (channel?.readyState === 'open' && channel.bufferedAmount < 4096) channel.send(JSON.stringify(message));
  };
  const release = () => { held.current.clear(); send({ type: 'release' }, true); capturedRef.current = false; setCaptured(false); };
  const capture = () => { capturedRef.current = true; setCaptured(true); stage.current?.focus(); };

  useEffect(() => {
    const down = (event) => {
      if (!capturedRef.current) return;
      const key = retroKey(event.code);
      held.current.add(event.code);
      if (key) { event.preventDefault(); if (!event.repeat) send({ type: 'key', key, down: 1 }, true); }
    };
    const up = (event) => {
      if (!capturedRef.current) return;
      const key = retroKey(event.code);
      held.current.delete(event.code);
      if (key) { event.preventDefault(); send({ type: 'key', key, down: 0 }, true); }
    };
    const blur = () => release();
    const visibility = () => { if (document.hidden) release(); };
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    window.addEventListener('blur', blur);
    document.addEventListener('visibilitychange', visibility);
    const timer = setInterval(() => {
      if (!capturedRef.current) return;
      const pads = navigator.getGamepads?.() || [];
      for (let port = 0; port < 2; port++) {
        const pad = [...pads].filter(Boolean)[port];
        let buttons = 0;
        if (port === 0) {
          const bindings = { ArrowUp: 4, ArrowDown: 5, ArrowLeft: 6, ArrowRight: 7,
            KeyZ: 0, KeyX: 8, KeyA: 1, KeyS: 9, Enter: 3, ShiftRight: 2, KeyQ: 10, KeyW: 11 };
          for (const [code, bit] of Object.entries(bindings)) if (held.current.has(code)) buttons |= 1 << bit;
        }
        pad?.buttons.forEach((button, index) => { if (button.pressed && PAD_MAP[index] !== undefined) buttons |= 1 << PAD_MAP[index]; });
        for (let axis = 0; axis < 4; axis++) {
          const value = Math.max(-32767, Math.min(32767, Math.round((pad?.axes[axis] || 0) * 32767)));
          send({ type: 'pad', port, buttons, axis, value });
        }
      }
    }, 33);
    return () => {
      clearInterval(timer); release();
      window.removeEventListener('keydown', down); window.removeEventListener('keyup', up);
      window.removeEventListener('blur', blur); document.removeEventListener('visibilitychange', visibility);
    };
  }, []);

  async function connect() {
    if (connection.current) return;
    setError('');
    const peer = new RTCPeerConnection({ ...buildRtcConfig(), bundlePolicy: 'max-bundle' });
    connection.current = peer;
    const media = new MediaStream();
    video.current.srcObject = media;
    peer.ontrack = ({ track }) => {
      media.addTrack(track);
      video.current?.play().catch(() => {
        // Autoplay with sound refused: start muted and offer an unmute button.
        if (video.current) { video.current.muted = true; video.current.play().catch(() => {}); }
        setSoundBlocked(true);
      });
    };
    controls.current = peer.createDataChannel('controls', { ordered: false, maxRetransmits: 0 });
    reliable.current = peer.createDataChannel('keys', { ordered: true });
    peer.addTransceiver('video', { direction: 'recvonly' });
    peer.addTransceiver('audio', { direction: 'recvonly' });
    try {
      await peer.setLocalDescription(await peer.createOffer());
      await new Promise((resolve, reject) => {
        if (peer.iceGatheringState === 'complete') { resolve(); return; }
        const timeout = setTimeout(() => reject(new Error('Could not prepare the connection (network or TURN problem)')), 15000);
        peer.onicegatheringstatechange = () => {
          if (peer.iceGatheringState === 'complete') { clearTimeout(timeout); resolve(); }
        };
      });
      const answer = await apiFetch(endpoint(sessionId) + '/offer', {
        method: 'POST', body: JSON.stringify({ type: 'offer', sdp: peer.localDescription.sdp }),
      });
      await peer.setRemoteDescription(answer);
      capture();
    } catch (e) {
      setError(e.message); peer.close();
      await apiFetch(endpoint(sessionId), { method: 'DELETE' }).catch(() => {});
    }
  }

  const unmute = () => { setMuted(false); if (video.current) { video.current.muted = false; video.current.play().catch(() => {}); } setSoundBlocked(false); };
  const toggleFullscreen = () => (document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen?.());
  const status = state?.status;
  const ended = status && ENDED.includes(status);
  const title = state?.game?.title || 'Loading game…';
  const admin = Boolean(state?.diagnostics);
  const overlay = !state ? 'Loading…' : PHASE_TEXT[status];
  const failure = status === 'failed' ? (FAIL_TEXT[state.reason] || 'The game could not be started.') : status === 'closed' && state.reason ? FAIL_TEXT[state.reason] : '';
  return <AppShell><div className="developer-shell dev-player">
    <div className="dev-player-head">
      <div><Link to="/developers" className="dev-back">← Developer Portal</Link><h1>{title}</h1></div>
      <div className="dev-player-badges">
        {state?.preview && <span className="dev-pill">Admin preview · no time limit</span>}
        {status === 'playing' && state.remaining_seconds != null && <span className={`dev-pill dev-timer${state.remaining_seconds <= 30 ? ' low' : ''}`}>Demo {clock(state.remaining_seconds)}</span>}
        {status === 'playing' && state.remaining_seconds == null && !state.preview && <span className="dev-pill">Unlimited play</span>}
        <span className={`dev-pill dev-state-${status || 'loading'}`}>{status === 'playing' ? 'Live' : ended ? 'Ended' : 'Connecting'}</span>
      </div>
    </div>
    <div className="dev-stage" ref={stage} tabIndex={0} data-fullscreen={fullscreen}>
      <video ref={video} autoPlay playsInline
        onClick={() => { if (!ended) { capture(); video.current?.play().catch(() => {}); } }}
        onContextMenu={(event) => event.preventDefault()}
        onMouseMove={(event) => { if (capturedRef.current) send({ type: 'mouse', x: Math.round(Math.max(-2048, Math.min(2048, event.movementX))), y: Math.round(Math.max(-2048, Math.min(2048, event.movementY))), buttons: ((event.buttons & 1) | (event.buttons & 2) | (event.buttons & 4)) }); }}
        onMouseDown={(event) => { if (capturedRef.current) send({ type: 'mouse', x: 0, y: 0, buttons: event.buttons & 7 }, true); }}
        onMouseUp={(event) => { if (capturedRef.current) send({ type: 'mouse', x: 0, y: 0, buttons: event.buttons & 7 }, true); }} />
      {!ended && status !== 'playing' && <div className="dev-overlay"><div className="dev-spinner" /><p>{overlay}</p></div>}
      {status === 'reconnecting' && <div className="dev-overlay"><div className="dev-spinner" /><p>{PHASE_TEXT.reconnecting}</p></div>}
      {soundBlocked && !ended && <button className="dev-sound" onClick={unmute}>🔈 Click to enable sound</button>}
      {ended && status !== 'expired' && <div className="dev-overlay"><p className="dev-fail">{failure || 'Session ended.'}</p>
        <Link className="button-like" to="/developers">Back to Developer Portal</Link></div>}
    </div>
    <div className="dev-bar">
      <span className="dev-hint">{captured ? 'Controls active: keyboard, mouse and gamepad' : 'Click the game to activate controls'}</span>
      <div className="dev-bar-actions">
        <label className="dev-volume" title="Volume">
          <button type="button" className="secondary" onClick={() => setMuted(m => !m)}>{muted || volume === 0 ? '🔇' : '🔊'}</button>
          <input type="range" min="0" max="1" step="0.05" value={muted ? 0 : volume} aria-label="Volume"
            onChange={event => { setMuted(false); setVolume(Number(event.target.value)); }} />
        </label>
        {state?.disks > 1 && <label>Disk <select defaultValue="0" onChange={event => send({ type: 'disk', index: Number(event.target.value) }, true)}>
          {Array.from({ length: Math.min(state.disks, 16) }, (_, index) => <option key={index} value={index}>{index + 1}</option>)}</select></label>}
        <button type="button" className="secondary" onClick={release}>Release controls</button>
        <button type="button" className="secondary" onClick={toggleFullscreen}>{fullscreen ? 'Exit full screen' : 'Full screen'}</button>
        <button type="button" className="danger" disabled={ended} onClick={() => apiFetch(endpoint(sessionId), { method: 'DELETE' }).then(setState).catch(e => setError(e.message))}>End session</button>
      </div>
    </div>
    {error && <p role="alert" className="dev-error">{error}</p>}
    {admin && <details className="dev-diag"><summary>Diagnostics (administrators)</summary>
      <pre>{JSON.stringify({ server: state.diagnostics, reason: state.reason, browser: peerInfo }, null, 2)}</pre></details>}
    {status === 'expired' && <div className="osg-dialog-scrim" role="presentation"><div className="osg-dialog" role="dialog" aria-modal="true" aria-labelledby="demo-ended">
      <h2 id="demo-ended">Your demo has ended</h2><p>Enjoyed {title}? Continue with the full game from its developer.</p>
      {state.game.purchase_url && <a className="button-like" href={state.game.purchase_url} target="_blank" rel="noopener noreferrer">Get the full game</a>}
      <Link to="/developers/showcase">Back to Showcase</Link><Link to="/developers">Developer Portal</Link></div></div>}
  </div></AppShell>;
}
