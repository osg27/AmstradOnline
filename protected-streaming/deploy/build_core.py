"""Build only code-reviewed, pinned sources; no game storage is mounted here."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def build(system, catalog, cache, output):
    entry = catalog[system]
    if not entry.get('automatic_install') or not (entry['license'].startswith(('GPL', 'MIT', 'BSD')) or entry.get('admin_test_only')):
        raise ValueError('Core license does not permit automatic installation')
    repository, commit = entry['repository'], entry['commit']
    if not repository.startswith('https://github.com/') or len(commit) != 40 or any(c not in '0123456789abcdef' for c in commit):
        raise ValueError('Unpinned or unapproved core source')
    source = Path(cache) / entry['core'] / commit
    source.mkdir(parents=True, exist_ok=True)
    def run(args):
        subprocess.run(args, cwd=source, check=True, timeout=5400)
    if not (source / '.git').is_dir():
        run(['git', 'init'])
        run(['git', 'remote', 'add', 'origin', repository])
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=source, capture_output=True, text=True)
    if head.stdout.strip() != commit:
        run(['git', '-c', 'protocol.file.allow=never', 'fetch', '--depth', '1', 'origin', commit])
        run(['git', 'checkout', '--detach', commit])
        run(['git', '-c', 'protocol.file.allow=never', 'submodule', 'update', '--init', '--recursive', '--depth', '1'])
    destination = Path(output) / (entry['core'] + '_libretro.so')
    stamp = Path(output) / (entry['core'] + '.build.json')
    if destination.is_file() and stamp.is_file():
        prior = json.loads(stamp.read_text())
        if prior.get('commit') == commit and prior.get('sha256') == hashlib.sha256(destination.read_bytes()).hexdigest():
            return
    command = ['make', '-C', str(source / entry['subdir']), '-f', entry['makefile'], '-j2', *entry['args']]
    # Avoid -march=native so an image/core can move to another x86-64 VPS.
    subprocess.run(command, check=True, timeout=5400)
    products = list(source.rglob(entry['core'] + '_libretro.so'))
    if not products:
        products = list(source.rglob('*_libretro.so'))
    if len(products) != 1:
        raise ValueError('Unexpected native build products')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.new')
    shutil.copyfile(products[0], temporary)
    os.chmod(temporary, 0o444)
    temporary.replace(destination)
    evidence = {'commit': commit, 'sha256': hashlib.sha256(destination.read_bytes()).hexdigest(),
                'repository': repository, 'license': entry['license']}
    stamp.write_text(json.dumps(evidence, indent=2) + '\n')
    # Keep source and upstream license files alongside the build cache so GPL
    # source/notice obligations are not discarded when installing binaries.
    notice = Path(output) / (entry['core'] + '.source.txt')
    notice.write_text(repository + '\ncommit=' + commit + '\nsource-cache=' + str(source) + '\n')


if __name__ == '__main__':
    build(sys.argv[1], json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else '/catalog.json').read_text()),
          sys.argv[3] if len(sys.argv) > 3 else '/cache', sys.argv[4] if len(sys.argv) > 4 else '/output')
