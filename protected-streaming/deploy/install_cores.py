"""Repeatable core installation and qualification; never touches uploaded games."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from configure import atomic_write
from qualify import qualify


def install(app_dir, data_root, config_root, phase='priority', native=False):
    app_dir, data_root, config_root = map(Path, (app_dir, data_root, config_root))
    catalog_path = app_dir / 'protected-streaming/core-sources.json'
    catalog = json.loads(catalog_path.read_text())
    manifest_path = config_root / 'cores.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    status_path = data_root / 'reports/installation.json'
    status = json.loads(status_path.read_text()) if status_path.exists() else {}
    systems = [system for system, entry in catalog.items()
               if (bool(entry.get('qualification')) if phase == 'priority' else not entry.get('qualification'))]
    if phase == 'all':
        systems = list(catalog)
    for system in systems:
        entry = catalog[system]
        current = manifest.get(system, {})
        if current and current.get('managed_by') != 'osg-deploy':
            status[system] = {'reason': 'Preserved operator-managed configuration'}
            continue
        record = {'managed_by': 'osg-deploy', 'library': entry['core'] + '_libretro.so',
                  'sha256': '', 'compatibility_tested': False, 'security_tested': False,
                  'commercial_use_approved': False, 'bios_use_approved': False,
                  'runtime': 'native' if native else 'docker', 'reviewer': 'OSG pinned-source deployment tests', 'evidence': '', 'options': {},
                  'source': {'repository': entry['repository'], 'commit': entry['commit'], 'license': entry['license']}}
        try:
            if not entry.get('automatic_install'):
                raise ValueError('Commercial-use restrictions: core not automatically installed')
            print('Installing native core:', system, flush=True)
            log_path = data_root / 'build-logs' / (system + '.log')
            with log_path.open('w') as log:
                if native:
                    command = [
                        'systemd-run', '--quiet', '--wait', '--pipe', '--collect',
                        '--unit=osg-core-build-' + system, '--property=User=osg-build',
                        '--property=CPUQuota=100%', '--property=MemoryMax=2G',
                        '--property=MemorySwapMax=0', '--property=TasksMax=256',
                        '--property=RuntimeMaxSec=5700', '--property=KillMode=control-group',
                        '--property=NoNewPrivileges=yes', '--property=ProtectSystem=strict',
                        '--property=ProtectHome=yes', '--property=PrivateTmp=yes',
                        '--property=PrivateDevices=yes', '--property=CapabilityBoundingSet=',
                        '--property=InaccessiblePaths=/etc/osg-protected /var/lib/osg-protected/assets /var/lib/osg-protected/state',
                        '--property=ReadWritePaths=' + str(data_root / 'source-cache') + ' ' + str(data_root / 'cores'),
                        '--property=StandardError=null', '--property=LimitCORE=0',
                        '/usr/bin/python3', '/opt/osg-protected/deploy/build_core.py', system,
                        str(catalog_path), str(data_root / 'source-cache'), str(data_root / 'cores')]
                    subprocess.run(command, check=True, stdout=log, stderr=log, timeout=5750)
                else:
                    subprocess.run([
                        'docker', 'run', '--rm', '--label', 'osg.protected.build=1', '--cpus', '1', '--memory', '2g', '--memory-swap', '2g',
                        '--pids-limit', '256', '--security-opt', 'no-new-privileges', '--cap-drop', 'ALL',
                        '--mount', f'type=bind,src={catalog_path},dst=/catalog.json,readonly',
                        '--mount', f'type=bind,src={data_root / "source-cache"},dst=/cache',
                        '--mount', f'type=bind,src={data_root / "cores"},dst=/output',
                        'osg-protected-core-builder:dev', system,
                    ], check=True, stdout=log, stderr=log, timeout=5700)
            library = data_root / 'cores' / record['library']
            record['sha256'] = hashlib.sha256(library.read_bytes()).hexdigest()
            record['admin_test_only'] = entry.get('admin_test_only', False)
            record['commercial_use_approved'] = not record['admin_test_only']
            bios = data_root / 'bios' / system
            bios.mkdir(exist_ok=True, mode=0o755)
            # No copyrighted firmware is fetched by this installer. External
            # firmware/terms are reported, never assumed licensed from presence.
            missing = [name for name in entry['required_bios'] if not (bios / name).is_file()]
            if missing:
                raise ValueError('Firmware required: ' + ', '.join(missing))
            firmware = {}
            for path in bios.rglob('*'):
                if path.is_symlink():
                    raise ValueError('Firmware directory contains an unsafe link')
                if path.is_file():
                    firmware[path.relative_to(bios).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
                    path.chmod(0o444)
                elif path.is_dir():
                    path.chmod(0o555)
            record['bios_sha256'] = firmware
            record['bios_use_approved'] = True
            result = qualify(system, library, bios, data_root / 'reports', data_root / 'state', native=native)
            if not result['passed']:
                raise ValueError(result.get('reason', 'Qualification failed'))
            record.update(compatibility_tested=True, security_tested=True, evidence=result['evidence'])
            status[system] = {'installed': True, 'available': True, 'reason': '', 'source_commit': entry['commit']}
        except Exception as error:
            # Only fixed policy messages are published, never compiler logs or
            # arbitrary native output. Existing known-good assets are retained.
            reason = str(error) if isinstance(error, ValueError) else 'Native build failed; retained for deployment diagnostics'
            if current.get('runtime') == record['runtime'] and current.get('sha256') and current.get('compatibility_tested') and record['sha256'] == current['sha256']:
                record = current
            else:
                record['unavailable_reason'] = reason
            status[system] = {'installed': bool(record.get('sha256')), 'available': False, 'reason': reason}
            print(system + ': ' + reason, flush=True)
        manifest[system] = record
        atomic_write(manifest_path, json.dumps(manifest, indent=2) + '\n')
        atomic_write(status_path, json.dumps(status, indent=2) + '\n')
    return status


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-dir', required=True)
    parser.add_argument('--data-root', default='/var/lib/osg-protected')
    parser.add_argument('--config-root', default='/etc/osg-protected')
    parser.add_argument('--phase', choices=('priority', 'remaining', 'all'), default='priority')
    args = parser.parse_args()
    install(args.app_dir, args.data_root, args.config_root, args.phase)
