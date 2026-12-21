# Ringside roadmap

Each phase lists a suggested **where / model / effort**. Per the working
rules in `CLAUDE.md`, confirm it with the owner before starting.

## Done

| Version | What |
|---|---|
| v1 | Step sequencer, piano roll, pads, transport, MIDI out to the K.O. II, installable offline app on GitHub Pages |
| v1.1 | Recording: first-hit start (default), count-in, overdub/replace, metronome, auto-arm, record into open tab |
| v1.2 | User guide, README; optional clock while stopped (App leads) |
| v2 | K.O. II layout (projects › groups › patterns 1–99 of 1–99 bars › scenes › song), 96 PPQN timing, per-pad piano roll and channels, sample names, opens `.pak`/`.ppak` backups (read-only), multiple projects, v1 migration |
| v2.1 | Handout (`CLAUDE.md`, this roadmap, format notes) and repeatable test suite |
| v2.3 | Phone preview with your own samples, played with the pad settings from the backup (phase 3 item), branch `feature/sample-preview` |
| v2.2 | Arrangement view (phase 1): song grid of positions × groups, copy-on-write scenes, play from a position, cued jumps. Waiting for the owner's K.O. II check (see below) |

Backups of earlier builds: branches `backup-v1`, `backup-v2.1`, `backup-v2.2`.

## Next phases

### 1. Arrangement view: built (branch `feature/arrangement`)
- **Build:** Claude Code · Opus 5.5 · high
- Still to check on the K.O. II: what an all-empty scene does in song mode
  (Ringside: 1 bar of silence) and whether the song loops at the end
  (Ringside: it loops).
- Later: an explicit "Tidy scenes" action (scenes are never renumbered or
  deleted automatically).
- **Design as planned: a "position grid"**:
  - Columns are song positions (up to 99) and rows are groups A–D. Each column
    is as wide as its longest pattern, like K.O. II song mode.
  - Paint pattern numbers into group rows: drag to fill, tap to change. It
    feels like FL Studio's playlist, but snapped to positions.
  - Ringside builds the scenes behind the grid (one per unique column, reusing
    duplicates), so every arrangement maps 1:1 onto the K.O. II's scenes and
    song. It warns before hitting 99 positions or 99 unique columns.
  - It gives up free-floating clips and mid-bar offsets, which the K.O. II
    can't represent.
- Decided: sections are selected and duplicated or nudged with ◀ ▶; three
  column widths (Fit, Bars wide, Bars narrow); an empty column is 1 bar of
  silence, and skipping a position means deleting it; tapping a scene while
  Song is on plays it once, then the song continues.

### 2. Effects: plan
- **Plan:** chat · Opus 5.5 · high
- Topics: controlling K.O. II effects from Ringside over MIDI (see
  `midi-reference.md` in the protocol docs for CCs and FX enums), playing
  fader automation from backups (already stored in `pattern.auto`), and app-side
  ideas (note repeat, probability, ratchets, humanise).

### 3. Missing modules: plan
- **Plan:** chat · Opus 5.5 · medium
- Candidates: time-signature editing per scene, deleting and reordering scenes,
  MIDI file export, wider desktop layout, syncing saves between devices, a
  sample browser from backup names, an undo history list.
- **Built:** phone preview with real samples (from the backup file or a folder,
  only the samples the pads use, cached in IndexedDB). Pads play with their
  K.O. II root note, trim, volume, pitch and play mode (one-shot, key, legato),
  read from the saved pad records (`group.padRaw`, layout in `docs/ko2-format.md`).
- **Next for samples:** attack/release, pan, sample loops and time-stretch.
  Plan: chat · Opus 5.5 · high
- **Mute groups:** on the K.O. II, pads in a mute group cut each other off (a
  closed hi-hat stops an open one). Ringside lets them ring, so hats sound busier
  than on the device. Pad record byte 22 is 1 on some hi-hats and is probably
  the mute group; work out its values from a backup with groups set on purpose
  first. Plan: chat · Opus 5.5 · medium, then Claude Code · Opus 5.5 · high

### 4. Live read over USB (read-only)
- **Build:** Claude Code · Opus 5.5 · xhigh (or Fable 5.2)
- Read a project straight from the K.O. II over SysEx (FILE protocol), then
  reuse `parseProject`. Needs `requestMIDIAccess({sysex:true})`. Serialise all
  file traffic, warn that the Sample Tool must be closed, and handle debug
  frames. See `docs/ko2-format.md`.
- Ask the owner first whether to update the K.O. II firmware (the docs were
  verified on 2.5.1; the owner now runs 2.6.1, whose pattern format differs:
  see `docs/ko2-format.md`).

### 5. Send to the K.O. II (write)
- **Build:** Claude Code · Fable 5.2 · xhigh, plus a separate review pass before merging
- The safer first step is **exporting a `.ppak`** that the owner loads with the
  Sample Tool. Live SysEx writes come later, if ever. Needs the owner's
  explicit approval, a fresh device backup, and checks against every safety
  invariant in `docs/ko2-format.md`.

## Decisions log

- **Mirror the K.O. II's structure** rather than inventing Ringside-only
  concepts. The aim is that whatever you make can go back to the device.
- **Keys tracks folded into pad notes.** Every note has a pitch, and melodies
  use a per-pad MIDI channel. Separate MIDI tracks for external synths can be
  added later.
- **Scenes keep K.O. II slot numbers** (gaps allowed). The UI shows only
  scenes in use.
- **Hidden notes past a pattern's end are kept**, as on the device.
- **Samples stay on the phone**: stored in IndexedDB keyed by slot, name and
  size, never in project JSON, backups or the repo.
- **Song grid edits scenes copy-on-write**: reuse an identical scene, else
  edit in place when only one position uses it, else take the lowest free
  slot. Never renumber or delete scenes automatically.
- **Backups add projects and never replace them.** v1 data is never deleted.
- **Import is read-only.** Nothing is written to the device without explicit
  approval.
- **Single static app** (no build step, no runtime network) so it installs
  and works offline from GitHub Pages.
