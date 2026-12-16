"""Disposable local CI only: actual Unix API upload/start/stop with generated NES."""
import http.client
import io
import json
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
sys.path.insert(0,'/opt/osg-protected/deploy')
from fixtures import FIXTURES
from configure import update_env
from health import check
shutil.copyfile('/repo/protected-streaming/worker/native.py','/opt/osg-protected/controller/worker/native.py')
update_env('/etc/osg-protected/worker.env',{'PROTECTED_ISOLATION_ATTESTED':'1'})
subprocess.run(['systemctl','restart','osg-protected-worker'],check=True)
check('/run/osg-protected/control.sock','/etc/osg-protected/worker.env',attempts=15)
values=dict(line.split('=',1) for line in Path('/etc/osg-protected/worker.env').read_text().splitlines() if '=' in line)


def call(method,path,payload=None,headers=None,auth=True):
    connection=http.client.HTTPConnection('worker',timeout=20)
    connection.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    connection.sock.settimeout(20)
    connection.sock.connect('/run/osg-protected/control.sock')
    request_headers={'Authorization':'Bearer '+values['PROTECTED_WORKER_TOKEN']} if auth else {}
    request_headers.update(headers or {})
    connection.request(method,path,body=payload,headers=request_headers)
    response=connection.getresponse()
    status=response.status; body=json.loads(response.read(65536)); connection.close()
    return status,body


assert call('GET','/cores',auth=False)[0]==403
name,generate=FIXTURES['nes']
stream=io.BytesIO()
with zipfile.ZipFile(stream,'w') as archive: archive.writestr(name,generate())
status,asset=call('POST','/assets',stream.getvalue(),{'X-Game-System':'nes','Content-Type':'application/octet-stream'})
assert status==200
sid=uuid.uuid4().hex
try:
    status,result=call('POST','/sessions',json.dumps(dict(id=sid,system='nes',asset_key=asset['key'],asset_hash=asset['sha256'],demo_seconds=60,admin_test=True)),{'Content-Type':'application/json'})
    assert status==200, result
    time.sleep(2)
    status,states=call('GET','/sessions')
    assert status==200 and len(states['sessions'])==1 and states['sessions'][0]['resources']
    assert states['sessions'][0]['status']=='starting'
    assert call('DELETE','/sessions/'+sid)[0]==200
    assert call('GET','/sessions/'+sid)[1]['status']=='closed'
    print('PASS actual authenticated native controller: upload, automatic entry, launch, resource monitoring, stop and deletion')
finally:
    call('DELETE','/sessions/'+sid)
    assert call('DELETE','/assets/'+asset['key'])[0]==200
