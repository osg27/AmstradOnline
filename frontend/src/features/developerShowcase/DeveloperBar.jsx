import React from 'react';
import { Link, NavLink } from 'react-router-dom';
import { useDeveloperRole } from './useDeveloperRole';
import './developerBar.css';

// A header of its own, above the site header, for people with the Developer role and for admins.
// Ordinary players never see it. Admin-only links additionally require the admin role.
export default function DeveloperBar() {
  const role = useDeveloperRole();
  if (!role?.developer) return null;
  return (
    <div className="osg-devbar">
      <div className="osg-devbar-in">
        <Link to="/developers" className="osg-devbar-badge" aria-label="Developer area">
          <i className="bi bi-code-slash" aria-hidden="true" />
          <span>Developer</span>
        </Link>
        <nav className="osg-devbar-nav" aria-label="Developer">
          <NavLink to="/developers" end>Dashboard</NavLink>
          <Link to="/developers#upload">Upload a game</Link>
          <Link to="/developers#games">My games</Link>
          {role.admin ? <Link to="/developers#review">Review &amp; approvals</Link> : null}
        </nav>
      </div>
    </div>
  );
}
