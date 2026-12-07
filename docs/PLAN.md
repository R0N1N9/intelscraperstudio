# Plan

## Goal

Shoot, then plug in the card. Everything after that is automated up to one approval tap:

- import and back up the footage
- cull the clips
- color-correct log footage
- cut Shorts, Reels and YouTube videos to music
- write titles and captions
- write a blog post
- post on a schedule

## Decisions so far

| Topic | Decision |
|---|---|
| Hardware | Windows PC with an NVIDIA GPU. Footage from a Sony A7C (S-Log3) and a DJI Mavic 3 (D-Log M). |
| Outputs | YouTube Shorts first, then Instagram Reels, full YouTube videos, and a blog/portfolio. |
| Posting | Always ask before posting. |
| Look | No presets yet. Start from a chosen look and learn from the user's adjustments. |
| Audience | Personal tool first; possibly a product later. |
| Name | intelscraperstudio |
| Design | Minimal graphite UI with one amber accent and quiet tactical touches: topographic background, coordinates, viewfinder marks, and an aperture-iris logo. The clickable mockup is in [`design/mockup.html`](design/mockup.html). |

## Architecture

- **Engine:** Python, running on the user's PC.
  - FFmpeg for decode, encode and color. Uses the NVIDIA GPU via hardware decode and NVENC.
  - OpenCV for clip analysis and librosa for music analysis.
  - SQLite for the catalog.
- **Interface:** a local web UI served by the engine at `127.0.0.1`.
  - It is plain HTML, CSS and JS with no build step.
  - It can later be wrapped in Tauri as a native Windows app without changing the UI.
- **AI writing (step 4):** the Claude API, given frames from the footage and the shoot's metadata, for titles, captions and blog drafts.

## Steps

### 1. Import, review and music library: done

- [x] Card detection, verified copy to library and backup, dedupe, shoot grouping
- [x] Metadata from ffprobe, Sony XML and DJI SRT (camera, log profile, GPS, exposure)
- [x] Clip scoring (focus, steadiness, light), verdicts with reasons, best moment, near-duplicates
- [x] Thumbnails and 540p preview files (NVENC when available)
- [x] Review screen with keyboard culling and user overrides
- [x] Music folder import: tempo, beats, octave correction, energy, sections, estimated vibe
- [x] Settings: library and backup folders, verify copies, previews, shoot gap
- [x] Test suite on synthetic cards and songs

### 1b. Drives and stories: done

- [x] External drives detected; indexed in place with no copying and no writes to the drive
- [x] Fast fingerprints (size + head + tail), re-linking when a drive letter or folder changes
- [x] Scenes inside a shoot from breaks in time and GPS distance
- [x] Story per shoot: best moments of kept clips, aerial opener, strongest clip last, photos with a push-in
- [x] 1080p30 render with scene fades, optional song with cuts on beats, camera sound underneath
- [x] Optional automatic run when a drive is plugged in
- [x] Stories screen, `index` command, tests on a synthetic drive

- [x] Typed requests: built-in rules, optional local language model (Ollama), optional local content search (CLIP)
- [x] Vertical and square output, pace, looks, music mood, clip filters
- [x] Post pack per story: thumbnail, title, caption, hashtags; editable; copy-and-open posting
- [x] Editing style learned from finished videos (cut timing, beat-sync, length, format, colour); My style / Recommended switch
- [x] Music sync modes: off, loose, on the beat, every N beats, follow the song's energy; song starts on its first beat
- [x] Photo review: scoring, burst grouping, non-destructive edits, export with caption and hashtags
- [x] Photo sorting: genre (local CLIP), looks score (LAION aesthetic predictor v1), best of each set of similar
  shots, EXIF (time, camera, GPS), national park lookup from bundled NPS boundaries

Stories are a first, rule-based cut. Step 2 replaces the quick log contrast boost with real LUTs and
adds the fuller cut-to-music engine, looks and vertical output on top of the same plan format.

### 2. Cutting room: next

- [ ] Log to Rec.709 conversion: Sony S-Log3/S-Gamut3.Cine LUT, DJI D-Log M LUT
- [ ] Looks (Natural, Golden, Moody, Soft film) on top, learning from adjustments
- [ ] Cut-to-music engine:
  - cuts land on the song's beats and section changes
  - cut-length modes: dynamic (default), longer holds, short cuts
  - target length, or match the song
- [ ] Edit sets: same vibe with different songs, or one edit per vibe
- [ ] Vertical reframing (subject tracking), stabilization, title and captions
- [ ] Render with NVENC: 9:16 Short/Reel and 16:9 full video

### 3. Editing, approval and publishing: done (manual posting)

- [x] Video editor: reorder, trim, add and remove clips; song, beat sync, format, look; renders a new story
- [x] Approve-posts queue: platform, words, approve / skip, post now (copy + open upload page), mark posted with link
- [x] Posting schedule: suggested times, one per platform a day, in-app reminders, `.ics` calendar export
- [ ] ~~YouTube Data API / Instagram Graph API upload~~: dropped. The user chose no API credentials;
  posting stays manual.

### 4. Writing and blog

- [x] Timeline export for DaVinci Resolve (FCP7 XML pointing at the original clips)
- [x] Composition read for photos and clips (horizon tilt, subject placement, cut-off subjects)
- [x] A-roll and B-roll by listening (Whisper on this PC), footage for a topic, rough cut for Resolve
- [x] Script per story (local model or template), `.srt` subtitles, burned-in captions, offline voiceover (Piper)
- [ ] Speech-to-text for footage where someone talks: subtitles from what was said, and A-roll / B-roll
  sorting for video essays (talking clips as the spine, cutaways matched to the words)
- [x] Blog drafts from the shoot's facts: local language model (Ollama) when running, otherwise a template
- [x] Blog/portfolio as a generated static site; only files the app wrote are ever changed
- [x] Photo culling and basic edits (done in step 1b; raw files need real-file testing)

## Known limits in step 1

- **Scoring thresholds** are tuned on synthetic test clips. They will need a pass on real A7C and Mavic 3 footage.
- **Vibe estimates** are rule-based. Correcting a song's vibe in the Music library is the intended workflow.
- **Tempo:** a very slow song (about 62 BPM or less) can still read at double speed. Use the ½× button.
- **Requests:** the built-in rules ignore wording they don't know rather than guess. The local-model and
  content-search paths are tested with a stand-in model server and a real CLIP run on test images, not yet on
  real footage or a real Ollama model. Auto hashtags from picture content are suggestions to check.
- **My style** copies what can be measured from the finished file: timing, format, music mood and overall colour.
  It does not learn which kinds of shots you pick, your transitions, titles, speed ramps or sound design. Cut detection
  sees hard cuts; dissolves are mostly missed. Tested on synthetic edits with known cut timing, not on real uploads.
- **Vertical output** crops the centre of the frame; it does not follow the subject yet.
- **Posting** is manual by design (copy caption, open upload page, mark posted). Reminders only fire while the app is
  open; the calendar file covers the rest. Suggested times are general rules of thumb.
- **Video editor** works on whole clips in a list, not on a timeline with transitions, titles or speed changes. Scenes in
  an edited story follow the clips' original scene labels.
- **Resolve export** is checked for structure (well-formed FCP7 XML, frame-accurate in/out points, real file
  links) but has not been opened in DaVinci Resolve itself yet. Sources at 23.976 or 59.94 fps on the 30 fps
  timeline may land a frame off.
- **Drag and drop** was tested with a stand-in for the browser's drop event, not with a real drag from File Explorer.
  A folder nested more than five levels deep, or on a network share, is not found and falls back to the picker.
- **Composition** is rules of thumb, tuned on about 70 photos. It only reports a horizon it is sure of (open sea or
  flat land right across the frame), so tilted horizons behind trees, hills or buildings go unremarked, and a long
  straight roofline can pass for one. A "subject" is only judged when the model outlines it crisply, which leaves
  most landscapes with a neutral 70. It does not know about faces, eyes, leading lines, looking room or balance.
- **A-roll and B-roll:** a clip is A-roll when speech fills 30% of it with at least 8 words, so a piece to camera
  with long pauses, or talking under loud wind or music, can land in B-roll (and a voice in the background can
  make B-roll look like A-roll). Topic matching of speech is by words, not meaning, unless Ollama is running.
  Checked with a synthetic voice and one real model run, not yet with real interviews or other languages.
  The rough cut places cutaways by a fixed rhythm, not by what each sentence says.
- **Scripts and voiceover:** the script writer only has the shoot's facts, so drafts are plain until you add what
  happened. It does not hear speech in your clips yet, so subtitles are the narration you write, not a transcript.
  Captions are one style (white, bold, low in the frame). The Piper voice is one English voice; the Windows and
  macOS voice paths are written but have not been run on those systems. A line longer than its slot is sped up
  by at most a third and flagged.
- **Photo sorting:** genre accuracy was 59 of 67 on a small labelled set of real photos; ambiguous pictures (a
  portrait taken in a street market) can land in either genre, and unsure ones go to Other. Macro and Aerial were
  barely covered by that set. The looks score is a general taste model, not your taste, and does not check for
  closed eyes or a missed moment. Park boundaries are simplified to about 300 m and cover U.S. National Park
  Service sites only: no state parks, national forests or parks in other countries. A borrowed position is a
  guess. EXIF was tested on files written by the test suite, not yet on real A7C or Mavic 3 photos.
- **Photos:** scoring thresholds come from synthetic pictures and need a pass on real ones. Raw support through
  `rawpy` is written but has not been run on a real ARW or DNG. Crops are from the centre only; there is no
  straighten, local adjustment or noise reduction.
- **Stories:** scenes need GPS to notice a change of place; without it only the time gap is used. Photos are dated
  by file time, raw photos (ARW/DNG) are skipped, and vertical clips are letterboxed rather than reframed.
- **Big drives:** indexing is quick, but scoring decodes every clip once, so a full archive drive takes a while
  the first time. It resumes where it stopped. Turn off preview files in Settings to save time and disk.
- **Plug-in automation** only runs while the app is open, and on Windows an internal second disk also appears as a drive.
- **Timestamps:** DJI clips store local clock time without a timezone, so the PC's timezone is used to place them on the timeline.
- **Find & build:** subject matching by look needs content search and only covers items it has already looked at
  (the screen offers to look at the rest). Match thresholds were measured on about 70 real photos; expect an
  occasional look-alike. Without content search a subject matches names, places and spoken words only.
- **Devices** come from what the file records. Video from cameras that write no model (many action cameras,
  re-encoded files) shows as Unknown camera; a file name such as `PXL_` or `GOPR` is used as a hint.
- **Photo touch-up** is tone, colour, level, grain and sharpening for the whole frame. It does not retouch
  (remove objects, skin, sensor dust), correct lens distortion or perspective, or embed keywords in the file
  (caption and hashtags are written beside it). The stock checklist cannot see faces, logos or releases.
  Horizon levelling only applies where a true horizon was found. Night scenes and low-key pictures are not brightened.
- **Stopping a job** takes effect at its next progress step, so one long step (a single big file) finishes first.
- **Composed music** is rule-based synthesis: a fixed four-chord loop per vibe with small variations per track.
  It has not been judged by ear in testing (only measured: level, tempo, length), so expect plain results.
- **Voice recording** uses the browser's microphone, which works on the app's own address (127.0.0.1). It was
  tested with a simulated microphone, not a real one. A take that runs past its line is sped up by at most 12%.
- **Cut marks** are taken at the moment the tap reaches the browser, with no correction for reaction time or
  audio output delay (Bluetooth speakers can add a noticeable one). Snap to beat or half speed helps.
- **Clean up** handles photos only (not video clips), and each file on its own: the raw and JPEG of one shot are
  judged separately, and sidecar files (.xmp) are not moved with their photo.
- **Sound effects** are rule-based synthesis and have not been judged by ear in testing (only measured: level,
  length, no click where a loop repeats). Automatic atmosphere relies on the image model's guess of what a
  picture shows. Exported editor timelines do not carry sound effects or a second song.
- **Several songs**: songs are matched to a part by tempo only, and a part is never shorter than 20 seconds.
- **Title thumbnails** take a frame from the finished video, so the frame carries the video's crop and colour.
  Frame matching uses the image model's guess; one frame per shot is offered, not every moment. The looks all name
  Arial, which the computer substitutes if it does not have it.
- **Fonts**: `.ttf` and `.otf` only (no `.woff`, no font collections). A family is found by the name inside the
  file, so two weights of one family imported separately appear as one or two entries depending on how the font
  was named. Caption place, size and font are chosen when making the narrated version and are not stored with
  the script, apart from a line's own place.
- **Fonts from the web**: a Google Fonts name fetches that family's regular weight only (no bold or italic
  file), and the name must be spelled as Google has it. A pasted link must lead straight to the font file or
  .zip; a font site's web page is not read. Licences are not checked by the app.
- **People and standouts** are estimates from the same small image model that sorts genres. People far from the
  camera are missed, statues and paintings of people count as people, and "interesting subject" is the model's
  guess, not taste. They are for a first sort. Exporting a set does not call any AI service; you hand the
  folder over yourself.
- **Time range**: the strip always spans the first to the last photo of the shoot or library in view, so a library
  that spans years has coarse bars; pick a shoot first for a finer strip.
- **Exporting one clip** re-encodes it to 1080p at 30 fps like a story does; it is not a copy at the camera's own
  resolution. Log footage gets the same quick normalise as previews, not a LUT.
- **Usage meters** need `psutil` (in requirements.txt; without it they stay hidden). On Windows a helper program
  that starts and ends between two readings (2 seconds apart) is not counted. Disk read and write speed is not shown.
- **Video and photos, woven**: photos keep their own order and clips theirs, but a photo is no longer exactly
  where it fell in time; photos taken away from any filming join the nearest scene that has film. A shoot's photos
  are thinned so they never outnumber its clips. Stories made from a hand-picked selection are not woven.
- **Loading bar**: it shows that the app is waiting, not how far along it is; a search does not report progress.
- **Kinds of device** are decided from the device's name. A phone video that was sent through a chat app or
  re-saved by an editor has usually lost its make and model and shows as an unknown device. A DJI file that names
  no model and is not a drone's counts as an action camera. Indexing started by plugging a drive in takes every kind.
- **A subject and what surrounds it** depends on content search finding the subject at all: it matches what a
  frame looks like, a shoot or file name, or words spoken in the clip. It does not know who "me" is. Check the
  matches and deselect what does not belong before making the video.
- **Device mix**: a file whose device is unknown counts as a camera. With your own mix, the kind with the least
  footage for its share sets the size of the cut, so a small share of a kind you have little of can make a short video.
- **Editor drag and drop** uses the mouse; on a touch screen use the arrows.
- **Import time range**: the timeline in the dialog goes by each file's date on the drive, which is quick to read;
  what is taken in goes by the time recorded inside the file. The two can differ for files that were copied or
  edited later. Every new file is still opened once to read its recorded time, so a narrow range on a very large
  drive saves the scoring time, not the look-through.
- **Variety and extra cuts** judge pictures, not meaning. Look-alike is measured on one frame per clip (the one
  content search looked at), so two different moments of one long take can still resemble each other; extra cuts
  are chosen for steadiness, focus and light along the clip, not for what happens in them.
- **The map** is a coarse outline (countries, US states, large lakes, about 1,250 cities). It shows where things
  are, not streets: close in, a city is a label and your dots. Files with no position and nothing shot near them
  in time cannot be placed; the app does not guess a place from what a picture looks like. A box cannot cross
  the 180° meridian when drawn by hand.
- **Shot sorting** uses a handful of written phrases per sort against the vectors content search keeps. It is a
  rough sort, wrong for some pictures, and "things happening" is judged from a single frame, not from motion.
- **Camera-move matching** reads moves at about 8 frames a second from a small copy of the picture. A whip pan
  so fast that neighbouring frames share nothing is inferred from the frames beside it and may be missed. It
  matches direction only, not speed, and has been checked on generated pans, not on real handheld footage.
- **Speed in the Resolve export** is written as a Final Cut Pro 7 time-remap filter. It has not been opened in
  Resolve or Premiere here; if a re-timed shot arrives at normal speed, the in and out points are still right.
- **The Claude round trip** depends on the reply following the format. The app repairs what it can and names
  the rest; it cannot judge whether the plan is a good one.
- **Extend** only draws on footage shot within six hours of the story; a story whose surroundings are used up
  ends shorter than asked, and says so.
- **Not built yet:** per-video cut timelines in the Music library, and a cut timeline with speed and music
  stretches inside the Video editor (the editor still lists shots; speed set elsewhere is carried through).
