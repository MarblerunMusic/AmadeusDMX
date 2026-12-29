# Song preparation and analysis editor

Working checklist for the song-library, analysis and manual-override project. This is a plan, not a description of
features that already exist. Keep the original request at the end for context, and update the checkboxes as work is
completed. Each phase should be independently reviewable; a phase can be split into smaller changes.

## Goal and boundaries

Prepare songs before an event: browse local music and supported DJ libraries, analyse and separate selected songs
without generating a light show, inspect the waveform and form, and correct the form and genre so the live show
actually follows those corrections. Leave space above the waveform for a future lighting editor; building that editor
is out of scope here.

Work on a non-`main` branch. Build the Windows app first, then bring the interface to Mac. Agree on additional
section/genre vocabulary with the user before implementing those parts. This plan currently prioritizes VirtualDJ;
other DJ libraries should be added through separate, researched integrations rather than assumed to have the same
capabilities.

## What exists today

- The shared Python engine analyses audio and caches the result in
  [`amadeus/audio/analysis.py`](../amadeus/audio/analysis.py). An analysis contains beats, downbeat indices and
  phrases in [`model.py`](../amadeus/audio/model.py); timing already uses that grid. Beat detection and downbeat
  selection are in [`beats.py`](../amadeus/audio/beats.py). This is not yet a user-editable DJ beatgrid.
- [`form.py`](../amadeus/audio/form.py) distinguishes song and club form. Song phrase parts currently include
  intro, verse, prechorus, chorus, bridge, instrumental, drop and outro. Separately, the director's section
  vocabulary includes intro, groove, buildup, drop, breakdown, outro, verse, verse 2, prechorus, chorus, bridge,
  middle, instrumental and instrumental 2. Verse 2 and instrumental 2 are intended to feel more intense than
  their originals but less intense than a chorus; middle is a slow, usually instrumental part a little quieter
  than a verse. Instrumental is groovy but less full than groove. Lighting also follows the music's actual energy.
  Song parts and lighting sections remain related but distinct concepts.
- [`genre.py`](../amadeus/audio/genre.py) defines cinematic, classical, ambient, EDM, chill, house, techno, trance,
  psytrance, hardstyle, hardcore, drum and bass, dubstep, hip-hop, R&B, pop, rock, metal, reggaeton, cumbia,
  afrobeats, amapiano, Latin, disco, funk and jazz. Genre can also be unknown. A per-track manual choice already
  exists via `amadeus genre` and is stored in `config/genres.json`; reuse or migrate it rather than introducing a
  competing override. Some familiar subgenres are currently grouped under a broader genre, not separate choices.
- [`stems.py`](../amadeus/audio/stems.py) optionally separates drums, bass, vocals and other using Demucs and
  caches them. The required packages and model must be installed locally; offline preparation must report when they
  are unavailable rather than pretend separation succeeded.
- Analysis and separation are not the same as a director's plan or a generated timecode show. The existing
  [`pipeline.py`](../amadeus/pipeline.py), [`tracks.py`](../amadeus/show/tracks.py) and
  [`timecode documentation`](timecode.md) show that derived plans and shows have their own caches. Manual changes
  must reach those consumers and invalidate stale results, including changes to labels with unchanged boundaries.
- Windows and Mac have separate native interfaces backed by the same Python engine; see
  [`architecture.md`](architecture.md). A live DJ integration is not necessarily a DJ library or beatgrid importer,
  so the format and availability of each library and grid need separate verification.

### Current preparation and planning data flow

- [`analysis.py`](../amadeus/audio/analysis.py) uses the original file when it is readable, or caches a decoded WAV
  for other formats. The decoded cache is keyed by original path, size and modification time; automatic analysis
  caches are keyed by the readable file's path, size and modification time, analysis version and tempo choice.
  Moving a file can therefore require preparing it again even when its byte-identical saved edits remain available.
- Audio-only preparation writes automatic analysis without a genre or show. Normal analysis loads the original
  file's saved edits, attaches available notes and vocal information from the readable file's
  [`stems.py`](../amadeus/audio/stems.py) cache, determines genre and automatic form, then overlays manual section
  intervals. Stem caches are also location- and metadata-based. Older analysis missing measurements needed for
  edited sections is refreshed; the automatic cache itself does not become the edited form.
- [`edits.py`](../amadeus/audio/edits.py) stores versioned sections separately from caches. On Windows, shared
  sections and manual genres follow a valid embedded ID; without one they follow full file bytes. A
  location-specific section copy takes precedence. Existing byte-keyed choices remain available while those bytes
  are unchanged and, for copy edits, the location is unchanged. [`genre.py`](../amadeus/audio/genre.py) also retains
  its legacy filename fallback.
- [`pipeline.py`](../amadeus/pipeline.py) receives the finished analysis for live, single-track and timecode
  planning. Its plan key includes the section/measurement signature for manually edited forms and the selected
  manual genre; an editor-only custom display name does not change lighting or invalidate a plan.
  [`show/tracks.py`](../amadeus/show/tracks.py) retains prepared shows in memory, can replan after stems finish,
  and rebuilds a loaded song's show when its saved sections, genre or VirtualDJ grid changed.
- [`timecode/build.py`](../amadeus/timecode/build.py) uses the same planning path; the
  [`timecode engine`](../amadeus/engine/timecode.py) checks a separate show key before loading or rewriting cues.
  [`tape.py`](../amadeus/timecode/tape.py) identifies a generated show by the original file's embedded ID (or its
  content and location), plus the rig. Older shows with only a filename and rig are retained but not automatically reused: they cannot be
  attributed safely, so a new show is generated. A mismatched show key still causes a rewrite, which would not
  preserve future hand-edited cues. The separate baked DMX file is only rewritten when baking.

### Override and regeneration rules

- The automatic analysis is disposable; sections and display labels are a separate sparse layer. A copy-specific
  layer takes precedence over shared edits, and automatic form fills the remaining intervals. Custom display names
  do not change lighting. A manual genre overrides detection for files sharing an ID, or identical untagged files;
  choosing automatic suppresses the legacy filename fallback for that identity.
- Resetting a section removes its manual interval so that automatic analysis supplies it again. Returning an
  independent copy to shared sections removes that copy's layer, revealing the current shared layer or automatic
  form. Resetting the genre is separate and does not remove sections. These choices must not erase unrelated edits.
- Reanalysis, completed stems and updated models can change the automatic measurements or form, but do not write
  over saved manual sections or genre choices. Reapply the manual layer after automatic form and recalculate
  measurements for its spans. Analysis versions select new audio caches; stem caches do not currently identify every
  model change, so upgrading a model does not itself guarantee that existing stems are regenerated.
- Planning must use the finished form and genre, with changed inputs invalidating dependent plans and generated
  cues. An already playing show changes on its next load. A future lighting editor must store hand edits in their
  own layer, separate from the generated show, so that regeneration cannot overwrite them.

### Planned song identity and recovery

The user chose automatic embedded IDs during preparation, and chose not to compare audio to validate an ID. On
Windows and macOS, offline preparation now writes an ID into supported music files before analysing them. Shared section
edits, genre choices and analysis, instrument and show caches follow this ID across moves and metadata changes.
Making a copy independent gives it a new ID that keeps using the original's analysis and instruments. Linked,
read-only or unsupported files are prepared untouched and keep byte- and location-based behavior. The user accepted
that existing test edits and caches may no longer be recognized after tagging. macOS tags songs the same way, but
cannot lock a file while doing it: the previous file's bytes are checked after the tagged copy takes its place,
and kept beside the song if they changed meanwhile.
ID lookups require the bundled tag helper; a source checkout can build it with
`dotnet build windows/AmadeusTags/AmadeusTags.csproj`, or set `AMADEUS_TAGGER` to a built helper. A missing helper
is reported rather than silently ignoring IDs. Files the helper cannot read use byte-based choices and log a warning.

- A versioned Amadeus ID identifies a set of edits, not the audio itself. Store it in a dedicated custom metadata
  field without changing other tags or the sound. Copies inherit the ID; making a copy independent assigns that
  file a new ID and copies its selected edits and show without changing the others. Future manual lighting edits
  must remain independent too. Existing byte-identical copies without IDs should be associated with the same
  identity when safely recognizable.
- Keep a durable, versioned local catalogue of IDs, known locations, edit scopes and references to generated data.
  A location is a hint, never proof that the file is the same song. Renames, moves, unavailable removable or
  network drives, and deletion must not delete edits or generated shows. A copy whose embedded ID was stripped
  can be suggested for recovery, not silently matched.
- As requested, do not compare audio to validate embedded IDs. A replaced or changed recording that retains an ID
  could consequently be treated as the original; changed audio may require reanalysis and review of timed edits.
  The current catalogue uses whole-file identity to associate byte-identical untagged files. File bytes also remain
  the revision token used to reject stale editor saves, even when saved choices follow an embedded ID.
- Adding a tag changes the current byte-based identity, so older sections, genre choices and caches may no longer
  be recognized; the user accepted this for the current test data. Cache reuse must still account for
  analysis/model versions and relevant settings. Preserve manually edited future shows rather than overwriting
  them on regeneration.
- Write only when the file is writable and its format supports a verified, non-destructive custom tag. Coordinate
  concurrent preparation and editing, detect changes made during the operation, preserve unrelated metadata and
  file attributes, and verify the new tag before considering the operation successful.
  If another process replaces the file during tagging, the displaced file is preserved as a backup and the error
  identifies its location. If tagging or verification fails before replacement, the original is untouched.
- Unknown versions, corrupt records and ambiguous matches must be reported, not silently resolved. Recovering a
  candidate must preserve its original record and avoid overwriting existing independent edits. Test format and
  DJ-software interoperability, cancellation, read-only media, interrupted writes, copies, hard links, migrations
  and concurrent updates before enabling tag writes.

## Phased checklist

### 0. Agree the first milestone

- [x] Choose the first app platform: Windows first, then Mac.
- [x] Confirm VirtualDJ is the first DJ library; add djay Pro and Mixxx later, Windows first. Decide on Mac
  support for those libraries later.
- [x] Review the existing sections above with the user and agree on additions and their lighting meaning. Add
  verse 2, instrumental 2 and middle, and make instrumental less full than groove.
- [x] Review the existing genres with the user. The current selection is sufficient for now; no additions were
  requested.
- [x] Decide when edits apply to a playing song: on its next load for the first version.
- [x] Decide how identical files share edits: share by default, with an independent per-copy override.

### 1. Durable song preparation foundation

- [x] Add storage for shared and per-copy section edits, separate from disposable caches, and connect it to the
  Windows editor. Shared edits now follow the embedded ID on Windows, or the whole file's bytes without an ID.
- [x] On Windows, make a song copy's section edits independent or explicitly return it to the current shared
  sections. Independent edits follow the copy's own ID; for an untagged file they stay with its location.
- [x] Apply saved section intervals on analysis and preserve them in rule, model and timecode plans, including
  cache keys when a label changes.
- [x] Recalculate the available energy, rhythm, vocal and instrument measurements for manually split spans,
  including after instrument separation; invalidate manual-form plans when their measured inputs change.
- [x] Recalculate brightness trends and tempo-ramp shares for split spans. New analyses retain the source detail;
  an older cached track with saved sections is reanalysed once on its next load to obtain it. Unedited tracks keep
  their existing caches. This one-time refresh can take time and should eventually be surfaced in preparation UI.
- [x] On Windows, explicitly recover independent copy edits after a move or rename using a matching embedded ID
  or, without an ID, byte-identical files. Choose the original location; the original and shared records remain
  unchanged. Recovering older location-keyed copy records for a tagged file remains open.
- [x] Trace the existing analysis, genre override, stems and plan/timecode cache paths end to end, including decoded
  audio and existing tracks. The current flow and unresolved identity risks are recorded above.
- [x] Design versioned, durable per-track manual edits separately from disposable analysis caches. The planned ID,
  catalogue and recovery policy above covers moved, renamed, duplicated, deleted and unavailable files, subject to
  the user's decision not to compare audio.
- [x] Start the identity catalogue: offline audio and instrument preparation now assign durable local IDs to
  byte-identical files, without writing to music files or changing existing edit and cache identities.
- [x] On Windows, write an ID to supported audio files before offline preparation, keeping existing IDs and giving
  byte-identical untagged copies the same ID. Existing byte-keyed test edits and caches are not migrated.
- [x] On Windows, use embedded IDs for shared section and genre choices and for locating existing independent
  section snapshots. Keep byte-based stale-write checks and the previous behavior for untagged files.
- [x] On Windows, give an independent copy its own embedded ID, carrying over its sections, genre and saved shows
  while still sharing analysis and instruments. Returning to shared restores the original ID. Analysis, instrument
  and show lookup follow IDs, and files that cannot be tagged are prepared untouched, with a note in the queue.
  Tagging and sample preservation are tested for WAV, FLAC, MP3, OGG, AIFF, M4A, AAC and Opus.
- [x] Check tagged files in VirtualDJ, djay Pro and Mixxx with the user's software (tags, cues and grids kept).
- [x] Define how detected data and individual manual corrections combine, how to reset to automatic, and how
  reanalysis, stem completion, model upgrades and genre changes preserve user work.
- [x] Apply overrides consistently before every relevant live, single-track and timecode planning path. Recompute
  dependent data and invalidate cached plans/shows when timing, section labels or genre change. Decide how to handle
  an already-generated show without silently losing future hand edits.
  A running show checks a song when it is loaded onto a deck, and after a save once the song is no longer heard.
  Generated timecode shows use content and location identity rather than filename alone; legacy shows are retained,
  not reassigned. Decision: future hand-edited cues are stored in their own layer, like section edits, never inside
  the generated show, so regeneration cannot overwrite them. The lighting editor must follow this.
- [x] Add focused tests for persistence, precedence, stale caches, missing/moved files and unchanged behavior when
  no overrides exist. Deliver a small vertical slice proving a saved correction affects a real show.

### 2. Song browser and offline preparation

- [x] Add an initial Windows **Songs** page for browsing local drives and folders and listing supported audio in the
  selected folder. This first slice is read-only; DJ libraries, preparation, statuses and the editor remain below.
- [x] Extend the library page to show inaccessible files and missing DJ-library tracks clearly.
  Windows rows say why a VirtualDJ track is missing, unsupported or unreadable, and name a drive that isn't
  connected. A file that can't be opened is flagged in both status icons. A disconnected drive's own VirtualDJ
  database can't be read until it is connected; other DJ libraries belong to section 3.
- [x] Add a right-click menu to favourite local folders for easier access later. Favourites persist across restarts;
  disconnected or missing folders remain listed and show an error when selected.
- [x] Display separate, accurate analysis and stem statuses, including missing, queued, in progress, complete,
  failed and stale where applicable; distinguish preparation from light-show generation.
  Windows shows current-version cache snapshots and queued, running and failed states for both audio and instruments.
  It identifies incomplete caches, and marks them out of date after an analysis version change or when a song without
  an Amadeus ID changed since it was analysed. It checks cache structure, not every byte, and by choice doesn't
  compare the audio of songs that carry an ID.
- [x] Support multi-selection including Shift-click, and a context action on selected songs or a folder. Folder
  preparation includes files directly in that folder, not subfolders; the menu says so.
- [x] Run a bounded background preparation queue that analyses and separates without invoking a director, writing a
  show or making network requests. Resolve the genre-detection path explicitly: existing detection may use the
  Decisions API, so offline preparation must disable that path rather than merely omit the director.
- [x] Add an offline, cache-only audio-analysis worker that skips genre detection and show generation, and make
  interrupted ffmpeg decodes safe to retry.
- [x] Let Windows users select songs and run that audio-only worker sequentially, with progress, per-song errors and
  cancellation. Starting a show in the app stops its queue first; an attached external show stops it when detected.
  It does not generate a light show.
- [x] Add instrument preparation to the same queue, including an explicit, separate online model download. Keep
  audio-only and instrument-only actions, and serialize separation with live workers for the same track.
- [x] Show preparation and song-editor activity in the Windows sidebar, including audio-reading percentage and
  approximate Demucs separation percentage. Unmeasured analysis and cache-writing stages show their names instead
  of an invented percentage; completion and failures remain visible when leaving the Songs page.
- [x] Show per-song and overall progress, failures, cancellation/retry, missing models, and storage requirements.
  Keep the interface responsive; coordinate resource use with any live show and avoid duplicate jobs.
  Windows shows each active song's measured stage, completed-step progress, all errors and stopped steps, and can
  retry failed or stopped steps without repeating successful ones. Before queuing or retrying songs, it estimates
  additional instrument-cache space for the actual selection and shows free space on the cache drive. Unknown song
  durations, inaccessible files, uncheckable free space and insufficient known space are reported explicitly.
  Decoded audio, analysis, working files and model downloads need additional, unestimated space; the estimate is not
  a guarantee. A show starting during the storage check cancels it rather than starting preparation beside the show.
- [x] Test real cached and uncached files, partial failures, cancellation, repeat runs and offline/no-model cases.

### 3. VirtualDJ library integration

- [x] Add an initial read-only Windows browser for VirtualDJ's main and connected-drive databases, XML virtual
  folders and saved M3U/M3U8 playlists. Preserve list order and repetitions, show unavailable entries, and allow
  available selections or a whole list to be prepared without modifying VirtualDJ files. Large VirtualDJ lists are
  paged; selection applies to the current page, while the list's context action prepares the whole list.
- [x] Research and test VirtualDJ's actual database, folders, playlists and references on the chosen platform,
  including external drives, missing files, format/version differences and read permissions. Do not write to or
  alter the DJ application's library.
  Checked read-only against a VirtualDJ 2026 library without exposing track names. The browser follows VirtualDJ's
  saved `order` files, shows `.subfolders` under their list's name, lists History (newest first) with `#EXTVDJ`
  titles, and opens older `.m3u` playlists in the system's ANSI encoding. Filter folders are VirtualDJ's own search
  language and are deliberately not evaluated; the app says so. A disconnected drive's database is read once it is
  connected. External-drive databases and subfolders are covered by tests, not by real data.
  [VirtualDJ's transfer guide](https://www.virtualdj.com/wiki/How%20to%20Transfer%20To%20A%20New%20Computer.html)
  documents the home, playlist, folder and external-drive database locations;
  [this format overview](https://mixgoat.com/guides/virtualdj-library-files-explained) describes the XML list shape.
- [x] Present available VirtualDJ song lists in the same browser with clear unavailable/unsupported states. Map
  entries to the same song records as filesystem browsing, avoiding accidental duplicates.
  Lists and folders share cache status, genre and saved edits for the same file, and preparation queues a repeated
  song once. Lists still show their repetitions.
- [ ] Add other DJ library adapters only after their formats and access constraints are verified.
  Deferred: none is requested yet.

### 4. Waveform and form editor

- [x] On Windows, keep section edits as a draft until Ctrl+S and ask whether to save before leaving.
  Ctrl+S shows a saving dialog, followed by a dismissible confirmation or an error. Ctrl+wheel zooms, dragging the
  waveform seeks, playback has keyboard shortcuts, and coloured lines mark section changes.
- [x] On Windows, follow the playhead while zoomed in, keeping it near 20% of the viewport when possible.
  Manual scrolling or boundary dragging pauses following until *Follow playhead* is enabled again. When a song ends,
  the playhead returns to the start without moving the view away from the end.
- [x] On Windows, edit sections from the right-click menu: change types, rename, reset, reanalyse, split or merge
  selected sections. Drag boundaries, Shift-click to select a range, and use undo/redo for draft changes.
  Custom display names are independent of lighting section types; split and move require at least 0.1 seconds per
  resulting section.
- [x] Change an existing section's label or return that interval to automatic in the Windows preview. The editor uses
  the existing section names, preserves other saved intervals and their shared/copy scope, and refuses stale changes.
  Changes apply when the song next loads.
- [x] Add an initial Windows song preview: double-click an available song to see its waveform, seek during playback,
  zoom and scroll, and view cached analysis phrases and saved section labels. Offline section labels are preliminary:
  the live genre model and director may choose differently. Club phrases use the offline rule director's section
  classification without creating a lighting plan.
  The preview may create decoded audio and derived stem caches, and refreshes an older cached analysis once when it
  lacks measurements needed for editing. It does not analyse a missing song, contact the Decisions API or generate
  a show. Further synchronized visual verification and wider playback format testing remain.
- [x] On Windows, double-click a song to open an editor with a zoomable/scrollable waveform, time ruler, labelled
  form sections and playback/seek controls for checking boundaries.
- [x] On Windows, reserve the area above the waveform for a future manual lighting editor; leave it nonfunctional for now.
  The attached reference shows a large upper grid with a thin section strip and waveform along the bottom; use it as
  a layout reference, not a requirement to copy another product.
- [ ] Bring the waveform and form editor, including the reserved lighting-editor area, to Mac.
  Written (with the Songs page, preparation, VirtualDJ lists and beatgrid setting), but not yet compiled or tried
  on a Mac.
- [x] Complete section editing beyond the Windows features above: create sections outside the analysed form,
  settle full-song coverage and review the section vocabulary and lighting meanings with the user.
  Windows extends the first and last displayed sections to the track edges, so the whole song is covered and new
  sections are made by splitting: *Split here* at the right-clicked point, or **S** at the playhead, snapping to
  analysed beats and free outside the grid. The section vocabulary has been reviewed.
- [x] Make edits work even where a musical section boundary does not match an existing computed phrase; preserve
  or recalculate the features and relationships needed by the director rather than merely changing a visual label.
- [ ] Verify save/reopen, edit plus reanalysis, genre changes, first/last boundaries, and audible alignment on real
  tracks. Prove the corrected structure is reflected in the live and timecode paths.
  Automated tests cover save/reopen, reanalysis, genre changes, first/last boundaries and both show paths on
  generated audio. Listening on real tracks remains, by the user.

### 5. DJ beatgrids

- [x] On Windows, display the analysed beatgrid and bar lines on the waveform as zoom permits, with section-coloured
  boundary lines. Section boundaries snap to available analysed beats within the grid and move freely outside it;
  the grid itself is not yet editable.
- [x] On Windows, read rigid VirtualDJ grids for local files on the same computer, without writing the library. Show and snap to
  the available imported grid in the Windows editor, including the intro before a late anchor. For lighting, prefer
  VirtualDJ by default; Settings › Integrations can return all songs to Amadeus analysis on their next load.
- [x] Import VirtualDJ fluid (variable-tempo) grids accurately. Windows follows the stored beat-run starts, spaces
  beats evenly inside each run and extends the grid to both ends of the song. Missing, stale, ambiguous, invalid,
  unreadable and unrecognized records still show an explicit fallback to Amadeus analysis.
- [x] Inspect real VirtualDJ data and determine whether an accurate grid, beat phase, variable tempo and downbeat
  information can be read reliably, including units, offsets and missing or stale metadata.
  Times are seconds. The stated run lengths are a smoothed tempo, so only run starts are used. `Phase` gives the
  downbeat. A run's `1/4` mark is read as a mid-song bar restart; this is inferred from one real song and should be
  checked by eye against VirtualDJ.
- [x] Show grid source and confidence/availability, with a clear fallback to Amadeus analysis. Preserve variable
  tempo rather than forcing every song onto a constant BPM grid.
- [x] Treat the first beat, bar phase/downbeat, phrase start and track start as distinct. Where reliable, display or
  extend a grid before a late anchor without inventing beats where the tempo is unknown. A late downbeat must not
  suppress lighting through the intro.
- [x] Define precedence between imported, analysed and any future manually corrected grids; apply consistently to
  timing, section editing, seeking, DJ playback and generated-show invalidation.
  A supported VirtualDJ grid comes first and Amadeus analysis is the fallback. The Settings switch changes lighting
  only; the editor always shows and snaps to the VirtualDJ grid. Grids are corrected in VirtualDJ.
- [x] Test late downbeats, long intros, offsets, tempo changes, missing metadata and tracks without a meaningful
  grid. Decide manual grid adjustment separately after inspecting the import behavior.
  No separate Amadeus grid editor is planned unless the user asks for one.

### 6. Genre controls and expansion

- [x] On Windows, choose an existing genre or automatic detection from the song list or individual editor. Editor
  choices are drafts until saved; list choices save immediately. New choices are shared by byte-identical copies,
  while older filename-based choices remain readable. Restart a running show to apply a changed genre.
- [x] On Windows, the editor and opened song-list genre picker show an offline automatic genre estimate, or say
  when the genre is unknown, the audio has not been analysed, or the estimate cannot be read. The estimate uses
  audio metadata and existing analysis and derived-data caches only, and may differ from the live show's genre.
- [x] On Windows, load genre choices and estimates progressively in the song list without opening each picker.
  Refresh estimates after preparation, keep visible identical copies in sync, and pause background loading while
  a show or preparation is running.
- [ ] Bring the genre controls to Mac. The user considers the current genre selection sufficient for now.
  Written, but not yet compiled or tried on a Mac.
- [x] Verify the chosen genre is respected by live set-genre behavior and single-track/timecode generation, including
  its effect on song-vs-club form and cached shows, without overwriting manual section edits.
  A deliberately selected named show still takes precedence for lighting style, without changing the saved genre or
  manual sections. Changes to a running show apply on the next load as agreed above.
- [x] Review additional genre choices with the user; none are requested for now. Future additions need real
  lighting behavior, detection/mapping where appropriate, localization and tests, and should distinguish musical
  genre from a selectable lighting style or named show.

### 7. Finish and validate

- [x] Test the complete workflow: prepare offline, reopen, edit form and genre, play from VirtualDJ, and verify
  the show follows the saved choices without regenerating needlessly. Tested by the user on Windows.
- [x] Check performance on large libraries and slower computers, keyboard/accessibility, errors and recovery,
  localization, documentation, and regression tests on supported platforms. Accepted by the user on Windows; repeat
  for Mac when its interface is built.
- [ ] Add English and Latin American Spanish release notes for each user-visible change as it is merged.

## Original request

The following is the original user message, retained for context. The screenshot was supplied as a chat attachment;
it is not stored in this repository. If the attachment is no longer available, ask the user to provide it again.

> ok new thing to add. this one is a pretty big one so id say to split this in chunks, ill explain what i want as a whole and then you can decide the best way to add the whole thing.
>
> so basically right now the program takes in the song from virtualdj and it analyses it, splits its instruments up and then makes a song form which is the base of the lightshow. furthermore the program also determines the genre of the song in order to better make a lightshow.
>
> the only problem with this is that because not all songs are the same, the 3 analysys methods arent always correct but the current program doesnt have any manual methods of overriding them thus making some parts of the song wrong and or not feeling right.
>
> what i want to add is features in order to be able to manually override the auto generated song form and genre. i currently use the program soundswitch to control the lighting for my dj sets and other lighting projects that i do. soundswitch allows me to import songs from virtualdj, view the whole song on a timeline and either auto-analyse the song to auto determine the form or manually set it or a combination of both. that combination is like a perfect mix of auto and manual work, i am able to pre-load songs before the event, make the form correct, so that on the night the lights react correctly and look good. this is the first thing i want to add to this program.
>
> i want to add another page that allows me to view a file tree of songs simmilar to soundswitch, it should both show the computers file tree (to find songs anywhere on the computer) but also show the like song lists from the dj program of choice (in soundswitches case it changes with what program you select) when i click a folder that contains supported audio files in it, it then displays a list of all of the songs on the right with 2 little icons, one to say that the song has been analysed (for song form) and the other to show that the song has been split into its instruments (this takes a while compared to the analysing so on slower computers this cant happen live). you are then able to select songs by shift clicking a set of them or by right clicking the folder in the tree, and then it opens a menu that lets you analyse all of them in that selection. when analysing them this way, the program just analyses and splits the instruments, for now it doesnt make an actual light show (i dont think this requires the ai director thus being able to be done offline).
>
> you are then able to double click a song to bring up the song on the timeline with the labled sections of the song along the waveform of the song. then above the waveform and the sections, is where you can manually edit the ai generated light show/make your own. for now leave this seciton blank leaving room to add this later. ive added a screenshot of the layout i want (its a screenshot from soundswitch)
>
> along the waveform, where the songs form is shown, you are able to move the boundary between sections, add new sections, merge sections, split sections. thus being able to fix any issues that the original analysis made. the current selection on song sections is good, however it is a little lacking, i dont know the full extent of the current song sections but when we get to tackling this section you can tell me all of the current sections and i can tell you what i want to add.
>
> one other thing is a beatgrid, currently i am unsure as to how the program detects beats but i would like to add a beatgrid, simmilar tou soundswitch. currently if i analyse a song in virtualdj it can then be loaded into soundswitch with the beatgrid already placed and i would like to transferr this functionality to this program. one issue i currently have with the soundswitch one is that the beaatgrid only starts from where the 'downbeat' is and some songs (especially those that have long instrumental intros) have the downbeat when the chorous hits halfway through the song. and thererfore with the way that soundswitch makes the lightshow it only starts tha actual like proper lightshow where that doubeat is, only placing a intro section with no mover movement and minimal light stuff in it beforahand. however i feel like this wont be an issue for the current program as i dont think it even currenly uses a beatgrid and would not behave like soundswitch if there wasnt one.
>
> finally comes the genre detection. im assimilating this to like the different auto modes in soundswitch being able to swap between hip-hop, colourful, dynamic and many more modes in order to more accutately suit the song. again, i dont know the extent of the current genre options but i would like to add more and be able to select what genre the song is both in the file explorer menu (where you can see all the songs in folders etc), as well as the more in depth individual song editor via a dropdown menu.
>
> i think thats everything i currently have in my head to add, again i dont nesecariully want to add everything at once but to add them slowly. ill keep a copy of this message in case you arent able to go back all of the way to see the message.
>
> can you maybe make a plan of how to tackle the whole thing, maybe making a checklist file to tick things off, which is where i can also paste this message so you can just analyse the file to see thi smessage again.
>
> finally whenever making changes to the code, be sure to make a new branch or work on the existing branch (ignore all of the current branches ill fix them later) in order to not edit the 'main' branch and possibly stuff something up.
>
> if you have any questions just talk to me and im excited to overhaul the whole song analysis functions of this program :3
