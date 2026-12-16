import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import AppShell from '../../components/AppShell';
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
  const [cores, setCores] = useState([]), [sessions, setSessions] = useState([]);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [message, setMessage] = useState('');
  const [selected, setSelected] = useState('cpc');
  const [health, setHealth] = useState(null);
  const navigate = useNavigate();
  async function refresh() {
    const roles = await apiFetch(base + '/me'); setMe(roles);
    const availableCores = (await apiFetch(base + '/cores')).cores;
    setCores(availableCores);
    setSelected(current => availableCores.some(c => c.system === current && c.available)
      ? current : availableCores.find(c => c.available)?.system || current);
    if (roles.developer) setGames((await apiFetch(base + '/portal')).games);
    if (roles.admin) {
      const status = await apiFetch(base + '/admin/health'); setHealth(status);
      setReview((await apiFetch(base + '/admin/games')).games);
      if (status.reachable) {
        try { setSessions((await apiFetch(base + '/admin/sessions')).sessions); } catch { setSessions([]); }
      } else setSessions([]);
    }
  }
  useEffect(() => {
    refresh().catch(e => setError(e.message));
    const timer = setInterval(() => refresh().catch(() => {}), 30000);
    return () => clearInterval(timer);
  }, []);
  async function action(task) {
    setBusy(true); setError(''); setMessage('');
    try { await task(); await refresh(); } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function upload(event) {
    event.preventDefault(); const form = event.currentTarget;
    if ((me?.admin && !health?.reachable) || !cores.some(c => c.system === selected && c.available)) {
      setError('Play is unavailable until the streaming service and selected system are ready.');
      return;
    }
    await action(async () => {
      const data = new FormData(form);
      data.set('metadata', JSON.stringify({ title: data.get('title'), description: data.get('description'),
        purchase_url: data.get('purchase_url'), demo_seconds: Number(data.get('demo_seconds')) || null, published: false }));
      const game = await apiFetch(base + '/games', { method: 'POST', body: data });
      const session = await apiFetch(base + '/sessions', { method: 'POST', body: JSON.stringify({ game_id: game.id }) });
      navigate(`/developer-play/${session.id}`);
    });
  }
  async function play(game, mode = 'preview') {
    await action(async () => {
      const session = await apiFetch(base + '/sessions', { method: 'POST', body: JSON.stringify({ game_id: game.id, mode }) });
      navigate(`/developer-play/${session.id}`);
    });
  }
  const card = (game, admin = false) => <article key={game.id}><h3>{cleanTitle(game.title)}</h3><p>{game.system} · {game.approved ? 'Approved' : 'Awaiting review'} · {game.published ? 'Publication requested' : 'Private'}</p>
    <button disabled={busy || !cores.some(c => c.system === game.system && c.available)} onClick={() => play(game)}>{admin ? 'Play (admin preview)' : 'Private preview'}</button>
    {admin && <button className="secondary" disabled={busy || !cores.some(c => c.system === game.system && c.available)} onClick={() => play(game, 'demo')}>Test timed demo</button>}
    <form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget);
      action(() => apiFetch(base + '/games/' + game.id, { method: 'PUT', body: JSON.stringify({ title: game.title,
        description: game.description, purchase_url: values.get('purchase_url'), demo_seconds: values.get('unlimited') ? null : Number(values.get('demo_seconds')),
        published: Boolean(values.get('published')) }) })); }}>
      <label>Demo duration (seconds)<input name="demo_seconds" type="number" min="10" max="86400" defaultValue={game.demo_seconds || 300} /></label>
      <label><input name="unlimited" type="checkbox" defaultChecked={game.demo_seconds == null} /> Unlimited play</label>
      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" defaultValue={game.purchase_url} /></label>
      <label><input name="published" type="checkbox" defaultChecked={game.published} /> Request public listing</label>
      <button disabled={busy}>Save settings for review</button>
    </form>{admin && <button disabled={busy} onClick={() => action(() => apiFetch(base + '/games/' + game.id + '/approve', { method: 'POST' }))}>Approve game and listing</button>}</article>;
  return <AppShell><main className="developer-shell"><nav><Link to="/developers/showcase">← Showcase preview</Link><Link to="/lobby">Old Style Gaming</Link></nav>
    <h1>Developer Portal</h1>{error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    {health && <details open={!health.reachable}><summary>Server status</summary><section><h2>Admin testing</h2><p>{health.public_enabled ? 'Public rollout enabled' : 'Admin-only testing · public Showcase remains closed'}</p>
      <p role="status">{health.reachable ? `${health.ready_systems} systems ready for testing` : "Game testing is not ready on this server yet."}</p>
      {!health.reachable && <p>The streaming service is not connected yet. Your game details can be filled in below, but Play needs the server connection restored.</p>}{!health.reachable && <p role="status">Connection status: {health.message || "Streaming worker unavailable"}</p>}{!health.reachable && <button type="button" disabled={busy} onClick={() => action(refresh)}>Check connection again</button>}</section></details>}
    {me && !me.developer && <p>A site administrator must assign you the Developer role before uploading.</p>}
    {me?.developer && <><section><h2>Add a game to test</h2><p>Choose your game ZIP and its system. The launch file is detected automatically.</p><form onSubmit={upload}><fieldset disabled={busy}>
      <label>Game title<input name="title" required maxLength="120" placeholder="Filled in from the file name" /></label>
      <details><summary>Description (optional)</summary><label>Description<textarea name="description" maxLength="4000" /></label></details>
      <label>System<select name="system" value={selected} onChange={e => setSelected(e.target.value)}>{cores.map(c => <option key={c.system} value={c.system} >{SYSTEM_NAMES[c.system] || c.system}{!c.available ? ' (setup pending)' : ''}</option>)}</select></label>
      <label>Game file or ZIP<input name="file" type="file" required onChange={event => { const file = event.target.files[0]; if (!file) return; const title = event.currentTarget.form.elements.namedItem("title"); title.value = cleanTitle(file.name);
        const guess = EXT_SYSTEM[(file.name.split('.').pop() || '').toLowerCase()]; if (guess && cores.some(c => c.system === guess && c.available)) setSelected(guess); }} /></label>


      <label>Demo length<select name="demo_seconds" defaultValue="300"><option value="60">1 minute</option><option value="180">3 minutes</option><option value="300">5 minutes</option><option value="600">10 minutes</option><option value="0">Unlimited</option></select></label>

      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" placeholder="https://your-store.example/game" /></label>
      {!me.admin && <label><input name="rights_confirmed" type="checkbox" value="true" required /> I am authorised to upload and stream this game.</label>}
      <button disabled={busy || (me.admin && !health?.reachable) || !cores.some(c => c.system === selected && c.available)}>{busy ? "Preparing game..." : "Play"}</button>
    </fieldset></form></section><h2>Your games</h2><div className="developer-grid">{games.map(g => card(g))}</div></>}
    <details><summary>System readiness</summary><section><div className="developer-grid">{cores.map(c => <p key={c.system}><strong>{c.system}</strong> · {c.name}<br />{c.available ? 'Approved build installed' : 'Unavailable pending build, compatibility, security and license approval'}</p>)}</div></section></details>
    {me?.admin && <><h2>Admin review and testing</h2><div className="developer-grid">{review.map(g => card(g, true))}</div>
      <section><h2>Protected sessions (pilot limit: 1)</h2><button onClick={() => action(refresh)}>Refresh monitoring</button>
        {sessions.map(s => <div key={s.id}><p>{s.id} · {s.status} · {s.remaining_seconds == null ? 'No demo expiry' : `${s.remaining_seconds}s remaining`}</p>
          {s.resources?.map((resource, index) => <p key={index}>CPU {resource.CPUPerc} · RAM {resource.MemUsage} · processes {resource.PIDs}</p>)}
          <button onClick={() => action(() => apiFetch(base + '/admin/sessions/' + s.id, { method: 'DELETE' }))}>Stop session</button></div>)}</section></>}
  </main></AppShell>;
}
