"""Candidates are not approvals. Operator manifests must qualify exact builds."""
import hashlib
import json
from pathlib import Path

CORES = {
    'cpc': ('Caprice32', 'cap32', ('dsk', 'cdt', 'sna', 'm3u')),
    'spectrum': ('Fuse', 'fuse', ('tap', 'tzx', 'z80', 'sna', 'szx')),
    'c64': ('VICE', 'vice_x64', ('d64', 't64', 'tap', 'prg', 'crt')),
    'msx': ('blueMSX', 'bluemsx', ('rom', 'mx1', 'mx2', 'dsk', 'cas', 'm3u')),
    'atari8': ('Atari800', 'atari800', ('atr', 'xfd', 'atx', 'xex', 'car', 'cas')),
    'atarist': ('Hatari', 'hatari', ('st', 'msa', 'stx', 'ipf')),
    'amiga': ('PUAE', 'puae', ('adf', 'adz', 'dms', 'hdf', 'lha', 'slave', 'cue', 'chd', 'iso', 'm3u')),
    'x68000': ('PX68k', 'px68k', ('dim', 'img', 'd88', 'hdm', '2hd', 'xdf', 'hdf', 'm3u')),
    'mastersystem': ('Genesis Plus GX', 'genesis_plus_gx', ('sms',)),
    'megadrive': ('Genesis Plus GX', 'genesis_plus_gx', ('bin', 'gen', 'md', 'smd')),
    'nes': ('FCEUmm', 'fceumm', ('nes',)),
    'snes': ('Snes9x', 'snes9x', ('sfc', 'smc')),
    'pcengine': ('Beetle PCE Fast', 'mednafen_pce_fast', ('pce', 'sgx')),
    'playstation': ('PCSX ReARMed', 'pcsx_rearmed', ('cue', 'chd', 'pbp', 'iso', 'm3u')),
    'saturn': ('Beetle Saturn', 'mednafen_saturn', ('cue', 'chd', 'm3u')),
    'arcade': ('MAME 2003 Plus', 'mame2003_plus', ('zip',)),
}
ALIASES = {'cpc_party': 'cpc', 'amiga_aga': 'amiga', 'amiga_link': 'amiga',
           'atarist_link': 'atarist', 'saturn_beetle': 'saturn'}
GATES = ('compatibility_tested', 'security_tested', 'commercial_use_approved', 'bios_use_approved')


def approved_build(system, manifest, core_root, allow_admin_test=False):
    """Fail closed on absent attestations, unsupported interfaces or changed files."""
    if system not in CORES or system in ALIASES:
        raise ValueError('Unsupported protected system')
    entry = manifest.get(system, {})
    gates = [gate for gate in GATES if not (gate == 'commercial_use_approved' and allow_admin_test and entry.get('admin_test_only') is True)]
    if not all(entry.get(gate) is True for gate in gates):
        raise ValueError('Core compatibility, security and licensing approval required')
    # Native link modes need a separate implementation and qualification.
    if not entry.get('evidence') or not entry.get('reviewer'):
        raise ValueError('Qualification evidence and reviewer required')
    name = entry.get('library', '')
    if not name or Path(name).name != name or not name.endswith('_libretro.so'):
        raise ValueError('Invalid approved library')
    root = Path(core_root).resolve(strict=True)
    if (root / name).is_symlink():
        raise ValueError('Core symlinks are not permitted')
    path = (root / name).resolve(strict=True)
    if path.parent != root or path.is_symlink() or not path.is_file():
        raise ValueError('Invalid core location')
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry.get('sha256'):
        raise ValueError('Core fingerprint mismatch')
    options = entry.get('options', {})
    if not isinstance(options, dict) or len(options) > 256:
        raise ValueError('Invalid core options')
    if any(not isinstance(k, str) or not isinstance(v, str) or len(k) > 127 or len(v) > 255
           or any(c in k + v for c in '\n\r\0\t=') for k, v in options.items()):
        raise ValueError('Invalid core option')
    return {**entry, 'path': str(path), 'options': options}


def load_manifest(path):
    if not path or not Path(path).is_file():
        return {}
    return json.loads(Path(path).read_text())
