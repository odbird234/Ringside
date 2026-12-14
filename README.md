# Ringside

A phone-first step sequencer and piano roll for the teenage engineering **EP-133 K.O. II**, running in the browser over USB MIDI.

**Open the app:** https://odbird234.github.io/Ringside/
**User guide:** https://odbird234.github.io/Ringside/guide.html

## What it does

- Organised like the K.O. II: projects, groups A–D, up to 99 patterns per group (1–99 bars each), up to 99 scenes, and a song list
- Song arrangement grid: song positions × groups, paint patterns, drag to fill, duplicate and move sections, play from any position
- Exact timing at the K.O. II's 96 ticks per beat, with pitch, velocity and length on every note
- Pad grid with sample names, plus a piano roll for any pad (per-pad MIDI channel for melodies)
- Opens K.O. II backups (.pak / .ppak from the Sample Tool), read-only
- Plays your own K.O. II samples on the phone (from a backup or a folder) with their pad settings (root note, trim, volume, pitch, play mode), kept offline on the device
- Live pads and keyboard for playing the K.O. II from your phone
- Recording from the K.O. II or the app: first-hit start, count-in, overdub/replace, metronome
- Clock sync either way (app leads, or follows the K.O. II)
- Backup and restore, installs as an app, works offline

## Requirements

Chrome on Android or a computer (Chrome/Edge; desktop Firefox also works), a USB-C data cable, and a K.O. II. Samsung Internet, Firefox for Android and iPhone browsers don't support Web MIDI here.

## Files

| File | Purpose |
|---|---|
| `index.html` | The app |
| `guide.html` | User guide (also opens from the app's Guide button) |
| `sw.js` | Offline support; bump its cache version when files change |
| `manifest.webmanifest`, `icon-*.png` | Install-as-app details and icons |

Patterns are saved in each browser on the device, not in this repository.

## For developers

Read [`CLAUDE.md`](CLAUDE.md) first: working rules, architecture, data model and how to run the tests. Plans and decisions are in [`docs/ROADMAP.md`](docs/ROADMAP.md), and backup format notes are in [`docs/ko2-format.md`](docs/ko2-format.md).

```bash
python3 tests/test_ringside.py
```

