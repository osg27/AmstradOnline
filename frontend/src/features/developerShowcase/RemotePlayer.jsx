import React, { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { API_BASE_URL, apiFetch } from '../../api/client';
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

export default function RemotePlayer() {
  const { sessionId } = useParams();
  const video = useRef(null);
  const connection = useRef(null);
  const controls = useRef(null);
  const reliable = useRef(null);
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [active, setActive] = useState(false);
  const [captured, setCaptured] = useState(false);
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const capturedRef = useRef(false);
  const held = useRef(new Set());

  useEffect(() => {
    let disposed = false;
    let stopped = false;
    const poll = async () => {
      try {
        const next = await apiFetch(endpoint(sessionId));
        if (!disposed) setState(next);
        if (['expired', 'closed', 'failed'].includes(next.status)) {
          stopped = true;
          connection.current?.close();
          if (video.current) video.current.srcObject = null;
          capturedRef.current = false;
          if (!disposed) setCaptured(false);
        }
      } catch (e) {
        if (!disposed) setError(e.message);
        connection.current?.close();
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

  useEffect(() => {
    if (state?.id && !connection.current && !['expired', 'closed', 'failed'].includes(state.status)) connect();
  }, [state?.id]);

  const send = (message, ordered = false) => {
    const channel = ordered ? reliable.current : controls.current;
    if (channel?.readyState === 'open' && channel.bufferedAmount < 4096) channel.send(JSON.stringify(message));
  };
  const release = () => { held.current.clear(); send({ type: 'release' }, true); capturedRef.current = false; setCaptured(false); };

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
    setActive(true); setError('');
    const peer = new RTCPeerConnection({ ...buildRtcConfig(), bundlePolicy: 'max-bundle' });
    connection.current = peer;
    const stream = new MediaStream();
    video.current.srcObject = stream;
    peer.ontrack = ({ track }) => { stream.addTrack(track); video.current?.play().catch(() => setPlaybackBlocked(true)); };
    peer.onconnectionstatechange = () => {
      if (peer.connectionState === 'failed') setError('The protected stream disconnected. Return to the showcase to retry.');
    };
    controls.current = peer.createDataChannel('controls', { ordered: false, maxRetransmits: 0 });
    reliable.current = peer.createDataChannel('keys', { ordered: true });
    peer.addTransceiver('video', { direction: 'recvonly' });
    peer.addTransceiver('audio', { direction: 'recvonly' });
    try {
      await peer.setLocalDescription(await peer.createOffer());
      await new Promise((resolve, reject) => {
        if (peer.iceGatheringState === 'complete') { resolve(); return; }
        const timeout = setTimeout(() => reject(new Error('Connection preparation timed out')), 15000);
        peer.onicegatheringstatechange = () => {
          if (peer.iceGatheringState === 'complete') { clearTimeout(timeout); resolve(); }
        };
      });
      const answer = await apiFetch(endpoint(sessionId) + '/offer', {
        method: 'POST', body: JSON.stringify({ type: 'offer', sdp: peer.localDescription.sdp }),
      });
      await peer.setRemoteDescription(answer);
      capturedRef.current = true;
      setCaptured(true);
      video.current?.focus();
    } catch (e) {
      setError(e.message); peer.close();
      await apiFetch(endpoint(sessionId), { method: 'DELETE' }).catch(() => {});
    }
  }
  const ended = state && ['closed', 'expired', 'failed'].includes(state.status);
  return <main className="developer-shell">
    <nav><Link to="/developers/showcase">← Developer Showcase</Link><Link to="/developers">Developer Portal</Link></nav>
    <h1>{state?.game?.title || 'Protected player'}</h1>
    <p>{state?.status || 'Connecting'} {state?.remaining_seconds != null && ` · ${state.remaining_seconds}s remaining`}</p>
    <div className="developer-screen">
      <video ref={video} autoPlay playsInline tabIndex={0}
        onClick={() => { if (active && !ended) { capturedRef.current = true; setCaptured(true); video.current?.focus(); video.current?.play().catch(() => {}); } }}
        onContextMenu={(event) => event.preventDefault()}
        onMouseMove={(event) => { if (capturedRef.current) send({ type: 'mouse', x: Math.round(Math.max(-2048, Math.min(2048, event.movementX))), y: Math.round(Math.max(-2048, Math.min(2048, event.movementY))), buttons: ((event.buttons & 1) | (event.buttons & 2) | (event.buttons & 4)) }); }}
        onMouseDown={(event) => { if (capturedRef.current) send({ type: 'mouse', x: 0, y: 0, buttons: event.buttons & 7 }, true); }}
        onMouseUp={(event) => { if (capturedRef.current) send({ type: 'mouse', x: 0, y: 0, buttons: event.buttons & 7 }, true); }} />
      {!active && !ended && <button className="developer-start" onClick={connect}>Start video and audio</button>}
      {playbackBlocked && !ended && <button className="developer-start" onClick={() => video.current?.play().then(() => setPlaybackBlocked(false)).catch(() => {})}>Enable video and sound</button>}
    </div>
    <p>{captured ? 'Keyboard, mouse and gamepads are active.' : 'Click the video to activate controls.'}</p>
    <div className="developer-actions"><button onClick={release}>Release controls</button><button onClick={() => video.current?.requestFullscreen?.()}>Full screen</button>
      <label>Disk<select defaultValue="0" onChange={event => send({ type: 'disk', index: Number(event.target.value) }, true)}>{Array.from({ length: 16 }, (_, index) => <option key={index} value={index}>{index + 1}</option>)}</select></label>
      <button onClick={() => apiFetch(endpoint(sessionId), { method: 'DELETE' }).then(setState).catch(e => setError(e.message))}>End session</button></div>
    {error && <p role="alert">{error}</p>}
    {state?.status === 'expired' && <div className="developer-modal" role="dialog" aria-modal="true" aria-labelledby="demo-ended"><section>
      <h2 id="demo-ended">Your demo has ended</h2><p>Continue with the full game from its developer.</p>
      {state.game.purchase_url && <a className="developer-button" href={state.game.purchase_url} target="_blank" rel="noopener noreferrer">Visit purchase page</a>}
      <Link to="/developers/showcase">Back to Showcase</Link></section></div>}
  </main>;
}
