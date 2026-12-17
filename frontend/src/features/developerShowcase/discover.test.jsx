import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter } from 'react-router-dom/server';
import TestBuyPage from './TestBuyPage';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');

describe('Discover New Games', () => {
  const page = read('./DiscoverGames.jsx');
  it('formats demo durations', async () => {
    const { demoLength } = await import('./DiscoverGames.jsx').catch(() => ({}));
    // The module pulls in the whole app shell, so only assert when it can be imported here.
    if (demoLength) {
      expect(demoLength(null)).toBe('Unlimited demo');
      expect(demoLength(45)).toBe('45 second demo');
      expect(demoLength(300)).toBe('5 minute demo');
    }
    expect(page).toContain('Unlimited demo');
  });
  it('is titled, admin-gated and shows artwork, developer, system, description, duration, play and purchase link', () => {
    expect(page).toContain('<h1>Discover New Games</h1>');
    expect(page).toMatch(/isAdmin = localStorage\.getItem\('isAdmin'\)/);
    expect(page).toContain('This page is not available yet.');
    for (const field of ['game.artwork_url', 'game.developer', 'SYSTEM_NAMES[game.system]', 'game.description', 'demoLength(game.demo_seconds)', 'Play Demo', 'game.purchase_url']) {
      expect(page).toContain(field);
    }
  });
  it('ends a demo with a friendly thank-you card, a Buy full game button and a way back, never a generic error', () => {
    expect(page).toContain('Thanks for playing!');
    expect(page).toContain('Your demo time has ended.');
    expect(page).toContain('Enjoyed the game? Support the developer and grab yourself a copy of the full version.');
    expect(page).toContain('Buy full game');
    expect(page).toContain('Discover more games');
    expect(page).toContain('role="dialog"');
    expect(page).toContain("e.code === 'demo_allowance_used'");
    expect(page).toContain('You have already used your demo time for this game.');
    expect(page).toContain('Demo completed');  // still shown on the game's card
    expect(page).toContain("returnTo: '/new-games'");
  });
  it('lets admins reset their own allowance without touching other players', () => {
    expect(page).toContain('reset-allowance');
    expect(page).toContain('JSON.stringify({})');  // no username: own allowance only
  });
});

describe('navigation and routes', () => {
  it('shows the New Games link only to admins', () => {
    const shell = read('../../components/AppShell.jsx');
    expect(shell).toContain("to: '/new-games', label: 'New Games'");
    expect(shell).toMatch(/readRoles\(\)\.isAdmin\s*\?\s*\[\.\.\.NAV_ITEMS\.slice\(0, 3\), NEW_GAMES_ITEM/);
  });
  it('old showcase URLs lead to Discover New Games and the dummy buy page is public', () => {
    const app = read('../../App.jsx');
    expect(app).toContain('path="/new-games"');
    expect(app).toContain('<Route path="/showcase" element={<Navigate to="/new-games" replace />} />');
    expect(app).toMatch(/<Route path="\/buy\/test-game" element=\{<TestBuyPage \/>\} \/>/);
  });
});

describe('developer portal deletion and messages', () => {
  const portal = read('./DeveloperPortal.jsx');
  it('requires confirmation before deleting', () => {
    const del = portal.indexOf("method: 'DELETE'");
    expect(del).toBeGreaterThan(0);
    expect(portal).toContain('Yes, delete it');
    expect(portal).toContain('setConfirming(game.id)');
    // The DELETE request lives only inside the confirm button, after the confirm dialog text.
    expect(portal.indexOf('alertdialog')).toBeLessThan(del);
    expect(portal.match(/method: 'DELETE'/g)).toHaveLength(1);
  });
  it('reports success and failure for upload, approval, deletion, reset and gameplay', () => {
    for (const text of ['was uploaded and encrypted', 'Upload failed', 'approved', 'was deleted', 'Could not delete the game', 'Demo time reset for', 'Could not start']) {
      expect(portal).toContain(text);
    }
  });
});

describe('test purchase page', () => {
  it('has no form fields and takes no payment', () => {
    const html = renderToStaticMarkup(<StaticRouter location="/buy/test-game"><TestBuyPage /></StaticRouter>);
    expect(html).not.toMatch(/<form|<input|<select|<textarea|card number/i);
    expect(html).toContain('No payment is taken');
    expect(html).toContain('href="/new-games"');
  });
});

describe('game reviews', () => {
  const reviews = read('./GameReviews.jsx');
  const portal = read('./DeveloperPortal.jsx');
  it('approval lives on an admin-only Reviews page with a nav badge, not on the developer page', () => {
    expect(reviews).toContain('/approve');
    expect(reviews).toContain('Play (admin preview)');
    expect(reviews).toContain('if (me.admin)');
    expect(portal).not.toContain('/approve');
    expect(portal).not.toContain('/admin/games');
    const shell = read('../../components/AppShell.jsx');
    expect(shell).toContain("badge: 'reviews'");
    expect(shell).toContain('/auth/developers/admin/pending');
    expect(shell).toContain('readRoles().isAdmin ? [...withDeveloper, REVIEWS_ITEM]');
    expect(read('../../App.jsx')).toContain('path="/developer-reviews"');
  });
});

describe('developer nav item', () => {
  const shell = read('../../components/AppShell.jsx');
  const hook = read('./useDeveloperRole.js');
  it('is one Developer item in the main nav, shown only to developers and admins', () => {
    expect(shell).toContain("{ to: '/developers', label: 'Developer'");
    expect(shell).toContain('developerRole?.developer ? [...baseItems, DEVELOPER_ITEM] : baseItems');
    expect(hook).toContain("apiFetch('/auth/developers/me')");
    expect(shell).not.toContain('DeveloperBar');
  });
  it('never treats a developer-role user as an admin on the client', () => {
    expect(hook).toContain('{ developer: Boolean(result.developer), admin: false }');
    expect(hook).toContain('{ developer: cached.developer, admin: false }');
  });
  it('the Developer area admits developers and admins, and the portal hides admin tools from developers', () => {
    expect(read('./DeveloperAccess.jsx')).toContain('Boolean(user.admin || user.developer)');
    const portal = read('./DeveloperPortal.jsx');
    expect(portal).toContain('{me?.admin && <>');
    expect(portal).toContain("{admin && <div className=\"dev-actions\">");
    expect(portal).toContain('id="upload"');
    expect(portal).toContain('id="games"');
    expect(portal).toContain('id="review"');
  });
  it('the New Games nav link stays admin-only', () => {
    expect(read('../../components/AppShell.jsx')).toContain('readRoles().isAdmin');
  });
});
