# Ringside

A phone-first step sequencer and piano roll for the teenage engineering **EP-133 K.O. II**, running in the browser over USB MIDI.

**Open the app:** https://odbird234.github.io/Ringside/
**User guide:** https://odbird234.github.io/Ringside/guide.html

## What it does

- Drum grid for groups A–D, laid out like the K.O. II's pads
- Two piano-roll tracks that play K.O. II sounds as melodies
- Live pads and keyboard for playing the K.O. II from your phone
- Recording from the K.O. II or the app: first-hit start, count-in, overdub/replace, metronome
- Clock sync either way (app leads, or follows the K.O. II)
- 8 patterns, song chaining, backup and restore
- Installs as an app and works offline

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
