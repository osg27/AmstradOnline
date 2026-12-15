"""Bounded input grammar shared by worker and tests. No paths or commands."""
import math
import struct

EVENT = struct.Struct('<IIII')


def input_event(message):
    if not isinstance(message, dict):
        raise ValueError('Invalid input')
    kind = message.get('type')
    def integer(key, low, high):
        value = message.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError('Invalid input range')
        return value
    if kind == 'pad' and set(message) == {'type', 'port', 'buttons', 'axis', 'value'}:
        port = integer('port', 0, 1)
        return EVENT.pack(1, port, integer('buttons', 0, 65535), 0) + EVENT.pack(
            4, port, integer('axis', 0, 3), integer('value', -32767, 32767) & 0xffffffff)
    if kind == 'key' and set(message) == {'type', 'key', 'down'}:
        return EVENT.pack(2, integer('key', 1, 323), integer('down', 0, 1), 0)
    if kind == 'mouse' and set(message) == {'type', 'x', 'y', 'buttons'}:
        return EVENT.pack(3, integer('x', -2048, 2048) & 0xffffffff,
                          integer('y', -2048, 2048) & 0xffffffff, integer('buttons', 0, 7))
    if kind == 'release' and set(message) == {'type'}:
        return EVENT.pack(0, 0, 0, 0)
    if kind == 'disk' and set(message) == {'type', 'index'}:
        return EVENT.pack(5, integer('index', 0, 15), 0, 0)
    raise ValueError('Unsupported input')
