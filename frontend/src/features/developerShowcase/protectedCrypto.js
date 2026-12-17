// Pure WebCrypto half of encrypted Developer Showcase delivery. No network, no storage.
const HKDF_INFO = new TextEncoder().encode('osg-developer-showcase-v1');
const BLOB_AAD = new TextEncoder().encode('osg-developer-showcase-blob-v1');
export const toBase64 = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)));
export const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
const hex = (text) => Uint8Array.from(text.match(/../g), (pair) => parseInt(pair, 16));

/** Temporary, non-extractable key pair for this one play session. */
export async function createBrowserKeys() {
  const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
  const publicRaw = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey));
  return { privateKey: pair.privateKey, publicRaw };
}

/** Unwrap the session's content key (ECDH + HKDF-SHA256 + AES-256-GCM) and decrypt the download. */
export async function decryptGrant(grant, ciphertext, privateKey) {
  const serverKey = await crypto.subtle.importKey('raw', fromBase64(grant.server_key), { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const shared = await crypto.subtle.deriveBits({ name: 'ECDH', public: serverKey }, privateKey, 256);
  const hkdf = await crypto.subtle.importKey('raw', shared, 'HKDF', false, ['deriveKey']);
  const kek = await crypto.subtle.deriveKey(
    { name: 'HKDF', hash: 'SHA-256', salt: hex(grant.session_id), info: HKDF_INFO },
    hkdf, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
  const wrapped = fromBase64(grant.wrapped_key);
  const rawContentKey = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: wrapped.slice(0, 12), additionalData: new TextEncoder().encode(grant.session_id) }, kek, wrapped.slice(12));
  const contentKey = await crypto.subtle.importKey('raw', rawContentKey, 'AES-GCM', false, ['decrypt']);
  new Uint8Array(rawContentKey).fill(0);
  const blob = ciphertext instanceof Uint8Array ? ciphertext : new Uint8Array(ciphertext);
  const plain = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: blob.slice(0, 12), additionalData: BLOB_AAD }, contentKey, blob.subarray(12));
  return new Uint8Array(plain);
}


export const PROTECTED_RETURN_PATHS = ['/developers/showcase', '/showcase', '/developers'];
export function safeProtectedReturn(path) {
  return PROTECTED_RETURN_PATHS.includes(path) ? path : '/developers/showcase';
}

