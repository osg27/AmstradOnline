import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';

describe('simple developer upload flow', () => {
  const source = readFileSync(new URL('./DeveloperPortal.jsx', import.meta.url), 'utf8');
  it('uses the logged-in account and automatic launch detection', () => {
    expect(source).not.toMatch(/name="(?:user_id|entrypoint)"/);
    expect(source).not.toContain('Assign myself');
    expect(source).toContain('detected automatically');
    expect(source).toContain('SYSTEM_NAMES[c.system]');
    expect(source).toContain('const session = await apiFetch');
    expect(source).toContain(': "Play"');
  });
  it('blocks doomed uploads and skips session requests when the worker is offline', () => {
    expect(source).toContain('<fieldset disabled={busy}>');
    expect(source).not.toContain('<fieldset disabled={busy ||');
    expect(source).toContain('Connection status: {health.message');
    expect(source).toContain('Check connection again');
    expect(source).toContain('me.admin && !health?.reachable');
    expect(source).toContain('if (status.reachable)');
    expect(source).toContain('Game testing is not ready on this server yet.');
  });
});
