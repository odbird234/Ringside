# K.O. II backup format: what Ringside uses

Ringside's importer is built from the community documentation at
[kmorrill/ep-series-sysex](https://github.com/kmorrill/ep-series-sysex)
(MIT licensed, verified on OS 2.5.1). It was checked against a real backup
from **firmware 2.0.5**: all 40 patterns matched an independent decode.
Import and sample loading were also checked against a backup from
**firmware 2.6.1** (`meta.json` `device_version` "2.6.1") and work unchanged.
For anything not covered here, read that repo's `docs/`.

## Container

A `.pak` (device backup) or `.ppak` (one project) is a **ZIP** with
leading-slash names:

```text
/meta.json                 device_name, device_version (firmware), generated_at, pak_type
/projects/P01.tar … P09    one EP TAR per project slot
/sounds/NNN name.wav       sample library; Ringside reads only the names (slot NNN -> name)
```

## Project TAR members

Each TAR uses plain 512-byte headers (name, octal size). Not every member is
always present.

| Member | Used for |
|---|---|
| `settings` | 222 bytes; tempo: float32 LE at bytes 4–7. Empty project slots may have no `settings` or `scenes` member |
| `patterns/{a,b,c,d}NN` | notes of group A–D pattern NN (01–99) |
| `pads/{a,b,c,d}/pNN` | pad record: sample slot, trim, volume, pitch, play mode, root note (below) |
| `scenes` | scene → pattern map, time signatures, song list |
| `fx_settings` | master FX (not read yet) |

### Pattern

```text
byte 0   format: 0 = 8-byte records (2.0.5), 1 = 7- and 6-byte records (2.6.1)
byte 1   bars (1–99)
byte 2,3 record count (low, high)
then, for format 0, 8-byte records:
  0–1  tick, u16 LE, 96 PPQN (a 16th step = 24 ticks); off-grid timing is just the tick
  2    pad byte = (pNN − 1) × 8 for notes; values 1–7 = fader automation record
  3    pitch, 60 = the pad's own pitch
  4    velocity 1–127 (>=128 behaves as 1)
  5–6  length in ticks, u16 LE
  7    flag (editor metadata, ignore)
```

**Firmware 2.6.1** writes patterns it saves with byte 0 = 1. Patterns it hasn't
rewritten stay in format 0, so one backup can hold both. In format 1 the
records have two sizes, so walk them by the record count:

```text
note (7 bytes):   the 8-byte note record without byte 7 (the flag)
  0–1 tick · 2 pad byte (multiple of 8) · 3 pitch · 4 velocity · 5–6 length
fader (6 bytes):  pad byte values 1–7 mark it
  0–1 tick · 2 type (1) · 3 parameter · 4–5 value, u16 LE (0–32767)
```

Reading format 1 as 8-byte records misaligns everything after the first note:
wrong pads, wrong pitches and ticks far past the end. All 127 format-1 patterns
in a real 2.6.1 backup decode to exactly their byte length this way.

Patterns can hold notes **past their length** (left over after shortening).
The device keeps them silent, and so does Ringside.

### Pad numbering (important)

The backup's `pNN` numbers count from the top row of the keypad. MIDI
notes count from the bottom row:

| pNN | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Pad | 7 | 8 | 9 | 4 | 5 | 6 | 1 | 2 | 3 | . | 0 | ent |
| Lane / note offset | 9 | 10 | 11 | 6 | 7 | 8 | 3 | 4 | 5 | 0 | 1 | 2 |

### Pad record (27 bytes, firmware 2.0.5 and 2.6.1)

Worked out from real backups by comparing each pad with the settings JSON
that the K.O. II writes into its sample's WAV (`LIST` chunk). That JSON uses
flat dotted keys (`sound.amplitude`, `sound.playmode`, `sound.rootnote`,
`envelope.release`, `sample.start`, …) and holds the **sample's defaults**.
On 2.0.5 the fields below matched it on all 165 pads that had a sample; on
2.6.1 a pad can differ from it. **The pad record is authoritative.**

```text
0        ?
1–2      sample slot, u16 LE (0 = none)
4–7      trim start, u32 LE, in frames of the WAV file
8–11     trim end, same units. 2.0.5: FFFFFFFF = whole sample (start and end).
         2.6.1: start 0 and end = the WAV's frame count, never FFFFFFFF;
         empty pads are 0/0. Ringside treats an end of 0 as the whole sample.
12–15    tempo for time-stretch, float32 LE
16       volume (100 = as recorded; seen 72–200)            = sound.amplitude
17       pitch in semitones, signed (FE = -2)
20       release (FF on drums)                              = envelope.release
22       1 on some hi-hats (probably the mute group; not used yet)
23       play mode: 0 one-shot, 1 key, 2 legato              = sound.playmode
24       root note (60 = C4)                                = sound.rootnote
```

A normal pad hit is recorded with the pad's **root note**, not 60. A pad with
root 36 records note 36 for every plain hit. Ringside plays a note's pitch
relative to its pad's root. Not used yet: 20 (release), 22, 12–15, and the
sample's loop points (`loopstart`/`loopend` in the WAV JSON).

### Scenes (712 bytes)

```text
0–6        header
7 + k×6    scene k+1: bytes 0–3 = pattern number per group A–D (0 = none),
                      bytes 4–5 = time signature (numerator, denominator)
601…       111-byte trailer: byte 11 = song length, bytes 12… = scene numbers (1-based)
```

- Scene slots can have gaps. Ringside sizes the list by the **last non-empty
  slot**.
- Trailer byte 3 is **not** a scene count (it disagreed on every real project).

## Device safety (for the future live-USB and write stages)

From the protocol docs. Treat these as hard rules:

- The FILE subsystem is single-threaded. **Never** overlap sessions, including
  with the official Sample Tool, or the device can freeze until power-cycled.
- Read exactly the size the device reports, and never read past the end.
- A reply whose byte 5 is `0x33` is a **debug frame**: stop all file traffic.
- Writes can corrupt projects. Never write a pattern whose byte 0 and record sizes disagree (see Pattern), never invent a
  `settings` member, never reference missing patterns from `scenes`, and keep
  automation values within 0–32767.
- Byte layouts were verified on 2.5.1. The owner's device runs 2.0.5, so
  re-verify any write path against a real backup from the owner first.
