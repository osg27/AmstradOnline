"""Internal service. Bind loopback/private TLS; never proxy this API publicly."""
from contextlib import asynccontextmanager
import hmac
import io
import os
import shutil
import tempfile
import threading
import time
import zipfile
from urllib.parse import unquote
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from app.protected.registry import CORES, load_manifest
from app.protected.storage import MAX_UPLOAD, package_zip, asset_path, private_root
from worker.supervisor import Supervisor

supervisor = None
upload_lock = threading.Lock()
readiness_lock = threading.Lock()
readiness_cache = (0, [])


@asynccontextmanager
async def lifespan(_app):
    global supervisor
    if os.environ.get('PROTECTED_RUNTIME') == 'native':
        from worker.native import NativeSupervisor
        supervisor = NativeSupervisor()
    else:
        supervisor = Supervisor()
    yield
    supervisor.shutdown()


def authenticate(authorization: str = Header(default='')):
    secret = os.environ.get('PROTECTED_WORKER_TOKEN', '')
    if len(secret) < 32 or not hmac.compare_digest(authorization, 'Bearer ' + secret):
        raise HTTPException(403, 'Forbidden')


app = FastAPI(lifespan=lifespan, dependencies=[Depends(authenticate)], docs_url=None, redoc_url=None, openapi_url=None)


class Start(BaseModel):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    system: str
    asset_key: str = Field(pattern=r'^[a-f0-9]{32}$')
    asset_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    demo_seconds: int | None = Field(default=300, ge=10, le=86400)
    admin_test: bool = False
    preview: bool = False


class Offer(BaseModel):
    type: str = Field(pattern='^offer$')
    sdp: str = Field(min_length=1, max_length=65536)


@app.get('/cores')
def cores():
    global readiness_cache
    # Browsing the public shelf must not repeatedly hash every installed core.
    # Start still verifies the exact build and BIOS afresh on every session.
    with readiness_lock:
        if time.monotonic() < readiness_cache[0]:
            return {'cores': readiness_cache[1]}
        result = []
        manifest = load_manifest(os.environ.get('PROTECTED_CORE_MANIFEST', '/etc/osg-protected/cores.json'))
        for system, spec in CORES.items():
            try:
                supervisor.qualification(system, admin_test=True)
                available = True
            except Exception:
                available = False
            result.append({'system': system, 'name': spec[0], 'available': available,
                           'reason': '' if available else manifest.get(system, {}).get('unavailable_reason', 'Installing or testing')})
        readiness_cache = (time.monotonic() + 30, result)
        return {'cores': result}


@app.post('/assets')
async def upload(request: Request, x_game_system: str = Header(), x_game_entrypoint: str = Header(default=''),
                 x_game_filename: str = Header(default='game.zip')):
    if x_game_system not in CORES:
        raise HTTPException(422, 'Unsupported system')
    if not upload_lock.acquire(blocking=False):
        raise HTTPException(429, 'An upload is already in progress')
    try:
        root = private_root(os.environ['PROTECTED_ASSET_ROOT'])
        used = sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
        quota = int(os.environ.get('PROTECTED_STORAGE_QUOTA_BYTES', str(160 * 1024**3)))
        if used + 512 * 1024**2 > quota or shutil.disk_usage(root).free < 2 * 1024**3:
            raise HTTPException(507, 'Private storage quota exceeded')
        with tempfile.TemporaryFile(dir=root) as incoming:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, 'Upload exceeds limit')
                incoming.write(chunk)
            incoming.seek(0)
            name = unquote(x_game_filename)
            # Developers may upload the bare game file; wrap it so the launch
            # file is known without asking for entry-point paths.
            if x_game_system != 'arcade' and not zipfile.is_zipfile(incoming):
                incoming.seek(0)
                from app.protected.storage import safe_relative
                safe_relative(name)
                if '/' in name:
                    raise ValueError('Invalid file name')
                with tempfile.TemporaryFile(dir=root) as wrapper:
                    with zipfile.ZipFile(wrapper, 'w') as package:
                        with package.open(name, 'w', force_zip64=True) as target:
                            shutil.copyfileobj(incoming, target, 65536)
                    wrapper.seek(0)
                    return await run_in_threadpool(package_zip, wrapper, root, name, CORES[x_game_system][2])
            incoming.seek(0)
            if x_game_system == 'arcade' and not x_game_entrypoint:
                # Arcade cores load the named ROM-set ZIP itself. Wrap it on
                # the server instead of making the uploader create nested ZIPs.
                name = unquote(x_game_filename)
                from app.protected.storage import safe_relative
                safe_relative(name)
                if '/' in name or not name.lower().endswith('.zip'):
                    raise ValueError('Invalid archive name')
                with tempfile.TemporaryFile(dir=root) as wrapper:
                    with zipfile.ZipFile(wrapper, 'w') as package:
                        with package.open(name, 'w') as target:
                            shutil.copyfileobj(incoming, target, 65536)
                    wrapper.seek(0)
                    return await run_in_threadpool(package_zip, wrapper, root, name, ('zip',))
            return await run_in_threadpool(package_zip, incoming, root,
                                           unquote(x_game_entrypoint), CORES[x_game_system][2])
    except HTTPException:
        raise
    except zipfile.BadZipFile:
        raise HTTPException(422, 'That is not a valid ZIP archive') from None
    except ValueError as error:
        # Package errors are fixed, authored sentences (no paths or content).
        raise HTTPException(422, str(error)[:200]) from None
    except Exception:
        raise HTTPException(422, 'Invalid game package') from None
    finally:
        upload_lock.release()


@app.delete('/assets/{key}')
def delete_asset(key: str):
    try:
        path = asset_path(os.environ['PROTECTED_ASSET_ROOT'], key)
        shutil.rmtree(path)
        return {'deleted': True}
    except Exception:
        raise HTTPException(404, 'Asset not found') from None


@app.post('/sessions')
def start(body: Start):
    try:
        return supervisor.start(body.model_dump())
    except BlockingIOError:
        raise HTTPException(409, 'Capacity exhausted') from None
    except ValueError as error:
        raise HTTPException(503, 'Core or isolation is not qualified: ' + str(error)[:120]) from None
    except Exception as error:
        raise HTTPException(503, 'Emulator could not start (' + type(error).__name__ + ')') from None


@app.get('/sessions')
def sessions():
    with supervisor.lock:
        result = []
        for sid in supervisor.active:
            state = supervisor.status(sid)
            # Only safe resource fields cross this admin-only monitoring path.
            try:
                if hasattr(supervisor, 'resources'):
                    state['resources'] = supervisor.resources(sid)
                    result.append(state)
                    continue
                stats = supervisor.docker('stats', '--no-stream', '--format', '{{json .}}',
                                          'osg-run-' + sid, 'osg-media-' + sid)
                state['resources'] = [{key: str(row.get(key, ''))[:80] for key in ('CPUPerc', 'MemUsage', 'PIDs')}
                                      for line in stats.stdout.splitlines() if (row := __import__('json').loads(line))]
            except Exception:
                state['resources'] = []
            result.append(state)
        return {'limit': 1, 'sessions': result}


@app.get('/sessions/{sid}')
def status(sid: str):
    try:
        return supervisor.status(sid)
    except KeyError:
        raise HTTPException(404, 'Session not found') from None


@app.post('/sessions/{sid}/offer')
def offer(sid: str, body: Offer):
    try:
        return supervisor.offer(sid, body.model_dump())
    except KeyError:
        raise HTTPException(410, 'Session ended') from None
    except Exception:
        raise HTTPException(422, 'Negotiation failed') from None


@app.delete('/sessions/{sid}')
def stop(sid: str):
    try:
        return supervisor.stop(sid)
    except KeyError:
        raise HTTPException(404, 'Session not found') from None
