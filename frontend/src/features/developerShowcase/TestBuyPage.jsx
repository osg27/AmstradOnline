import React from 'react';
import { Link } from 'react-router-dom';
import './showcase.css';

// A placeholder "store" page so purchase links from Discover New Games can be tested end to end.
// It deliberately has no forms, no payment fields and sells nothing.
export default function TestBuyPage() {
  return (
    <main className="developer-shell">
      <p className="developer-eyebrow">Test page</p>
      <h1>Test Game: buy page</h1>
      <section>
        <p>This is a placeholder page used to check that purchase links on <strong>Discover New Games</strong> work.</p>
        <p><strong>No payment is taken and nothing is sold here.</strong> A real developer's purchase link would take you to their own store.</p>
        <p><Link to="/new-games">← Back to Discover New Games</Link></p>
      </section>
    </main>
  );
}
