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
  vocabulary includes intro, groove, buildup, drop, breakdown, outro, verse, prechorus, chorus, bridge and
  instrumental. Prechorus and instrumental keep their own names in shows; shared lighting behaviors start from
  buildup and groove respectively. Song parts and lighting sections remain related but distinct concepts.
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

## Phased checklist

### 0. Agree the first milestone

- [x] Choose the first app platform: Windows first, then Mac.
- [ ] Confirm VirtualDJ is the first DJ library; list other desired DJ applications and platforms.
- [ ] Review the existing sections above with the user and agree on additions and their lighting meaning before
  building the section picker.
- [ ] Review the existing genres with the user; agree which additional genres need distinct lighting styles rather
  than just aliases or display labels.
- [x] Decide when edits apply to a playing song: on its next load for the first version.
- [x] Decide how identical files share edits: share by default, with an independent per-copy override.

### 1. Durable song preparation foundation

- [x] Add storage for shared and per-copy section edits, separate from disposable caches, and connect it to the
  Windows editor. Shared identity currently uses the entire file's bytes, so changing tags or audio creates a new
  identity; recovery for changed files is still needed.
- [x] On Windows, make a song copy's section edits independent or explicitly return it to the current shared
  sections. Independent edits are tied to the file location; moving or renaming the file does not move them.
- [x] Apply saved section intervals on analysis and preserve them in rule, model and timecode plans, including
  cache keys when a label changes.
- [x] Recalculate the available energy, rhythm, vocal and instrument measurements for manually split spans,
  including after instrument separation; invalidate manual-form plans when their measured inputs change.
- [x] Recalculate brightness trends and tempo-ramp shares for split spans. New analyses retain the source detail;
  an older cached track with saved sections is reanalysed once on its next load to obtain it. Unedited tracks keep
  their existing caches. This one-time refresh can take time and should eventually be surfaced in preparation UI.
- [ ] Add recovery for independent copy edits when their file is moved or renamed. Until then, copy-specific edits
  remain tied to their original location; shared edits follow byte-identical files. Keep the original location in the
  independent record so a later recovery workflow can identify it.
- [ ] Trace the existing analysis, genre override, stems and plan/timecode cache paths end to end, including decoded
  audio and existing tracks, before choosing storage and identity rules.
- [ ] Design versioned, durable per-track manual edits separately from disposable analysis caches. Define how files
  moved, renamed, replaced, duplicated, deleted or on removable/network drives are identified and recovered; never
  silently apply an edit to the wrong recording.
- [ ] Define how detected data and individual manual corrections combine, how to reset to automatic, and how
  reanalysis, stem completion, model upgrades and genre changes preserve user work.
- [ ] Apply overrides consistently before every relevant live, single-track and timecode planning path. Recompute
  dependent data and invalidate cached plans/shows when timing, section labels or genre change. Decide how to handle
  an already-generated show without silently losing future hand edits.
- [ ] Add focused tests for persistence, precedence, stale caches, missing/moved files and unchanged behavior when
  no overrides exist. Deliver a small vertical slice proving a saved correction affects a real show.

### 2. Song browser and offline preparation

- [x] Add an initial Windows **Songs** page for browsing local drives and folders and listing supported audio in the
  selected folder. This first slice is read-only; DJ libraries, preparation, statuses and the editor remain below.
- [ ] Extend the library page to show inaccessible files and missing DJ-library tracks clearly.
  Windows shows missing and unsupported tracks for the initial VirtualDJ sources; other DJ libraries and
  disconnected-drive discovery remain.
- [x] Add a right-click menu to favourite local folders for easier access later. Favourites persist across restarts;
  disconnected or missing folders remain listed and show an error when selected.
- [ ] Display separate, accurate analysis and stem statuses, including missing, queued, in progress, complete,
  failed and stale where applicable; distinguish preparation from light-show generation.
  Windows shows current-version cache snapshots and queued, running and failed states for both audio and instruments.
  It checks cache structure, not every byte. Stale reasons and full
  verification still need to be added.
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
- [ ] Show per-song and overall progress, failures, cancellation/retry, missing models, and storage requirements.
  Keep the interface responsive; coordinate resource use with any live show and avoid duplicate jobs.
- [ ] Test real cached and uncached files, partial failures, cancellation, repeat runs and offline/no-model cases.

### 3. VirtualDJ library integration

- [x] Add an initial read-only Windows browser for VirtualDJ's main and connected-drive databases, XML virtual
  folders and saved M3U/M3U8 playlists. Preserve list order and repetitions, show unavailable entries, and allow
  available selections or a whole list to be prepared without modifying VirtualDJ files. Large VirtualDJ lists are
  paged; selection applies to the current page, while the list's context action prepares the whole list.
- [ ] Research and test VirtualDJ's actual database, folders, playlists and references on the chosen platform,
  including external drives, missing files, format/version differences and read permissions. Do not write to or
  alter the DJ application's library.
  Windows' database and filter-folder XML structures have been checked locally without exposing track names.
  Dynamic filter evaluation, other VirtualDJ folder variants, old playlist encodings and disconnected-drive
  discovery remain to be researched and tested.
  [VirtualDJ's transfer guide](https://www.virtualdj.com/wiki/How%20to%20Transfer%20To%20A%20New%20Computer.html)
  documents the home, playlist, folder and external-drive database locations;
  [this format overview](https://mixgoat.com/guides/virtualdj-library-files-explained) describes the XML list shape.
- [ ] Present available VirtualDJ song lists in the same browser with clear unavailable/unsupported states. Map
  entries to the same song records as filesystem browsing, avoiding accidental duplicates.
- [ ] Add other DJ library adapters only after their formats and access constraints are verified.

### 4. Waveform and form editor

- [x] On Windows, keep section edits as a draft until Ctrl+S and ask whether to save before leaving.
  Ctrl+S shows a saving dialog, followed by a dismissible confirmation or an error. Ctrl+wheel zooms, dragging the
  waveform seeks, playback has keyboard shortcuts, and coloured lines mark section changes.
- [x] On Windows, follow the playhead while zoomed in, keeping it near 20% of the viewport when possible.
  Manual scrolling or boundary dragging pauses following until *Follow playhead* is enabled again. When a song ends,
  the playhead returns to the start without moving the view away from the end.
- [x] On Windows, edit sections from the right-click menu: change types, rename, reset, reanalyse, split or merge
  selected sections. Drag boundaries to beats, Shift-click to select a range, and use undo/redo for draft changes.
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
- [ ] Complete section editing beyond the Windows features above: create sections outside the analysed form,
  settle full-song coverage and review the section vocabulary and lighting meanings with the user.
- [ ] Make edits work even where a musical section boundary does not match an existing computed phrase; preserve
  or recalculate the features and relationships needed by the director rather than merely changing a visual label.
- [ ] Verify save/reopen, edit plus reanalysis, genre changes, first/last boundaries, and audible alignment on real
  tracks. Prove the corrected structure is reflected in the live and timecode paths.

### 5. DJ beatgrids

- [x] On Windows, display the analysed beatgrid and bar lines on the waveform as zoom permits, with section-coloured
  boundary lines. Section boundaries snap to analysed beats; this is not yet a VirtualDJ-imported or editable grid.
- [ ] Inspect real VirtualDJ data and determine whether an accurate grid, beat phase, variable tempo and downbeat
  information can be read reliably, including units, offsets and missing or stale metadata.
- [ ] Show grid source and confidence/availability, with a clear fallback to Amadeus analysis. Preserve variable
  tempo rather than forcing every song onto a constant BPM grid.
- [ ] Treat the first beat, bar phase/downbeat, phrase start and track start as distinct. Where reliable, display or
  extend a grid before a late anchor without inventing beats where the tempo is unknown. A late downbeat must not
  suppress lighting through the intro.
- [ ] Define precedence between imported, analysed and any future manually corrected grids; apply consistently to
  timing, section editing, seeking, DJ playback and generated-show invalidation.
- [ ] Test late downbeats, long intros, offsets, tempo changes, missing metadata and tracks without a meaningful
  grid. Decide manual grid adjustment separately after inspecting the import behavior.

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
- [ ] Bring the genre controls to Mac and review any additional genre choices with the user.
- [ ] Verify the chosen genre is respected by live set-genre behavior and single-track/timecode generation, including
  its effect on song-vs-club form and cached shows, without overwriting manual section edits.
- [ ] Add agreed genres in small groups with real lighting behavior, detection/mapping where appropriate,
  localization and tests; distinguish musical genre from a selectable lighting style or named show.

### 7. Finish and validate

- [ ] Test the complete workflow: prepare offline, reopen, edit form and genre, play from VirtualDJ, and verify
  the show follows the saved choices without regenerating needlessly.
- [ ] Check performance on large libraries and slower computers, keyboard/accessibility, errors and recovery,
  localization, documentation, and regression tests on supported platforms.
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
