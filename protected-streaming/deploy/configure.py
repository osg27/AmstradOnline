"""Idempotent private configuration, deliberately independent of app secrets."""
import ipaddress
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
from urllib.parse import urlsplit


def atomic_write(path, content, mode=0o600):
    path = Path(path)
    original = path.stat() if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.new')
    # Create with restricted mode before writing any secret, regardless of umask.
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    if hasattr(os, 'fchmod'):
        os.fchmod(descriptor, mode)
    with os.fdopen(descriptor, 'w') as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    if original and hasattr(os, 'chown'):
        os.chown(temporary, original.st_uid, original.st_gid)
    if os.name == 'nt' and path.exists():
        os.chmod(path, 0o600)
    temporary.replace(path)


def update_env(path, values):
    path = Path(path)
    lines = path.read_text().splitlines() if path.exists() else []
    output = []
    seen = set()
    for line in lines:
        key = line.split('=', 1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else ''
        if key in values:
            if key not in seen:
                output.append(key + '=' + values[key])
                seen.add(key)
        else:
            output.append(line)
    output.extend(key + '=' + value for key, value in values.items() if key not in seen)
    atomic_write(path, '\n'.join(output) + '\n', 0o600)


def configure(config_root, data_root, app_dir, public_ip, api_gid):
    if not ipaddress.ip_address(public_ip).is_global:
        raise ValueError('A publicly routable IPv4 address is required for media')
    config_root, data_root, app_dir = map(Path, (config_root, data_root, app_dir))
    config_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(config_root, 0o700)
    data_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(data_root, 0o700)
    for name in ('assets', 'state', 'cores', 'bios', 'source-cache', 'reports', 'build-logs'):
        (data_root / name).mkdir(exist_ok=True, mode=0o700)
    # Never rotate working credentials simply because code was redeployed.
    state_path = config_root / 'managed.json'
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    subnet = previous.get('network_cidr')
    if not subnet:
        try:
            routes = json.loads(subprocess.check_output(['ip', '-j', '-4', 'route'], text=True))
            occupied = [ipaddress.ip_network(row['dst'], strict=False) for row in routes
                        if row.get('dst') not in (None, 'default') and row.get('dev') != 'br-osgprotected']
        except (OSError, subprocess.CalledProcessError):
            occupied = []
        subnet = next((candidate for candidate in ('172.31.240.0/28', '10.254.240.0/28', '192.168.254.0/28')
                       if not any(ipaddress.ip_network(candidate).overlaps(route) for route in occupied)), None)
        if not subnet:
            raise ValueError('No unused private subnet available for streaming isolation')
    relay = str(ipaddress.ip_network(subnet).network_address + 2)
    state = {**previous, 'token': previous.get('token') or secrets.token_hex(32),
             'turn_password': previous.get('turn_password') or secrets.token_hex(24),
             'public_ip': public_ip, 'api_gid': int(api_gid), 'network_cidr': subnet}
    atomic_write(state_path, json.dumps(state, indent=2) + '\n')
    worker = {
        'PROTECTED_WORKER_TOKEN': state['token'], 'PROTECTED_ASSET_ROOT': str(data_root / 'assets'),
        'PROTECTED_STATE_ROOT': str(data_root / 'state'), 'PROTECTED_CORE_ROOT': str(data_root / 'cores'),
        'PROTECTED_BIOS_ROOT': str(data_root / 'bios'), 'PROTECTED_CORE_MANIFEST': str(config_root / 'cores.json'),
        'PROTECTED_MAX_SESSIONS': '1', 'PROTECTED_ISOLATION_ATTESTED': '0',
        'PROTECTED_ACCESS_SCOPE': 'admin-only',
        'PROTECTED_MEDIA_NETWORK': 'osg-protected-media',
        'PROTECTED_TURN_URI': 'turn://osg:' + state['turn_password'] + '@' + relay + ':3478',
        'PROTECTED_VIDEO_QUALITY': '480p', 'PROTECTED_VIDEO_CODEC': 'h264', 'PROTECTED_VIDEO_KBPS': '2500',
    }
    # Operator quality/relay overrides survive updates; generated credentials and
    # roots remain managed. No manual settings are needed for the default route.
    override = config_root / 'overrides.json'
    if override.exists():
        allowed = {'PROTECTED_TURN_URI', 'PROTECTED_VIDEO_QUALITY', 'PROTECTED_VIDEO_CODEC', 'PROTECTED_VIDEO_KBPS'}
        worker.update({key: value for key, value in json.loads(override.read_text()).items() if key in allowed})
    parsed_turn = urlsplit(worker['PROTECTED_TURN_URI'])
    state['managed_turn'] = parsed_turn.hostname == relay
    state['turn_host'] = parsed_turn.hostname
    state['turn_port'] = parsed_turn.port or (5349 if parsed_turn.scheme == 'turns' else 3478)
    atomic_write(state_path, json.dumps(state, indent=2) + '\n')
    atomic_write(config_root / 'worker.env', ''.join(key + '=' + str(value) + '\n' for key, value in worker.items()))
    api = {'PROTECTED_WORKER_URL': 'unix:///run/osg-protected/control.sock',
           'PROTECTED_WORKER_TOKEN': state['token'], 'PROTECTED_ADMIN_ONLY': '1',
           'DEVELOPER_SHOWCASE_ENABLED': '0', 'VITE_DEVELOPER_SHOWCASE_ENABLED': '0'}
    for path in (app_dir / '.env', app_dir / 'backend/.env'):
        update_env(path, api)
        if hasattr(os, 'chown'):
            os.chown(path, path.stat().st_uid or app_dir.stat().st_uid, int(api_gid))
        os.chmod(path, 0o640)
    atomic_write(config_root / 'turnserver.conf', '\n'.join([
        'listening-port=3478', 'listening-ip=' + relay, 'relay-ip=' + relay,
        'external-ip=' + public_ip + '/' + relay, 'min-port=49160', 'max-port=49179',
        'realm=osg-protected', 'lt-cred-mech', 'user=osg:' + state['turn_password'],
        'no-cli', 'no-tls', 'no-dtls', 'no-multicast-peers', 'no-tcp-relay', 'no-ipv6', 'userdb=/tmp/turndb',
        'pidfile=/tmp/turnserver.pid', 'relay-threads=1',
        'denied-peer-ip=0.0.0.0-0.255.255.255', 'denied-peer-ip=10.0.0.0-10.255.255.255',
        'denied-peer-ip=127.0.0.0-127.255.255.255', 'denied-peer-ip=169.254.0.0-169.254.255.255',
        'denied-peer-ip=172.16.0.0-172.31.255.255', 'denied-peer-ip=192.168.0.0-192.168.255.255',
        'denied-peer-ip=224.0.0.0-255.255.255.255', 'no-stdout-log', 'log-file=/dev/null',
    ]) + '\n')
    if hasattr(os, 'chown'):
        os.chown(config_root / 'turnserver.conf', 0, 65532)
    os.chmod(config_root / 'turnserver.conf', 0o440)
    return state


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-dir', required=True)
    parser.add_argument('--public-ip', required=True)
    parser.add_argument('--api-gid', type=int, required=True)
    args = parser.parse_args()
    configure('/etc/osg-protected', '/var/lib/osg-protected', args.app_dir, args.public_ip, args.api_gid)
