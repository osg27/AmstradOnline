"""Systems a developer may upload a game for. Metadata only; nothing here runs content."""

CORES = {
    'cpc': ('Amstrad CPC', 'cpc', ('dsk', 'cdt', 'sna', 'm3u')),
    'spectrum': ('ZX Spectrum', 'spectrum', ('tap', 'tzx', 'z80', 'sna', 'szx')),
    'c64': ('Commodore 64', 'c64', ('d64', 't64', 'tap', 'prg', 'crt')),
    'msx': ('MSX / MSX2', 'msx', ('rom', 'mx1', 'mx2', 'dsk', 'cas', 'm3u')),
    'atari8': ('Atari 8-bit', 'atari8', ('atr', 'xfd', 'atx', 'xex', 'car', 'cas')),
    'atarist': ('Atari ST', 'atarist', ('st', 'msa', 'stx', 'ipf')),
    'amiga': ('Amiga / AGA / CD32', 'amiga', ('adf', 'adz', 'dms', 'hdf', 'lha', 'slave', 'cue', 'chd', 'iso', 'm3u')),
    'x68000': ('Sharp X68000', 'x68000', ('dim', 'img', 'd88', 'hdm', '2hd', 'xdf', 'hdf', 'm3u')),
    'mastersystem': ('Master System', 'mastersystem', ('sms',)),
    'megadrive': ('Mega Drive', 'megadrive', ('bin', 'gen', 'md', 'smd')),
    'nes': ('NES', 'nes', ('nes',)),
    'snes': ('SNES', 'snes', ('sfc', 'smc')),
    'pcengine': ('PC Engine', 'pcengine', ('pce', 'sgx')),
    'playstation': ('PlayStation', 'playstation', ('cue', 'chd', 'pbp', 'iso', 'm3u')),
    'saturn': ('Saturn', 'saturn', ('cue', 'chd', 'm3u')),
    'arcade': ('Arcade (MAME)', 'arcade', ('zip',)),
}
