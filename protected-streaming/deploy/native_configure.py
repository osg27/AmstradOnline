"""Preserve private storage/credentials while selecting native service execution."""
import argparse
import grp
import ipaddress
import json
import os
from pathlib import Path
import pwd
from configure import configure, update_env, atomic_write


def prepare(app_dir, public_ip, api_gid):
    config, data = Path('/etc/osg-protected'), Path('/var/lib/osg-protected')
    state = configure(config, data, Path(app_dir), public_ip, api_gid)
    relay = str(ipaddress.ip_network(state['network_cidr']).network_address + 2)
    # A dedicated native namespace replaces the old container bridge. Its TURN
    # control listener is loopback-only inside that namespace.
    update_env(config / 'worker.env', {
        'PROTECTED_RUNTIME': 'native', 'PROTECTED_IPC_GID': str(grp.getgrnam('osg-stream').gr_gid),
        'PROTECTED_TURN_URI': 'turn://osg:' + state['turn_password'] + '@127.0.0.1:3478',
    })
    state.update(managed_turn=True, turn_host='127.0.0.1', turn_port=3478, runtime='native')
    atomic_write(config / 'managed.json', json.dumps(state, indent=2) + '\n')
    turn = (config / 'turnserver.conf').read_text().replace('listening-ip=' + relay, 'listening-ip=127.0.0.1')
    atomic_write(config / 'turnserver.conf', turn, 0o440)
    os.chown(config / 'turnserver.conf', 0, pwd.getpwnam('osg-relay').pw_gid)
    # The build user can traverse to its source/output directories. Assets,
    # state and configuration remain private, with no web-server access.
    os.chmod(data, 0o711)
    build = pwd.getpwnam('osg-build')
    for directory in ('source-cache', 'cores'):
        root = data / directory
        os.chown(root, build.pw_uid, build.pw_gid)
        os.chmod(root, 0o755)
        for path in root.rglob('*'):
            if not path.is_symlink(): os.chown(path, build.pw_uid, build.pw_gid)
    manifest = config / 'cores.json'
    if manifest.exists():
        values = json.loads(manifest.read_text())
        for entry in values.values():
            if entry.get('runtime') != 'native':
                entry.update(compatibility_tested=False, security_tested=False,
                             unavailable_reason='Native sandbox qualification pending')
        atomic_write(manifest, json.dumps(values, indent=2) + '\n')
    rootfs = Path('/opt/osg-protected/rootfs')
    for name in ('usr', 'etc', 'dev', 'proc', 'sys', 'tmp', 'scratch', 'runtime', 'content', 'bios', 'app'):
        (rootfs / name).mkdir(parents=True, exist_ok=True)
    for name, target in (('bin','usr/bin'),('sbin','usr/sbin'),('lib','usr/lib'),('lib64','usr/lib64')):
        path = rootfs / name
        if not path.exists() and not path.is_symlink(): path.symlink_to(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-dir', required=True)
    parser.add_argument('--public-ip', required=True)
    parser.add_argument('--api-gid', required=True, type=int)
    args = parser.parse_args()
    prepare(args.app_dir, args.public_ip, args.api_gid)
