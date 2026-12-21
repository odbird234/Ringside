"""Build a small, synthetic K.O. II backup (.pak) for the import tests.

It follows the byte layouts in docs/ko2-format.md and contains no real user
data: one project with a 2-bar pattern (on-grid, off-grid, pitched and a fader
automation record), a pattern in the firmware 2.6.1 form with notes past its end, named pads, scenes in
slots 1 and 3, a song list and a tempo. Its sounds are generated tones and noise:
001 is 16-bit with an extra chunk, 002 is 24-bit, 003 is a large unused sample
(it must never be read), 004 is an empty file, and slot 5 is used by a pad but
missing from sounds/.

    python3 tests/make_fixture.py            # writes tests/fixture.pak
"""
import io, json, math, random, struct, sys, zipfile
from pathlib import Path


def tar_member(name, data):
    h = bytearray(512)
    h[0:len(name)] = name.encode()
    h[100:108] = b"0000644\0"
    h[124:124 + len(oct(len(data))[2:])] = oct(len(data))[2:].encode()
    h[156] = ord("0")
    h[148:156] = b"        "
    chk = sum(h)
    h[148:148 + len(oct(chk)[2:]) + 1] = oct(chk)[2:].encode() + b"\0"
    pad = (-len(data)) % 512
    return bytes(h) + data + b"\0" * pad


def event(tick, archive_pad, note=60, vel=100, dur=24, flag=0):
    # archive_pad is the backup's pNN number (1..12); byte 2 stores (pNN-1)*8
    return struct.pack("<HBBBHB", tick, (archive_pad - 1) * 8, note, vel, dur, flag)


def pattern(bars, records, fmt=0):
    """fmt 0: firmware 2.0.5 form (8-byte records); fmt 1: 2.6.1 form (7-byte notes, 6-byte fader records)"""
    return bytes([fmt, bars, len(records) & 255, len(records) >> 8]) + b"".join(records)


def event7(tick, archive_pad, note=60, vel=100, dur=24):
    # firmware 2.6.1 note record: the 8-byte form without its last (flag) byte
    return struct.pack("<HBBBH", tick, (archive_pad - 1) * 8, note, vel, dur)


def fader6(tick, param, value):
    # firmware 2.6.1 fader automation record: tick, type 1, param, value (u16)
    return struct.pack("<HBBH", tick, 1, param, value)


def wav(bits=16, rate=46875, secs=0.05, extra=False, noise=False):
    """mono PCM WAV: a 440 Hz tone, or seeded noise; extra=True adds an unknown chunk before the data"""
    rnd = random.Random(7)
    n = int(rate * secs)
    vals = [(rnd.uniform(-1, 1) if noise else math.sin(2 * math.pi * 440 * i / rate)) * 0.5 for i in range(n)]
    if bits == 16:
        data = b"".join(struct.pack("<h", int(v * 32767)) for v in vals)
    else:
        data = b"".join(struct.pack("<i", int(v * 8388607))[:3] for v in vals)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * bits // 8, bits // 8, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt
    if extra:
        body += b"LIST" + struct.pack("<I", 5) + b"ringx" + b"\0"   # odd size, padded
    body += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def pad_record(slot, root=60, mode=0, vol=100, tune=0, start=0xFFFFFFFF, end=0xFFFFFFFF):
    """a 27-byte pad record: 1-2 sound slot, 4-7/8-11 trim start/end in sample frames (FFFFFFFF = whole sample),
    12-15 tempo (float), 16 volume (100 = as recorded), 17 pitch in semitones (signed), 20 release,
    23 play mode (0 one-shot, 1 key, 2 legato), 24 root note"""
    r = bytearray(27)
    r[1:3] = struct.pack("<H", slot)
    r[4:12] = struct.pack("<II", start, end)
    r[12:16] = struct.pack("<f", 120.0)
    r[16], r[17], r[20], r[23], r[24] = vol, tune & 255, 255, mode, root
    return bytes(r)


def build():
    members = []
    # group A pattern 1: 2 bars
    a01 = [
        event(0, 10),                 # pad "."   -> lane 0, step 0
        event(30, 7, note=36),        # pad 1     -> lane 3, off-grid (step 1 + 6 ticks); a normal hit records the pad's root (36)
        event(384, 11, vel=127),      # pad 0     -> lane 1, bar 2, accent
        event(96, 1, note=67, dur=48),  # pad 7   -> lane 9, pitched +7 semitones
        struct.pack("<HBBBHB", 0, 1, 5, 0, 16384, 0),  # fader automation record (type 1, param 5)
    ]
    members.append(tar_member("patterns/a01", pattern(2, a01)))
    # group B pattern 2, in the firmware 2.6.1 form: 1 bar, but holds a note at bar 3 (shortened pattern), and a fader record
    # between the notes (6 bytes, so the notes after it only line up if it's read at its real size)
    members.append(tar_member("patterns/b02", pattern(1, [event7(0, 8), fader6(48, 2, 28641), event7(96, 9, note=62, vel=90, dur=12), event7(800, 8)], fmt=1)))
    # pad records: bytes 1-2 = sound slot. Group A p10 ('.') = slot 1, p07 (pad 1) = slot 2, p01 (pad 7, pitched note) = slot 2,
    # p08 (pad 8) = slot 4 (empty file), p12 (ent) = slot 5 (no file); group B p07 (pad 1) = slot 2. Group A p07 has root note 36.
    for name, slot in (("a/p10", 1), ("a/p07", 2), ("a/p01", 2), ("a/p08", 4), ("a/p12", 5), ("b/p07", 2)):
        # a/p10 is written the way firmware 2.6.1 does: start 0, end = the sample's frame count (2.0.5 writes FFFFFFFF for both)
        extra = dict(start=0, end=int(46875 * 0.05)) if name == "a/p10" else {}
        members.append(tar_member("pads/" + name, pad_record(slot, root=36 if name == "a/p07" else 60, **extra)))
    # scenes: 7-byte header, 99 x 6-byte chunks, 111-byte trailer
    sc = bytearray([0, 0, 0, 0, 0, 4, 4])
    for k in range(99):
        sc += bytes([1, 0, 0, 0, 4, 4]) if k == 0 else bytes([1, 2, 0, 0, 6, 4]) if k == 2 else bytes([0, 0, 0, 0, 4, 4])
    tr = bytearray(111)
    tr[3] = 7          # deliberately misleading: this byte is NOT a scene count
    tr[11] = 3          # song length
    tr[12:15] = bytes([1, 3, 1])
    members.append(tar_member("scenes", bytes(sc + tr)))
    # settings: tempo float at bytes 4..7
    settings = bytearray(222)
    settings[4:8] = struct.pack("<f", 140.0)
    members.append(tar_member("settings", bytes(settings)))
    tar = b"".join(members) + b"\0" * 1024

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("/meta.json", json.dumps({"device_name": "EP-133", "device_version": "2.0.5", "generated_at": "2026-01-02T00:00:00Z"}))
        z.writestr("/projects/P01.tar", tar)
        z.writestr("/projects/P02.tar", b"\0" * 1024)   # empty project
        for name, data in SOUNDS.items():
            z.writestr("/sounds/" + name, data)
    return buf.getvalue()


SOUNDS = {"001 test kick.wav": wav(16, extra=True), "002 test snare.wav": wav(24),
          "003 big unused.wav": wav(16, secs=2.0, noise=True), "004 empty.wav": b""}


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("fixture.pak")
    out.write_bytes(build())
    print("wrote", out)
