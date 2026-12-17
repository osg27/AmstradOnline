import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
import AuthImage from './AuthImage';
import { launchProtectedGame } from './securePlay';
import './showcase.css';

const SYSTEM_NAMES = { cpc: 'Amstrad CPC', spectrum: 'ZX Spectrum', c64: 'Commodore 64', msx: 'MSX / MSX2', atari8: 'Atari 8-bit', atarist: 'Atari ST', amiga: 'Amiga / AGA / CD32', x68000: 'Sharp X68000', mastersystem: 'Master System', megadrive: 'Mega Drive', nes: 'NES', snes: 'SNES', pcengine: 'PC Engine', playstation: 'PlayStation', saturn: 'Saturn', arcade: 'Arcade' };
const base = '/auth/developers';
const EXT_SYSTEM = { adf: 'amiga', adz: 'amiga', dms: 'amiga', lha: 'amiga', st: 'atarist', msa: 'atarist', stx: 'atarist', d64: 'c64', t64: 'c64', prg: 'c64',
  tap: 'spectrum', tzx: 'spectrum', z80: 'spectrum', sna: 'spectrum', szx: 'spectrum', cdt: 'cpc', dsk: 'cpc', nes: 'nes', sfc: 'snes', smc: 'snes',
  sms: 'mastersystem', gen: 'megadrive', md: 'megadrive', smd: 'megadrive', pce: 'pcengine', atr: 'atari8', xex: 'atari8' };
export function cleanTitle(name) {
  return name.replace(/\.(zip|dsk|adf|st|msa|d64|t64|tap|tzx|z80|sna|nes|sfc|smc|sms|gen|md|pce|lha|hdf|cdt)$/i, '')
    .replace(/\.(dsk|adf|d64|tap|tzx|z80|sna|nes|sfc|smc|sms|gen|md|pce|lha|hdf|cdt)$/i, '')
    .replace(/\s*[([][^)\]]*[)\]]/g, '').replace(/_/g, ' ').replace(/\s+/g, ' ').trim() || name;
}
export default function DeveloperPortal() {
  const [me, setMe] = useState(null), [games, setGames] = useState([]), [review, setReview] = useState([]);
  const [systems, setSystems] = useState([]);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [message, setMessage] = useState('');
  const [selected, setSelected] = useState('cpc');
  const navigate = useNavigate();
  const { hash } = useLocation();
  const [confirming, setConfirming] = useState('');
  async function play(game, mode) {
    setBusy(true); setError(''); setMessage('');
    try {
      await launchProtectedGame({ game, mode, returnTo: '/developers', navigate });
    } catch (e) {
      setError(e.code === 'demo_allowance_used'
        ? `Demo time for "${cleanTitle(game.title)}" has been used. An admin can reset it with "Reset demo time".`
        : `Could not start "${cleanTitle(game.title)}": ${e.message}`);
      setBusy(false);
    }
  }
  async function refresh() {
    const roles = await apiFetch(base + '/me'); setMe(roles);
    setSystems((await apiFetch(base + '/systems')).systems);
    if (roles.developer) setGames((await apiFetch(base + '/portal')).games);
    if (roles.admin) setReview((await apiFetch(base + '/admin/games')).games);
  }
  // Header links such as /developers#upload scroll to their section once the data has rendered.
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
  }, [hash, me, games.length, review.length]);
  useEffect(() => {
    refresh().catch(e => setError(e.message));
    const timer = setInterval(() => refresh().catch(() => {}), 30000);
    return () => clearInterval(timer);
  }, []);
  async function action(task, success, failure = 'That did not work') {
    setBusy(true); setError(''); setMessage('');
    try {
      const result = await task();
      await refresh();
      if (success) setMessage(typeof success === 'function' ? success(result) : success);
    } catch (e) { setError(`${failure}: ${e.message}`); }
    finally { setBusy(false); }
  }
  async function upload(event) {
    event.preventDefault(); const form = event.currentTarget;
    const name = cleanTitle(new FormData(form).get('title') || 'Game');
    await action(async () => {
      const data = new FormData(form);
      if (!data.get('artwork')?.name) data.delete('artwork');
      data.set('metadata', JSON.stringify({ title: data.get('title'), description: data.get('description'),
        purchase_url: data.get('purchase_url'), demo_seconds: Number(data.get('demo_seconds')) || null, published: false }));
      await apiFetch(base + '/games', { method: 'POST', body: data });
      form.reset();
    }, `"${name}" was uploaded and encrypted. It stays private until an admin approves it; use its card below to preview it.`, 'Upload failed');
  }
  const title = (game) => cleanTitle(game.title);
  const card = (game, admin = false) => <article key={game.id}>
    {game.artwork_url && <AuthImage className="dev-card-art" src={game.artwork_url} alt={`${title(game)} artwork`} />}
    <h3>{title(game)}</h3><p>{SYSTEM_NAMES[game.system] || game.system}{game.developer ? ` · by ${game.developer}` : ''} · {game.approved ? 'Approved' : 'Awaiting review'} · {game.published ? 'Publication requested' : 'Private'}</p>
    <button disabled={busy || !game.room_system} onClick={() => play(game, 'preview')}>{game.room_system ? (admin ? 'Play (admin preview)' : 'Private preview') : 'Playback coming soon for this system'}</button>
    {game.room_system && <button className="secondary" disabled={busy} onClick={() => play(game, 'demo')}>Test timed demo</button>}
    <form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget);
      action(() => apiFetch(base + '/games/' + game.id, { method: 'PUT', body: JSON.stringify({ title: game.title,
        description: game.description, purchase_url: values.get('purchase_url'), demo_seconds: values.get('unlimited') ? null : Number(values.get('demo_seconds')),
        published: Boolean(values.get('published')) }) }), `Settings saved for "${title(game)}". It needs admin approval again before it is listed.`, 'Could not save settings'); }}>
      <label>Demo duration (seconds)<input name="demo_seconds" type="number" min="10" max="86400" defaultValue={game.demo_seconds || 300} /></label>
      <label><input name="unlimited" type="checkbox" defaultChecked={game.demo_seconds == null} /> Unlimited play</label>
      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" defaultValue={game.purchase_url} /></label>
      <label><input name="published" type="checkbox" defaultChecked={game.published} /> Request public listing</label>
      <button disabled={busy}>Save settings for review</button>
    </form>
    {admin && <div className="dev-actions">
      <button disabled={busy} onClick={() => action(() => apiFetch(base + '/games/' + game.id + '/approve', { method: 'POST' }),
        game.published ? `"${title(game)}" approved. It is now listed on Discover New Games.` : `"${title(game)}" approved, but its developer has not requested a public listing yet.`, 'Could not approve')}>Approve game and listing</button>
      <form className="dev-actions" onSubmit={event => { event.preventDefault(); const who = new FormData(event.currentTarget).get('username').trim();
        action(() => apiFetch(base + '/games/' + game.id + '/reset-allowance', { method: 'POST', body: JSON.stringify(who ? { username: who } : {}) }),
          result => `Demo time reset for ${result.username} on "${title(game)}". Other players are unaffected.`, 'Could not reset demo time'); event.currentTarget.reset(); }}>
        <input name="username" maxLength="64" placeholder="Player username (blank = me)" aria-label="Player username" />
        <button className="secondary" disabled={busy}>Reset demo time</button>
      </form></div>}
    {confirming === game.id
      ? <div className="dev-confirm" role="alertdialog" aria-label={`Delete ${title(game)}`}>
          <p><strong>Delete "{title(game)}"?</strong> This permanently removes the game, its encrypted file and artwork, and ends any active demos. It cannot be undone.</p>
          <div className="dev-actions"><button disabled={busy} onClick={() => { setConfirming(''); action(() => apiFetch(base + '/games/' + game.id, { method: 'DELETE' }), `"${title(game)}" was deleted.`, 'Could not delete the game'); }}>Yes, delete it</button>
            <button className="secondary" onClick={() => setConfirming('')}>Cancel</button></div></div>
      : <div className="dev-actions"><button className="secondary" disabled={busy} onClick={() => setConfirming(game.id)}>Delete game</button></div>}
  </article>;
  return <AppShell><main className="developer-shell"><h1>Developer Portal</h1>{error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    {me && !me.developer && <p>A site administrator must assign you the Developer role before uploading.</p>}
    {me?.developer && <><section id="upload"><h2>Add a game to test</h2><p>Choose your game ZIP and its system. The launch file is detected automatically.</p><form onSubmit={upload}><fieldset disabled={busy}>
      <label>Game title<input name="title" required maxLength="120" placeholder="Filled in from the file name" /></label>
      <details><summary>Description (optional)</summary><label>Description<textarea name="description" maxLength="4000" /></label></details>
      <label>System<select name="system" value={selected} onChange={e => setSelected(e.target.value)}>{systems.map(c => <option key={c.system} value={c.system}>{SYSTEM_NAMES[c.system] || c.system}</option>)}</select></label>
      <label>Cover artwork (optional PNG, JPEG, WebP or GIF, up to 2 MB)<input name="artwork" type="file" accept="image/png,image/jpeg,image/webp,image/gif" /></label>
      <label>Game file or ZIP<input name="file" type="file" required onChange={event => { const file = event.target.files[0]; if (!file) return; const title = event.currentTarget.form.elements.namedItem("title"); title.value = cleanTitle(file.name);
        const guess = EXT_SYSTEM[(file.name.split('.').pop() || '').toLowerCase()]; if (guess && systems.some(c => c.system === guess)) setSelected(guess); }} /></label>


      <label>Demo length<select name="demo_seconds" defaultValue="300"><option value="60">1 minute</option><option value="180">3 minutes</option><option value="300">5 minutes</option><option value="600">10 minutes</option><option value="0">Unlimited</option></select></label>

      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" placeholder="https://oldstylegaming.co.uk/buy/test-game" /></label>
      {!me.admin && <label><input name="rights_confirmed" type="checkbox" value="true" required /> I am authorised to upload this game.</label>}
      <button disabled={busy}>{busy ? "Uploading..." : "Upload game"}</button>
    </fieldset></form></section><h2 id="games">Your games</h2><div className="developer-grid">{games.map(g => card(g))}</div></>}
    {me?.admin && <><h2 id="review">Admin review and testing</h2><div className="developer-grid">{review.map(g => card(g, true))}</div></>}
  </main></AppShell>;
}
