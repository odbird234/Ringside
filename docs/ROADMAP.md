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

Backups of earlier builds: branch `backup-v1`.

## Next phases

### 1. Arrangement view: plan, then build
- **Plan:** chat · Opus 5.5 · high
- **Build:** Claude Code · Opus 5.5 · high (it changes playback, so add timing tests)
- **Recommended design: a "position grid"** (the owner hasn't approved it yet):
  - Columns are song positions (up to 99) and rows are groups A–D. Each column
    is as wide as its longest pattern, like K.O. II song mode.
  - Paint pattern numbers into group rows: drag to fill, tap to change. It
    feels like FL Studio's playlist, but snapped to positions.
  - Ringside builds the scenes behind the grid (one per unique column, reusing
    duplicates), so every arrangement maps 1:1 onto the K.O. II's scenes and
    song. It warns before hitting 99 positions or 99 unique columns.
  - It gives up free-floating clips and mid-bar offsets, which the K.O. II
    can't represent.
- Open questions: should song positions also be draggable as whole blocks
  (copy or move sections)? Should there be zoom levels for long songs? What
  do empty positions mean (silence or skip)?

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

### 4. Live read over USB (read-only)
- **Build:** Claude Code · Opus 5.5 · xhigh (or Fable 5.2)
- Read a project straight from the K.O. II over SysEx (FILE protocol), then
  reuse `parseProject`. Needs `requestMIDIAccess({sysex:true})`. Serialise all
  file traffic, warn that the Sample Tool must be closed, and handle debug
  frames. See `docs/ko2-format.md`.
- Ask the owner first whether to update the K.O. II firmware (the docs were
  verified on 2.5.1; the owner runs 2.0.5).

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
- **Backups add projects and never replace them.** v1 data is never deleted.
- **Import is read-only.** Nothing is written to the device without explicit
  approval.
- **Single static app** (no build step, no runtime network) so it installs
  and works offline from GitHub Pages.
