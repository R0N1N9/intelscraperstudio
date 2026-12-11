# IntelScraperStudio — Concrete Revision Plan

This plan turns the codebase review into focused, verifiable engineering phases.
Every phase preserves backwards compatibility with existing SQLite catalogs (`db.py`),
`config.json`, and the existing test suite while raising first-try video quality,
style accuracy, render speed, and editor usability.

---

## Phase 1 — First-Try Visual, Audio & Render Quality

### 1.1 Real Camera Log-to-Rec.709 `.cube` LUT Pipeline (`engine/iss/luts.py`, `engine/iss/story.py`)
- **Problem:** `_render_segment()` applies `analyze.LOG_PREVIEW` (`eq=contrast=1.45:brightness=-0.05:saturation=1.6`) to Sony S-Log3, S-Log2, DJI D-Log M, and D-Log footage on final renders, crushing shadows and distorting skin tones.
- **Change:**
  - Add `engine/iss/luts.py` to generate and cache mathematically accurate 17×17×17 `.cube` 3D LUTs on demand for:
    - **Sony S-Log3 / S-Gamut3.Cine → Rec.709** (official Sony S-Log3 transfer curve + gamut matrix + filmic highlight roll-off)
    - **Sony S-Log2 → Rec.709**
    - **DJI D-Log M → Rec.709** (log-to-linear curve + subtle saturation/roll-off)
    - **DJI D-Log → Rec.709**
  - Support a user-supplied custom LUT folder (`lut_root` in `config.py`) so dropping `slog3.cube` or `dlogm.cube` overrides the built-in LUT automatically.
  - Carry `color_profile` on each segment in `story._segment()` and `plan_from_edit()`.
  - In `_render_segment()`, apply `lut3d=file='<path>'` (with proper FFmpeg filter escaping) whenever a log profile is present, falling back to `LOG_PREVIEW` only if a LUT cannot be generated.

### 1.2 Subject-Aware Smart Reframing for 9:16 & 1:1 (`engine/iss/story.py`)
- **Problem:** Vertical (`9:16`) and square (`1:1`) renders blind-crop the exact horizontal center (`crop=W:H`), frequently cutting subjects off-frame.
- **Change:**
  - Read `metrics["subject"]` (already computed by U2-Net in `compose.py` during analysis) onto each segment as `subject_x` / `subject_y` (0..1 normalized).
  - Compute clamped crop offsets in `_render_segment()`:
    - `crop=W:H:x='clamp(iw*subject_x - W/2, 0, iw-W)':y='clamp(ih*subject_y - H/2, 0, ih-H)'`
    - When no subject is detected, gracefully fall back to center crop (`(iw-W)/2`, `(ih-H)/2`).

### 1.3 Broadcast-Ready Audio Mix by Default (`engine/iss/story.py`)
- **Problem:** `_cut()` only applies `loudnorm` when `render.loudness` is explicitly set (only `trip.py` sets it, not `plan_story()`), and camera audio sits at a flat 0.3 gain without music ducking.
- **Change:**
  - Default `loudness` to `-14.0` LUFS (`TP=-1.0`, `LRA=11`) for all rendered stories unless explicitly disabled (`loudness: false`).
  - When both camera audio and music are present (`camera_sound=True` and `songs`), apply subtle `sidechaincompress` ducking on the music bus triggered by the camera audio stream so speech/action peaks sit cleanly above the music without harsh jumps.

### 1.4 Segment-Cached Parallel Rendering (`engine/iss/story.py`)
- **Problem:** `_cut()` renders every shot sequentially in a single loop and discards all intermediate `.mkv` parts immediately, so changing 1 shot in the editor re-renders the entire video from scratch.
- **Change:**
  - Compute a deterministic SHA-256 cache key per segment from `(path, mtime, size, start, length, frames, speed, blend, mute, color_profile, lut_key, grade, look, aspect, fps, bars, photo_style, words, fade_in, fade_out, tones, camera_sound)`.
  - Store rendered segment `.mkv` files in `config.cache_dir("segcache")` (with automatic LRU pruning capped at 2 GB) and hardlink/copy cache hits in milliseconds.
  - Render uncached segments concurrently using `ThreadPoolExecutor(max_workers=render_workers)` (default: 2 on NVENC, `min(4, cpu // 2)` on CPU) while reporting accurate progress.

---

## Phase 2 — True "My Style" Engine & Closed-Loop Learning

### 2.1 Section-Level Style DNA (`engine/iss/style.py`)
- **Problem:** `style.profile()` collapses finished edits into 7 global medians and `grade_for()` only emits `eq=saturation:contrast`.
- **Change:**
  - Extend `study_video()` to align detected cuts with `shape.parts()` (when audio is present) to measure **per-section shot length distributions** (`intro`, `groove`, `drop`, `breakdown`), burst rate (cuts < 0.75s), and 3-way color stats (shadow/midtone/highlight warmth & luma + saturation/contrast).
  - Upgrade `grade_for()` to include warmth (`colorbalance`) and brightness/gamma matching alongside saturation and contrast.
  - Add **closed-loop learning from editor renders** (`style.record_edit_feedback(initial_plan, final_plan)`):
    - Stored in a new `style_feedback` table in `db.py` (auto-migrated).
    - Tracks deltas between auto-generated plans and user-rendered edits: preferred median shot length, preferred `look`, `bars`, `photo_style`, `fps`, `aspect`, `music_sync`, slow-mo usage rate, and whether the user tightened or lengthened cuts.
    - Blends learned editor feedback into `style.profile()` so the app continuously adapts to every edit you actually render.

### 2.2 Unify First-Try Cutting Under One Engine (`engine/iss/story.py`)
- **Problem:** Choosing `mode="mine"` in `plan_story()` sets `sync="tight"` and disables `rhythm=not mine`, bypassing `cuts.py` (`LAYERS` / `SONG` musicality) and `trip.py` polish.
- **Change:**
  - When `mode="mine"` and the user cuts to the beat (`cuts_to_beat=True`), keep dynamic musicality active (`sync="energy"` or section-matched `cuts.generate(..., level=style.level_for(mine))`) instead of forcing a rigid flat grid.
  - Apply learned Style DNA preferences (`look`, `bars`, `photo_style`, `fps`, `aspect`, section pacing) as defaults in `plan_story()` whenever the user hasn't explicitly overridden them in the request.
  - Hook `style.record_edit_feedback()` into `server.py` whenever a story is rendered from the editor after modifications.

---

## Phase 3 — Responsive NLE Editor & UI Polish

### 3.1 Fix Navigation & Editor Clutter (`web/index.html`, `web/posting.js`, `web/app.css`)
- **Fix bug:** Remove duplicate `id="navPhotos"` across 4 nav links in `web/index.html` (give each link its own unique ID or keep `navPhotos` only on Photos).
- **Double-buffered beat-accurate `playAll()` (`web/posting.js`):**
  - Replace single-`<video>` `setTimeout` playback with two `<video>` elements (`active` + `standby`).
  - Pre-load and pre-seek the next shot while the current shot plays; drive transitions via `requestAnimationFrame` synchronized to `allAudio.currentTime` (or `performance.now()` when silent) so rapid beat cuts stay locked to the music.
- **Live visual overlays in the preview monitor (`web/posting.js`, `web/app.css`):**
  - Render live CSS overlays over the preview player for cinema bars (`2.39:1`), aspect ratio frame (`9:16` / `1:1`), framed photo card on white, mood filter approximation, and active `words` titles so edits are visible immediately without waiting for a 10-second FFmpeg preview.
- **Tabbed Inspector & Streamlined Toolbar (`web/posting.js`, `web/app.css`):**
  - Deduplicate the top toolbar (remove duplicate `#edSongTop`, group secondary export/action buttons cleanly).
  - Organize the 15-field right sidebar into 4 focused tabs: **Shot**, **Auto-Cut**, **Look**, **Audio & Export** (remembering the active tab across redraws).
  - Add a compact toggle for the redundant vertical `#edList` shot table (collapsed by default when the visual strip is active, expandable with one click).
  - Add NLE keyboard shortcuts: `I` (set start), `O` (set end), `J / K / L` (rewind/pause/play).

---

## Phase 4 — Modularization, 3-Take A/B Drafting & Settings Polish

### 4.1 Codebase Modularization
- Extracted the FFmpeg rendering, LUT/smart-crop, segment cache, parallel render pool, audio mixing, and render-time estimation pipeline (~600 lines) out of `engine/iss/story.py` into `engine/iss/render.py` with full re-exports in `story.py` for zero breaking changes.
- Extracted the double-buffered audio-synchronized playback engine and live look CSS map out of `web/posting.js` into `web/editor_player.js`.

### 4.2 Instant 3-Take A/B Draft Generator
- Added `story.plan_takes()` and `POST /api/stories/{story_id}/takes` to generate 3 distinct unrendered cuts (**My Style**, **Lively · drop-driven**, **Calm · cinematic**) in under a second.
- Added an **✨ 3 Takes** button and A/B switcher pill bar in the Video Editor (`web/posting.js`) so you can compare all 3 cuts live with the double-buffered player before rendering.

### 4.3 Settings & Style DNA UI
- Exposed **Custom `.cube` LUTs folder** (`lut_root`) and **Parallel render workers** (`render_workers`) in `web/app.js` Settings.
- Updated `stylePanel()` in `web/app.js` to display closed-loop editor render counts (`edits_learned`) and per-section shot pacing (`intro`, `groove`, `drop`, `breakdown`).

### 4.4 Verification
- Verified with `engine/tests/test_revision.py`, existing engine suites (`test_style.py`, `test_compose.py`, `test_rhythm.py`, `test_v4.py`, `test_layout.py`), and `node --check` across all web modules.
