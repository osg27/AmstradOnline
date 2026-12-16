"""Authenticate a TURN allocation without sending media or exposing credentials."""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time
from urllib.parse import unquote, urlsplit

COOKIE = 0x2112a442


def attribute(kind, value):
    return struct.pack('!HH', kind, len(value)) + value + bytes((-len(value)) % 4)


def attributes(packet):
    offset, result = 20, {}
    while offset + 4 <= len(packet):
        kind, length = struct.unpack_from('!HH', packet, offset)
        if offset + 4 + length > len(packet): raise ValueError('Invalid relay response')
        result[kind] = packet[offset + 4:offset + 4 + length]
        offset += 4 + ((length + 3) // 4) * 4
    return result


def check(config_root='/etc/osg-protected'):
    config_root = Path(config_root)
    state = json.loads((config_root / 'managed.json').read_text())
    values = dict(line.split('=', 1) for line in (config_root / 'worker.env').read_text().splitlines() if '=' in line)
    uri = urlsplit(values['PROTECTED_TURN_URI'])
    if uri.scheme != 'turn':
        # External TLS TURN is operator-managed; it is not replaced or exposed.
        return
    address = (uri.hostname, uri.port or 3478)
    username, password = unquote(uri.username or ''), unquote(uri.password or '')
    def exchange(sock, payload):
        transaction = os.urandom(12)
        packet = struct.pack('!HHI12s', 3, len(payload), COOKIE, transaction) + payload
        sock.sendto(packet, address)
        result = sock.recv(65536)
        if len(result) < 20 or result[8:20] != transaction:
            raise ValueError('Invalid TURN transaction')
        return result
    for _ in range(15):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(2)
                transport = attribute(0x19, bytes([17, 0, 0, 0]))
                challenge = attributes(exchange(sock, transport))
                realm, nonce = challenge[0x14], challenge[0x15]
                key = hashlib.md5(username.encode() + b':' + realm + b':' + password.encode()).digest()
                payload = (attribute(6, username.encode()) + attribute(0x14, realm)
                           + attribute(0x15, nonce) + transport + attribute(0x0d, struct.pack('!I', 10)))
                transaction = os.urandom(12)
                authenticated = struct.pack('!HHI12s', 3, len(payload) + 24, COOKIE, transaction) + payload
                integrity = hmac.new(key, authenticated, hashlib.sha1).digest()
                sock.sendto(authenticated + attribute(8, integrity), address)
                response = sock.recv(65536)
                if response[8:20] != transaction or struct.unpack_from('!H', response)[0] != 0x103:
                    raise ValueError('TURN allocation rejected')
                relay = attributes(response)[0x16]
                port = struct.unpack_from('!H', relay, 2)[0] ^ (COOKIE >> 16)
                public_ip = str(ipaddress.ip_address(struct.unpack_from('!I', relay, 4)[0] ^ COOKIE))
                if state.get('managed_turn') and (public_ip != state['public_ip'] or not 49160 <= port <= 49179):
                    raise ValueError('Unexpected relay allocation')
                print('Protected TURN authentication and relay allocation healthy')
                return
        except (OSError, KeyError, ValueError):
            time.sleep(1)
    raise RuntimeError('TURN health check failed; protected playback remains unavailable')


if __name__ == '__main__': check(sys.argv[1] if len(sys.argv) > 1 else '/etc/osg-protected')
