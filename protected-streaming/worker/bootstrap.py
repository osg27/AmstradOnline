"""Read internal media credentials from a pipe, then run the media-only worker."""
import json
import os
import runpy
import sys
config = json.loads(sys.stdin.buffer.readline(8192))
for key in ('TURN_URI', 'VIDEO_KBPS', 'MAX_HEIGHT', 'VIDEO_CODEC'):
    os.environ[key] = str(config[key])
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
sys.path.insert(0, '/app')
runpy.run_module('worker.media', run_name='__main__')
