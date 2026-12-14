# Ringside: instructions for Claude

Ringside is a phone-first web app that sequences a teenage engineering
**EP-133 K.O. II** over USB MIDI. It is organised like the device (projects,
groups, patterns, scenes, song) and opens K.O. II backup files.

- Live app: https://odbird234.github.io/Ringside/ (GitHub Pages, `main` branch, repo root)
- User guide: `guide.html` (also opens from the app's Guide button)
- Plan and decisions: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Backup format notes: [`docs/ko2-format.md`](docs/ko2-format.md)

The owner uses an Android phone with Chrome, a K.O. II on **firmware 2.0.5**,
and often works from their phone. Keep replies concise and iterative.

## Working rules (follow every time)

1. **Before running any task, suggest where, which model and what effort,
   then wait for the owner's OK.** One line is enough, for example:
   *"Suggest: Claude Code, Opus 5.5, effort high, because it touches the
   playback engine."* Options:
   - **Where:** chat (planning, design, questions, reviewing ideas) or
     Claude Code (anything that changes the repo).
   - **Model:** Opus 5.5 (default, most work), Sonnet 5.5 (routine UI or copy
     tweaks, cheaper), Haiku 5.5 (simple lookups or subagent chores),
     Fable 5.2 (highest-risk work, such as writing to the device).
   - **Effort:** low (quick back-and-forth), medium (well-scoped features),
     high/xhigh (timing, playback engine, import/format code, bugs with
     easy-to-miss cases), max (rarely).
   `docs/ROADMAP.md` lists a suggestion for each planned phase.
2. **Discuss feasibility and tradeoffs before large or architectural
   changes.** Present options and a recommendation, then wait.
3. **Fix bugs fully.** The owner pushes back on partial fixes. Find the root
   cause, add or extend a test that catches it, and say what changed.
4. **Back up before big changes:** push a `backup-<name>` branch from `main`
   first (`backup-v1` already exists). Work on a feature branch and open a
   pull request. The owner tests on the K.O. II, then merges.
5. **Never write to the K.O. II** (SysEx file writes, project uploads) without
   the owner's explicit go-ahead for that specific step. Device access is
   read-only by default. See the safety notes in `docs/ko2-format.md`.
6. **The repo is public.** Never commit the owner's backups (`*.pak`, `*.ppak`
   are git-ignored), samples, or personal data. Tests use the synthetic
   fixture from `tests/make_fixture.py`.

## Definition of done for any change to the app

- `python3 tests/test_ringside.py` passes (add tests for new behaviour).
- In `sw.js`, bump `const V = 'ringside-vN'` whenever a shipped file changes,
  and add any new shipped file to `FILES`. Otherwise phones keep the old
  version.
- Update `guide.html` (and `README.md` if features change) in the same change.
  Guide style: plain words, short sentences, button names in `<span class="b">`,
  K.O. II keys in `<span class="k">`.
- Check the phone layout at 390 px wide: no horizontal scroll, no buttons
  stranded on their own line.
- Commit messages: a short summary line, then bullets.

## Architecture

Everything ships as static files with no build step and no runtime network
dependencies, so the app works offline once installed.

| File | Role |
|---|---|
| `index.html` | The whole app: markup, CSS and one `<script>` block |
| `guide.html` | User guide |
| `sw.js` | Service worker: cache-first offline copy, refreshed in the background |
| `manifest.webmanifest`, `icon-*.png` | Install-as-app metadata |
| `tests/` | Playwright suite with a fake K.O. II, plus the backup fixture builder |

### Script layout (`index.html`, in order)

1. Constants and helpers (`PPQ=96`, `TPS=24` ticks per 16th step, pad tables)
2. **Data model**, cleaning/validation (`cleanProject`), demo, v1 migration (`fromV1`)
3. Storage and startup
4. Audio preview (phone-speaker sounds and metronome click; `atT` maps MIDI time to
   audio time; `playSample` voices for your own samples)
5. MIDI out (`padNote`, `connect`, `ports`)
6. **Transport**: worker timer, lookahead scheduler, `fire`, `adv`/`nextCol`, count-in, idle clock.
   In Song mode `songPos` is the playing position, `nextPos` the one after it, and
   `pendingPos`/`pendingSc` are cued jumps taken at the end of a column
7. Incoming MIDI: clock follow, `route`, `handleIn` (recording), `noteOff`
8. Editor: grid and piano roll rendering and gestures
9. Pads view
10. Scenes, groups, patterns UI, and the song arrangement grid (`songApply`,
    `setCell` copy-on-write on scenes, gestures, pattern picker)
11. Projects
12. **K.O. II backup import**: ZIP reader (reads File slices, never the whole file),
    EP TAR reader, `parseProject`; then your own samples: sound store, sources, `loadSounds`, `loadBuffers`
13. Setup sheet and JSON backup
14. Frame loop (playhead, follow, count-in messages)

### Data model

```text
project  {id, name, bpm, swing, groups[4], scenes[], sc, song[], songOn}
group    {pats: {1..99: pattern}, ch[12] (per-pad MIDI channel, 0 = none), names[12],
          slots[12] (K.O. II sound slot, 0 = none), snd[12] (sample key, '' = none), padRaw[12] (raw pad record, base64)}
pattern  {bars 1..99, ev: [event], auto: [raw 8-byte fader records, kept but unplayed]}
event    [tick from pattern start (96 PPQN), lane 0..11, pitch (the note number; the pad's root = its own pitch), velocity 1..127, length in ticks]
scene    {p: [pattern number per group A..D, 0 = none], ts: [numerator, denominator]}
song     [scene index, ...]   (0-based; shown 1-based)
```

- **Root note:** each pad's own pitch is its root note from the K.O. II pad record
  (`padCfg`/`rootOf`, read from `padRaw`; 60 when there is none). A plain hit is
  stored with the root. Phone pitch, the "pitched" mark, new steps and the piano
  roll marker all go by the root. Pad trim, volume, pitch and play mode come from
  `padCfg` too.
- **Lane** = the pad's MIDI note offset: `.`=0, `0`=1, `ent`=2, pads 1–9 = 3–11.
  Group note = `36 + group*12 + lane`. The screen order is in `PHYS`.
- Scenes keep **K.O. II slot numbers**. They can have gaps (for example
  1, 2, 7, 89). Only scenes in use are shown.
- Scene length = its longest pattern. Shorter patterns loop inside it.
  Steps per bar = `ts[0]*16/ts[1]`.
- Notes at or past a pattern's end are **kept but silent**, as on the device.
- Playback: a 16th-step loop with about 100 ms lookahead. Events inside each step
  are scheduled at their exact tick with `MIDIOutput.send(data, timestamp)`.
  Swing delays odd steps.
- A pitched note goes out on the pad's own channel when it has one. Otherwise
  the group note goes out on the pads channel (`S.drumCh`).

### Storage

- `localStorage['ringside.v2']` = `{S (device/UI settings), list:[{id,name}]}`
- `localStorage['ringside.v2.p.<id>']` = one project
- IndexedDB `ringside.sounds`, store `wav`: key `NNN|name|bytes` → `{slot, name, bytes, added}`.
  Only samples that pads use; shared across projects; never in JSON backups.
- `localStorage['ringside.v1']` = the old format, **never deleted** (rollback
  safety). It is migrated once into a project called "My beats".
- JSON backups (`{app:'ringside', v:2, projects:[...]}`) **add** projects and
  never replace them. v1 backups are also accepted.

## Testing

```bash
python3 tests/test_ringside.py            # all tests (about 90 s)
python3 tests/test_ringside.py import     # tests whose name contains "import"
```

Setup depends on where the tests run:

- **Claude Code cloud sessions:** use the **Ringside** environment. Its setup
  script installs the Python `playwright` package at the version that matches
  the pre-installed Chromium, so nothing else is needed. Don't run
  `playwright install`: it downloads a different browser that the package
  then expects. If a session lacks the package, install the matching version:
  `pip install "playwright==$(node -p "require('playwright/package.json').version")"`.
- **Your own computer:** `pip install playwright && python3 -m playwright install chromium` (once).

The fake K.O. II records everything sent (`window.__sent`, with timestamps)
and injects MIDI with `window.__in([...])`. Timing tests check exact
millisecond offsets. Nothing has been tested on real hardware by Claude, so
ask the owner to try changes on the device.
