"""Linux synthetic core integration; no commercial content/firmware."""
import mmap
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time

runner, core = sys.argv[1:]
with tempfile.TemporaryDirectory() as name:
    root = Path(name)
    # Native runner has fixed policy paths; test in an isolated build container.
    Path('/runtime').mkdir(exist_ok=True)
    lease = Path('/runtime/lease')
    lease.write_text(str(time.monotonic() + 8))
    frames = root / 'frames'
    with frames.open('wb') as handle:
        handle.truncate(64 + 1024 * 1024 * 4 + 262144 * 2)
    os.mkfifo(root / 'input')
    fps = int(os.environ.get('OSG_TEST_HZ', '60'))
    (root / 'game.test').write_bytes(b'PAL!' if fps == 50 else b'TEST')
    process = subprocess.Popen([runner, core, str(root / 'game.test'), str(frames), str(root / 'input')])
    try:
        with frames.open('rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
            end = time.monotonic() + 5
            while not struct.unpack_from('<I', mapping, 36)[0] and time.monotonic() < end:
                assert process.poll() is None, 'runner exited before producing frames'
                time.sleep(.01)
            header = struct.unpack_from('<16I', mapping)
            assert header[:2] == (0x4f534731, 1)
            assert header[3:7] == (320, 240, fps * 1000, 48000), header
            assert header[7] > 0 and header[8] > 0
            input_fd = os.open(root / 'input', os.O_WRONLY | os.O_NONBLOCK)
            os.write(input_fd, struct.pack('<IIII', 1, 0, 1 << 8, 0))
            time.sleep(.1)
            assert struct.unpack_from('<I', mapping, 64 + 4000)[0] == 0x00ff00, 'pad input did not reach core'
            os.close(input_fd)
            lease.write_text(str(time.monotonic() - 1))
            process.wait(timeout=2)
            assert process.returncode == 0
            assert struct.unpack_from('<I', mapping, 36)[0] == 0
        print(f'PASS native frames, PCM, {fps}Hz, pad input, lease expiry and graceful teardown')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    # Watchdog must work while retro_run itself never returns.
    lease.write_text(str(time.monotonic() + .5))
    (root / 'game.test').write_bytes(b'HANG')
    process = subprocess.Popen([runner, core, str(root / 'game.test'), str(frames), str(root / 'input')])
    try:
        process.wait(timeout=2)
        assert process.returncode == 0
        print('PASS independent watchdog terminates a hung core')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
