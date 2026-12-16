import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../api/client';

export default function DeveloperAccess({ children }) {
  const [allowed, setAllowed] = useState(null);
  useEffect(() => {
    let cancelled = false;
    apiFetch('/auth/developers/me').then(user => {
      if (!cancelled) setAllowed(user.admin || import.meta.env.VITE_DEVELOPER_SHOWCASE_ENABLED === '1');
    }).catch(() => { if (!cancelled) setAllowed(false); });
    return () => { cancelled = true; };
  }, []);
  if (allowed === null) return <main className="developer-shell">Checking Developer Portal access…</main>;
  if (!allowed) return <main className="developer-shell"><h1>Developer testing is restricted to administrators</h1><Link to="/lobby">Back to Old Style Gaming</Link></main>;
  return children;
}
