import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import AppShell from '../components/AppShell';
import { apiFetch } from '../api/client';
import useEntitlement from '../hooks/useEntitlement';
import '../features/home/home.css';
import '../features/compete/compete.css';
import { Countdown, Empty, Section, StatePill } from '../features/compete/CompeteParts';
import {
  buildTournamentForm, gameOptionId, gameOptionLabel, launchTournamentGame, useSelectedGame, useTournamentGameOptions,
} from '../features/compete/tournamentGames';

const formatDate = (value) => (value ? new Date(value).toLocaleString() : '');

export default function TournamentSeriesPage() {
  const { code } = useParams();
  const navigate = useNavigate();
  const canCreate = useEntitlement('create_tournaments');
  const [series, setSeries] = useState(null);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(null);
  const [codeCopied, setCodeCopied] = useState(false);
  const [gameQuery, setGameQuery] = useState('');
  const [romName, setRomName] = useState('');
  const myUsername = localStorage.getItem('username') || '';

  const canAddGames = Boolean(series?.can_manage && canCreate && series.status !== 'completed' && series.round_count < series.max_rounds);
  const { games, libraryGames, loading: gamesLoading, message: gamesMessage } = useTournamentGameOptions(canAddGames);
  const { game: selectedGame, libraryFile, ready: selectedReady } = useSelectedGame(games, libraryGames, romName);

  const load = useCallback(() => apiFetch(`/auth/tournaments/series/${encodeURIComponent(code)}`).then(setSeries), [code]);

  useEffect(() => { load().catch((error) => setStatus(error.message)); }, [load]);
  useEffect(() => {
    const timer = window.setInterval(() => { load().catch(() => {}); }, 15000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function run(label, work) {
    setBusy(true);
    setStatus(label);
    try {
      await work();
    } catch (error) {
      setStatus(error.message);
      setProgress(null);
    } finally {
      setBusy(false);
    }
  }

  const join = () => run('Joining series…', async () => {
    await apiFetch(`/auth/tournaments/series/${encodeURIComponent(code)}/join`, { method: 'POST' });
    await load();
    setStatus('You are in. Play each game before the clock runs out.');
  });

  const addGame = (event) => {
    event.preventDefault();
    return run('Reading the ROM from your library…', async () => {
      if (!selectedReady) throw new Error(`Add ${selectedGame?.file_name || 'the selected ROM'} to your connected MAME library first.`);
      const form = await buildTournamentForm({
        name: `${series.name} · Game ${series.round_count + 1}`,
        game: selectedGame, libraryFile, durationHours: 1, isPublic: series.is_public, seriesCode: series.code,
      });
      setStatus('Adding game…');
      await apiFetch('/auth/tournaments', { method: 'POST', body: form });
      setGameQuery('');
      setRomName('');
      await load();
      setStatus('Game added.');
    });
  };

  const playRound = (round) => run('Preparing game…', async () => {
    await launchTournamentGame(round, navigate, setProgress, `/tournaments/series/${series.code}`);
  });

  const deleteSeries = () => {
    if (!window.confirm(`Permanently delete "${series.name}" and all of its games, scores and entries?`)) return undefined;
    return run('Deleting series…', async () => {
      await apiFetch(`/auth/tournaments/series/${encodeURIComponent(code)}`, { method: 'DELETE' });
      navigate('/tournaments', { replace: true });
    });
  };

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(series.code);
      setCodeCopied(true);
      window.setTimeout(() => setCodeCopied(false), 1800);
    } catch {
      setStatus(`Could not copy automatically. Series code: ${series.code}`);
    }
  }

  const rounds = series?.rounds || [];
  const live = series?.status === 'active';

  return (
    <AppShell className="osg-legacy-page">
      <div className="page tournaments-page cmp-page">
        <header className="cmp-head">
          <div>
            <span className="osg-eyebrow">Compete · Series</span>
            <h1>{series ? series.name : 'Series'}</h1>
            <p>Play every game before the clock runs out. Each game awards placement points (10, 8, 6, 5, 4, 3, 2, 1) and the cumulative table decides the series.</p>
          </div>
          <div className="cmp-head-actions"><Link className="button-like secondary" to="/tournaments">All tournaments</Link></div>
          {status || gamesMessage ? <p className="status-message cmp-status" role="status">{status || gamesMessage}</p> : null}
        </header>

        <main className="cmp-main">
          {series ? (
            <section className={`cmp-detail${live ? ' is-live' : ''}`}>
              <div className="cmp-detail-top">
                <div className="cmp-detail-title">
                  <StatePill status={series.status} />
                  <h2>{series.name}</h2>
                  <p>{series.round_count} of {series.max_rounds} games · {series.is_public ? 'Public' : 'Private'}</p>
                </div>
                <div className="tournament-code cmp-code"><small>CODE</small><strong>{series.code}</strong><button type="button" className="secondary" onClick={copyCode}>{codeCopied ? 'Copied' : 'Copy code'}</button></div>
              </div>
              {series.status !== 'completed' ? <Countdown target={live ? series.ends_at : series.starts_at} label={live ? 'Time left' : 'Starts in'} /> : null}
              <div className="cmp-facts">
                <span>Ends <b>{formatDate(series.ends_at)}</b></span>
                <span><b>{series.member_count}</b> player{series.member_count === 1 ? '' : 's'}</span>
              </div>
              {!series.ready ? (
                <p className="cmp-note">
                  {series.can_manage
                    ? `Add at least ${series.min_rounds - series.round_count} more game${series.min_rounds - series.round_count === 1 ? '' : 's'} (a series needs ${series.min_rounds} to ${series.max_rounds}) before sharing the code.`
                    : 'The organiser is still adding games to this series.'}
                </p>
              ) : null}
              {!series.joined && series.status !== 'completed' && series.ready ? (
                <button type="button" className="cmp-main-action" onClick={join} disabled={busy}>Enter series</button>
              ) : null}
              {series.can_manage ? (
                <div className="tournament-manage-actions"><button className="danger" type="button" disabled={busy} onClick={deleteSeries}>Delete series</button></div>
              ) : null}
            </section>
          ) : null}

          {series ? (
            <Section id="series-games" title="Games" hint="Each game keeps its own scoreboard. Your best verified score counts.">
              {rounds.length ? (
                <ol className="cmp-mine-list">
                  {rounds.map((round) => {
                    const mine = series.standings.find((row) => row.username === myUsername)?.rounds?.[round.code];
                    return (
                      <li key={round.code}>
                        <span className="cmp-mine-game"><strong>{round.round_order}. {round.display_name}</strong>{mine ? ` — your best ${Number(mine.score).toLocaleString()} (#${mine.rank}, ${mine.points} pts)` : ''}</span>
                        {series.joined && round.status === 'active' ? (
                          <button type="button" disabled={busy} onClick={() => playRound(round)}>{busy ? `Preparing${progress ? ` ${progress.percent}%` : '…'}` : 'Play'}</button>
                        ) : null}
                      </li>
                    );
                  })}
                </ol>
              ) : <Empty title="No games yet">The organiser adds 2 to 5 games to this series.</Empty>}

              {canAddGames ? (
                <form className="tournament-create-form" onSubmit={addGame}>
                  <label>
                    Add game {series.round_count + 1} of {series.max_rounds}
                    <input
                      type="search"
                      list="series-games-list"
                      value={gameQuery}
                      onChange={(event) => {
                        const value = event.target.value.trim().toLowerCase();
                        const match = games.find((game) => gameOptionLabel(game).toLowerCase() === value || game.rom_name.toLowerCase() === value);
                        setGameQuery(event.target.value);
                        setRomName(match ? gameOptionId(match) : '');
                      }}
                      placeholder={gamesLoading ? 'Loading games…' : 'Type a game name or ROM name'}
                      autoComplete="off"
                      required
                    />
                    <datalist id="series-games-list">
                      {games.map((game) => <option key={gameOptionId(game)} value={gameOptionLabel(game)} />)}
                    </datalist>
                    <small>Arcade games come from your connected MAME library; console games need a matching unzipped ROM in your library. Systems can be mixed.</small>
                  </label>
                  <div className="tournament-modal-actions">
                    <button type="submit" disabled={busy || !selectedReady}>{busy ? 'Adding…' : 'Add game'}</button>
                  </div>
                </form>
              ) : null}
            </Section>
          ) : null}

          {series?.ready ? (
            <Section id="series-standings" title={series.status === 'completed' ? 'Final standings' : 'Cumulative standings'}>
              {series.standings.length ? (
                <div className="cmp-board-wrap">
                  <table className="osg-board cmp-board series-table">
                    <thead>
                      <tr>
                        <th scope="col">#</th>
                        <th scope="col">Player</th>
                        {rounds.map((round) => <th key={round.code} scope="col" title={round.display_name}>G{round.round_order}</th>)}
                        <th scope="col">Points</th>
                      </tr>
                    </thead>
                    <tbody>
                      {series.standings.map((row) => (
                        <tr key={row.username} className={`${row.rank <= 3 ? `top top-${row.rank}` : ''}${row.username === myUsername ? ' you' : ''}`}>
                          <td>{row.rank}</td>
                          <td>{row.username}{row.username === myUsername ? ' (you)' : ''}</td>
                          {rounds.map((round) => {
                            const cell = row.rounds[round.code];
                            return <td key={round.code}>{cell ? `${cell.points} (${Number(cell.score).toLocaleString()})` : '–'}</td>;
                          })}
                          <td><strong>{row.points}</strong></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="cmp-note">Cells show points earned, with your best score in brackets. Ties on points are split by the number of game wins.</p>
                </div>
              ) : <Empty title="No players yet">Enter the series to appear here.</Empty>}
            </Section>
          ) : null}
        </main>
      </div>
    </AppShell>
  );
}
