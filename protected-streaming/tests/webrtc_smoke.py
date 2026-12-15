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
root = Path('/runtime')
root.mkdir(exist_ok=True)
(root / 'frames').write_bytes(bytes(64 + 1024 * 1024 * 4 + 262144 * 2))
(root / 'lease').write_text(str(time.monotonic() + 45))
os.mkfifo(root / 'input')
Path('/test/game.test').write_bytes(b'PAL!' if os.environ.get('OSG_TEST_HZ') == '50' else b'TEST')
processes = []
pipeline = None
try:
    address = socket.gethostbyname(socket.gethostname())
    turn = subprocess.Popen(['turnserver', '-n', '--no-cli', '--no-tls', '--no-dtls',
        '--lt-cred-mech', '--realm=osg.test', '--user=test:password', '--listening-ip=' + address,
        '--relay-ip=' + address, '--listening-port=3478', '--min-port=49160', '--max-port=49180',
        '--allow-loopback-peers', '--no-multicast-peers', '--log-file=stdout'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    processes.append(turn)
    runner = subprocess.Popen(['/test/osg-runner', '/test/osg_test_libretro.so', '/test/game.test',
                                '/runtime/frames', '/runtime/input'])
    processes.append(runner)
    time.sleep(.5)
    media = subprocess.Popen(['python3', '-m', 'worker.media'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             env={**os.environ, 'TURN_URI': f'turn://test:password@{address}:3478',
                                  'VIDEO_CODEC': os.environ.get('VIDEO_CODEC', 'h264')})
    processes.append(media)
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
    media.stdin.write(json.dumps({'type': 'offer', 'sdp': sdp}).encode() + b'\n')
    media.stdin.flush()
    assert select.select([media.stdout], [], [], 20)[0], 'server SDP timeout'
    answer = json.loads(media.stdout.readline())
    assert answer.get('type') == 'answer', answer
    _, parsed = GstSdp.SDPMessage.new()
    GstSdp.sdp_message_parse_buffer(answer['sdp'].encode(), parsed)
    promise = Gst.Promise.new()
    rtc.emit('set-remote-description', GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, parsed), promise)
    promise.wait()
    deadline = time.monotonic() + 12
    while (decoded['video'] < 10 or decoded['audio'] < 10) and time.monotonic() < deadline:
        assert media.poll() is None, 'media worker exited'
        assert runner.poll() is None, 'runner exited'
        time.sleep(.02)
    assert decoded['video'] >= 10 and decoded['audio'] >= 10, decoded
    controls.emit('send-string', json.dumps({'type': 'pad', 'port': 0, 'buttons': 256, 'axis': 0, 'value': 0}))
    time.sleep(.1)
    with (root / 'frames').open('rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        assert struct.unpack_from('<I', mapping, 64 + 4000)[0] == 0x00ff00, 'WebRTC controller input did not reach core'
    print('PASS native -> TURN/WebRTC -> decoded video/audio and WebRTC input:', decoded, flush=True)
    (root / 'lease').write_text(str(time.monotonic() - 1))
    runner.wait(timeout=2)
    media.wait(timeout=2)
    print('PASS supervisor-loss lease terminates native and media processes', flush=True)
finally:
    if pipeline:
        pipeline.set_state(Gst.State.NULL)
    for process in reversed(processes):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
