<p align="center"><img src="web/icon.svg" width="120" alt="intelscraperstudio logo"></p>

<h1 align="center">intelscraperstudio</h1>

<p align="center"><b>A local studio app for photographers and videographers</b>: import and back up camera cards, score every clip, analyse your music library, cut stories to it, and queue them up to post.</p>

<p align="center"><img src="docs/screenshots/review-clips.png" alt="Review clips screen: a scored shoot with keep / reject verdicts and the clip detail panel" width="900"></p>

A personal studio app for photographers and videographers. You shoot, then drop in the raw
footage. It imports and backs up your cards, scores every clip, learns your music library, cuts
Shorts, Reels and YouTube videos to your music, writes the captions, and lines them up for you to
approve and post yourself.

Built for a Windows PC with an NVIDIA GPU, a **Sony A7C** and a **DJI Mavic 3**, but works with
any camera that records MP4/MOV.

> **Status:** import, review, stories, the video editor, post approval, the schedule and the
> blog/portfolio site are built and tested. Posting itself stays in your hands: the app never
> logs in to YouTube, Instagram or TikTok. See [docs/PLAN.md](docs/PLAN.md).

## What works today

**Today: what to shoot for stock, then approve what goes out**
- A shoot brief for the day ahead: three subjects plus an indoor one if the weather turns, each with angles, Sony A7C photo and video settings, the focal length on one of *your* lenses, and the orientation to shoot.
- Every reason is something the app checked, never an invented figure: golden and blue hour worked out for where you are; the US National Weather Service forecast (free, no key); holidays against Adobe's advice to submit seasonal work two to three months ahead; how many Stock files you already have of each kind; and, with an optional free Adobe Stock API key, how many files Adobe has for a subject and how many of its 30 most downloaded were added in the last year. Fog, rain and snow subjects are only suggested when the forecast has them.
- A morning alert to your phone through [ntfy](https://ntfy.sh) (free app; pick a long topic name).
- Plug in the camera (A7C: USB Connection set to Mass Storage) or its card, and with *import on plug-in* switched on the card is copied, verified, scored and tiered, and your phone is told what is waiting. Nothing is exported or uploaded at that point.
- *Waiting for your review* lists the Stock picks with their titles and keywords. Untick or move any to Social or Portfolio, then *Approve and send*: touch-up, titles, keywords, the agency CSVs, and upload to the agencies you switched on. Portfolio files are never sent to microstock, and you still press Submit in each agency's portal.

**Import**
- Detects camera cards when you plug them in (Sony `PRIVATE/M4ROOT`, DJI/any `DCIM`).
- Copies footage into your library folder plus an optional backup folder on another drive.
- Hashes every file while copying, then re-reads each copy to verify it.
- Skips anything already imported, so importing the same card twice is harmless.
- Never changes, renames or deletes anything on the card.
- Groups clips into shoots by time, so one evening of A7C and drone footage becomes one shoot.

**Drives, indexed in place**
- Plug in an SSD and it shows up on the Studio screen next to camera cards.
- *Index & build stories* catalogs every photo and video where it sits. Nothing is copied, and nothing on the drive is created, changed, renamed or deleted: thumbnails, previews and the catalog live in the app folder on your PC.
- Files are recognised by size plus their first and last 256 KB, so a large drive is indexed without reading every byte. If the drive comes back under a new letter, or you move files around on it, the catalog follows them.
- Turn on *Build stories when a drive is plugged in* in Settings and the whole thing runs with no clicks while the app is open. It is off by default so a backup drive isn't crawled by surprise.

**Videos.** One finished video per shoot, cut automatically:
- A shoot is one stretch of time. Inside it, a break of 20 minutes or a move of about 500 m (from GPS) starts a new scene.
- Rejected clips and weaker duplicate takes are left out. Each remaining clip gives its best moment; JPG/TIFF/HEIC photos are held for a few seconds with a slow push-in.
- Scenes run in the order you shot them. A scene opens on its aerial shot when there is one, and the story ends on the strongest clip of the last scene.
- Everything is conformed to 1080p30, log footage gets the same quick contrast boost as the previews, scenes dip through black, and a song from your music library sits underneath with cuts nudged onto its beats.
- Videos are saved to the Stories folder on your PC. The app refuses to write them onto the drive the footage came from.
- Change a keep or reject in Review clips and press *Build again* to recut.

**Describe the edit.** Type what you want on the Videos screen, for example
*"45 second vertical reel, fast cuts, drone only, energetic music"*. Nothing here uses a paid service or sends footage anywhere.
- **Built-in rules** (always on) understand length, pace, vertical / square / widescreen, music mood or no music, drone only or no drone, photos, time of day, best-first or reverse order, black and white / vivid / warm / cool, and muting camera sound. The chips under the box show how your request was read before you build.
- **A local language model** takes over for free-form wording when [Ollama](https://ollama.com) is running with any chat model. Its answer is checked field by field, and the rules fill in whatever it leaves out. Set `prompt_model` in `config.json` to choose a model.
- **Content search** lets you ask for what is in the shot (*"the waves"*, *"no people"*). It is one 155 MB download of an open image model (CLIP ViT-B/32, MIT licence) that runs on your CPU and looks only at the thumbnails already made.

**Photos.** A review screen for stills, with the same keys as clip review (<kbd>K</kbd> keep, <kbd>X</kbd> reject, <kbd>U</kbd> undo, arrows to move).
- Every photo is scored on focus and light and given a keep / close call / reject verdict with reasons. Blurred, black and badly exposed frames are rejected, and rejected photos stay out of stories.
- **Composition** is read for every photo and for each clip's best moment, and shown as a 0-100 score with its reasons: whether a sea or flat-land horizon is level (the tilt is measured to a fraction of a degree) and where it divides the frame, and whether the main subject sits on a third or the centre line or is cut off by the edge of the frame. The subject is found by a small open model that ships with the app (U2-Net, Apache-2.0, 4.6 MB; it needs the content search packages). Composition is taste, so it never rejects a shot: it is advice, and it counts for a quarter of the choice between similar shots. Press *Sort photos* to read photos and clips that were analyzed before this existed.
- **Sorted by genre**: Landscape, Portraits, Street, Wildlife, Architecture, Aerial, Night sky, Macro, Floral, Still life, Food or Other (photos already sorted are sorted again once, so Floral and Still life show up). Filter by genre across one shoot or the whole library (*All photos*), and correct any photo's genre by hand. Genres need content search turned on (the one-time 155 MB image model); drone photos are sorted as Aerial either way.
- **Best of each set**: bursts, and the same view recomposed within ten minutes on the same camera, form a set. The pick comes from the middle half of the set (its first and last frames are the walk in and the walk out, and are never taken while a middle frame will do), with the subject not cut off or against an edge; among those it is the frame that is sharp, well lit, best composed and scores highest on *Looks*, a 0-100 score from LAION's open aesthetic predictor (trained on how much people like a picture), running on the same local image model. The others are held back as close calls with the reason shown. *Best of each set only* hides them; *Show the set* compares them. Without the image model, sets are bursts picked on sharpness and light.
- **Export a selection, as a zip or as the files**: on *Review clips* and *Photos*, select two or more (Ctrl-click, Shift-click, or drag across) and press *Export as a zip* or *Export the files*. Copies of the files, exactly as they are, go into one zip or side by side into a new folder, in the order shot, in a folder you choose (the *Exports* folder inside your Stories folder if you choose none; never a folder your footage was indexed from); the folder opens when it is done. The originals are only read, and an earlier zip of the same name is never written over.
- **National parks**: every photo and clip is matched against National Park Service boundaries that ship with the app (all 63 national parks, plus national monuments, preserves, seashores, lakeshores and recreation areas), so it works offline. Filter by *Any national park* or one park. A photo with GPS in its EXIF is placed exactly. A camera without GPS (an A7C not paired with your phone) borrows the position of the nearest GPS-tagged file in the same shoot, such as drone footage or a phone photo, taken within an hour, and the photo says it was estimated.
- EXIF is read from JPEG, TIFF and TIFF-based raws (ARW, DNG, NEF, CR2): camera, lens, exposure, the time the photo was taken and GPS. Shoots are grouped by when photos were taken, not by file dates.
- Nothing is moved or renamed: sorting lives in the app's catalog, and the drive stays as it was.
- Edit with auto enhance (a restrained white balance, tonal range and clarity fix), exposure, contrast, colour, warmth, black and white, and a centre crop to 4:5, 1:1, 3:2, 16:9 or 9:16. *Hold for original* compares.
- Edits are stored as settings. Your original files are never changed, on the card, the drive or in the library.
- *Export* writes a new JPEG (full size, or 1080 px wide for Instagram) to the Photos folder on your PC, with a caption and hashtags beside it.
- **People**: every photo is checked for people, whatever its genre. *With people* shows portraits, street scenes and a friend in front of a view together, and a picture that is mostly a person is sorted under Portraits.
- **Standouts**: each photo also gets a score for how interesting its subject looks. *Order* lists the photos by standouts first (composition, looks and subject together), best composition, most interesting subject, best looking, or sharpest. Photos sorted before this was added are sorted again once, on the next start.
- **A stretch of time**: the *When* strip shows bars for how many photos were taken when, with the whole stretch highlighted between two brackets. Narrow it any of four ways: drag a bracket in, drag across the bars, click where it should start and then where it should end, or set the *From* and *To* dates (a calendar; with times when the stretch is under three days). *Whole range* or Escape shows everything again. It works for one shoot or all photos, and the Review screen has the same strip for clips.
- **Export a set**: *Export…* copies the photos in view (after genre, place, people and time filters) into one new folder in `Sets` inside your Photos folder: all of them, the keepers, the best of each set, or the top standouts, at small (1280 px), 2048 px or full size. `manifest.csv` and `manifest.json` in that folder list date, camera, genre, place, people, every score, the set each photo belongs to and the path of the original, so the folder can be handed to another tool or a stronger AI model to sort further.
- JPEG, PNG and TIFF work out of the box. Raw files (ARW, DNG and others) need the optional `rawpy` package (`pip install rawpy` in the app's `.venv`); HEIC is not readable yet.

**Your editing style.** Point the Videos screen at a folder of videos you have already finished and it studies how you cut:
- how long you hold a shot, how you open and close, and how many cuts a minute;
- whether your cuts keep time with the music, and the mood of the music you use;
- your usual length and format, and how saturated and contrasty your finished picture is.

A switch on the Videos screen chooses between **Recommended** (the tool's own cut) and **My style** (shot lengths, opener and closer, length, format, music mood, beat-cutting and colour taken from your videos). Each story is labelled with the mode it was built in, and a typed request still wins wherever it is specific. The videos are only read, and you can remove any of them from the profile. For YouTube uploads, use your exported files or the downloads YouTube Studio offers for your own videos; the app does not fetch from YouTube itself.

**Rendering, colour and sound.** Footage shot in a log profile (S-Log3, S-Log2, D-Log, D-Log M) is converted with a colour table made for that profile, with highlights that roll off instead of clipping; put your own `.cube` files in a folder and name it under Settings to use those instead. Vertical and square videos are cropped around the subject the app found in each shot (clips analyzed before this get theirs noted once, in the background, from the small pictures the app already keeps). Shots render side by side and are kept, so changing one shot in the editor does not render the others again. Every video is set to one loudness (-14 LUFS) with a single fixed gain, so nothing pumps, and the music dips only while someone is talking in a shot, not for wind or waves. Narration lines are set to one speaking level above the music.

**My style, continued.** Besides your finished videos, My style learns from videos you change in the editor and render: only what you changed counts, and a video worked on several times counts once. Where your videos show how long you hold shots in the quiet, moving and loudest parts of a song, new cuts in your style follow that. In the editor, *3 Takes* builds three cuts of the same footage to compare; *Your cut* or Undo brings back the video as it was, with its look, format and song.

**Cutting to the music.** *How cuts follow the music* in Settings (or a phrase in your request) picks one of:
- **Off**: cut where the clips say and ignore the beat.
- **Loose** (default): keep the planned shot lengths, nudging each cut onto a nearby beat.
- **On the beat**: every shot lasts a whole number of beats. *"cut every bar"* or *"every 2 beats"* fixes the count.
- **Follow the energy**: on the beat, with long holds where the song is quiet and quick cuts where it is loud.

The song starts on its first beat so the opening frame lines up with it, and each story notes how many cuts landed on a beat. If the tempo was read at half or double speed, fix it with the ½× / 2× buttons in the Music library and build again.

**Ready to post.** Every story is saved with a thumbnail (`.jpg`) and a title, caption and hashtags (`.txt`) beside the video.
- Hashtags come from your cameras, drone use, time of day and, with content search on, what the footage shows. The caption is written by the local language model when there is one, otherwise by a plain template.
- Edit all of it in the app. *Open YouTube upload* / *Open Instagram* copies the caption, opens the video's folder and opens the upload page, so posting is a drag and a paste.
- The app never posts for you, and needs no account or API key anywhere.

**Video editor.** Open any story with *Edit* (or the Video editor screen):
- reorder clips, change where each one starts and how long it runs, take clips out or add any clip from the shoot, including ones the automatic cut left out;
- scrub the preview, pause, and use *Set start here* / *Set end here*; *Play this cut* plays just that piece;
- change the title, format (16:9, 9:16, 1:1), look, song, how cuts follow the beat, and whether the camera sound stays.

*Render* makes a new story with its own post pack; the original is kept. Every value is checked on the engine side, so a start or length past the end of a clip is pulled back in.

**Script, subtitles and voiceover.** Press *Script* on any story:
- *Write a draft* writes one narration line per scene, sized to fit the time it has. With Ollama running, a local model writes it from the shoot's facts (date, place including the national park, time of day, what the pictures show) and your own note on what the video is about, in a tone you pick. Without it, a plain template does. It only knows those facts, so the story and the feeling are yours to add: every line is editable, with a count of words written against words that fit.
- Saving writes an `.srt` subtitle file beside the video, which YouTube and most players accept.
- *Make narrated version* saves a new story with captions burned into the picture, a spoken voiceover, or both. The music and camera sound dip under each spoken line. The original story is kept.
- The voice is [Piper](https://github.com/OHF-Voice/piper1-gpl), an offline voice the launcher installs when it can, with the LJ Speech voice (one 61 MB download; its recordings are public domain, so there is no licence question when you publish). Without Piper, the voice built into Windows or macOS is used. Nothing is sent anywhere.

**Finish in DaVinci Resolve.** *Resolve* on a story saves a timeline file (`.xml`, Final Cut Pro 7 XML) beside the video. In Resolve, *File → Import → Timeline* opens it as a normal timeline built from your **original** clips, in the story's order with the same in and out points, camera sound on one audio track and the song on another. Everything stays editable there: trim, slip, reorder, grade. Clips arrive ungraded (log stays log). The app's quick look, scene fades, photo push-ins, captions and voiceover are not carried over; import the `.srt` for subtitles. The drive the footage is on has to be connected when you open it. Premiere Pro reads the same file.

**Music categories.** On the Studio screen, click a category (Cinematic, Energetic, Chill, Dreamy, Nostalgic, Adventure) to list its songs. In the music library each song shows the categories it is filed under; the first is its main one, set by the app's guess until you change it. *Move or copy* on a row moves the song to another category or files it under a second one, the × on a category removes it, and dragging a song's name onto a category moves it there (hold Ctrl to copy). A story asked for "chill music" picks from every song filed under Chill. Click or drag anywhere on a song's timeline to play from that point, like a streaming player; the arrow keys skip five seconds. The search box finds songs by title, artist, album, genre or file name (read from each file's tags), and the list can be sorted by title, artist, album, length, tempo or energy and filtered by tempo and length. After halving or doubling a tempo, *Reset* puts back the measured value.

**Find & build.** One box searches the whole library by time, subject and device, in any mix: `Dec 2024`, `surfing last summer`, `drone sunsets 2023`, `photos of waterfalls`, `pixel june 2025 to august 2025`. A time can be a day, month, season, year, a stretch between two of those, or `last 3 months`. Month and device buttons do the same with a click. Subjects are matched against shoot names, places, file names and words spoken in a clip, and, when content search is on, against what each picture shows. Everything found is listed with what can go into a video already selected; click a picture to take it out or put it back, then *Make the video* cuts one story from the selection, even when it spans many shoots. Add a line such as "vertical, fast cuts, chill music" to steer the cut. Another program can plan the cut itself through `POST /api/find/story`: `ordered: true` plays the clips in the order of `ids` (a clip may repeat, and both takes of a shot can be used), and `cuts` gives a start and length per clip, clamped to the clip; beat sync still moves each cut to a nearby beat.

**Devices.** Every file is filed under the camera, drone or phone that shot it, read from the file itself: the make and model a photo records (EXIF), the phone model stored in iPhone and Android videos, a DJI flight log, a Sony sidecar file. The Find screen lists each device with its counts and filters by it.

**Photo touch-up.** *Auto touch-up* on a photo works out an edit for that picture: neutral white balance, full tonal range without clipping the highlights, a level horizon (trimmed to fit), grain reduction when the picture needs it, brightening when it is underexposed, and light sharpening. It lists each change it made; click a change to read what it means, see the control behind it highlighted, and hold a button to see the photo without that one change. Every part stays adjustable with the sliders. *Before and after* shows the original and the edit side by side. *Touch up keepers* does the same for every kept photo you have not edited yourself. A stock-library checklist shows what a technical review looks at (size of at least 4 megapixels, focus, clipped highlights or shadows, grain, a level horizon) and what only you can judge (model releases, logos and property). It is a guide, not a guarantee of acceptance. Originals are never changed; exports are new JPEG files.

**Clean up weak photos.** From the Photos screen, *Clean up weak photos…* lists every photo that could go: the rejected ones (blurry, badly exposed) and, for a set of shots of the same view such as a tripod interval series, the frames that lost to the best one, each shown with the frame kept instead. This is the only part of the app that changes your own photo files, and it never acts on its own. Step 1 moves the photos you leave ticked into a folder named `To delete - intelscraperstudio` on the same drive (and their backup copy, on its drive); nothing is deleted, the folder can be opened in your file manager, and any photo can be put back where it was. Step 2 deletes what is in that folder for good, only after you type DELETE. Photos you marked Keep, exported or used in a video are never offered, and a photo whose drive is not connected is left alone. Deleting bypasses the Recycle Bin.

**File types.** On the Studio screen, *File types to bring in* lists every video, photo and music type the app reads, with a checkbox each. Untick a type (say `.tif` or `.dng`) and Import, Index a drive and Import music skip it from then on. Files already in the library are not removed.

**Jobs.** A waiting job can be cancelled and a running one stopped (it stops at its next step and keeps what it already finished). Any job can be paused and resumed: it waits at its next step and carries on from there, and while it waits the jobs queued behind it run; resumed, it takes the next turn. A pause lasts only while the app is running; closing the app ends the job, with what it finished kept. Every job shows the time it has spent working so far (pauses left out), and how long it took once it is done. Finished jobs can be removed from the list one by one or all at once; that deletes nothing they made.

**Photo reels.** On the Find screen, find the photos you want (a month, a subject, a device), press *Photos only* or click the ones to use, and *Make the video* stitches them into a short video. Choose how long each photo stays, tick *Camera shutter sound* for a click as each photo comes in, and photos you edited or touched up appear with their edit. The same options work when clips and photos are mixed.

**Music for a video.** When you make a video from the Find screen, pick a song from your library, let the app pick one, use no music, or have it compose a new atmospheric track for a vibe (cinematic, energetic, chill, dreamy, nostalgic, adventure) cut to the length of the video. The Music library has the same *Compose a track* button. Composed tracks are synthesized in the app from simple tones (a pad, bass, plucked notes and a light beat over four chords), use no samples or recordings, and are saved in your music library like any other song. They are a simple bed under pictures rather than a finished song.

**Cuts and the music.** How cuts follow the song is a choice: *Off*, *Loose* (nudged onto nearby beats), *On the beat*, *Follow the energy* (quicker where the song is louder), *Every beat*, *Every 2 beats*, *Every bar*, *Every 2 bars*, or *On my marks*. *Follow the energy* is what a new video uses unless you choose otherwise: every cut on a beat, short shots where the song is loud, longer holds where it is quiet. Settings that still held the older *On the beat* default move to it once; choose *On the beat* again in Settings and it stays. Set it for every video in Settings, per video on the Find screen and in the editor, or type it ("cut every bar", "cut on my marks").

**Sound effects.** The app has a small library of sounds for atmosphere and transitions: wind, ocean waves, rain, a stream, birdsong, city hum, night crickets and a campfire, plus a whoosh, a riser, an impact, a chime and a camera shutter. Listen to them under *Sound effects library* at the bottom of the Music screen. They are synthesized in the app from noise and simple tones (no recordings), so they are plain but free to use anywhere; to use your own recordings instead, choose a folder of sound files in Settings and they appear in the same list.
- *Automatically:* tick *Add sound effects where they fit* when you make a video (or turn it on for every story in Settings). An atmosphere goes under shots that have no sound of their own (photos, drone shots, or every shot when the camera sound is off) when the picture shows what it is; this needs content search turned on, otherwise only drone shots get wind. A whoosh crosses each change of scene, and a riser leads into an impact where the song lifts the most, if a cut is near it.
- *By hand:* in the editor, pick a sound, press *Add at clip N*, and set when it starts, how long it runs (atmosphere) and how loud it is. Effects the app placed are listed there too, so you can change or remove them.

**Music in and out.** Choose how the music comes in (straight in, soft to loud over 3 seconds, or a slow build over 8) and how it goes out (quick, loud to soft over 2½ seconds, or a long fade over 6): in Settings for every story, on the Find screen per video, or in the editor. A fade never takes more than a third of the video.

**More than one song.** With *Songs: more than one*, a video that is long enough (about 30 seconds per song, up to three) and has more than one scene changes song where a scene changes. The first song is the one you chose or the app picked; each later part gets the song from the same category whose tempo best suits how fast that part is cut, and songs hand over with a short crossfade. Cuts in each part follow that part's song. Cutting on your own marks uses one song.

**Title thumbnail.** Each story's *Ready to post* box has a *Title thumbnail…* button. Type the words, choose a look (bold capitals, an amber banner, small corner words, spaced capitals between black bars, or no words) and whether the words sit at the top, middle or bottom. The app marks the frame whose picture best matches the words (this needs content search turned on; without it, it marks the best-scored shot), and you can click any other frame from the video instead. The result replaces the `.jpg` saved beside the video. The post title is not changed.

**Caption placement.** On a story's script screen, click one of nine spots (corners, edges, middle) to set where burned-in captions sit, and choose small, normal or large. Any single line can have its own place, set beside that line. The `.srt` file beside the video stays plain, since YouTube places those itself.

**Fonts.** The built-in looks all use one plain, clean typeface (Arial, or your computer's stand-in for it). Anything more stylized is a font you bring, from the font list in the thumbnail maker or on the script screen:
- *Get a font from the web…*: type the name of a font on Google Fonts exactly as it is written there (Bebas Neue, Playfair Display, Pacifico…), or paste its fonts.google.com page link, and the app downloads it. You can also paste a direct `https://` link to a `.ttf`, `.otf` or `.zip` file from another site.
- *Import font files or a .zip…*: pick font files you already downloaded. A `.zip` from a font site is opened and every font inside it is added.

The app keeps its own copy (your files are not changed) and the font can then be used for thumbnail words and captions. Nothing is downloaded unless you ask for it. Google Fonts are open-licensed and free to use in videos; for a font from anywhere else, check its licence before publishing with it. *Remove this font from the app* in the same list takes it out again.

**Mark your own cuts.** In the Music library, press *Mark cuts* on a song, play it, and tap where each cut should be: click the big button or press Enter. Space pauses and plays (anywhere on the Music screen) and Backspace removes the mark you tapped last. Marks show on the song's timeline; click one to remove it, and *Undo* steps back. Amber brackets on a song's timeline show which part of it each finished video plays. You can slow the song down while tapping, snap taps to the nearest beat, or start from a preset (every beat, 2 beats, bar, 2 bars, or each section) and remove the ones you do not want. Marks are saved with the song. With *On my marks*, the song plays from its start and each cut lands on the next mark; a clip too short to reach the next mark is followed by one more cut, and after the last mark shots keep their planned lengths.

**Your own voice.** On a story's Script screen, press *● Record* beside a line and read it aloud; the video plays silently from that line so you can speak to the picture. Each recording is trimmed and evened out, can be played back, redone or deleted, and stays on this PC. *Make narrated version* then uses your voice on every line you recorded; other lines use the built-in voice if it is on, or stay silent. Captions can be burned in with or without any voice, for silent subtitles.

**Quit and restart.** *Restart* and *Quit* sit at the bottom of the left sidebar. Restart stops the app and starts it again (it also picks up an update you pulled and anything new the update needs), and the page reloads by itself. Quit stops it; start it again by double-clicking `run.bat` (Windows) or `Start intelscraperstudio.command` (Mac) in the app's folder. Tasks that are still running are stopped first, after asking; work already finished is kept.

**Slow motion, photos and choosing on the strip (Video editor).**
- *Sprinkle slow motion* (top bar) plays a few of the shots filmed at 60 frames a second or more in smooth slow motion: the ones with the most movement first, about one in three, never two in a row. The cuts do not move. Press it again to put them back.
- *Cut everything to the beat* and *More scenes* now slow a very short clip (4 seconds or less) by themselves when it was filmed at 50 frames a second or more.
- *Choose: All · All photos · All videos*, at the right of the line under the strip, chooses every shot of that kind; then Delete takes them out, or drag, slow or pin them together. Undo brings them back.
- *+ Photos ▾* and *+ Video cuts ▾*, in the dashed box above the strip labelled *Add where they fit*, each open a list of the places to add them, with a line on what each does.
- *Photos as a framed print on white* (on by default) shows each photo smaller, in the middle of a white background; switch it off and photos fill the screen. *Shutter sound as each photo comes in* sits under it.
- On the strip: click a shot, Ctrl-click to add one, Shift-click or Shift-drag for a stretch, Ctrl-drag to add a stretch to what is chosen, drag to reorder, Backspace or Delete to remove.
- The one button that matters most on a screen is filled: *Open in the editor* on each video, *Cut everything to the beat* and *Render* in the editor.

**Musicality from the song itself.** Beside *Cut everything to the beat* in the Video editor is a *Musicality* choice. *The song's own* (the default) measures every eight beats of the song against the rest of the same song: long holds where it is quiet, a cut on the bar or every two beats as it fills up, cuts on the beat at the top of a drop, with quick cuts into each drop and a held shot after. Each pace has two patterns taken in turn, so two phrases in a row are never cut the same way, and a very fast or very slow song is cut a step slower or quicker. Your shots and their order stay; where the song has more cuts than you have shots, a shot takes the next cut as a quick cut inside it. *Calm*, *Balanced* and *Lively* cut the whole song at one level, and *Closest to my cuts* picks whichever level needs the fewest changes. Changing the choice cuts the same shots again; Undo puts the old cuts back.

**Photos where they work best.** The *+ Add photos…* menu beside *More scenes* in the Video editor puts photos in the places that suit them: *Intro* (below), *A burst into each drop* (a photo on each of the four beats before the song drops), *Held over each breakdown* (up to three, a bar each, where the song goes quiet), *Outro* (four, a bar each, after the last shot), *One at the start of each new day*, and *Between the shots, where they were taken* (photos taken between two neighbouring shots go between them). Photos placed on the song take the place of film there, so no cut moves; the others add whole beats. *One moment, a frame on each beat* finds sets of photos taken in a row (four or more within a couple of seconds of each other, from one camera) and plays four or eight frames of each, one to the beat, where the set was taken; for video it takes a strong unused clip and shows it as four jump cuts a beat apart. *Someone walking into frame* does the same with the full-body check: only sets where a person is whole from head to feet as they walk in to the middle of the picture or out from it, and only those frames. *One at the start of each new place* is a chapter marker where the footage moves to a place with another name, or 20 km or more away. For video, *A burst into each drop* cuts quickly between several fresh clips on the four beats before a drop, and *One shot cut in steps into each drop* takes the shot already playing there and jumps it forward on each beat (a panning drone shot seen in four steps); the burst falls back to steps where there are too few fresh clips. Quick cuts of video added this way (the intro, the bursts and steps into a drop, the jump cuts) come in muted, so the music carries them; right-click a shot, or several chosen ones, and pick *Sound on* to hear the camera again, or *Mute* to silence any other shot. The same menu has a *Video clips (quick cuts)* group that puts fresh clips in the same places: an intro, a burst into each drop, over each breakdown, an outro, and one at each new day. With *From that moment* on (the default), each place gets photos taken at that point of the trip, between the shots either side; off, it takes the best photos of the chosen time. Undo takes them back.

**Best parts.** Choose shots (or *Choose: All videos*) and press *★ Best parts* above the strip, or right-click *Use its best part*: each video shot plays the best part of its clip at its length and speed. Every place in the clip is tried, a quarter second apart, and scored on: how much of a moment you marked it holds (this outweighs everything else), how much of the analysis's best moment and its other good moments, how worth showing the picture is across it, and how much of it lies in one smooth camera move. "Worth showing" is the picture (sharp, steady, well exposed) and what happens in it: something moving once the camera's own move is taken out (a person walking, a wave breaking), and detail in the middle of the frame, where the subject usually is. So a shot slides to where the action peaks instead of being centred on a moment, and a pan or a follow is not cut through the middle. A clip used more than once shows a different part each time. Places and lengths stay, so the cuts stay on the beat; photos are left as they are. Undo (or *Ctrl Z*) takes it back.

The camera's shake is read from the edges of the picture as well as the whole of it, so a subject moving through the middle of a steady shot no longer counts as shake (which used to mark the moment with the action as the shaky part). Clips analyzed before this have what happens in their picture measured once, in the background, when the app starts; their stored steadiness stays as it was until they are analyzed again.

**Fewer cuts.** Choose shots and press *⇥ Fewer cuts* (or right-click *Fewer cuts*): pieces of one video side by side, or with one quick shot between them, play as one continuous shot, and in runs of three or more quick cuts (under a second each) every second one goes, its time given to the shot beside it. The video stays as long, so every cut after them stays on the beat; the longer shots then play their clip's best part at the new length. Pinned shots are never joined or taken out, and pieces that together run longer than their clip stay apart.

**How long a render takes.** Beside *Render* in the editor, *≈ 2 min to render* says about how long this computer will take; hold the mouse over it for the range. Every finished render notes its length, its number of shots, its format and how long it took, and the estimate scales from your last renders (each shot adds set-up time, about as much as 1.75 seconds of picture, so many quick cuts take longer than a few long shots). Before the first render it is a first guess from the graphics card (an NVIDIA card encodes) or the number of processor cores, with a wider range.

**Storage at a glance.** *Settings → Storage* opens with a ring for each disk of this computer the app keeps things on, and for every connected drive: how full it is (percent, and used of total in GB or TB), its used part split into what this app made, footage, and everything else, with free space as the track. Hold the mouse over a ring for exact sizes. A disk over 90% full says *Almost full*, over 97% *Nearly out of room*. What the app keeps on this computer is a bar split into what it made, what it makes again when needed, and what it needs, coloured to match the table below.

**Drives in the sidebar.** Between the menu and *This PC*, every disk and connected drive has a row with a bar of how full it is (footage, the app's files, the rest) and used of total. Click one for: index it (or index it again), open it in Finder or File Explorer, review each shoot indexed from it, sort its photos, make videos from what is analyzed, save everything to it, or the storage settings. The rows refresh every half minute. Only a disk or drive listed there can be opened.

**Recommended videos.** *Videos → Recommended*, between *All videos* and *Editor*, lists the trips in your library, worked out from when and where the footage was shot: a run of days with footage (a day without any still holds it together), split into chapters where you moved on to a new place (the middle of a day's footage more than 60 km from where the chapter has been) or after five days. A chapter needs three usable video clips, or two with photos making eight files. Each card shows the place (named on this computer from the place files the app ships with), the days, how much film and how many photos and drone shots it holds, about how long its video would be, and a song suggested for its time: one you added to a playlist around then, else one long enough that your videos have used least, with two of a similar tempo as alternatives (or any song, or none). *Lay it out* saves a video for the editor with every usable clip and photo of those days cut to the song, and opens it; *Lay out all new chapters* does it for every chapter without one. Nothing is rendered: review, edit and render each in the editor. The videos laid out from a chapter are listed on its card, rendered or not, and in *All videos*.

**The B track.** Under the song lane in the editor, the B track holds every file from the chosen time that is not in the video, in the order shot, with a mark at each new day. Only the best of each take is shown (*Near-duplicates* shows them all), and *All*, *Video*, *Photos* or *Drone* narrows it. Drag a file up onto a shot (left or right half) to put it before or after it, or onto the strip past the last shot to end with it; double-click puts it where it was shot in time. A clip comes in a bar long and a photo two counts, so every cut after moves by whole counts and stays on the beat; drag its edge for more. Drag a shot down onto the B track to take it out of the video. Only the strip above it (the A track) is rendered. The *B track* switch hides or shows it, and is remembered.

**Establishing shots from the air.** *✈ Establishing shots* beside *+ Video cuts* places a couple of drone views where they set the scene: the opening, the ending, and where the time or the place changes (a new day, hours later, a new place more than 20 km on), the biggest changes first, at most one change per 45 seconds of video and three in all. Drone video comes first, a drone photo when there is none, shot in the change itself or else within six hours of it. Each lasts whole bars (two for video, one for a photo), so every cut after stays on the beat. Press it again to take them out. When at least half the video is drone footage (a drone reel), the button becomes *✈ Aerials ▾*, with drone footage for the intro, the drops, the breakdowns, the outro and each new place or day. *✈ From the air* beside *Bring in* makes *More scenes*, *+ Photos* and *+ Video cuts* bring in drone footage only.

Duplicates are thinned everywhere footage is brought in: photos, video from the ground and video from the air are each grouped into takes shot within two minutes of one another, and only the best of each group comes in (1 of up to 3 video takes, 2 of up to 10, else 3; photos as before). Frames or takes the library found alike count as one.

**Save everything to a drive, and clean up.** Settings, *Save and clean up what the app made*:
- *Save everything to this drive* copies the finished videos with their thumbnails, Resolve folders, timeline files, upload kits, exports, exported photos and a dated copy of the library (shoots, scores and every edit, rendered or not) into one folder, `IntelScraperStudio`, on the drive you choose, sorted into Videos, Resolve, Timelines, Ready to upload, Exports, Photos and Library. Nothing on the computer is moved; saving again copies only what is new or changed, and checks the drive has room. A drive footage was indexed from is listed but cannot be chosen: the app never writes there.
- A table shows the room each kind takes on this computer and how much of it is on the drive, the free space, and what is kept because the app needs it (the library, thumbnails, photo previews, downloaded models, your songs and fonts).
- Tick kinds and *Delete the ticked ones here*: by default only what is on the drive, the same size, is deleted. Previews, leftover render files, decoded sound effects, old dropped files and video playback copies are made again when needed. A finished video cleaned off the computer says on its card where it is on the drive. Original footage is never in these folders and is never deleted.

**Play the whole edit, and pause it.** While *▶ Play the whole edit* runs, click the picture, press *❚❚ Pause* or Space to pause the picture and the song together, and again to carry on from there. Starting another video, or leaving the window, pauses or stops the song too.

**Sound effects follow their shots.** A sound effect stays with the shot it is on: trim, move or take out shots before it and it moves with its shot; take out its shot and it goes too; make the video shorter and anything after the new end is taken out, with a message saying so. Atmosphere stops at the end. If an older saved edit still has one after the end, the Sound effects list offers *Remove them*, and a render leaves it out and names it in its notes instead of stopping with an error.

**Your edit is saved as you go.** Every change in the editor (shots, trims, song, titles, settings) is saved about a second after you make it, without rendering; *✓ Saved* beside Close says when. Close the editor, or the app, and open the video again: the changes are back, and the Videos screen says which videos have changes not rendered yet. *Discard changes* goes back to the video as last rendered (or as first laid out). Rendering keeps the new video and clears the saved changes.

**Zoom in and trim by hand.** Above the editor's strip: zoom from 1× to 32× (− and +, the slider, Fit, or Ctrl+scroll over the strip), with the song lanes zoomed alongside. Drag the right edge of a shot to make it longer or shorter, or the left edge of a video shot to change where in its clip it starts. Nothing is left blank: the shots after close up behind it. Cuts snap to the song's beats and half-beats (hold Alt for none); hold Shift to roll the cut instead, so the shot beside it takes up the difference and nothing after moves. Alt-drag the middle of a video shot to slip it: the same place and length in the video, a different moment of the clip. A clip never runs past its end. Undo takes each change back.

**Take shots out by their rating.** *By rating ▾*, beside *Choose* above the editor's strip, picks shots by the library's quality rating: not rated yet, rated poorly (rejected), just good (a close call), keepers, and any under a score you choose (30 to 70); for photos, videos or both. It shows how many match; *Choose them* outlines them on the strip to look over, *Remove* takes them out at once. Pinned shots are always kept, and it never takes out every shot. Undo puts them back.

**How many counts a shot lasts.** Choose one shot or several on the strip (click, Ctrl-click, Shift-click or drag), or right-click a shot and *Choose its cluster* for the shots around it that were taken together (one set, or each within two minutes of the next). To cut a cluster by the song's musicality, right-click a shot in it and *♪ Cut its cluster by the instruments* (or, with shots chosen, *♪ Cut these by the instruments*, or the *♪ Vary the cuts* button): only those shots are laid out again on their stretch of the song, and the rest does not move. Then *♩ Counts* on the bar above the strip, or right-click *How many counts…*: each shot lasts 1, 2, 4, 8 or 16 counts, or 4, 8, 16 or 32 counts are shared out between them, or any number you type (half counts too). A count is one beat of the song under the video. The shots after them move by whole counts, so cuts that were on the beat stay on it. A clip too short for its counts is slowed to fill it, never below a quarter speed. Undo takes it back.

**Choose the song when you start.** Next to the time on the Videos screen, *Song* takes one that suits the footage (as before), no music (the camera's own sound), or any song in your music library, shown with its length and tempo. A chosen song is used whole, as far as the footage reaches, for both *Build this edit* and *Build and render now*; in the editor the song bar changes how much of it is used. The choice is remembered.

**Where your footage is.** The Videos screen shows, under the time you choose, a column for every month from your first file to your last: videos and photos stacked, in date order or sorted by most videos or most photos. Hover a month for its counts and minutes of film; click it to choose that month. Below it, a heat map shows where the chosen time (a shoot, a day, around a day, or a range) was shot, brighter where more was shot, with the nearest towns named. Positions come from the files themselves; a file without GPS is placed by a drone or phone file shot around the same time, and the message says how many were. The map ships with the app and nothing is looked up online.

**The musicality button keeps a balance.** *♪ Vary the cuts by the instruments* lays every photo and video out again on the song, or only the stretch from the first to the last shot you have chosen. Every cut of the song is shared out over the shots in order (a video gets about three times the time of a photo), then evened out: no clip is chopped into more than three pieces; a chopped shot is followed by one that plays through; a shot the song would hold for more than ten seconds keeps one cut near its middle; of the chopped shots, one is syncopated (held, one quick cut, held) and the next paced; some held shots filmed with frames to spare play in slow motion, never two in a row; and photos within four shots of a run of quick cuts come together there as a burst, one a cut, in the order taken. Other photos are paced by the song's own cuts. Quick cuts left inside a clip by an earlier press are joined first, so pressing again never piles them up. The message gives the balance: steady shots, slow motion, quick cuts.

**Sprinkle photo bursts.** *📷 Sprinkle photo bursts*, at the top of the editor, does it in one click: bursts of up to four photos, one a beat (two on a fast song), where the song turns: into each drop, where it comes back after a quiet part and, when the song has few of those, at the end of a 32-count phrase; never two within 16 counts, none over a breakdown. Each burst is photos taken at that point of the trip, between the shots either side, in the order taken, 1 to 3 from one cluster at most. Photos are framed on white and the shutter sound is switched on. Undo takes it back.

**Describe the edit, from any time.** On the Videos screen, *Describe the edit* takes its footage from a shoot, one day, the days around a day (± 1 to 30 days), or between two dates (by the day it was shot where you are), with photos too if you tick it. *Build this edit* lays the best and good clips of that time on a timeline in the video editor, cut to a song, and the editor's time bar starts on those days; nothing is rendered until you press *Render*, and the laid-out video waits on the Videos screen until then. *Build and render now* is the one-tap way: it cuts and renders the video straight away.

**Vary the cuts by the instruments.** *♪ Vary the cuts by the instruments*, at the top of the editor (and *Musicality: Instruments and phrases*, now the usual one), cuts the same shots again by what is playing in the song. The app splits the song's sound into what rings and what hits and reads four layers beat by beat: the kick, the snare and hats, the bass, and the voice and melody (a voice and a lead instrument cannot be told apart without a model, so they are one layer). Phrase by phrase, eight counts at a time: long, steady shots while a voice or melody plays alone, a cut on the bar as the bass joins, every two beats once the drums are in, and on the beat where they are busiest. Wherever a layer comes in or drops out there is a cut; drums come in on two quick cuts and the shot after they leave is held; and no pace runs longer than three phrases without a change. Press the button again for another take. The first time on a song it listens for a few seconds; after that it is kept with the song.

**Watch a finished video straight away.** When a video finishes, its box in the corner stays for a while with *▶ Watch it* (plays it over the page; *Close* or Esc puts it away), *Edit* and *Close*.

**Cut finer.** *✂ Cut finer ▾*, at the top of the editor and beside the chosen shots, cuts the chosen shots (or every shot when none is chosen) again on a tighter pattern of the song. *At the song's high points* finds the finest places in the song itself and cuts finer there alone: the four beats that build into each drop, on the half-beat, and the phrases at the top of the song, on every beat; the cuts anywhere else stay as they are. Its two other forms choose what the quick cuts there are: *with photos* (photos from around that moment, 1 to 3 of a cluster) or *with video* (other video clips from around that moment, muted). The patterns for the whole stretch: *Syncopated* (a cut after a beat and a half, another a beat and a half on, then the bar: 3-3-2), *On every beat*, or *On every half-beat*. The cuts between the shots move onto the pattern, and a video shot with film to spare is cut again inside, jumping forward each time. A photo is never cut in two: where a cut falls inside one, the next unused photo taken closest to it in time is cut in instead. The stretch stays as long as it was; pinned shots are left alone.

**The song bar.** Under the timeline the whole song is drawn as a bar, with a box over the part the video takes. Drag the box to start somewhere else in the song; drag an end to take more or less of it. When you let go the video is fitted to that stretch: the shots are cut to it again, and when it is longer than the video, more scenes are brought in first. Choosing another song takes all of it unless you drag the box before pressing *Cut to the new song*; *Use the whole song* does the same at any time.

**New video from shoots.** The list of shoots on the Video editor screen can be searched by name or date (*june 2025*, *saturday*, *2025-06-14*) and narrowed with a From and a to date; *Choose all shown* takes every shoot left.

**On the strip.** Hold the mouse over a shot to see what it is beside the directions: photo or video, when and where it was shot, where it sits in the video and which part of the clip it uses, its speed, frame rate, size, camera, score and file name. A click highlights a shot, a double click plays the video from it, and a right-click opens everything that can be done to it or to the chosen shots: slow motion, speed, cut finer, mute, pin, remove. *Mute* is also a button beside the chosen shots, and the **M** key mutes or unmutes the highlighted shots.

**Photos from a big cluster.** Wherever photos are added (More scenes, the intro, bursts into a drop, breakdowns, the outro, chapter markers, between the shots, Cut finer), photos taken one after another at one spot count as one cluster (no more than two minutes between any two), and only 1 to 3 of it come in: one from a cluster of up to 5, two from up to 15, three from more. The best of each burst or set of near-identical shots comes first, and a second from the same set only when the cluster has nothing else, taken as far apart in time as it can. Photos of the cluster already in the video count toward that. *One moment, a frame on each beat* and the walk are left as they are: they show one moment on purpose.

**Big title at count 32.** Sets the video's title large in the middle of the picture, coming in after 32 counts of the song as the video plays it and staying for 8, across the cuts. Press again to take it off. Its font and colour are the ones in Settings.

**Photo intro on the drop.** The intro now takes the sixteen counts that lead into the song's first drop, so the video's own first shot lands on the drop; a song with no drop keeps the sixteen counts before the first shot. *Intro: the 16 counts before the first drop*, in that menu, opens the video with photos alone for sixteen counts of the song, cut to its beat: held for a bar at first, then every two beats, then on the beat, so it runs up to your first shot. The photos come from the chosen time, the best spread through it, in the order they were taken. The song starts sixteen counts sooner, so every cut after the intro stays where it was on the song. Press the button again to take it out.

**Where More scenes looks.** A menu beside the *Videos* and *Photos* switches says where the new shots come from: *Inside the chosen time* (the default), *From the first shot onwards*, *Up to the last shot*, *Outside the chosen time, nearest first*, or *Inside and outside*. Outside the chosen time it reaches as far as the bar shows (press *Wider* to see further), and the chosen time grows to hold what came in.

**More scenes brings in video by default.** Next to *More scenes* in the Video editor are two switches, *Videos* and *Photos*. Videos is on and Photos is off to begin with, so pressing More scenes adds the best video clips from the chosen time. Switch Photos on to bring those in too, or Videos off for photos only; the choice is remembered. Rejected files are never brought in.

**Big libraries stay quick.** The Music screen shows 100 songs at a time and Photos 240 pictures, each with a *Show more* button; search and the filters still look through everything. When the app takes two seconds or more to answer the page, it says so in its window (`slow: 3.2 s for GET /api/...`), which tells you which screen is waiting on what.

**One copy at a time.** Starting the app while an earlier copy is still running no longer leaves two. The new start asks the old copy to close and takes its place, so you are always on the newest version; a copy that hangs and does not answer is stopped, together with the video tools it started. The one exception: when the old copy is in the middle of a task (a render, an index), it is left alone and the browser opens to it. The app's pages are also checked for changes each time they load, so an update never shows an old screen from the browser's memory.

**Damaged photos.** A JPEG that stops before its picture is complete (it did not finish writing on the card, or a copy was interrupted) is marked *Damaged file* in the Photos screen and rejected, with the reason shown. What could be read is still displayed. If the card still has the photo, copy it again.

**Film first.** Indexing a drive makes stories from shoots that have video. Shoots that hold only photos wait: when there are any, the Videos screen shows *Make photo compilations*, which makes one for each of them (it asks whether to add a camera shutter sound as each photo comes in). To have indexing make them straight away again, turn on *Make photo compilations while indexing* in Settings.

**Which song, and which part of it.** When the app picks the song itself, it looks for a tempo that suits how fast the video is cut (about four beats to a shot, a little quicker for footage with a lot of movement) and steers away from songs your other stories already use, so a batch of stories does not all get the same one. A song normally plays from its beginning. If the song is much longer than the video and a later section is clearly livelier, or the beginning is already under another video, it starts at that section instead, comes in softly over three seconds, and the story notes where it starts. Music fades out at the end by default (Settings → how the music goes out). A song you choose yourself always plays from its start.

**Change the song.** *Change song / recut* on a story lets you pick another song from the library, or *Pick a different one for me*, and renders the same clips in the same order as a new story.

**Recut to music.** Every story has a *Recut to music* button. Choose how the cuts follow the song (off, loose, on the beat, every bar, follow the energy, on my marks…), tick the shutter sound for photos if you want it, and press *Render*: same clips, order and song, saved as a new story. *Tap the cuts on this song…* takes you to that song in the Music library with the tap panel open; play it, press Enter where each cut should land, then press *Recut “…” on these marks* and the video is made again on your taps. The editor has the shutter sound switch too.

**Shake and the best moment.** A video clip is judged as steady as its best moment, because that is the part an edit uses. If you shoot run-and-gun (start rolling, settle for a couple of seconds, stop), a clip that shakes on the way in is kept when it settles, the reason reads *Shaky overall, but steady in its best moment*, and the best moment is tightened to that settled stretch (at least 1½ seconds), which is what stories cut from. A clip that never settles is still rejected. *Judge shake in video clips by* in Settings switches back to judging the whole clip; either way every clip is re-scored in seconds from stored measurements, and your own Keep and Reject calls stay. Clips analyzed before this rule get a careful estimate of their best moment; analyzing them again measures it exactly.

**Phones, drones, action cameras, cameras.** Videos and photos from a phone are indexed like any others: the app reads the device from each file (an iPhone or Android phone writes its make and model into its videos and photos) and sorts every device into cameras, phones and tablets, drones, action cameras, or unknown. Find & build has *By kind of device* next to *By device*. When you index a drive, *What to index* asks which kinds to take in; files from the kinds you leave out are skipped and can be taken in later by indexing the same drive again.

**Selecting in Find & build.** Click a picture to put it in or take it out. Hold Shift or Ctrl and click another to select everything in between, or press and drag across pictures.

**A subject and what surrounds it.** Type what the video is of ("me making bread") and choose *Plus what was shot within 15 minutes / an hour / 3 hours* or *Plus the rest of the same shoot*. The matches and the footage around them come back together, in the order they were shot, so the video has the moment and its atmosphere.

**Which devices a story uses.** Settings has *Which devices a story takes its film from*: mostly camera with a few drone establishing shots (the default: drone shots are kept to the best one in five, never fewer than two), everything as shot, camera only, phone only, drone only, action camera only, or your own mix with a slider per kind. Find & build has the same menu for a video made from clips you picked.

**Editing a story.** In the Video editor, drag a clip by its row to move it. *Select more footage…* opens what was shot around the story (within 2 hours up to 2 weeks, from any shoot, filtered by video, photos or kind of device): drag a picture into the list or click it to add it. A video post in Approve posts has *Edit video*, which opens it in the editor.

**Choosing a shoot.** The shoot menu on Review clips and Photos shows each year and its months. Click a month for everything shot in it; point at a month to open its weeks and days, then click a week or one day's shoot. Both screens open on the latest month that has shoots. A shoot tile in Studio opens that shoot (its photos, when it has no video).

**Taking in only a stretch of time.** Importing or indexing asks *From when*: everything, the latest day, week, month or year on that card or drive, or any stretch you set on the timeline (drag a bracket, click a start and an end) or type into the date boxes. Files recorded outside it are left for another time and counted in the job's summary.

**More footage for a story.** Each story has *Add more from around that time*: + Camera, + Drone, + Phone, + Action camera. It makes a new version with up to three more of the best unused clips of that kind shot within 6 hours of the story, each set where it belongs in time. The version you had stays.

**Variety in an automatic cut.** Videos made by the app keep look-alike shots apart and never set two drone shots side by side: the repeat changes places with a later shot of the same scene, and the same shot taken twice is used once. The note under the story says what was moved. It goes by the pictures content search has already looked at, so it is sharper once that has run. Settings has a switch for it. Clips you picked yourself are set apart in the same way, but none of them is left out, and Extend / shorten and Regenerate keep the rule when they bring in new shots (pinned shots stay where they are). After a scene opens wide it steps in: people next, then a detail, when the scene has those shots filmed within a quarter of an hour.

**More than one cut from a long clip.** When a story would run short of its length, long clips give further cuts from their other good moments: as steady and sharp as the clip's best one (at least three quarters as good), well apart from it, in the order they were filmed, with another shot set between them where the scene has one. Up to three extra cuts a clip. A clip that is good only once is still used once.

**By place, on a map.** Find & build has a map of where your footage was shot: a dot per place, larger where there is more. Drag a box over a place (or type a city and press Go) and everything shot inside comes up, from every camera, drone and phone. Results come a page at a time so the page stays quick: *Show 60 / 120 / 240 / 480 / 960 / All at a time* above and below the pictures (240 unless you change it), with Earlier and Later. What you chose stays chosen across pages, and *All*, *Best of both*, *Look-alikes* and the rest still work on everything found. When a time or place holds more than the search brings back (3,000), what cannot go into a video makes room first (RAW files, then blurred photos and look-alikes of a better one, then unusable video), and only then is the rest thinned evenly through the time chosen, never cut short at the end; a note says what was left out. *How long* in the Make form is a slider, with a box beside it that takes any length you type (45, 1:30, 3 min), from 5 seconds to 30 minutes. Do it again, by box or by city, to add another place: each one shows as a chip you can take off on its own, and the footage is whatever was shot in any of them. Pick months under *Time of year, any year* to keep it to, say, every June; combine with the month and device filters as you like. Then choose a song (one is picked for you) and make one video of it; *Change song / recut* on the story makes it again with another. Positions come from the files: a drone's flight log, a phone's GPS, a camera paired with a phone. A file with no position borrows the one from a GPS-tagged file shot within the hour, or from its shoot; those are drawn as rings and the result says how many there are. The map is an outline that ships with the app (Natural Earth, public domain; rebuilt with `engine/tools/build_map.py`), so it works offline and no map service learns where you looked.

**What indexing makes.** Videos made while indexing are cut from video only. Settings has *Videos made while indexing are cut from* (video only, video with photos set between the clips, or film and photos as they come) and the *Make photo compilations while indexing* switch.

**Small things.** Quit is red and Restart is amber, and both ask before they act, as does cancelling a task. *Mark cuts* in the music library is a filled button. The story list in the Video editor shows each story's thumbnail and the whole row opens it. Video posts in Approve posts play in place with the play button.

**Videos by what they are made of.** The Videos screen filters the list to *Video only*, *Photos only* or *Video and photos*, each story carries that label, and *Order* sorts by newest, oldest, date shot, length or title. For a shoot that has both film and photos, the menu beside *Build story* chooses what the story is made of. *Video and photos, woven* sets the photos between the clips (film, a photo of the place, back to film), opening and closing on film.

**Instant feedback.** A chip, tab or menu entry lights up the moment it is clicked, and a thin bar runs along the top of the window while the app is fetching what you asked for. Find & build shows the chosen month, year or device at once with a *Searching your library* bar while the results load.

**What the app is using.** The box at the bottom left shows the processor and memory the app is using right now, counting the ffmpeg runs it starts; the faint bar behind each is the whole computer. With an NVIDIA card it also shows the card and its memory. Below that: how many jobs are running and waiting. Hover a row for the detail; Settings, System lists the same plus threads, helper programs, free memory, free space on the library drive and the size of the app's previews and catalog.

**Export one clip.** On the Review screen, the panel beside a clip has *Export this clip*: its best moment or the whole clip, wide, vertical or square, saved as a new 1080p file in `Clips` inside your Stories folder. On the Photos screen, *Export this photo* under Keep and Reject saves the photo with its edits at full size. Originals are only read.

**Review all shoots.** The shoot list on the Review screen holds only shoots that have video clips, and starts with *All shoots* to go through every clip in the library at once.

**Graphics card.** Video is decoded and encoded on an NVIDIA card when there is one, and speech listening and content search use it when their GPU libraries are installed (otherwise they run on the processor by themselves). Measuring sharpness, shake and exposure runs on the processor. The meter in the corner counts video decoding and encoding too; hover over it for the split.

**Which camera.** Every DJI device names its files `DJI_0001`, so the app reads the device from the file's own details when they name it (Mavic 3, Osmo Action 3, Mini 3 Pro…). When they do not, it goes by evidence: a flight log beside the file, or a video with no sound track, means a drone ("DJI drone"); a video with sound cannot be a drone's ("DJI camera"), and the other files in the same folder follow it. Only drones are treated as aerial footage. If a name is wrong, click the camera name beside a clip's file name in Review or Photos and type the right one, for that file or its whole folder. *Check cameras again* in Settings re-reads every DJI file on connected drives; names you set yourself are kept.

**Speed.** Analysis works on several files at once (photos up to 8, videos up to 4, chosen from your processor) and reads each video once to both measure it and make its preview copy. File details are read several at a time too. In Settings you can set *Files analyzed at the same time* yourself (lower it if the PC becomes sluggish while you work; raise it on a strong machine), and turn off *Make preview files*, which is the single biggest saving: clips then play from the original files while reviewing. Indexing a drive in place is much faster than importing, because nothing is copied.

**Progress.** Anything that takes time runs as a task with a progress bar, a percentage, what it is doing right now, how long it has been running and an estimate of the time left (worked out from its pace so far, so it settles after the first few steps): importing, indexing, analysis, listening, sorting photos, studying your finished videos, cutting stories, exports and the one-time model downloads (shown in megabytes). The bar appears beside the button that started it, in a tray in the corner of every screen, and in the Jobs panel on the Studio screen. Problems stay in the tray until you close them.

**Drag and drop.** Drag a folder or a whole drive from File Explorer onto the app window, then choose what happens: index it in place, import a copy, or add it as a music folder. Dropping onto an open folder picker moves the picker there. A browser never tells a page where a dropped folder is, only its name and contents, so the app finds the folder on this PC by name (in your home folder and on connected drives) and confirms it by a few of its files. Nothing is uploaded. If it can't tell which folder you meant, the folder picker opens instead. Single files work too: drop songs and they join the music library (kept in *Added songs* in the app folder), drop videos or photos and they are imported into your library like a camera card. Several files and folders can be dropped at once. A browser gives a page a dropped file's contents but not where it sits, so single files are copied on this PC; the files you dropped are only read, and nothing leaves the computer. For a whole card or a big folder, drop the folder itself: it is read where it is.

**A-roll and B-roll, for video essays and documentaries.** The app listens to every clip on this PC and writes down what is said, with times. Clips where someone is talking are A-roll; the rest is B-roll, and you can overrule either call. On the *A-roll & B-roll* screen, type a topic:

- **A-roll** shows the passages where the topic is talked about, as whole sentences you can play. It matches the words (so "glaciers" finds "glacier"); with Ollama running, a local model adds related words.
- **B-roll** shows the clips whose pictures look like the topic (this uses content search), best match first.
- **Rough cut for Resolve** saves a timeline with the talking on one video track, with its sound, and B-roll cutaways laid over it on a second track. Nothing is rendered: it is a starting point to edit.
- On a story's *Script* screen, *Use the spoken words* turns what is said in its clips into subtitles.

Listening uses Whisper "base" through faster-whisper (MIT, one 145 MB download, no account). New footage is listened to as part of analysis once it is set up. Speech recognition makes mistakes, more so with wind, music or accents, so read the words as a guide.

**Approve posts.** Every story with a post pack and every exported photo joins a queue as a draft.
- Pick where it goes (YouTube video, YouTube Short, Instagram Reel or post, TikTok), edit the title, caption and hashtags, then *Approve* or *Skip*.
- *Post now* copies the caption, opens the file's folder and opens that platform's upload page. You upload it, then press *Mark posted* and paste the link to the post if you want it on your site.

**Schedule.** Approved posts get a time.
- *Suggest times* fills in general rule-of-thumb slots (for example weekday lunchtime and evening for Reels, late-week afternoons for YouTube), at most one post per platform a day. They are not measured from your audience; change any of them.
- While the app is open it reminds you when a post is due, with a desktop notification if you allow it.
- *Download calendar file* saves an `.ics` file. Open it in Google Calendar, Outlook or Apple Calendar and each post becomes an event with its caption, hashtags, file location and a 10-minute alarm, so the reminder reaches your phone without the app needing any account.

**Portfolio, stock and social.** The app never posts or logs in anywhere unless you switch on an upload to a stock agency (below). Every analyzed photo and clip gets a suggested tier, shown as a dashed badge on its tile; confirm it or choose your own (<kbd>1</kbd> Portfolio, <kbd>2</kbd> Stock, <kbd>3</kbd> Social, <kbd>0</kbd> back to the suggestion, or the buttons in the detail panel and the bar for a selection). Your call is a solid badge and always wins.
- **Portfolio** is your best work: Standout 70 or more, Looks 60 or more, composition 55 or more and a sharpness-and-light score of a keeper (clips: score 82 and composition 70). It is never exported to stock, so it stays off microstock and can be sold or licensed for more.
- **Stock** is good, generic work: sharp and well lit (60 or more), at least 4 megapixels for a photo, HD and 5 seconds or more for a clip, and no people in it.
- **Social** is the rest: a near-duplicate of a better frame, a shot with people (stock needs a signed model release), or one that is fine but too soft for a stock review. Rejected files are not tiered.
- *Portfolio and stock…* on the Photos screen counts what is in view by tier, confirms every suggestion at once, and runs the two exports. The *Tier* chips filter the grid.
- *Export stock* writes full-size JPEGs with your edits (and clips as they are; a clip over 60 seconds is cut to 30 around its best moment, without re-encoding) into `Stock` inside your Photos folder, with `adobe_stock.csv` (Filename, Title, Keywords, Category, Releases: Adobe Stock's layout, file names of at most 30 characters, titles of at most 70, up to 49 keywords most important first, no brand names) and `metadata.csv` with the scores. Upload the files and then the CSV in the Adobe Stock contributor portal. Files already exported are left out unless you tick *Include ones exported before*.
- *Export portfolio* writes a full-size master of each into `Portfolio` inside your Photos folder (clips into `Portfolio/Film`). Name a site folder, your local copy of the RoninRecon site, and each photo is also saved about 2000 px wide and under 1 MB into its `media/images/` and added as a tile to `content/work.json` (title, category, gear, location, tile size). A photo already on the site is not added twice. The app never commits, pushes or publishes: review the tiles and push the site yourself.
- **Ready for review.** A stock export first gives every photo you have not edited yourself the automatic touch-up (white balance, tone, a level horizon, grain); untick it in the panel to export them as shot. Your own edits are never replaced.
- **The whole library at once.** *Export all new stock* in the same panel takes every Stock photo and clip across all shoots and indexed drives that has not been exported yet: the ones you confirmed, or the suggested ones too if you tick that. Files on a drive that is not connected are skipped and named.
- **One metadata file per agency** in every export: `adobe_stock.csv`, `shutterstock.csv` (Filename, Description, Keywords, Categories, Illustration, Mature Content, Editorial, with Shutterstock's own category names for photos and for video) and `pond5_footage.csv` (Pond5's footage template, clips only). `amazing_aerial.txt` lists the drone files.
- **Stock accounts.** *Stock accounts…* has a card for Adobe Stock, Shutterstock, Pond5 and Amazing Aerial: the link to create an account, the steps on their side, what each takes and pays, how many of your exported files have been sent there, and links to each agency's uploads and sales pages. None of them offers contributors an interface for sign-up, submitting or sales figures, so those stay on their sites.
- **Uploading is off until you switch it on, one agency at a time.** Enter the server, ID and password on the card (Adobe: SFTP, with the password its portal generates; Shutterstock: FTPS; Pond5: FTP with its FTP-only password), press *Test the connection*, then either *Upload the newest export* when you want, or turn on *Upload each export automatically*. Only the pictures and clips of a stock export are sent, each once per agency. Passwords are kept in their own files in the app folder, readable only by you, never in `config.json`, the log or anything the page is sent. An SFTP server's key is remembered and a changed key stops the upload; FTPS checks the certificate. In each portal you still apply the CSV, check releases and press Submit: Adobe does not allow automated submission.
- Titles and keywords come from what the catalog knows (genre, what content search sees, the national park or nearest town, aerial or not, time of day). Edit them in the CSV before you submit.

**Blog & portfolio.** Builds a plain static website from the posts you switch on:
- a home page with a card per post, and a page for each with its video or photo, your write-up, hashtags and a link to the original post;
- *Write a draft* fills in the write-up from the shoot's facts (date, time of day, cameras, scenes), written by the local language model when Ollama is running, otherwise by a template; edit it freely;
- *Preview* opens it in the app; *Show folder* opens the folder to upload to any static host or open from disk.

The site folder must be empty the first time, and on this PC, not on a footage drive. Afterwards the app only rewrites or deletes files it wrote itself (it keeps a list in `.intelscraperstudio-site`), so anything else you put there is left alone.

**Metadata.** Reads camera model, S-Log3 / D-Log M color profile, GPS, ISO, shutter, aperture,
altitude and record time. Sources are the Sony XML and DJI SRT sidecar files the cameras write
next to each clip.

**Clip scoring.** Each clip is scored 0–100 on three things:
- **Focus:** sharpness with sensor noise filtered out.
- **Steadiness:** frame-to-frame camera jitter. A smooth pan or drone move is not counted as shake.
- **Light:** under- or overexposure and clipped highlights. Flat log footage is judged on its own terms.

From those scores, each clip is:
- given a verdict: keep, close call or reject, with plain-English reasons;
- given a **best moment**, the 3–8 second window with the best quality;
- compared with similar takes; near-duplicates are flagged and only the best is kept automatically;
- shown with a thumbnail and a 540p preview file for smooth playback. On a log clip, both get a quick contrast boost so it's easier to judge.

**Review clips.** A grid of clips with a detail panel and video preview. Keyboard shortcuts:
- <kbd>K</kbd> keep
- <kbd>X</kbd> reject
- <kbd>U</kbd> go back to the engine's call
- <kbd>←</kbd> <kbd>→</kbd> move between clips
- <kbd>Space</kbd> play the best moment

**Music library.** Import a folder of songs. Each one gets:
- tempo and beat grid, with half- and double-time readings corrected automatically and ½×/2× buttons in case it's still wrong;
- an energy curve;
- sections (Intro, Verse, Build, Chorus, Drop, Bridge, Outro);
- an estimated vibe (Cinematic, Energetic, Chill, Dreamy, Nostalgic, Adventure) that you can change.

### Building a video on a timeline

In **Find & build**, tick *Use the timeline* to get a timeline of the video. Add a song and it
appears as a block you can drag and trim; a second song gets its own block; the striped gaps are where the
camera's own sound plays. Each song also shows its own ribbon with a bracket around the part that plays, placed
on its liveliest stretch and draggable. Press play and hit **Enter** to drop a cut, optionally saying whether
the next shot should come from the drone, the phone, the camera or the action camera, or let the app place cuts
on the beat. *Make the video* then cuts on those marks with footage chosen to fit: in the order it was shot, no
clip following itself, talking clips in the stretches without music.

### What the shots are of

The build panel sorts the ticked footage by what each shot shows: opening and aerial views, landscapes, people,
things happening, objects, close-ups, and whether the camera moves or holds still. Each sort has a slider:
all of them by default, down to none. Turned down, the best of that sort are kept. Sorting into landscapes,
people and the rest needs content search switched on (it reuses what content search already looked at); without
it only aerial views and camera movement are known.

### Speed, good moments and camera moves

- **Slow motion and speed-ups.** With the option on, footage whose frame rate allows it (see *Frames a second*) may be slowed
  (at most one shot in four), and long steady moves play at double speed. A re-timed shot plays without its sound.
- **Several good moments per clip.** Review clips shows every steady, sharp stretch the analysis found, not
  only the best one. Drag across the strip to mark a moment of your own, and give each its own speed (quarter
  speed to four times). Videos take your moments first and use the others when they need more from a clip.
  Double-click a clip in Find & build to do the same there.
- **Cuts on matching camera moves.** Each clip keeps a record of how the camera moves. A shot that ends on a
  quick pan or tilt is set before one that starts on a pan the same way, and both are cut mid-move, so the two
  read as one sweep. Clips analyzed before this was added are measured from Settings (*Measure them now*).

### Plan it with Claude, by copy and paste

In the build panel, *Plan it with Claude* writes a prompt from what you typed, the length, your songs and the
ticked footage (ids, times, good moments, steadiness, what each shows, quick pans, slow-motion-capable clips,
spoken words). You paste it into Claude yourself and paste the reply back; the app checks it against your
selection (unknown clips and songs are left out and named, times are pulled inside each clip) and renders it.
The app sends nothing and holds no key. The prompt contains file names, times, places and spoken words: read
it before you paste it if that matters.

### Videos: length, upload and Resolve

- **Recut to the song** opens the Video editor with the story's song ready: play it, press **Enter** (or *Cut
  here*) where each cut goes, or place cuts every 4, 8 or 16 beats, and say if the next shot should come from
  the drone, camera or phone. *Fill the cuts with footage* sets the story's clips on your cuts at their good
  moments, brings in the best unused footage shot within six hours when there are more shots than clips, and
  lets clips return with another moment after that. Check the list, then render; the song starts where you
  heard it. The same panel is in the editor for any story (*Cut to the song…*).
- **Teaching it your style, video by video.** Finish a cut yourself (in the editor, or in Resolve from the
  two-track timeline), export it, and add the finished file under *Learn from my style*. Each one is measured:
  how long you hold a shot, how you open and close, how often your cuts keep time with the music, how long the
  video is, and its colour. Under *How the cuts play with the song*, **My style** makes automatic trip vlogs and
  the upper track of a Resolve timeline follow that: calm, balanced or lively by how long you hold a shot, and
  as long as your videos usually are when you set no length. It learns pace and length, not yet which shots
  you choose.
- **A timeline for DaVinci Resolve, straight from Make.** In Find & build, the Make form ends with two tabs:
  *A finished video* and *A timeline for DaVinci Resolve*. The second renders nothing. It saves a folder in your
  Stories folder with a timeline of two video tracks: on the lower one (B) every good moment of everything you
  chose, end to end in the order filmed, whether or not it fits the song (the moments you marked, each clip's
  best one and the other good ones the analysis found; a moment over 20 seconds is trimmed to its middle; photos
  get 3 seconds); on the upper one (A) the best of them cut to the song, at the length you set, with the song
  under both. Drag a clip up from B to A to swap it in. The folder also holds the script that sorts the files
  into bins and the same sorting as a list. In Resolve: File → Import → Timeline, and choose the .fcpxml file.
- **Footage from** is a bar at the top of the editor, over the shots and the song's sections: every column is
  footage shot at that time, bright where it is in the video. Drag either end of the box to take footage from
  earlier or later (hours, days or months); dragged past the edge, the bar reaches further, and *Wider* doubles
  it. **+ More scenes** brings in the best of what is left inside that time, spread through it, each shot put
  where it belongs by when it was filmed; press again for more. **− Fewer** takes the weakest out. Pulling an
  end in asks before it takes out shots filmed outside the time.
- **The strip of shots** is where most of the editing happens. Click a shot to select it; Ctrl-click adds one;
  Shift-click or Shift-drag takes a stretch. Drag a shot to move it, and every chosen shot moves with it, in
  order. Backspace or Delete removes the chosen shots, or the one you are on. Right-click a shot (or the chosen
  ones) for its speed, pin, use again and remove. A ◐ in the corner marks film shot fast enough to play in
  smooth slow motion at this video's frame rate; *◐ Smooth slow motion* in the menu, or *◐ Slow motion* on the
  bar under the strip, slows those as far as they go while staying smooth.
- **♪ Cut everything to the beat**, the filled button in the toolbar, retimes every shot onto the beat of the
  song chosen in the box beside it.
- **Several shots at once**: Ctrl-click shots on the strip or in the list, or Shift-click the last of a stretch,
  then *Remove them* or the Delete key. Undo brings them back.
- **Cut to the new song**: choose another song and the button appears. Your shots stay in their order and every
  cut moves onto that song's beat: the app makes cuts from the song at the level (calm, balanced, lively) that
  asks for about as many shots as you have, with quick cuts jumping forward inside a shot where the song builds
  and a held shot after them. Nothing is saved until you render.
- **Extend / shorten** opens a slider for the length. Longer adds the best unused footage shot within six hours,
  each shot where it belongs in time, then lets shots run longer; shorter drops the weakest shots (never the
  first or last) and trims the rest. A new version is made; the old one stays. The same button is on posts.
- **Export for upload** puts the video (named after its title, which YouTube takes from the file name), the
  thumbnail, `Description.txt` with caption and hashtags, and the subtitles `.srt` when the story has a script,
  in `Stories/Ready to upload/<title>/` and opens it. Drag the video onto the upload page; add the `.srt` under
  Subtitles. Nothing is uploaded by the app.
- **Export for Resolve** (in the Video editor) writes a folder `<video> - Resolve` beside the saved video. It
  holds the cut as `.fcpxml` (FCPXML 1.9) pointing at your original files at their real frame rates, every
  shot on its exact frame, slow motion as a retime, photos as stills (scaled down where they were cards),
  the song under the cut at full length and the finished video over it, switched off, to compare. It also
  holds `Import <video> into Resolve.py`, which the free version of Resolve runs (Workspace → Console, choose
  Py3, drag the file in): it makes the project, brings in every file of the trip, not only the ones in the
  cut, in a bin for each day and place (`03 Dec 29 · Road to Hāna`, with *Video*, *Photos – keepers* and
  *Photos – more* inside; anything more than four hours from every shot of the cut goes to `99 Unsorted`),
  and opens the timeline. `bins.csv` is the same sorting as a list. The white behind a photo card, fades,
  captions and the look do not carry over. No original file is moved or changed.
- **Export to Resolve** writes a timeline (`.xml`) that DaVinci Resolve and Premiere Pro open with your original
  clips, the cuts, speed changes and each music stretch on its own track. *Export all to Resolve* writes one
  project file with a timeline per story, in `Stories/For editing/`.

### Selecting many, counts, and the map

- **Choosing in bulk, and looking through it.** Above the options in Find & build: *All*, *Best of both*, *Best
  videos*, *Best photos* (the best-scored third, one of each set of look-alikes), *None*; and *Take out* all
  photos, all videos, or look-alikes (where several chosen pictures show the same subject against the same
  background, only the best-scored stays). *Look through them one at a time* opens a viewer: each chosen clip
  or photo in the order it was shot, playing from its best moment, with a strip of all of them underneath.
  Left and right arrows step, X takes one out or puts it back.
- **Say what the video is about.** The box under the title is read by the app itself (subjects to show or
  leave out, length, pace, shape, music); "top-down", "from above" or "straight down" keeps the drone clips
  read as looking straight down. Both it and *Plan it with Claude* have a *Dictate* button; speech is
  written down on this computer.
- **Only what applies is shown.** The options are on one page under four headings. A trip vlog shows how the
  cuts play with the song; the other styles show how cuts follow the music, how much music and its fades.
  *Title on the picture* is huge in the centre on the first drop (count 16, or 32 where the song opens up
  there) unless you choose a smaller one or none.
- **By frames a second.** Find & build has a row of chips for the frame rates in your library, with *Can play
  in slow motion* for everything filmed at 60 frames a second or more. Typing "slow motion" or "60fps" in
  the box does the same, and `/api/find` takes `fps=` (that many or more) and `slow=true`.

- In Review clips and Photos: click one card, **Shift-click** another to take everything between, **Ctrl-click**
  to add or remove one, or drag across cards. Keep, reject or make a video from the whole selection. In Videos,
  Ctrl- and Shift-click select cards for a joint Resolve export or removal from the list.
- The menu shows the total on the left and, highlighted, what is new since you last opened that screen.
- Import and index ask what to take (a stretch of time, which devices) and whether to also make a video of each
  shoot; by default files are only indexed and scored.
- The map places cameras without GPS by a drone or phone file shot around the same time: within a day by
  default, or an hour, six hours, a week or a month. When a box you drew hides everything, the screen says so
  and offers *Show them from everywhere*. **Save the map as a picture** exports what is on screen with a title
  and counts.
- Photos can be narrowed by kind of device or one device, by file type, and by the nearest town or city, next
  to the existing genre (landscape, portrait, street, wildlife and more), people and park filters.

### Vertical and horizontal footage

- A clip counts as vertical when it plays taller than wide, including a phone clip stored wide with a quarter
  turn. When stories are made automatically and a shoot holds both kinds, the horizontal clips make the wide
  video and the vertical clips make their own 9:16 video, titled *(vertical)*. A Settings switch turns this off.
- In Find & build, when your selection holds vertical clips, choose: two videos (one of each), one video with
  both mixed, or either kind alone.

### Music that steps back, little music, or none

- *How much music* (Settings, and per video in Find & build): **steps back** (the default), **all the way
  through**, **only at the opening and the close**, or, in Settings, **vary it** from one automatic story to
  the next, some with no music at all. *No music* is in the Music list.
- Steps back: where someone talks in a clip, or its sound stands at least 6 dB above the usual sound of the
  clips around it, that shot is held for about five seconds, the music fades out for it and for the shots that
  follow until at least four seconds have passed, then returns where the song would have been. The sound of
  each clip is measured once, the first time a plan needs it. Loud wind counts as sound, so check the result.
- Talking (A-roll): in a clip where *Listen for A-roll and B-roll* heard someone say at least three words, the
  shot starts a quarter of a second before they start and stays until they finish (up to 12 seconds), with the
  music away; then the cut goes back to the other shots and the music returns. Clips that were never listened
  to are judged on loudness alone.

### Words on the picture

- *Words on the picture* (off by default; Settings and Find & build): the title over the opening shot, place
  and date stamps in the corner as each scene opens, or both. Words come in on a cut, or one beat after the
  picture opens, and go out a whole number of beats later.
- The title sits in the middle of an aerial or landscape opening shot; otherwise on the side of the picture
  with less detail, kept to about a third of the width. A stamp reads like *Boise · July 4, 2025*.
- In the Video editor, select a shot and use **Words on this shot** to add or change up to four lines: big
  title or small stamp, where it sits, when it comes in and how long it stays. Words belong to one shot and end
  with it. They are not carried into the Resolve timeline file.

### Smoother best moments

- Drone and gimbal clips: a best moment never includes a twitch (a sudden change in the camera's move, such as
  the nudge while lining up a shot), and it takes the whole smooth stretch, up to 20 seconds. Other cameras are
  allowed far more shake.
- For any camera, when the move carries on smoothly past the best moment and the picture stays about as good,
  the moment runs on with it (up to 15 seconds), so a shot following a subject is not cut off part-way.
- This reads the camera moves already measured, so nothing is analyzed again. Clips analyzed before moves were
  kept need *Measure camera moves* in Settings first.

### The Video editor is where the detail goes

- A toolbar on each video: **Extend / shorten**, **Cut to the song**, **Export to Resolve**, **Show files and
  sources**, **Script**. Below it the whole video is drawn to scale as a strip of shots; click one to select it.
- Drag a shot on that strip onto another to move it there. **Play the whole edit** plays every shot in order
  with the song before you render; it is a preview, so fades, the look and words on the picture appear only in
  the rendered video.
- Each video shot has a **Speed** choice (¼× to 4×) next to its start and length.
- **Extend** now looks in this order: unused clips shot within the time you choose (6 hours to a month), other
  good moments of the clips already in the video, then, if you leave *Look further away* ticked, a day, three
  days, a week and a month. Only after that do shots run longer. The dialog shows how many unused clips there
  are at each distance, and the new version's notes say what was used.
- **Show files and sources** opens the video and up to four folders of the clips it was cut from.

### Trip vlog: the style videos are cut in

*Trip vlog* is the style a video is cut in unless you choose another (Settings, or *Style* in Find & build).
It works from what the library already knows about each file; no AI is asked and nothing is sent anywhere. The
same footage and song always give the same edit. Cinematic, vlog and raw are still in the same list, and
videos made before keep the style they were made in.

- **It chooses, and film is the edit.** Photos take at most 8% of the screen time. Three photos stand on
  their own when the trip has them, each from a different place, each held two beats on its card, and never
  a soft or a dim one. A part of the trip that was photographed and never filmed gets a run of up to seven:
  the first and the last are held two beats and the ones between cut every half beat (2 + 5 × ½ + 2), so
  the run breathes. The film shots beside the photos give up the time and keep two beats at least. A burst
  of someone walking into the frame gives one frame: from the middle of the series, the person within about
  13% of the middle of the frame (never further than 25% from it), whole from head to feet with no part off
  an edge, and sharp. A set where the person is never wholly in the frame gives nothing. With cuts on your own
  marks, a run of quick cuts plays such a set as the walk: in to that frame, or out from it, whichever is longer,
  skipping every frame the person is not wholly in. Sharpness is the crispness inside
  the person's own box, compared only within that burst; a frame under 60% of the burst's crispest is left
  out. A subject is shown once. RAW photos, clips of the other shape and stretches with a whip-pan or a blur
  inside are left out.
- **Drone shots: orbits, hovers and smooth rises; never a yaw.** Every drone clip is read a second at a time
  from the picture alone, by comparing how the top, middle and bottom of the frame move. A letter a second
  is kept with the clip (`metrics.drone_moves`, for example `SSSOOOOVVY`): **S** static (a hover), **V**
  rising, descending, flying forward or tilting, **O** an orbit or a sideways pass (near and far move at
  different speeds), **Y** a yaw (the drone turns on the spot, so the whole picture slides together) and
  **J** jerky. A shot never includes a Y or a J second, and cut matching never slides onto one. Orbits and
  hovers are preferred, then smooth vertical moves; a steady hover is good material and is kept. A clip that
  yaws or jerks all the way through is left out and the notes say so. A shot that looks straight down (no
  sky in the top of the frame) is marked so. Each drone shot in the plan carries `drone` (orbit, static or
  rise) and `drone_moves`, its `why` names the class, and `bins.csv` in the Resolve export lists every drone
  clip's moves ("orbit 6 s, static 3 s"), so similar takes are easy to find in the bins.
- **A dronie starts once the drone is pulling away.** A clip that opens with a person filling at least 8% of
  the frame, who then shrinks, starts where they are a third of how they began, and not before two seconds
  in. It plays at half speed when it was filmed at 60 frames a second.
- **A camera whose steadiness cannot be read** (every clip reads the same, or zero) is scored on focus and
  light instead, and clips turned down only for that reading are back in. Your own *reject* always stands.
- **Order.** Strictly the order it happened: day by day, place by place, with no look ahead. A camera or
  phone whose clock was off is lined up with the device whose files carry a position: the shift (in half
  hours, up to 14 h) that brings the most of its files beside the other device's; within one device its own
  clock decides. The plan's notes say what was shifted. Each place opens on its best view from the air. One
  exception: when the last days were only photographed, the final shot may go back to the trip's strongest
  moment, under the credits.
- **The song's own shape.** Every song is measured a beat at a time (loudness, the band under 150 Hz and the
  band over 2 kHz), and from that the app finds its quiet opening, its drops (a step up that holds for eight
  beats after a quieter stretch), its breakdowns (eight beats or more well under the song's level) and its
  dropouts (one to three beats of near silence). The plan's notes list them, and the shape is kept with the
  song. The trip is laid onto it: one or two calm, slowed shots of the first place over the opening; quicker
  cuts as the song gets going; the title on the first drop; four beats a shot in a drop; six to eight beat
  holds in slow motion in a breakdown; a dip to black on a dropout with a hard cut back in. The biggest part
  of the trip starts on the strongest drop it can reach without changing the order, and the last hit takes
  the strongest shot with the credits. A song with no drops is cut as one even stretch.
- **Frames a second, and slow motion that follows it.** A video is made at 24, 30 or 60 frames a second
  (Settings, Find & build, or per video in the editor; `story_fps`). The app slows a shot on its own only
  where every slowed frame is a real one: in a video of 30, film shot at 60 (59.94) or more plays at half
  speed; in a video of 24, film shot at 30 plays at 80% and film shot at 60 at 40%; in a video of 60, only
  film shot at 120. It does so in the opening and the breakdowns, on the first shot of a drop or after a
  dip, and on the last shot, and every automatic cut gets at least one slowed shot when its film allows it.
  A clip too short for its place is passed over for one that fits. By hand, in the editor, a shot goes from
  8× slower to 8× faster; slower than its frame rate gives, neighbouring frames are blended (softer than
  true slow motion) and the plan says so. The slowed stretch always stays inside the clip.
- **Quick cuts, answered by a held shot** (`story_musicality`: `calm`, `balanced`, `lively`). The last two
  beats before a drop become four cuts of half a beat that jump forward inside the same camera shot, and
  the shot the drop lands on is held four beats (slowed when its film allows). `lively` does the same where
  the song picks up again after a quiet part; `calm` never does. Views from the air are never jump cut.
- **Framing is varied.** Each shot carries how it is composed where analysis read it (`framing`: subject on a
  third, subject centred, the camera moving, a wide view), the plan notes the mix, and in a video cut on
  your marks two shots framed the same way are kept apart where there is a choice.
- **Photos as cards on white.** In a video with film, a photo is shown as a card in the middle of a white
  frame (56% of the width, 62% of the height), with no zoom: the shot before fades to white, the photo pops
  in with a shutter sound, and the next shot fades in from white. Settings has `photo_style`: `card` or
  `full` (the photo fills the frame, cropped, never with bars). Everything else is a hard cut.
- **Cuts that follow the camera.** How the camera moves is measured for every clip after it is analysed
  (older libraries are measured once, in the background). Where a cut joins two moving shots, the incoming
  shot's start slides inside its good stretch to one moving the same way. This also applies to cuts you
  build by hand and to plans sent to `/api/cut`.
- **Cuts land on the beat.** Each cut is put on the frame nearest its beat, counted from the start of the
  video, so nothing drifts. Rendering now writes exactly that many frames for every shot of every style;
  before, each shot could run a frame long and thirty cuts put the picture a tenth of a second behind.
- **Sound.** The song comes in at once when it starts at its beginning and goes out softly; camera sound sits
  under it. The mix is levelled to about −13 LUFS with peaks under −1 dBTP.
- **Words.** The title is in capitals in Arial Black (any family can be set in Settings), with no outline and
  a soft drop shadow. `huge` is 0.31 of the picture's shorter side, held to 86% of the width by how wide
  that font's letters are (`title_size`: `normal`, `big` or `huge`; `title_caps`). It comes in on the first
  drop: count 16 or count 32 of the song, whichever is where the loudness really steps up to the song's full
  level, else the first drop found. One caption a scene at most with the
  place and the date, and credits over the last shot: places, dates, and "Music: title — artists". Captions
  off: `"words": "none"`.
- **When it cannot.** With too little footage (or enough for less than half the length asked for) or no song
  in the library, the standard cut is made instead and the video's notes say why.
- **Not done yet.** A drone clip that opens on you is not yet preferred over a photo on its own; of two
  takes that fit a place equally the one whose movement matches is not yet chosen (only the start slides);
  people in bursts and dronies are found by what stands out from the background, without the face finder;
  the editor keeps a shot's dip or rise but has no control to set one. A cut you tap by hand in Find & build follows the same
  slow-motion rule: a clip that cannot be slowed and is shorter than its place is passed over for one that
  fits, or shares the place with a second clip. In a trip vlog, photos still go where the trip puts them
  (the choice of where photos go is for videos cut on a timeline). The time zone a camera writes into a photo (EXIF OffsetTime) is not read; clocks are lined
  up from the footage alone, which needs one device with positions. A clip filmed sideways is left out rather
  than turned. Town names are used in captions and credits only; the library's *place* filter still lists
  national parks.
- **In the plan.** Every shot carries `why`, `score`, `dup_group`, `section`, `beats`, `frames` and `place`;
  `plan.trip` holds the mix, the clock shifts, and each section with its beats.
- **Place names** come from two lists that ship with the app: the national parks and 34,000 towns (GeoNames
  `cities15000`, CC BY 4.0, geonames.org). Nothing is looked up online. A spot more than 40 km from any town
  on the list has no name.

Also fixed along the way: `/api/find/story` plans inside the job instead of holding the request; a cut sent to
`/api/cut` falls into scenes by when and where it was filmed (or by a `scene` name per shot) instead of one
scene; and a task that was waiting or running when the app stopped is listed afterwards as *cut short*, so it
can be started again.

### Shaped as a story

- On by default (*Shape each video as a story* in Settings). Each scene opens on a wide or aerial shot when it
  has one; wide, people and close shots alternate instead of standing three in a row; and the video ends on
  people walking away when the last scene has such a shot, otherwise on its strongest shot.
- Time of day stays together: scenes play in the order they were filmed, and a shot only changes places with
  shots filmed within a quarter of an hour of it.
- What a shot is of comes from content search. Without it only drone and high views are known, so only the
  wide opening applies.

### Photos: All photos, Touch-ups, Interval shoots, Editor

Photos has its own group of tabs, next to Videos.

- **All photos** is the grid as before. It shows photos from a dedicated camera first when there are others too
  (*Every device* or *Drones*, *Phones* in the device menu). A **RAW or JPEG** menu shows each RAW + JPEG pair once
  (by its JPEG), or only pairs, only RAW with no JPEG, only JPEG with no RAW, or every RAW or JPEG file.
- **RAW + JPEG are one photo.** A camera set to both writes DSC01234.ARW and DSC01234.JPG side by side. Keep,
  Reject, an edit or a touch-up on one is made on the other; moving one to the To delete folder moves both, putting
  one back puts back both, and deleting one deletes both. If either file is kept, exported or used in a video,
  neither is offered for deleting. A JPEG that is only "similar" to its own RAW is not offered as a weak photo.
- **Touch-ups** lists good photos you have not edited that have something to fix (a tilted horizon, a dark frame,
  highlights close to white, flat light, grain from ISO 3200 and up), keepers first. *Touch up* one, or *Touch up
  all*; *Editor* opens it.
- **Interval shoots** finds every run of 8 or more frames from one camera at a steady beat (0.5 to 120 seconds
  apart; a frame or two missing does not break the run). Each shows its frames with the duds crossed out in red
  (blurred, black, badly exposed, rejected by you, or far weaker than the frames around them) and the best frames
  starred, picked across the whole run. *Keep the best*, *Edit the best*, *Move N duds to To delete* (or *Move all
  duds* for every shoot shown); click a frame to reject it or take that back. Filter by device (camera first) and by
  file type (RAW + JPEG, RAW only, JPEG only). Duds go to the To delete folder first; Clean up deletes them for good
  once you type DELETE.
- **Editor** works on one photo at a time (Previous / Next, or the arrow keys). Compare *Before | after* (drag the
  line), *Side by side*, *After* (hold B for the original), or **Where it changed**: the result in grey with the
  changes painted over it, orange where it was brightened, blue where it was darkened and violet where only the
  colour moved, with how much of the picture each covers. **One-click touch-up** lists what it did and why.
  **Colour grades** by mood (Natural, Moody, Teal & orange, Film fade, Warm vintage, Bright & airy, Black & white)
  or by setting (Golden hour, Crisp alpine, Coastal, Forest, Desert, Night city), with a strength. Then exposure,
  contrast, saturation, warmth, straighten, reduce grain, black and white and crop. Changes save as you make them;
  *Export JPEG* writes a new file. Your original is never changed.

### Camera first, everywhere

Wherever footage from several kinds of device is listed, a dedicated camera comes first: All photos, Touch-ups,
Interval shoots, what Find & build found (chips: Camera, Drone, Phone, Action camera, Every device), and the
editor's B track and *More footage* (Camera, then Video, Photos, Drone, Phone, All). Drone shots stay one click
away, and the editor's establishing shots still come from the drone.

### Music library: genres, and songs whose file is gone

- **Genre** chips sit over the song list, one for every genre the song files' own tags carry ("Rock; Indie" is
  both; "hip hop" and "Hip-Hop" are one). Pick any number: the list shows songs in any of them. *No genre tag*
  lists the songs whose files carry none.
- **A deleted extra copy is taken out by itself.** When a song is in the library twice and you delete one file
  from disk, that copy leaves the library at the next start (or when the Music page opens); its playlist adds,
  videos and cut marks move to the copy that is left. A song moved to another of your music folders is found
  again under its new path.
- **Songs with no copy left** are listed in a red panel: every copy is gone. Put them back from the Recycle Bin
  or Trash, or press *Take them out of the library* (no file is touched).
- **The list of doubled songs can no longer cost you both copies.** Two library entries that point at one file
  (its path spelled two ways: letter case, slashes, a link) are marked *same file (do not delete)* in
  `duplicates.txt`, and a copy whose used copy is missing is marked *only copy left (do not delete)*. Only
  lines marked *copy* are second files that may go.

### Where and what: the month chart and the time strip

Choosing a month on the Videos page shows, beside the map of where it was shot, **What it looks like**: up to 12
examples spread across that time, the best of each stretch, oldest first. Videos are shown on the Videos page and
photos on the Photos page (picking a stretch on the Photos time strip shows the same map and examples); the switch
shows the other.

### Music library: the videos cut to each song

- Under a song that videos use, *N videos cut to this song* opens a list: each video with the part of the song
  it plays and a bar showing where it cuts on the song. **Redo the cuts** opens the editor with the song ready
  to tap new cuts; **Open in the editor** opens it for everything else.
- **Cut a video to this song**, beside every song (and *Cut a video to these marks* in the marking panel), opens
  Find & build with the whole song on the timeline, from its first second to its last, and a cut on every
  mark you tapped. It stays at the top of the page while you choose the footage: a month or days, a place on
  the map, a device, or words. *Make the video* then cuts that footage on your timeline. You can still add,
  move and remove cuts there, and stretches you leave without cuts are cut up by the app.
- **A cut generator.** On the timeline, *Generate cuts…* reads each song's shape (quiet opening, groove, drops,
  breakdowns) for the part that plays and places the cuts at one of three levels: *calm* (long holds, a cut
  on each phrase), *balanced* (cuts on the bar, and the two beats before each drop as four quick cuts) and
  *lively* (cuts on the beat, quick cuts wherever the song picks up). *Another variation* keeps the level
  and arranges the long and short shots differently; the same song, level and variation always give the
  same cuts (`GET /api/music/{id}/cuts?level=&variation=&a=&b=`). A quick cut is the shot before it jumped
  forward 0.6 seconds, or the next photo of a run when the selection has enough unused photos; every run is
  answered by a held shot, film, from the air or steady.
- **Where photos go, and ground or air.** On the timeline: photos mixed in, in the quick cuts (film takes
  every paced shot), the first half, the second half, or none; or film until every clip has been shown and then photos to the end. Of photos
  that look alike only the best is used, except in a run of three or more quick cuts, where a series of one
  subject plays as a series; otherwise the photos in a run each show something else and are spread over the
  time they were taken. Enter drops a cut and Backspace takes the last one back. *Ground first* prefers film with the
  camera's own sound; *Air first* prefers views from the air, which are silent, so the music carries them.
- **As much of the song as you want.** On the timeline in Find & build, the bracket on a song shows the part
  that plays. Drag it along the song, or drag either end to take more or less, up to the whole song (or
  double-click it, or press *Whole song*). The video is as long as what plays, up to 30 minutes, and the
  marks you tapped on the newly covered part come in as cuts. A first song put on the timeline is taken
  whole, and a later one adds all of itself. *Whole song* and *Use my marks* are also on *Cut to the song*
  in the editor.

### Playlists from Spotify, without a login

- Spotify's own **Download your data** export (Account → Privacy; the "Account data" package arrives by email
  in a few days) holds every playlist with the day each song was added. In the Music library, open *Playlists
  from Spotify* and choose the folder it unpacks to, or type the path of the .zip. Nothing is sent to Spotify.
- Songs are matched to your music library by title and artist. When a video is made and you leave the song to
  the app, a matched song added within 14 days of the footage is taken first, and the video's notes say which
  playlist it came from. Find & build lists those songs under the Music choice: click one to use it.
- Songs you do not have show *Open in Spotify*. The app does not download music: Spotify does not allow it.
- The Spotify Web API was not used: it needs a registered app and an account login, which this app avoids.

### National parks, across the whole library

- Find & build has a *By national park* row. **Find the national parks in my library** goes through every
  video and photo; a file without GPS is placed as on the map, by a GPS-tagged file shot within the time you
  chose there. Click a park to see everything shot in it. United States parks and NPS sites only.

### Photo albums by place and time

- In Photos, **Albums by place and time** gathers photos taken within eight hours of each other and within
  60 km. Each album is named for its park or nearest town and its dates, and has its picks: no rejected
  photos, the best one of each set of near-duplicates, forty at most.
- Open an album, click photos to leave them out, choose a song, *Pick a song for me* or *No music*, with or
  without the shutter sound, and **Make a video of this album**.

### Choosing the days footage comes from

- Find & build has a calendar, *By exact day*: days with footage show how many files there are. Click a day,
  then a second day to take everything from the first to it, or type the two dates.
- Music library → *Playlists from Spotify* → **Songs added while you were filming** lists each playlist song
  with the videos and photos shot within a few days of the day it was added, and makes a video of that
  footage with that song (or, when the song is not in the library, with one you pick).
- The same panel reads **Soundify**'s folder (`soundify_library.json` / `soundify_playlist.json`): playlists with
  the time each song was added, and the audio files it saved, which can be added to the music library.
  **Playlists worth adding** lists playlists whose songs were added while you were filming but are not in the
  library yet. Nothing is downloaded by this app. A video's song is, by default, the library song added to a
  playlist closest to when its footage was shot.
- **Touch up** (on a story and in the editor) makes a new version of the same cut with a mood (Polished, Golden
  hour, Moody, Cinema, Faded, Dreamy, Crisp and more: light colour grades), the clips matched to each other in
  colour and contrast, and optional 2.39:1 cinema bars. The default stays natural, as it came out of the camera.
- **Tribute**: a video or a photo gallery of one person. *Set up people* downloads two small open face models
  once (YuNet and SFace from OpenCV's model zoo, about 37 MB); *Look for people* goes through the analyzed
  footage on this PC and groups faces that look like the same person. Nothing is sent anywhere and no file is
  changed. Pick a person to see every day they appear, choose a range of days, a song (or let the app pick one
  from playlists around those days) and a length, then make it. Groups have no name until you type one; two
  groups of the same person can be joined, a group can be hidden, and *Forget everyone* clears it all.
- **Titles, outros and cinema bars.** With *title* ticked, the video's title is set on the picture where the song
  opens up (the first clear step up in the music; the opening shot when there is none), in the middle of a wide
  shot and otherwise beside the subject, and the automatic thumbnail is taken from that frame. *Outro* sets when
  and where it was shot and the music credits over the last shot. *Cinema bars* adds 2.39:1 bars. *Title colour*
  and *font* (an imported font, or one installed on the PC) style the words. All of these are ticks in the
  Automatic videos bar; Find & build has its own. The app cannot read titles out of your past videos, so this
  is set by these choices and not learned.
- **Soundify's information files are read by themselves**: when a music folder is added (songs already analyzed
  are not listened to again), and at each start of the app. Lyrics and genre stored in a song file are kept
  with its tags; Soundify itself records neither.
- **Dictate** on Plan & build: press, say what you want, press again. The app writes it down with its own
  speech recognition (set up once on the A-roll & B-roll screen); the recording stays on this PC.
- **Video editor chooser.** Search, sort (newest, length, number of clips, title) and filter stories by song or
  number of clips. Below it, start a new story from several shoots: click, Shift-click a range, Ctrl-click to
  add or remove, or drag one shoot onto another.
- **Song dates.** A playlist song is tied to a library file only when it is the very file Soundify saved, or
  title and artist both agree (a file with no artist is tied by title only when that title is unique, and the
  screen says so). A song has one date: the first time it was added to any playlist; later adds are listed but
  not counted. A song in the library twice counts once (*Songs you have twice* in the Music library), and that
  list can be written into a `duplicates` folder inside the Soundify folder. The extra copies can be taken out of
  the library there too. No file is moved or deleted.
- **Song search.** Wherever a video's song is chosen (Quick recut, the editor, Tribute), type part of a name
  and pick from the matches.
- **Shape, style and sound effects** for automatic videos sit in the same bar: horizontal and vertical reels
  (default), horizontal only or vertical 9:16 reels only; trip vlog (default, see below), cinematic music video, vlog (camera sound, music at
  the opening and close) or raw (no music); and sound effects where they fit. Find & build has the same Style.
- **Automatic videos** (Studio, top of the Music library, and in the index and import dialogs): *One video from* each
  shoot, or footage within a day, 3 days, a week, 2 weeks or a month, a *Length*, and *Made from*: video
  clips only, video with photos, photos only, or everything in the order shot. The same bar is on the Studio
  screen. Every video the app makes on its own goes by these.
- **Plan & build** (above Find & build): describe the video in your own words, with the time, the kind of
  music and how it should be cut. The app gathers the footage and songs that fit (a time named in your words is
  understood; songs from your playlists around then are offered first) and writes a prompt for Claude. You paste
  it into Claude, paste the reply back, and the app builds the video. No AI runs in the app and nothing is sent.
- Cuts land on the beat by default (*Every cut on a beat*); *Nudge onto nearby beats* is still in Settings and
  in each video's Quick recut. **Quick recut** lists the songs you added to playlists around when the video was
  filmed first, to change its song. In the Music library, **Footage to edit to this song** under a song shows
  the shoots filmed around each time you added it to a playlist, with **Generate a video** and how close in time
  counts (the same day up to a month).
- Videos can be filtered by the song they use. **Regenerate** (on a story and in the editor) makes a fresh
  version with the same song: the cuts retimed, more footage from around that time, or both, always in the
  order it was filmed.
- Indexing a drive asks what to do: **Index** (list the files), **Analyze** (score what is indexed from there
  and waiting), **Make videos** (one for each analyzed shoot from there without one), or **All three**, with
  **Cancel** beside them. A running job can be paused or cancelled from its progress bar.
- On that calendar the arrow at the start of a row takes the whole week, and the weekday letters keep only
  those days of the week. **Show everything in the library** lists all of it with no filter.
- The build panel says how much video the selection holds and how much of it is best moments. **One video per
  place** splits the selection into groups shot no more than a day and a half apart and within 60 km, and makes a video of each.
- Find & build: *First footage from* and *Last footage until* leave out anything in the selection outside
  those days.
- Extend: more footage can come from around the video, only before its first clip, only after its last, or
  from two dates you choose.
- Video editor: the *More footage from around then* panel also takes two dates.
- **Photos cut to the music.** In a video with photos and a song, each photo is held for a changing number of
  beats: quick runs that end on a longer hold where the song is loud, long holds where it is quiet, every cut on
  a beat. A photo time you set yourself is left alone. With *quicker where the song is louder*, film swings
  between short and long shots too.
- **A length you ask for is reached** with the best moments first, then other good moments of the same clips
  (up to six a clip), and only then by letting shots run past their best moment.
- **One shape per video.** Vertical film is never put in a wide video or the other way: a mixed selection makes
  a wide video and a vertical reel (a single stray clip of the other shape is left out). Extend, Regenerate,
  *More footage* and *Cut to the song* in the editor only bring in film shot the same way as the video.
- **Vlog style takes turns**: a stretch of music, then the camera's own sound alone, and so on; the camera is
  silent under the music.
- **Extend / shorten and Regenerate in the Video editor work on the timeline you are looking at**: the new cut
  arrives shot by shot, and nothing is written until you press **Render**. From the Videos screen
  the same buttons still make a new file. The editor also has ticks for *Add the title where the song opens
  up* and *Outro*, beside cinema bars.
- **When you filmed** (Studio): a square for each day of the year, brighter the more was shot. Hover a day for
  its videos, photos, minutes of film and which camera each came from; click it to open that day in Find & build.
- **The new menu, and the way back.** The menu has five sections, each holding the screens it replaced as tabs:
  *Library* (Studio, Review clips, Photos), *Music*, *Make* (Find & build, Plan with Claude, A person, A-roll &
  B-roll), *Videos* (All videos, Editor) and *Publish* (Approve posts, Blog, Schedule). **Classic menu** at
  the bottom of the menu puts every screen back in the list as it was, and **New menu** switches back. Only the
  menu changes; every screen and link works in both.
- **Videos is for making, Publish is for posting.** In the new menu a video card no longer carries the post
  form. It says the words are written and has one **Publish…** button, which opens that video's post on
  *Publish → Approve posts*. The title, caption, hashtags, **Title thumbnail…**, **Export for upload**, approval
  and the schedule are all there, with one link back to the editor. The classic menu keeps the form on the card.
- **Songs you have twice can be removed.** *Songs you have twice* in the Music library has **Remove … extra
  copies from the library**, and each copy has its own *Remove from library*. Only the library entry goes: the
  song file stays on disk, untouched. Playlist dates, cut marks and finished videos move to the copy that is
  kept, and reading the music folder again does not bring the copy back (*Let them come back* undoes that). A
  song whose file has gone missing can be removed from the library the same way.
- **Drafts.** A video the app makes on its own (after indexing, importing or *Check for new files*) is a draft:
  Videos shows *Finished* and *Drafts*, and each draft has **Keep** and **Discard** (which takes it off the
  list; the file stays in the Stories folder).
- **In the Video editor**: **Undo** takes back the last change to the cut, including a whole Extend or
  Regenerate. **Pin this shot** keeps a shot as it is when Extend / shorten or Regenerate rework the cut in the
  editor. **Why this shot** says how the clip scored and what the app saw in it. Under the timeline, the song's
  sections and a tick on every bar are lined up with the video. **Preview 10 seconds** renders ten seconds from
  the selected shot as the finished video would be (look, words, fades, music) without saving anything.
  **Title look** sets the colour and font of titles as your default.
- **Music library rows**: *Footage to edit to this song* shows how many videos and photos were shot around the
  day the song joined a playlist, and is left out for songs with none until footage comes in. Click anywhere on
  a song's row to open or close what is under it.

### Autopilot: the AI keeps working, and asks before anything it can't take back

Autopilot shares the **AI helpers** card under the menu: the model on top, what Autopilot is doing below. Click the Autopilot half (or the pill at the top right when something waits for you) to open its panel:

- **Mode**: *Off*; *Suggest* (finds work and lists it, runs only what you approve); *Safe* (runs low-risk work by
  itself, with a rest between tasks); *Nonstop* (starts the next task as soon as one finishes while the PC has room).
- **How hard**: 25%, 50%, 100% or *Auto*. Between tasks it samples the processor, memory and graphics card
  (nvidia-smi when there is one). Auto backs off while you use the PC and ramps up when it is idle. Whatever the
  setting, an open editor, game, OBS or render, a busy graphics card, or heavy load from other programs pauses it,
  and the app jobs it started wait at their next step until the PC is free again.
- **Where work comes from**: only the library as it is. Footage imported but never analyzed (or that failed),
  finished videos with no post text, videos the AI has not reviewed, draft posts. In Nonstop the model may also
  suggest tasks from the same facts and your notes; a suggestion that names an id it was not shown, or quotes a
  number that is not in the data, is thrown away. The same task is not suggested twice within two weeks.
- **Waiting for your approval**: anything that publishes, deploys, spends money, messages people or deletes is a
  draft with **Review**, **Approve** and **Dismiss**. **Review** opens what it will do and the real data it acts on:
  a post's picture, caption, tags and time; each change to a video; the amounts in a request for funds. **Approve**
  does it right away; **Dismiss** drops it. The check is made again right before a task runs. New drafts stop at
  20 waiting. A phone push (ntfy) is optional; with the app's address from your phone (Tailscale) the push has
  Review, Approve and Dismiss buttons too, each carrying that task's own secret.
- **Models**: per kind of task, the model on this PC, a helper PC's model over a private network (back to this PC
  when it does not answer), or Claude online. Online is off until you tick it, and then has a daily token and
  spend cap; at the cap the AI shows a **request funds** card (reason, what it buys, expected use). Approving it
  raises today's cap. It never moves money.
- **Quality**: every result is checked; empty, thin or duplicate results are dropped, and written answers get a
  second scoring pass from the model. **Log** lists every action with its cause.

## Screenshots

| | |
|---|---|
| <img src="docs/screenshots/studio-home.png" alt="Studio home screen"> | <img src="docs/screenshots/music-library.png" alt="Music library"> |
| **Studio**: card watcher, import buttons, music vibe counts and the imported shoot (8 clips from an A7C and a Mavic 3 card). | **Music library**: tempo, vibe and the section/energy strip for each analysed song. |
| <img src="docs/screenshots/design-mockup.png" alt="Design mockup of the full app"> | |
| **Design mockup** (`docs/design/mockup.html`, sample data): the planned processing pipeline and later steps. Not built yet. | |

The app screenshots use synthetic footage and songs made with the test suite's FFmpeg helpers
(`engine/tests/conftest.py`): steady, shaky, blurry, accidental and near-duplicate clips with Sony XML and DJI SRT sidecars.
This is why the hero shows a fractal test scene rather than real footage.

## Run it on Windows

1. Install **64-bit Python 3.11 to 3.14** from <https://www.python.org/downloads/windows/>. Tick *Add python.exe to PATH*.
   Python 3.15 also works, but content search isn't available for it yet; the launcher skips it and says so.
2. Install **FFmpeg**:
   ```bash
   winget install Gyan.FFmpeg
   ```
3. Double-click **`run.bat`**. The first run installs dependencies, which takes a few minutes. Your browser then opens the app at <http://127.0.0.1:8765>.
4. In **Settings**, choose your library folder and, ideally, a backup folder on a second drive.

The app runs only on your PC. The server listens on `127.0.0.1`, so other devices can't reach
it, and footage never leaves your machine.

Command-line options (from the repo folder, with `PYTHONPATH=engine`):

```bash
python -m iss import "E:\"
```

```bash
python -m iss index "F:\"
```

```bash
python -m iss music "C:\Users\you\Music\Edit songs"
```

`index` catalogs a drive in place, scores the clips and builds the stories; add `--no-stories` to stop after scoring.

## Run it on macOS / Linux

Install Python 3.11+ and FFmpeg (macOS: `brew install ffmpeg`), then from the repo folder:

```bash
./run.sh
```

On a Mac you can instead double-click **`Start intelscraperstudio.command`** in the folder (the first time, macOS may ask you to right-click it and choose Open).

The first run creates `.venv` and installs `requirements.txt`. The app then serves on <http://127.0.0.1:8765>.
`run.sh` passes extra flags through to `python -m iss serve`, which accepts `--port` and `--no-browser`.

## Where things are stored

| What | Where |
|---|---|
| Imported footage (+ sidecars) | Library folder → `YYYY/YYYY-MM-DD/<camera>/` |
| Backup copy | Backup folder, same layout |
| Footage indexed in place | Stays on its drive, exactly as it was |
| Finished videos | Stories folder (default `Videos/intelscraperstudio/Stories`) |
| Edited photos | Photos folder (default `Pictures/intelscraperstudio`), in a folder per day |
| Blog & portfolio site | Site folder (default `Documents/intelscraperstudio site`) |
| Catalog, thumbnails, preview files | `%USERPROFILE%\.intelscraperstudio\` (`~/.intelscraperstudio/` on macOS/Linux; override with `ISS_HOME`) |
| Settings | `%USERPROFILE%\.intelscraperstudio\config.json` |
| Autopilot queue, log and settings | `autopilot.db` and `autopilot.json` in the same folder |

The catalog is a database on disk, so everything indexed, analyzed, sorted and edited is still there after the app is closed, restarted or updated. Updating the app (`git pull`) changes only the program; a newer version adds what it needs to the catalog when it starts. Only the list of recent jobs starts empty each time.

## Development

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

The tests generate synthetic camera cards with FFmpeg: steady, shaky, blurry, smooth-pan,
accidental and near-duplicate clips, plus Sony XML and DJI SRT sidecars. They also generate
songs at known tempos. That way the import, scoring and music analysis are checked against
known answers.

## Structure

```
engine/iss/
  media.py     metadata: ffprobe + Sony XML + DJI SRT
  ingest.py    card detection, verified copy, dedupe, shoot grouping
  analyze.py   focus / steadiness / light, best moment, duplicates, thumbs, proxies
  music.py     tempo, beats, energy, sections, vibe
  story.py     stories: scenes, cut to music, hand edits, render
  prompt.py    typed requests: built-in rules + optional local model
  vision.py    optional content search (CLIP, local)
  publish.py   post packs: thumbnail, title, caption, hashtags
  style.py     editing style learned from finished videos
  narrate.py   scripts, subtitles (.srt), captions and voiceover
  autopilot.py the always-on work engine: queue, modes, capacity, model routing, approval gates
  compose.py   composition: horizon tilt, subject placement
  speech.py    listening to clips: A-roll or B-roll, transcripts, footage for a topic
  timeline.py  timeline export for DaVinci Resolve (FCP7 XML), rough cuts from A-roll and B-roll
  resolve.py   export for Resolve: FCPXML 1.9, the script that sorts a trip into bins, bins.csv
  shape.py     the shape of a song read from its sound: opening, drops, breakdowns, dropouts
  cuts.py      the cut generator: cuts from a song's shape at three levels of musicality
  drone.py     how a drone clip moves, a second at a time: static, rise, orbit, yaw, jerky; dronies
  photo.py     photo scoring, edits, export
  sorting.py   photo genres, looks score, best of each set
  places.py    national park lookup (data/parks.json.gz, built by tools/build_parks.py)
  posts.py     post queue, schedule, calendar file
  site.py      static blog & portfolio site
  tiers.py     portfolio / stock / social tiers, the stock export (a metadata file per agency) and the portfolio-site export
  upload.py    stock accounts: each agency's rules, and the opt-in SFTP / FTPS upload of a stock export
  server.py    local API (FastAPI) + serves the UI
web/           the interface (no build step); posting.js holds the editor, approval, schedule and blog screens
docs/design/   clickable mockup of the full app
docs/PLAN.md   the build plan
docs/screenshots/  README images
run.bat / run.sh   launchers (Windows / macOS + Linux)
```
