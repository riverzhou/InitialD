#!/usr/bin/env python3
"""sfo_dump.py -- dump a PS3 PARAM.SFO (PSF) as key = value pairs."""
import struct, sys

def parse(data):
    assert data[:4] == b"\x00PSF", "not a PSF"
    key_start, data_start, count = struct.unpack("<III", data[8:20])
    out = {}
    for i in range(count):
        e = data[20 + i * 16: 36 + i * 16]
        koff, = struct.unpack("<H", e[0:2])
        fmt = e[2]
        ln, = struct.unpack("<I", e[4:8])
        doff, = struct.unpack("<I", e[12:16])
        key = data[key_start + koff:].split(b"\x00", 1)[0].decode("utf-8", "replace")
        raw = data[data_start + doff: data_start + doff + ln]
        if fmt == 0x02:
            try:
                val = raw.rstrip(b"\x00").decode("utf-8")
            except UnicodeDecodeError:
                val = raw.rstrip(b"\x00").decode("utf-8", "backslashreplace").encode("ascii", "backslashreplace").decode("ascii")
        elif fmt == 0x04 and ln == 4:
            val = str(struct.unpack("<I", raw)[0])
        else:
            val = raw.hex()
        out[key] = val
    return out

if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(f"== {path}")
        for k, v in parse(open(path, "rb").read()).items():
            try:
                v.encode("ascii")
                shown = v
            except UnicodeEncodeError:
                shown = v.encode("unicode_escape").decode("ascii")
            print(f"  {k} = {shown}")
