"""Local Docker-host fixture: qualify real pinned cores with original test data."""
import json
from pathlib import Path
import shutil
import sys
sys.path.insert(0, '/deploy')
from qualify import qualify

root = Path('/var/lib/osg-protected-qual-test')
for name in ('cores', 'bios', 'reports', 'runtime'):
    (root / name).mkdir(parents=True, exist_ok=True)
for system, core in (('nes', 'fceumm'), ('cpc', 'cap32')):
    source = Path('/built') / (core + '_libretro.so')
    target = root / 'cores' / source.name
    shutil.copyfile(source, target)
    bios = root / 'bios' / system
    bios.mkdir(exist_ok=True)
    result = qualify(system, target, bios, root / 'reports', root / 'runtime')
    print(json.dumps(result), flush=True)
    assert result['passed'], result
