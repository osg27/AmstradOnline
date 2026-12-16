"""Original, generated test programs. No commercial ROMs or BIOS included."""
import struct


def nes():
    code = bytearray()
    labels, branches, jumps = {}, [], []
    def emit(*values): code.extend(values)
    def label(name): labels[name] = len(code)
    def branch(op, name): emit(op, 0); branches.append((len(code) - 1, name))
    def jump(name): emit(0x4c, 0, 0); jumps.append((len(code) - 2, name))
    def store(address, value): emit(0xa9, value, 0x8d, address & 255, address >> 8)
    emit(0x78, 0xd8, 0xa2, 0xff, 0x9a)
    store(0x2000, 0); store(0x2001, 0); store(0x4010, 0)
    label('boot'); emit(0x2c, 0x02, 0x20); branch(0x10, 'boot')
    store(0x4015, 1); store(0x4000, 0xbf); store(0x4002, 0xfd); store(0x4003, 8)
    label('frame'); emit(0x2c, 0x02, 0x20); branch(0x10, 'frame')
    store(0x4016, 1); store(0x4016, 0)
    emit(0xad, 0x16, 0x40, 0x29, 1); branch(0xf0, 'red')
    emit(0xa2, 0x2a); jump('paint')
    label('red'); emit(0xa2, 0x16)
    label('paint'); store(0x2006, 0x3f); store(0x2006, 0); emit(0x8e, 0x07, 0x20)
    store(0x2006, 0); store(0x2006, 0); jump('frame')
    for position, name in branches:
        offset = labels[name] - position - 1
        assert -128 <= offset <= 127
        code[position] = offset & 255
    for position, name in jumps:
        struct.pack_into('<H', code, position, 0x8000 + labels[name])
    prg = bytearray(16384)
    prg[:len(code)] = code
    for offset in (0x3ffa, 0x3ffc, 0x3ffe): struct.pack_into('<H', prg, offset, 0x8000)
    return b'NES\x1a\x01\x01' + bytes(10) + prg + bytes(8192)


def cpc():
    # Standard CPC SNA v2. A tiny Z80 loop changes the border and runs PSG tone.
    header = bytearray(256)
    header[:8] = b'MV - SNA'
    header[0x10] = 2
    struct.pack_into('<H', header, 0x21, 0xbff0)  # SP
    struct.pack_into('<H', header, 0x23, 0x4000)  # PC
    header[0x25] = 1  # IM1
    header[0x40] = 0x8c  # Disable upper/lower ROM; mode 0.
    header[0x43:0x43+18] = bytes([63, 40, 46, 0x8e, 38, 0, 25, 30, 0, 7, 0, 0, 0x30, 0, 0, 0, 0, 0])
    header[0x55] = 1
    header[0x59] = 0x82
    struct.pack_into('<H', header, 0x6b, 64)
    header[0x6d] = 0  # CPC464: no external firmware required by this fixture.
    # PSG channel A: fixed tone, maximum volume.
    header[0x5b] = 64
    header[0x62] = 0x3e
    header[0x63] = 15
    memory = bytearray(65536)
    # Read the CPC joystick matrix through PPI/PSG, not emulator shortcuts.
    # Fire changes the border colour: qualification checks the returned input.
    program = bytearray([0xf3])
    def output(port, value):
        program.extend([0x01, port & 255, port >> 8, 0x3e, value, 0xed, 0x79])
    start = len(program)
    output(0xf700, 0x82); output(0xf400, 14)
    output(0xf600, 0xc0); output(0xf600, 0)
    output(0xf700, 0x92); output(0xf600, 0x49)
    program.extend([0x01, 0, 0xf4, 0xed, 0x78, 0xe6, 0x30, 0xfe, 0x30,
                    0x28, 4, 0x16, 0x52, 0x18, 2, 0x16, 0x46,
                    0x01, 0x10, 0x7f, 0xed, 0x49, 0x7a, 0xed, 0x79,
                    0xc3, (0x4000 + start) & 255, (0x4000 + start) >> 8])
    memory[0x4000:0x4000+len(program)] = program
    return header + memory


FIXTURES = {'nes': ('test.nes', nes), 'cpc': ('test.sna', cpc)}
