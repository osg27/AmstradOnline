import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
import AuthImage from './AuthImage';
import { launchProtectedGame } from './securePlay';
import './showcase.css';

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
    {notice && <section className="dev-notice" role="status"><h2>Demo completed</h2>
      <p>{notice.allowanceUsed ? `You have used your demo time for ${notice.title}.` : `Your demo of ${notice.title} has finished.`}{' '}
        {notice.purchaseUrl ? 'Enjoyed it? You can get the full game:' : 'Thanks for playing.'}</p>
      <PurchaseLink url={notice.purchaseUrl} /></section>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {games === null && !error && <p>Loading games…</p>}
    <div className="developer-grid">{(games || []).map((game) => <article key={game.id}>
      {game.artwork_url ? <AuthImage className="dev-card-art" src={game.artwork_url} alt={`${game.title} artwork`} /> : <div className="dev-card-art dev-art-empty" aria-hidden="true" />}
      <h2>{game.title}</h2>
      <p className="dev-meta">{SYSTEM_NAMES[game.system] || game.system}{game.developer ? ` · by ${game.developer}` : ''}</p>
      {game.description && <p>{game.description}</p>}
      <p className="dev-meta">{demoLength(game.demo_seconds)}</p>
      {game.demo_used && <p><strong>Demo completed</strong> · you have used your demo time for this game.</p>}
      <div className="dev-actions">
        <button disabled={busy || !game.room_system || game.demo_used} onClick={() => play(game)}>{game.demo_used ? 'Demo used' : 'Play Demo'}</button>
        <PurchaseLink url={game.purchase_url} />
        {isAdmin && <button className="secondary" disabled={busy} onClick={() => reset(game)}>Reset my demo time</button>}
      </div>
      {!game.room_system && <p className="dev-meta">Playback for this system is coming soon.</p>}
    </article>)}</div>
    {games && !games.length && !error && <p>No approved games yet. Approved developer games will appear here.</p>}
  </main></AppShell>;
}
