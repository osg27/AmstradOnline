"""Synthetic Linux end-to-end native -> WebRTC -> decoded audio/video test."""
import json
import mmap
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import threading
import time
import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstWebRTC', '1.0')
gi.require_version('GstSdp', '1.0')
from gi.repository import Gst, GstWebRTC, GstSdp, GLib

Gst.init(None)
import hashlib
import shutil
import sys
import uuid
sys.path.insert(0, '/opt/osg-protected/controller')
from worker.native import NativeSupervisor
for line in Path('/etc/osg-protected/worker.env').read_text().splitlines():
    if '=' in line:
        key,value=line.split('=',1); os.environ[key]=value
os.environ['PROTECTED_ISOLATION_ATTESTED']='1'
os.environ['PROTECTED_STATE_ROOT']='/var/lib/osg-protected/e2e-state'
manifest_path=Path('/var/lib/osg-protected/e2e-manifest.json')
os.environ['PROTECTED_CORE_MANIFEST']=str(manifest_path)
core=Path('/var/lib/osg-protected/cores/osg_test_libretro.so')
shutil.copyfile('/opt/osg-protected/build/osg_test_libretro.so',core)
manifest_path.write_text(json.dumps({'nes':dict(library=core.name,sha256=hashlib.sha256(core.read_bytes()).hexdigest(),
    compatibility_tested=True,security_tested=True,commercial_use_approved=True,bios_use_approved=True,
    reviewer='isolated synthetic CI',evidence='synthetic core only',bios_sha256={},runtime='native')}))
key=uuid.uuid4().hex; sid=uuid.uuid4().hex
content=Path('/var/lib/osg-protected/assets')/key
content.mkdir(mode=0o755)
(content/'game.test').write_bytes(b'TEST')
(content/'.osg-manifest.json').write_text(json.dumps({'entrypoint':'game.test','sha256':'c'*64}))
supervisor=NativeSupervisor()
pipeline=None
try:
    supervisor.start(dict(id=sid,system='nes',asset_key=key,asset_hash='c'*64,demo_seconds=60,admin_test=True))
    root=supervisor.active[sid]['runtime']
    media=supervisor.active[sid]['media']
    loop = GLib.MainLoop()
    threading.Thread(target=loop.run, daemon=True).start()
    pipeline = Gst.Pipeline.new('receiver')
    rtc = Gst.ElementFactory.make('webrtcbin', 'client')
    rtc.set_property('bundle-policy', 'max-bundle')
    pipeline.add(rtc)
    decoded = {'video': 0, 'audio': 0}
    sinks = []
    def on_pad(_rtc, pad):
        caps = pad.get_current_caps()
        if not caps:
            return
        kind = caps.get_structure(0).get_string('media')
        if kind not in decoded:
            return
        if kind == 'video':
            codec = caps.get_structure(0).get_string('encoding-name')
            chain = 'rtph264depay ! avdec_h264' if codec == 'H264' else 'rtpvp8depay ! vp8dec'
            description = f'queue ! {chain} ! videoconvert ! video/x-raw,format=RGB ! fakesink name=out signal-handoffs=true sync=false'
        else:
            description = 'queue ! rtpopusdepay ! opusdec ! fakesink name=out signal-handoffs=true sync=false'
        branch = Gst.parse_bin_from_description(description, True)
        sink = branch.get_by_name('out')
        sink.connect('handoff', lambda *_: decoded.__setitem__(kind, decoded[kind] + 1))
        pipeline.add(branch)
        branch.sync_state_with_parent()
        pad.link(branch.get_static_pad('sink'))
        sinks.append(branch)
    rtc.connect('pad-added', on_pad)
    pipeline.set_state(Gst.State.PLAYING)
    controls = rtc.emit('create-data-channel', 'controls', None)
    codec = 'VP8' if os.environ.get('VIDEO_CODEC') == 'vp8' else 'H264'
    for kind, encoding, payload, clock in [('video', codec, 96, 90000), ('audio', 'OPUS', 97, 48000)]:
        caps = Gst.Caps.from_string(f'application/x-rtp,media={kind},encoding-name={encoding},payload={payload},clock-rate={clock}')
        rtc.emit('add-transceiver', GstWebRTC.WebRTCRTPTransceiverDirection.RECVONLY, caps)
    promise = Gst.Promise.new()
    rtc.emit('create-offer', None, promise)
    promise.wait()
    reply = promise.get_reply()
    offer = reply.get_value('offer').copy()
    promise = Gst.Promise.new()
    rtc.emit('set-local-description', offer, promise)
    promise.wait()
    deadline = time.monotonic() + 10
    while rtc.get_property('ice-gathering-state') != GstWebRTC.WebRTCICEGatheringState.COMPLETE:
        assert time.monotonic() < deadline, 'client ICE timeout'
        time.sleep(.01)
    sdp = rtc.get_property('local-description').sdp.as_text()
    answer = supervisor.offer(sid, {'type': 'offer', 'sdp': sdp})
    assert answer.get('type') == 'answer', answer
    _, parsed = GstSdp.SDPMessage.new()
    GstSdp.sdp_message_parse_buffer(answer['sdp'].encode(), parsed)
    promise = Gst.Promise.new()
    rtc.emit('set-remote-description', GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, parsed), promise)
    promise.wait()
    deadline = time.monotonic() + 12
    while (decoded['video'] < 10 or decoded['audio'] < 10) and time.monotonic() < deadline:
        assert media.poll() is None, 'media worker exited'
        assert supervisor.status(sid)['status'] in ('starting', 'running'), 'native session failed'
        time.sleep(.02)
    if decoded['video'] < 10 or decoded['audio'] < 10:
        print('Synthetic peer state:', rtc.get_property('connection-state'), rtc.get_property('ice-connection-state'), supervisor.status(sid), flush=True)
        print('Synthetic server candidates:', [line for line in answer['sdp'].splitlines() if line.startswith('a=candidate:')], flush=True)
        print('Synthetic server media:', [line for line in answer['sdp'].splitlines() if line.startswith(('m=', 'a=inactive', 'a=send', 'a=recv', 'a=setup'))], flush=True)
        print('Synthetic client candidates:', [line for line in sdp.splitlines() if line.startswith('a=candidate:')], flush=True)
    assert decoded['video'] >= 10 and decoded['audio'] >= 10, decoded
    controls.emit('send-string', json.dumps({'type': 'pad', 'port': 0, 'buttons': 256, 'axis': 0, 'value': 0}))
    time.sleep(.1)
    with (root / 'frames').open('rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        assert struct.unpack_from('<I', mapping, 64 + 4000)[0] == 0x00ff00, 'WebRTC controller input did not reach core'
    print('PASS native -> TURN/WebRTC -> decoded video/audio and WebRTC input:', decoded, flush=True)
    supervisor.stop(sid)
    assert supervisor.status(sid)['status'] == 'closed'
    assert not root.exists()
    print('PASS native systemd whole-session cleanup', flush=True)
finally:
    if pipeline: pipeline.set_state(Gst.State.NULL)
    supervisor.shutdown()
    shutil.rmtree(content)
    manifest_path.unlink(missing_ok=True)
    core.unlink(missing_ok=True)
