import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
import AuthImage from './AuthImage';
import { launchProtectedGame } from './securePlay';
import { cleanTitle } from './DeveloperPortal';
import './showcase.css';
import { AI_USE_OPTIONS, aiUseLabel } from './aiUse';

const base = '/auth/developers';

// Where admins review what developers have uploaded: play it, then approve it.
// Developers never see this page; the API also requires the admin role.
export default function GameReviews() {
  const [allowed, setAllowed] = useState(null), [games, setGames] = useState([]);
  const [error, setError] = useState(''), [message, setMessage] = useState(''), [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState('');
  const navigate = useNavigate();

  async function refresh() {
    const me = await apiFetch(base + '/me');
    setAllowed(Boolean(me.admin));
    if (me.admin) setGames((await apiFetch(base + '/admin/games')).games);
  }
  useEffect(() => {
    refresh().catch((e) => { setAllowed(false); setError(e.message); });
    const timer = setInterval(() => refresh().catch(() => {}), 30000);
    return () => clearInterval(timer);
  }, []);

  async function action(task, success, failure) {
    setBusy(true); setError(''); setMessage('');
    try {
      const result = await task();
      await refresh();
      window.dispatchEvent(new Event('osg-reviews-changed'));
      setMessage(typeof success === 'function' ? success(result) : success);
    } catch (e) { setError(`${failure}: ${e.message}`); }
    finally { setBusy(false); }
  }
  async function play(game, mode) {
    setBusy(true); setError(''); setMessage('');
    try {
      await launchProtectedGame({ game, mode, returnTo: '/developer-reviews', navigate });
    } catch (e) {
      setError(e.code === 'demo_allowance_used'
        ? `Demo time for "${cleanTitle(game.title)}" has been used. Use "Reset demo time" on its card.`
        : `Could not start "${cleanTitle(game.title)}": ${e.message}`);
      setBusy(false);
    }
  }

  const title = (game) => cleanTitle(game.title);
  const card = (game) => <article key={game.id}>
    {game.artwork_url && <AuthImage className="dev-card-art" src={game.artwork_url} alt={`${title(game)} artwork`} />}
    <h3>{title(game)}</h3>
    <p>{game.developer ? `by ${game.developer} · ` : ''}{game.system} · {game.approved ? 'Approved' : 'Awaiting review'} · {game.published ? 'Listing requested' : 'Not listed'} · <span className={game.ai_use ? 'dev-ai' : 'dev-ai is-unknown'}>{aiUseLabel(game.ai_use)}</span></p>
    <p className="dev-plays" title="Real demo plays by other people. Your own previews and tests are not counted."><i className="bi bi-controller" aria-hidden="true" /> {game.play_count ?? 0} {game.play_count === 1 ? 'play' : 'plays'} · {game.player_count ?? 0} {game.player_count === 1 ? 'player' : 'players'}</p>
    <div className="dev-actions">
      <button disabled={busy || !game.room_system} onClick={() => play(game, 'preview')}>{game.room_system ? 'Play (admin preview)' : 'Playback coming soon for this system'}</button>
      {game.room_system && <button className="secondary" disabled={busy} onClick={() => play(game, 'demo')}>Test timed demo</button>}
    </div>
    <div className="dev-actions">
      {!game.approved && <button disabled={busy} onClick={() => action(() => apiFetch(`${base}/games/${game.id}/approve`, { method: 'POST' }),
        game.published ? `"${title(game)}" approved. It is now listed on Discover New Games.` : `"${title(game)}" approved, but its developer has not requested a public listing yet.`, 'Could not approve')}>Approve game and listing</button>}
      <form className="dev-actions" onSubmit={(event) => { event.preventDefault(); const who = new FormData(event.currentTarget).get('username').trim();
        action(() => apiFetch(`${base}/games/${game.id}/reset-allowance`, { method: 'POST', body: JSON.stringify(who ? { username: who } : {}) }),
          (result) => `Demo time reset for ${result.username} on "${title(game)}". Other players are unaffected.`, 'Could not reset demo time'); event.currentTarget.reset(); }}>
        <input name="username" maxLength="64" placeholder="Player username (blank = me)" aria-label="Player username" />
        <button className="secondary" disabled={busy}>Reset demo time</button>
      </form>
    </div>
    {confirming === game.id
      ? <div className="dev-confirm" role="alertdialog" aria-label={`Delete ${title(game)}`}>
          <p><strong>Delete "{title(game)}"?</strong> This permanently removes the game, its encrypted file and artwork, and ends any active demos. It cannot be undone.</p>
          <div className="dev-actions"><button disabled={busy} onClick={() => { setConfirming(''); action(() => apiFetch(`${base}/games/${game.id}`, { method: 'DELETE' }), `"${title(game)}" was deleted.`, 'Could not delete the game'); }}>Yes, delete it</button>
            <button className="secondary" onClick={() => setConfirming('')}>Cancel</button></div></div>
      : <div className="dev-actions"><button className="secondary" disabled={busy} onClick={() => setConfirming(game.id)}>Delete game</button></div>}
  </article>;

  if (allowed === false) return <AppShell><main className="developer-shell"><h1>Game reviews are for administrators</h1>{error && <p role="alert">{error}</p>}<Link to="/lobby">Back to Old Style Gaming</Link></main></AppShell>;
  const waiting = games.filter((g) => !g.approved), approved = games.filter((g) => g.approved);
  return <AppShell><main className="developer-shell"><h1>Game reviews</h1>
    {error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    {allowed === null && <p>Loading…</p>}
    {allowed && <>
      <h2 id="waiting">Waiting for review ({waiting.length})</h2>
      {waiting.length ? <div className="developer-grid">{waiting.map(card)}</div> : <p>Nothing is waiting for review.</p>}
      <h2 id="approved">Approved ({approved.length})</h2>
      <div className="developer-grid">{approved.map(card)}</div>
    </>}
  </main></AppShell>;
}
