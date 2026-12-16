"""Authenticated private control-socket health check; never prints credentials."""
import http.client
import json
from pathlib import Path
import socket
import sys
import time


def check(socket_path, env_path, attempts=30):
    values = dict(line.split('=', 1) for line in Path(env_path).read_text().splitlines() if '=' in line)
    token = values['PROTECTED_WORKER_TOKEN']
    for _ in range(attempts):
        try:
            connection = http.client.HTTPConnection('osg-worker', timeout=3)
            connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.sock.settimeout(3)
            connection.sock.connect(socket_path)
            connection.request('GET', '/cores', headers={'Authorization': 'Bearer ' + token})
            response = connection.getresponse()
            data = json.loads(response.read(65536))
            connection.close()
            assert response.status == 200
            ready = [core['system'] for core in data['cores'] if core['available']]
            if not ready:
                raise RuntimeError('No tested systems available')
            print('Protected worker healthy; ready systems: ' + ', '.join(ready))
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError('Protected worker health failed; see /var/lib/osg-protected/reports and systemctl status osg-protected-worker')


if __name__ == '__main__':
    check(sys.argv[1], sys.argv[2])
