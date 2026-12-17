import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';

describe('developer portal upload flow', () => {
  const source = readFileSync(new URL('./DeveloperPortal.jsx', import.meta.url), 'utf8');
  it('uses the logged-in account and automatic launch detection', () => {
    expect(source).not.toMatch(/name="(?:user_id|entrypoint)"/);
    expect(source).not.toContain('Assign myself');
    expect(source).toContain('detected automatically');
    expect(source).toContain('SYSTEM_NAMES[c.system]');
    expect(source).toContain('Upload game');
  });
  it('launches only through the encrypted protected-play flow', () => {
    expect(source).toContain('launchProtectedGame');
    expect(source).toContain('game.room_system');
    expect(source).not.toContain('developer-play');
    expect(source).not.toContain('/admin/health');
    expect(source).not.toContain('createObjectURL');
  });
});
