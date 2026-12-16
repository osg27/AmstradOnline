"""Exercise actual mount, identity, network and write isolation before admission."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
sys.path.insert(0, '/opt/osg-protected/controller')
from worker.native import command


def check():
    root = Path(tempfile.mkdtemp(prefix='native-check-', dir='/var/lib/osg-protected/state'))
    sid = uuid.uuid4().hex
    try:
        (root / 'content').mkdir(); (root / 'content/probe').write_text('private fixture')
        (root / 'bios').mkdir()
        for name in ('frames','lease','options','core'):
            (root / name).write_text('0')
        os.chmod(root / 'frames', 0o666)
        os.mkfifo(root / 'input', 0o666); os.chmod(root / 'input', 0o666)
        # Only the systemd manager needs to traverse the private host directory.
        common = "import os,pathlib,socket; assert os.getuid()!=0; assert not pathlib.Path('/etc/osg-protected').exists(); assert not pathlib.Path('/var/lib/osg-protected').exists(); "
        run_code = common + "assert pathlib.Path('/content/probe').read_text()=='private fixture'; "
        run_code += "\ntry: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\nexcept OSError: pass\nelse: raise AssertionError('Network socket available')\ntry: pathlib.Path('/content/probe').write_text('bad')\nexcept OSError: pass\nelse: raise AssertionError('Content writable')\npathlib.Path('/runtime/frames').write_text('PASS')"
        args = command('run',sid,root,['/usr/bin/python3','-I','-c',run_code],
                       content=root/'content',core=root/'core',bios=root/'bios')
        args.insert(1, '--wait')
        args[args.index('--property=StandardError=null')] = '--property=StandardError=journal'
        subprocess.run(args,check=True,timeout=20)
        assert (root/'frames').read_text() == 'PASS'
        media_code = common + "assert not pathlib.Path('/content/probe').exists(); assert pathlib.Path('/runtime/frames').read_text()=='PASS'; "
        media_code += "\ntry: pathlib.Path('/runtime/frames').write_text('bad')\nexcept OSError: pass\nelse: raise AssertionError('Media can write frames')\nprint('Native media isolation passed')"
        subprocess.run(command('media',sid,root,['/usr/bin/python3','-I','-c',media_code]),check=True,timeout=20)
        rules = subprocess.check_output(['ip','netns','exec','osg-protected','iptables-save'],text=True)
        assert ':OUTPUT DROP' in rules and '--uid-owner' in rules and '127.0.0.1/32' in rules
        print('Native process, content, media and network isolation passed')
    finally:
        for kind in ('run','media'):
            subprocess.run(['systemctl','stop','osg-'+kind+'-'+sid],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        shutil.rmtree(root)


if __name__ == '__main__': check()
