"""Private control plane client. This credential is never returned to players."""
import json
import os
import urllib.error
import urllib.request
import http.client
import socket
from urllib.parse import urlsplit
from fastapi import HTTPException
from app.core.config import settings


def enabled():
    value = os.getenv('DEVELOPER_SHOWCASE_ENABLED')
    return value == '1' if value is not None else settings.DEVELOPER_SHOWCASE_ENABLED


def admin_only():
    value = os.getenv('PROTECTED_ADMIN_ONLY')
    return value != '0' if value is not None else settings.PROTECTED_ADMIN_ONLY


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=45):
        super().__init__('osg-worker', timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class UnixHandler(urllib.request.HTTPHandler):
    def __init__(self, path):
        super().__init__()
        self.path = path

    def http_open(self, request):
        return self.do_open(lambda _host, timeout=45, **_kwargs: UnixConnection(self.path, timeout), request)


def call(method, path, payload=None, raw=None, headers=None):
    base = os.getenv('PROTECTED_WORKER_URL', settings.PROTECTED_WORKER_URL).rstrip('/')
    secret = os.getenv('PROTECTED_WORKER_TOKEN', settings.PROTECTED_WORKER_TOKEN.get_secret_value())
    url = urlsplit(base)
    unix = url.scheme == 'unix' and not url.netloc and url.path.startswith('/')
    # Plain HTTP is permitted only on loopback, e.g. an SSH tunnel or local daemon.
    if (len(secret) < 32 or url.username or url.password or url.query or url.fragment
        or not (unix or url.scheme == 'https' or (url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1')))):
        raise HTTPException(503, 'Protected worker is not securely configured')
    data = raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(('http://osg-worker' if unix else base) + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + secret,
        'Content-Type': 'application/octet-stream' if raw is not None else 'application/json',
        **(headers or {}),
    })
    # Never follow redirects carrying internal credentials/content.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        handlers = [NoRedirect, urllib.request.ProxyHandler({})]
        if unix:
            handlers.append(UnixHandler(url.path))
        with urllib.request.build_opener(*handlers).open(request, timeout=45) as response:
            body = response.read(262145)
            if len(body) > 262144:
                raise HTTPException(502, 'Invalid worker response')
            return json.loads(body)
    except urllib.error.HTTPError as error:
        status = error.code if error.code in (404, 409, 410, 422, 429, 503) else 502
        detail = ''
        try:
            value = json.loads(error.read(4096)).get('detail')
            detail = value[:200] if isinstance(value, str) else ''
        except Exception:
            pass
        if detail and status in (422, 503):
            # Worker messages are authored sentences with no paths or secrets.
            raise HTTPException(status, detail) from None
        # Never relay worker logs, filesystem paths, or traceback text.
        raise HTTPException(status, {409: 'Protected player is busy', 410: 'Protected session ended',
                                     422: 'Game package or core configuration is invalid',
                                     503: 'Protected core is not qualified or worker unavailable'}.get(status, 'Protected worker request failed')) from None
    except (OSError, ValueError):
        raise HTTPException(503, 'Protected worker unavailable') from None
