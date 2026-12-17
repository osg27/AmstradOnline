"""Private ZIP packaging for developer uploads. Never used by the normal game library."""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

MAX_UPLOAD = 128 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_FILES = 4096
KEY = re.compile(r'^[a-f0-9]{32}$')


def private_root(path):
    root = Path(path).resolve()
    # Absolute deployment-owned roots only; not repository/public/API storage.
    if not Path(path).is_absolute() or any(p.lower() in {
        'public', 'dist', 'library_media', 'tournaments', 'link-games', '.git',
    } for p in root.parts):
        raise ValueError('A dedicated private storage root is required')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    return root


def safe_relative(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name or '\0' in name:
        raise ValueError('Unsafe archive path')
    parts = name.rstrip('/').split('/')
    if name.startswith('/') or any(p in ('', '.', '..') for p in parts):
        raise ValueError('Unsafe archive path')
    if len(name) > 512 or len(parts) > 20:
        raise ValueError('Archive path is too long')
    if any(p.lower().startswith('.osg-') for p in parts):
        raise ValueError('Reserved archive path')
    return PurePosixPath(*parts).as_posix()


def package_zip(source, root_path, entrypoint, extensions):
    """Never extractall: enforce bounded regular files and relative dependencies."""
    root = private_root(root_path)
    key = uuid.uuid4().hex
    temporary = root / ('.upload-' + key)
    destination = root / key
    temporary.mkdir(mode=0o700)
    try:
        source.seek(0, 2)
        if source.tell() > MAX_UPLOAD:
            raise ValueError('Upload exceeds 128 MiB')
        source.seek(0)
        entrypoint = safe_relative(entrypoint) if entrypoint else ''
        with zipfile.ZipFile(source) as archive:
            members = archive.infolist()
            if not members or len(members) > MAX_FILES:
                raise ValueError('Invalid archive file count')
            total = 0
            seen = set()
            for info in members:
                name = safe_relative(info.filename)
                if Path(name).suffix.lower() in ('.so', '.dll', '.dylib'):
                    raise ValueError('Executable emulator libraries cannot be uploaded')
                mode = info.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
                    raise ValueError('Links, special files and encrypted ZIPs are forbidden')
                if name.casefold() in seen:
                    raise ValueError('Duplicate archive path')
                seen.add(name.casefold())
                total += info.file_size
                if total > MAX_EXPANDED or info.file_size > MAX_EXPANDED or info.file_size > max(1, info.compress_size) * 200:
                    raise ValueError('Archive expansion limit exceeded')
                path = temporary / name
                if info.is_dir():
                    path.mkdir(parents=True, exist_ok=True, mode=0o700)
                    continue
                # Content can contain native-looking bytes as ROMs. Cores are
                # always chosen from operator-owned storage, never from here.
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.open(info) as incoming, path.open('xb') as outgoing:
                    copied = 0
                    while chunk := incoming.read(65536):
                        copied += len(chunk)
                        if copied > info.file_size:
                            raise ValueError('Invalid expanded size')
                        outgoing.write(chunk)
                os.chmod(path, 0o600)
        if not entrypoint:
            candidates = [p.relative_to(temporary).as_posix() for p in temporary.rglob('*')
                          if p.is_file() and p.suffix.lower().lstrip('.') in extensions]
            # Prefer launch descriptors/loaders to their supporting game data.
            for extension in ('.m3u', '.slave', '.cue', '.chd', '.lha', '.hdf'):
                preferred = [name for name in candidates if name.lower().endswith(extension)]
                if preferred:
                    candidates = preferred
                    break
            disk_types = {'.adf', '.adz', '.dsk', '.dim', '.img', '.d88', '.hdm', '.xdf', '.hdf', '.chd', '.cue', '.iso'}
            if len(candidates) > 1 and 'm3u' in extensions and all(Path(name).suffix.lower() in disk_types for name in candidates):
                (temporary / '.osg-disks.m3u').write_text('\n'.join(sorted(candidates)) + '\n')
                entrypoint = '.osg-disks.m3u'
            elif len(candidates) == 1:
                entrypoint = candidates[0]
            else:
                raise ValueError('Could not identify the game file in this archive; check the selected system')
        content = temporary / entrypoint
        if not content.is_file() or content.suffix.lower().lstrip('.') not in extensions:
            raise ValueError('This file type is not supported by the selected system')
        # Validate all playlist/track dependencies. No host/absolute references.
        for path in temporary.rglob('*'):
            if path.suffix.lower() not in ('.cue', '.m3u'):
                continue
            if path.stat().st_size > 65536:
                raise ValueError('Oversized media descriptor')
            lines = path.read_text(encoding='utf-8-sig').splitlines()
            references = ([m.group(1) or m.group(2) for line in lines
                           if (m := re.match(r'\s*FILE\s+(?:"([^"]+)"|(\S+))', line, re.I))]
                          if path.suffix.lower() == '.cue' else
                          [line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#')])
            for ref in references:
                dependency = path.parent / safe_relative(ref)
                if not dependency.is_file():
                    raise ValueError('Missing media dependency')
        digest = hashlib.sha256()
        for path in sorted(temporary.rglob('*')):
            if path.is_file():
                digest.update(path.relative_to(temporary).as_posix().encode() + b'\0')
                with path.open('rb') as handle:
                    for chunk in iter(lambda: handle.read(65536), b''):
                        digest.update(chunk)
        (temporary / '.osg-manifest.json').write_text(json.dumps({'entrypoint': entrypoint, 'sha256': digest.hexdigest()}))
        for path in temporary.rglob('*'):
            os.chmod(path, 0o555 if path.is_dir() else 0o444)
        os.chmod(temporary, 0o555)
        temporary.rename(destination)
        return {'key': key, 'sha256': digest.hexdigest(), 'bytes': total, 'entrypoint': entrypoint}
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def asset_path(root_path, key):
    if not KEY.fullmatch(key):
        raise ValueError('Invalid content key')
    root = private_root(root_path)
    if (root / key).is_symlink():
        raise ValueError('Invalid private asset')
    path = (root / key).resolve(strict=True)
    if path.parent != root or not path.is_dir():
        raise ValueError('Invalid private asset')
    return path


def store_upload(source, filename, root_path, entrypoint, extensions, nested_zip=None):
    """Package an upload into private storage. Bare files are wrapped so the
    launch file is known without asking developers for entry-point paths."""
    root = private_root(root_path)
    if shutil.disk_usage(root).free < 2 * 1024**3:
        raise ValueError('Private storage is full')
    name = filename.replace('\\', '/').split('/')[-1] or 'game.zip'
    source.seek(0)
    if nested_zip or not zipfile.is_zipfile(source):
        source.seek(0)
        safe_relative(name)
        if nested_zip and not name.lower().endswith('.zip'):
            raise ValueError('Invalid archive name')
        with tempfile.TemporaryFile(dir=root) as wrapper:
            with zipfile.ZipFile(wrapper, 'w') as package:
                with package.open(name, 'w', force_zip64=True) as target:
                    shutil.copyfileobj(source, target, 65536)
            wrapper.seek(0)
            return package_zip(wrapper, root, name, extensions if not nested_zip else ('zip',))
    source.seek(0)
    return package_zip(source, root, entrypoint, extensions)


def delete_asset(root_path, key):
    """Remove a just-created asset (read-only tree) after a failed DB commit."""
    path = asset_path(root_path, key)
    def writable(function, target, _info):
        os.chmod(target, 0o700)
        function(target)
    for item in [path, *path.rglob('*')]:
        os.chmod(item, 0o700)
    shutil.rmtree(path, onerror=writable)
