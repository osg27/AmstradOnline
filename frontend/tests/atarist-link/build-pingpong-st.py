"""Assemble serial-pingpong-st.s with vasm and write a bootable 720 KB .st test disk.
Usage: python build-pingpong-st.py [path-to-vasmm68k_mot]"""
import pathlib, struct, subprocess, sys
here = pathlib.Path(__file__).resolve().parent
vasm = sys.argv[1] if len(sys.argv) > 1 else "vasmm68k_mot"
binary = here / "serial-pingpong-st.bin"
subprocess.run([vasm, "-Fbin", "-quiet", "-m68000", "-o", str(binary), str(here / "serial-pingpong-st.s")], check=True)
code = binary.read_bytes()
if len(code) > 510:
    raise SystemExit(f"boot code is {len(code)} bytes; it must fit in 510")
boot = bytearray(code.ljust(512, b"\0"))
# BPB for a double-sided 80-track 9-sector disk (little-endian fields).
boot[0x0B:0x1E] = struct.pack("<HBHBHHBHHHH", 512, 2, 1, 2, 112, 1440, 0xF9, 5, 9, 2, 0)
# Executable boot sector: the big-endian word sum must equal $1234.
total = sum(struct.unpack(">256H", boot)) - struct.unpack(">H", boot[510:512])[0]
boot[510:512] = struct.pack(">H", (0x1234 - total) & 0xFFFF)
assert sum(struct.unpack(">256H", boot)) & 0xFFFF == 0x1234
disk = bytearray(737280)
disk[0:512] = boot
disk[512] = 0xF9; disk[513:515] = b"\xff\xff"            # FAT 1 media bytes
disk[512 + 5 * 512] = 0xF9; disk[513 + 5 * 512:515 + 5 * 512] = b"\xff\xff"  # FAT 2
(here / "serial-pingpong-st.st").write_bytes(disk)
print(f"boot code {len(code)} bytes -> serial-pingpong-st.st")
