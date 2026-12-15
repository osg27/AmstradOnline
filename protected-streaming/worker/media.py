"""Media-only container. No game/core/BIOS mounts. JSON stdin/stdout control."""
import json
import mmap
import os
import struct
import sys
import threading
import time
import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstWebRTC', '1.0')
gi.require_version('GstSdp', '1.0')
from gi.repository import Gst, GstWebRTC, GstSdp, GLib
from app.protected.protocol import input_event

VIDEO_BYTES = 1024 * 1024 * 4
AUDIO_SAMPLES = 262144
MAP_SIZE = 64 + VIDEO_BYTES + AUDIO_SAMPLES * 2


class Media:
    def __init__(self):
        Gst.init(None)
        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()
        self.mapping_file = open('/runtime/frames', 'rb')
        self.mapping = mmap.mmap(self.mapping_file.fileno(), MAP_SIZE, access=mmap.ACCESS_READ)
        self.input = os.open('/runtime/input', os.O_WRONLY | os.O_NONBLOCK)
        self.failed = False
        self.connected = False
        self.offered = False
        self.last_message = 0
        self.audio_cursor = 0
        self.video_seq = -1
        self.audio_pts = 0
        self.video_pts = 0
        self.rate = None
        self.geometry = None
        self.audio_anchor = None
        self.last_activity = time.monotonic()
        self.channels = []
        self.window = time.monotonic()
        self.messages = 0
        self.pad_states = {}
        threading.Thread(target=self.watchdog, daemon=True).start()
        bitrate = max(250, min(8000, int(os.environ.get('VIDEO_KBPS', '2500'))))
        # The pilot requires relay-only media. This keeps client-supplied ICE
        # candidates from becoming arbitrary host-network connection targets.
        turn = os.environ['TURN_URI']
        codec = os.environ.get('VIDEO_CODEC', 'h264')
        encoder = (f'x264enc tune=zerolatency speed-preset=ultrafast bitrate={bitrate} bframes=0 key-int-max=60 threads=1 '
                   '! video/x-h264,profile=constrained-baseline ! h264parse ! rtph264pay config-interval=-1 pt=96 '
                   '! application/x-rtp,media=video,encoding-name=H264,payload=96'
                   if codec == 'h264' else
                   f'vp8enc deadline=1 cpu-used=8 target-bitrate={bitrate * 1000} threads=1 keyframe-max-dist=60 '
                   '! rtpvp8pay pt=96 ! application/x-rtp,media=video,encoding-name=VP8,payload=96')
        self.pipeline = Gst.parse_launch(
            'webrtcbin name=rtc bundle-policy=max-bundle ice-transport-policy=relay '
            'appsrc name=video is-live=true format=time block=false max-buffers=2 leaky-type=downstream '
            '! queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream '
            '! videoconvert ! videoscale ! capsfilter name=size '
            f'! {encoder} ! rtc. '
            'appsrc name=audio is-live=true format=time block=false max-buffers=8 leaky-type=downstream '
            '! queue max-size-time=100000000 max-size-bytes=0 max-size-buffers=0 '
            '! audioconvert ! audioresample ! audio/x-raw,rate=48000,channels=2 '
            '! opusenc audio-type=restricted-lowdelay frame-size=10 bitrate=96000 complexity=3 '
            '! rtpopuspay pt=97 ! application/x-rtp,media=audio,encoding-name=OPUS,payload=97 ! rtc.')
        self.rtc = self.pipeline.get_by_name('rtc')
        self.rtc.set_property('turn-server', turn)
        self.rtc.connect('on-data-channel', self.data_channel)
        self.rtc.connect('notify::connection-state', self.connection_changed)
        self.pipeline.get_bus().add_signal_watch()
        self.pipeline.get_bus().connect('message::error', self.error)
        self.pipeline.set_state(Gst.State.PLAYING)
        threading.Thread(target=self.pump, daemon=True).start()

    def error(self, *_):
        # Never relay GStreamer diagnostics/paths/SDP to players or logs.
        self.failed = True

    def watchdog(self):
        while True:
            time.sleep(.2)
            try:
                with open('/runtime/lease') as lease:
                    if time.monotonic() < float(lease.read()):
                        continue
            except Exception:
                pass
            os._exit(0)

    def connection_changed(self, *_):
        state = self.rtc.get_property('connection-state')
        self.connected = state == GstWebRTC.WebRTCPeerConnectionState.CONNECTED
        if state in (GstWebRTC.WebRTCPeerConnectionState.FAILED, GstWebRTC.WebRTCPeerConnectionState.CLOSED):
            self.failed = True
        if not self.connected:
            self.release()

    def release(self):
        try:
            os.write(self.input, input_event({'type': 'release'}))
        except OSError:
            pass

    def data_channel(self, _rtc, channel):
        if channel.get_property('label') not in ('controls', 'keys') or len(self.channels) >= 2:
            channel.emit('close')
            return
        self.channels.append(channel)
        channel.connect('on-message-string', self.message)
        channel.connect('on-close', lambda *_: self.release())

    def message(self, _channel, text):
        if not self.connected or not isinstance(text, str) or len(text) > 256:
            return
        now = time.monotonic()
        if now - self.window > 1:
            self.messages = 0
            self.window = now
        self.messages += 1
        if self.messages > 600:
            self.failed = True
            return
        try:
            message = json.loads(text)
            event = input_event(message)
            os.write(self.input, event)
            kind = message['type']
            activity = kind == 'disk' or (kind == 'key' and message['down'])
            if kind == 'mouse':
                activity = message['x'] or message['y'] or message['buttons']
            if kind == 'pad':
                key = (message['port'], message['axis'])
                state = (message['buttons'], message['value'])
                activity = state != self.pad_states.get(key) or message['buttons'] or abs(message['value']) > 4000
                self.pad_states[key] = state
            if activity:
                self.last_activity = now
        except (ValueError, TypeError, OSError):
            self.release()

    def pump(self):
        try:
            while not self.failed:
                with open('/runtime/lease') as lease:
                    if time.monotonic() >= float(lease.read()):
                        self.release()
                        self.pipeline.set_state(Gst.State.NULL)
                        os._exit(0)
                h = struct.unpack_from('<16I', self.mapping)
                if h[0] != 0x4f534731 or h[1] != 1 or not h[9]:
                    time.sleep(.002)
                    continue
                _, _, seq, width, height, fps, rate, audio_write, frame_no, *_ = h
                if (not 1 <= width <= 1024 or not 1 <= height <= 1024 or not 45000 <= fps <= 65000
                        or not 8000 <= rate <= 192000):
                    raise ValueError('Invalid frame header')
                if self.rate is None:
                    self.rate = rate
                    self.audio_cursor = audio_write
                    self.audio_anchor = self.pipeline.get_clock().get_time() - self.pipeline.get_base_time()
                    caps = Gst.Caps.from_string(f'audio/x-raw,format=S16LE,layout=interleaved,channels=2,rate={rate}')
                    self.pipeline.get_by_name('audio').set_property('caps', caps)
                if rate != self.rate:
                    raise ValueError('Unqualified sample rate change')
                geometry = (width, height, fps)
                if geometry != self.geometry:
                    self.geometry = geometry
                    self.pipeline.get_by_name('video').set_property('caps', Gst.Caps.from_string(
                        f'video/x-raw,format=BGRx,width={width},height={height},framerate={fps}/1000'))
                    max_height = int(os.environ.get('MAX_HEIGHT', '480'))
                    out_height = min(height, max_height) if max_height else height
                    out_width = max(2, round(width * out_height / height) // 2 * 2)
                    out_height = max(2, out_height // 2 * 2)
                    self.pipeline.get_by_name('size').set_property('caps', Gst.Caps.from_string(
                        f'video/x-raw,format=I420,width={out_width},height={out_height}'))
                if seq != self.video_seq and not seq & 1:
                    data = self.mapping[64:64 + width * height * 4]
                    if struct.unpack_from('<I', self.mapping, 8)[0] == seq:
                        self.video_seq = seq
                        buffer = Gst.Buffer.new_wrapped(data)
                        # One shared running-time clock for both streams. Keep
                        # frames at native core cadence; don't encode duplicates.
                        buffer.pts = self.pipeline.get_clock().get_time() - self.pipeline.get_base_time()
                        buffer.duration = Gst.SECOND * 1000 // fps
                        self.pipeline.get_by_name('video').emit('push-buffer', buffer)
                available = (audio_write - self.audio_cursor) & 0xffffffff
                if available > AUDIO_SAMPLES // 2:
                    # The consumer fell behind: reset bounded audio latency.
                    self.audio_cursor = audio_write
                    self.audio_pts = 0
                    self.audio_anchor = self.pipeline.get_clock().get_time() - self.pipeline.get_base_time()
                    available = 0
                if available >= 2:
                    available -= available % 2
                    start = self.audio_cursor % AUDIO_SAMPLES
                    first = min(available, AUDIO_SAMPLES - start)
                    offset = 64 + VIDEO_BYTES
                    data = self.mapping[offset + start * 2:offset + (start + first) * 2]
                    if first < available:
                        data += self.mapping[offset:offset + (available - first) * 2]
                    buffer = Gst.Buffer.new_wrapped(data)
                    buffer.pts = self.audio_anchor + self.audio_pts * Gst.SECOND // rate
                    buffer.duration = available // 2 * Gst.SECOND // rate
                    self.audio_pts += available // 2
                    self.audio_cursor = audio_write
                    self.pipeline.get_by_name('audio').emit('push-buffer', buffer)
                time.sleep(.001)
        except Exception:
            self.failed = True

    def offer(self, request):
        if self.offered or request.get('type') != 'offer' or len(request.get('sdp', '')) > 65536:
            raise ValueError('Invalid or repeated offer')
        self.offered = True
        result, sdp = GstSdp.SDPMessage.new()
        if GstSdp.sdp_message_parse_buffer(request['sdp'].encode(), sdp) != GstSdp.SDPResult.OK:
            raise ValueError('Invalid SDP')
        description = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.OFFER, sdp)
        promise = Gst.Promise.new()
        self.rtc.emit('set-remote-description', description, promise)
        promise.wait()
        promise = Gst.Promise.new()
        self.rtc.emit('create-answer', None, promise)
        promise.wait()
        reply = promise.get_reply()
        answer = reply.get_value('answer').copy()
        promise = Gst.Promise.new()
        self.rtc.emit('set-local-description', answer, promise)
        promise.wait()
        deadline = time.monotonic() + 15
        while self.rtc.get_property('ice-gathering-state') != GstWebRTC.WebRTCICEGatheringState.COMPLETE:
            if self.failed or time.monotonic() > deadline:
                raise ValueError('ICE gathering failed')
            time.sleep(.01)
        local = self.rtc.get_property('local-description')
        return {'type': 'answer', 'sdp': local.sdp.as_text()}

    def status(self):
        return {'connected': self.connected, 'failed': self.failed,
                'idle_seconds': int(time.monotonic() - self.last_activity)}


def main():
    media = Media()
    for line in sys.stdin:
        if len(line) > 70000:
            break
        try:
            request = json.loads(line)
            response = media.offer(request) if request.get('type') == 'offer' else media.status()
            print(json.dumps(response), flush=True)
        except Exception:
            print('{"failed":true}', flush=True)
            break
    media.release()
    media.pipeline.set_state(Gst.State.NULL)
    media.loop.quit()


if __name__ == '__main__':
    main()
