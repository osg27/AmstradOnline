import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
import AuthImage from './AuthImage';
import { launchProtectedGame } from './securePlay';
import './showcase.css';
import { aiUseLabel } from './aiUse';

const SYSTEM_NAMES = { cpc: 'Amstrad CPC', spectrum: 'ZX Spectrum', c64: 'Commodore 64', msx: 'MSX / MSX2', atari8: 'Atari 8-bit', atarist: 'Atari ST', amiga: 'Amiga', x68000: 'Sharp X68000', mastersystem: 'Master System', megadrive: 'Mega Drive', nes: 'NES', snes: 'SNES', pcengine: 'PC Engine', playstation: 'PlayStation', saturn: 'Saturn', arcade: 'Arcade' };

export function demoLength(seconds) {
  if (seconds == null) return 'Unlimited demo';
  if (seconds < 60) return `${seconds} second demo`;
  const minutes = Math.round(seconds / 60);
  return `${minutes} minute demo`;
}

function PurchaseLink({ url }) {
  return url ? <a href={url} target="_blank" rel="noopener noreferrer">Buy the full game ↗</a> : null;
}

// Shown when a demo finishes (or the player tries to replay one whose time is used up).
function DemoEndedCard({ notice, onClose }) {
  useEffect(() => {
    const onKey = (event) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return <div className="dev-end-scrim" onClick={onClose}>
    <section className="dev-end-card" role="dialog" aria-modal="true" aria-labelledby="dev-end-title" onClick={(event) => event.stopPropagation()}>
      <i className="bi bi-controller dev-end-icon" aria-hidden="true" />
      {notice.title && <p className="dev-end-game">{notice.title}</p>}
      <h2 id="dev-end-title">Thanks for playing!</h2>
      <p className="dev-end-lead">Your demo time has ended.</p>
      {notice.allowanceUsed && <p className="dev-end-sub">You have already used your demo time for this game.</p>}
      <p className="dev-end-sub">{notice.purchaseUrl
        ? 'Enjoyed the game? Support the developer and grab yourself a copy of the full version.'
        : 'Enjoyed the game? Support the developer by keeping an eye out for the full version.'}</p>
      {notice.purchaseUrl && <a className="dev-end-buy" href={notice.purchaseUrl} target="_blank" rel="noopener noreferrer">Buy full game</a>}
      <button type="button" className="dev-end-more" autoFocus onClick={onClose}>Discover more games</button>
    </section>
  </div>;
}

export default function DiscoverGames() {
  const isAdmin = localStorage.getItem('isAdmin') === 'true' || localStorage.getItem('isSuperAdmin') === 'true';
  const navigate = useNavigate();
  const location = useLocation();
  const [games, setGames] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(location.state?.demoEnded || null);

  async function load() {
    setGames((await apiFetch('/auth/developers/games')).games);
  }
  useEffect(() => {
    if (!isAdmin) return;
    load().catch((e) => { setGames([]); setError(e.message); });
  }, [isAdmin]);

  async function play(game) {
    setBusy(true); setError(''); setMessage(''); setNotice(null);
    try {
      await launchProtectedGame({ game, mode: 'demo', returnTo: '/new-games', navigate });
    } catch (e) {
      if (e.code === 'demo_allowance_used') setNotice({ title: game.title, purchaseUrl: game.purchase_url, allowanceUsed: true });
      else setError(`Could not start the demo: ${e.message}`);
      setBusy(false);
    }
  }

  async function reset(game) {
    setBusy(true); setError(''); setMessage('');
    try {
      await apiFetch(`/auth/developers/games/${game.id}/reset-allowance`, { method: 'POST', body: JSON.stringify({}) });
      setNotice(null);
      setMessage(`Your demo time for "${game.title}" has been reset.`);
      await load();
    } catch (e) { setError(`Could not reset demo time: ${e.message}`); }
    finally { setBusy(false); }
  }

  if (!isAdmin) {
    return <AppShell><main className="developer-shell"><h1>Discover New Games</h1><p>This page is not available yet.</p><Link to="/lobby">Back to Old Style Gaming</Link></main></AppShell>;
  }

  return <AppShell><main className="developer-shell">
    <p className="developer-eyebrow">Independent games</p>
    <h1>Discover New Games</h1>
    <p>Try a demo of new games from independent developers, then support them if you like what you play.</p>
    {notice && <DemoEndedCard notice={notice} onClose={() => setNotice(null)} />}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {games === null && !error && <p>Loading games…</p>}
    <div className="discover-grid">{(games || []).map((game) => <article key={game.id} className="discover-card">
      {game.artwork_url ? <AuthImage className="dev-card-art" src={game.artwork_url} alt={`${game.title} artwork`} /> : <div className="dev-card-art dev-art-empty" aria-hidden="true" />}
      <h3>{game.title}</h3>
      <p className="dev-meta">{SYSTEM_NAMES[game.system] || game.system}{game.developer ? ` · by ${game.developer}` : ''}</p>
      {game.ai_use ? <p className="dev-meta dev-ai">{aiUseLabel(game.ai_use)}</p> : null}
      <p className="dev-meta">{game.demo_used ? 'Demo completed' : demoLength(game.demo_seconds)}</p>
      <div className="dev-actions discover-actions">
        <button disabled={busy || !game.room_system || game.demo_used} onClick={() => play(game)}>{game.demo_used ? 'Demo used' : 'Play Demo'}</button>
        <PurchaseLink url={game.purchase_url} />
        {isAdmin && <button className="secondary" disabled={busy} onClick={() => reset(game)}>Reset my demo time</button>}
      </div>
      {!game.room_system && <p className="dev-meta">Playback for this system is coming soon.</p>}
    </article>)}</div>
    {games && !games.length && !error && <p>No approved games yet. Approved developer games will appear here.</p>}
  </main></AppShell>;
}
