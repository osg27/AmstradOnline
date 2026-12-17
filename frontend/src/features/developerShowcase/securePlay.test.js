import { describe, it, expect } from 'vitest';
import { createECDH, hkdfSync, createCipheriv, randomBytes } from 'node:crypto';
import { createBrowserKeys, decryptGrant, toBase64, safeProtectedReturn } from './protectedCrypto';

// Plays the server's part using Node primitives, mirroring backend/app/protected/crypto.py.
function serverGrant(clientPublicRaw, plaintext) {
  const contentKey = randomBytes(32);
  const nonce = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', contentKey, nonce);
  cipher.setAAD(Buffer.from('osg-developer-showcase-blob-v1'));
  const blob = Buffer.concat([nonce, cipher.update(plaintext), cipher.final(), cipher.getAuthTag()]);

  const sessionId = randomBytes(16).toString('hex');
  const server = createECDH('prime256v1');
  server.generateKeys();
  const shared = server.computeSecret(Buffer.from(clientPublicRaw));
  const kek = Buffer.from(hkdfSync('sha256', shared, Buffer.from(sessionId, 'hex'), Buffer.from('osg-developer-showcase-v1'), 32));
  const wrapNonce = randomBytes(12);
  const wrap = createCipheriv('aes-256-gcm', kek, wrapNonce);
  wrap.setAAD(Buffer.from(sessionId));
  const wrapped = Buffer.concat([wrapNonce, wrap.update(contentKey), wrap.final(), wrap.getAuthTag()]);
  return {
    grant: { session_id: sessionId, server_key: toBase64(server.getPublicKey()), wrapped_key: toBase64(wrapped) },
    blob,
  };
}

describe('encrypted showcase delivery (browser side)', () => {
  it('decrypts what the server wrapped for this browser key, in memory', async () => {
    const keys = await createBrowserKeys();
    expect(keys.publicRaw.length).toBe(65);
    const plaintext = Buffer.from('PROTECTED-AMIGA-DISK');
    const { grant, blob } = serverGrant(keys.publicRaw, plaintext);
    const result = await decryptGrant(grant, new Uint8Array(blob), keys.privateKey);
    expect(Buffer.from(result).toString()).toBe('PROTECTED-AMIGA-DISK');
  });

  it('the temporary private key is non-extractable', async () => {
    const { privateKey } = await createBrowserKeys();
    expect(privateKey.extractable).toBe(false);
    await expect(crypto.subtle.exportKey('pkcs8', privateKey)).rejects.toThrow();
  });

  it('another browser key, or tampered ciphertext, cannot decrypt', async () => {
    const mine = await createBrowserKeys();
    const theirs = await createBrowserKeys();
    const { grant, blob } = serverGrant(mine.publicRaw, Buffer.from('secret'));
    await expect(decryptGrant(grant, new Uint8Array(blob), theirs.privateKey)).rejects.toThrow();
    const tampered = new Uint8Array(blob);
    tampered[tampered.length - 1] ^= 1;
    await expect(decryptGrant(grant, tampered, mine.privateKey)).rejects.toThrow();
  });

  it('only returns to Discover New Games or the Developer Portal', () => {
    expect(safeProtectedReturn('/new-games')).toBe('/new-games');
    expect(safeProtectedReturn('/developers')).toBe('/developers');
    expect(safeProtectedReturn('/library')).toBe('/new-games');
    expect(safeProtectedReturn('https://evil.example')).toBe('/new-games');
  });
});
