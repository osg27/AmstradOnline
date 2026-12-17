"""Practical copy protection for Developer Showcase games (not unbreakable DRM).

At rest: each upload is encrypted with its own random AES-256-GCM key; that key
is wrapped by the server-side DEVELOPER_MASTER_KEY.
In transit: per play session the server wraps the content key for a temporary
browser ECDH P-256 key (ECDH + HKDF-SHA256 + AES-256-GCM). The browser then
downloads the ciphertext and decrypts it in memory.
"""
import base64
import binascii
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

HKDF_INFO = b'osg-developer-showcase-v1'
BLOB_AAD = b'osg-developer-showcase-blob-v1'  # public label; the per-upload random key is what binds a blob


class EncryptionNotConfigured(Exception):
    """The master key is missing or malformed. Callers must fail closed."""


def master_key():
    raw = os.getenv('DEVELOPER_MASTER_KEY')
    if raw is None:
        raw = settings.DEVELOPER_MASTER_KEY.get_secret_value()
    raw = raw.strip()
    try:
        key = bytes.fromhex(raw) if len(raw) == 64 else base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        raise EncryptionNotConfigured('invalid') from None
    if len(key) != 32 or len(set(key)) < 8:  # wrong size, or an obvious placeholder
        raise EncryptionNotConfigured('invalid')
    return key


def key_id(key):
    return hashlib.sha256(b'osg-kid' + key).hexdigest()[:16]


def encrypt_asset(plaintext, asset_key):
    """Returns (ciphertext blob = nonce || ct || tag, sidecar metadata dict)."""
    master = master_key()
    content_key, nonce, wrap_nonce = os.urandom(32), os.urandom(12), os.urandom(12)
    blob = nonce + AESGCM(content_key).encrypt(nonce, plaintext, BLOB_AAD)
    wrapped = wrap_nonce + AESGCM(master).encrypt(wrap_nonce, content_key, b'osg-cek:' + asset_key.encode())
    return blob, {'kid': key_id(master), 'wrapped_key': base64.b64encode(wrapped).decode()}


def unwrap_content_key(meta, asset_key):
    master = master_key()
    if meta.get('kid') != key_id(master):
        raise EncryptionNotConfigured('master key does not match this upload')
    wrapped = base64.b64decode(meta['wrapped_key'])
    try:
        return AESGCM(master).decrypt(wrapped[:12], wrapped[12:], b'osg-cek:' + asset_key.encode())
    except InvalidTag:
        raise EncryptionNotConfigured('stored key is damaged') from None


def wrap_for_client(content_key, client_public, session_id):
    """Wrap the content key for a browser's temporary public key (65-byte X9.62 point)."""
    try:
        client = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), client_public)
    except ValueError:
        raise ValueError('Invalid browser key') from None
    ephemeral = ec.generate_private_key(ec.SECP256R1())
    kek = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(session_id), info=HKDF_INFO).derive(
        ephemeral.exchange(ec.ECDH(), client))
    nonce = os.urandom(12)
    wrapped = nonce + AESGCM(kek).encrypt(nonce, content_key, session_id.encode())
    server_public = ephemeral.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return server_public, wrapped
