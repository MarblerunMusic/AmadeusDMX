# New program ideas

Development checklist for the Windows app. Keep the original notes below. Work on a reviewable branch, preserve
prepared lighting, and check items only after implementation and verification.

## Implementation order

1. Separate regular/timecode generation choices, then improve the preparation progress workflow.
2. Simplify the lighting editor and standardize confirmation buttons.
3. Establish one persistent, safe DMX output owner and make Room controls available immediately.
4. Add durable special moments and their waveform lane.
5. Add temporary, whole-song AI feedback using the existing director and load-token safeguards.

## Checklist

### DJ library integrations

- [x] Browse a local Mixxx library, playlists and crates in the Windows song browser, including preparation and lighting generation for available tracks.
- [x] Import Mixxx beatgrids without replacing manual song edits or guessing unsupported formats. Mixxx does not identify downbeats, so bar positions are estimated from the first saved beat.
- [x] Browse local tracks in the djay Pro media library in Windows, and prepare or generate lighting for available files.
- [x] Browse djay Pro playlists read-only, preserving track order and identifying streamed songs that cannot be prepared.
- [x] Offer djay Pro as a beatgrid source using Amadeus analysis; djay's beatgrids are not imported.
- [ ] Port and verify these song-editing features on macOS after the Windows workflow is accepted.

### 1. Regular and timecode generation

- [x] Replace the timecode checkbox with **Regular show**, **Timecode show**, and **Both regular and timecode shows**.
- [x] Regular-only generation leaves timecode untouched; timecode-only generation leaves regular lighting untouched.
- [x] Both uses the separate stores for the same audio file, never replacing the regular version with timecode.
- [x] Apply the choice to the song editor and folder/multi-song generation; update only the icons actually completed.
- [x] Explain which settings/director apply to each mode and what will be replaced; report partial completion explicitly.
- [x] Test all modes, existing manual shows, invalid/stale requests and timecode failures.
  The worker dispatch tests exercise all three choices, preserve manual regular lighting and history for timecode-only
  requests, and reject stale form before writing. Native responses distinguish the two completed versions without
  inventing a regular revision for timecode-only work. On partial failure, statuses are refreshed from disk rather
  than claiming both versions completed. Timecode retains its existing separate Amadeus program; regular settings
  and director controls are disabled when only timecode is selected.

### 2. Modal preparation progress

- [x] Reuse preparation jobs for analysis, instrument separation and lighting generation.
- [x] Show a modal song list, current-song progress, completed checks and explicit failures instead of the top bar.
- [x] Block other app actions while work runs; enable **Done** only when the queue has finished.
- [x] Provide **Cancel**, accurately distinguishing stopping between songs from cancellable current operations.
- [x] Preserve finished work, unsaved edits and failed-job details; verify close/cancel/retry and workspace changes.
  The existing queue retains completed steps and retries only unfinished ones. Its modal groups steps by song,
  shows real stage percentages when available, and waits for the worker to settle before enabling Done.
  Lighting preflight and generation use separate modals around the existing settings confirmation, avoiding
  nested dialogs. Generation cancellation finishes the active song before stopping; no estimated percentage
  is invented. Editor loading, selected-section analysis, rules/AI fills and regeneration also use the modal.
  Cancellation uses operation-local tokens so it does not disable the editor's later loading/saving.
  Failures remain in the preparation queue or batch error list, including cancelled preflight checks.
  Window/tray exit is blocked until the active dialog is closed, preventing an orphaned generation worker
  or a second close-confirmation waiting on the dialog semaphore.
  Automated queue/cancellation/retry, batch callbacks, stale requests and draft-preservation checks pass;
  the user accepted the preparation workflow as working flawlessly.

### 3. Lighting-editor cleanup

- [x] Review toolbar grouping, section selection, role controls and settings/recovery actions.
- [x] Make the layout easier to scan at laptop sizes without hiding roles or losing scrolling and selection.
- [x] Preserve multi-section edits, fills, undo, explicit saving and unsaved-change protection.
- [x] Preserve keyboard navigation and accessible names; verify readable warnings and English/es-419 wording.
  Save/Undo/Redo stay in the fixed header. Shorter fill rows, warnings and every fixture-role group scroll
  together; saved settings, recovery, discard, reload and cross-rig copy are grouped in an expander.
  Existing field/section selection and draft callbacks are unchanged. New progress labels include accessible
  names and live announcements; visible new wording is translated into es-419. The user accepted the editor
  workflow. Detailed assistive-technology acceptance remains an operator check below.

### 4. Confirmation buttons

- [x] Put unhighlighted **Cancel** on the left and the main action on the right.
- [x] Reuse the shared dialog mechanism; handle three-button dialogs and non-destructive default actions consistently.
- [x] Preserve mouse/keyboard, Escape and Enter handling without mirroring dialog content.
  Only the native footer is reversed; labels and dialog content retain their original direction. Tab order
  follows Cancel / secondary / primary. The main action uses the accent style, while destructive confirmations
  focus Cancel without making it the highlighted default action. Non-destructive Enter defaults are preserved.
  An unsupported native footer is logged rather than silently accepted. The user accepted the dialog workflow;
  detailed screen-reader acceptance remains an operator check below.
  Rig/fixture editors, New Rig, DJ linking, OS2L settings and main-window dialogs now use the shared mechanism too.

### 5. Persistent DMX output

- [x] Trace current output ownership, rig selection, Test Bench and performance shutdown.
- [x] Define one output owner outside performance, with explicit handover to/from the live show.
- [x] Allow fixture testing in Sets/Rigs and manual Room control while performance is stopped.
- [x] Keep live output authoritative; editing another venue must never silently reroute its output.
- [x] Preserve brightness/aim/laser/strobe protections, blackout, disconnect and application-exit behavior.
- [x] Test output-device failure, rig changes, duplicate senders and port conflicts with isolated transports.
  The setup service keeps the selected Set/Rig output open in Perform Only and Perform + Visualise modes.
  Live/play use authenticated local leases and binary UDP frames, not a second physical sender or a fake
  performance feed. A cross-process, per-user output lock also prevents competing Amadeus senders.
  Fixture tests temporarily own that sender while stopped; performance retires their leases. Edited-venue
  saves cannot select the output. Device mappings are frozen through live disconnect/retry and change only
  after performance stops. Room returns after stopping; stale frames black out, and application exit blacks
  out and releases the output. Errors are reported in the Night sidebar. Offline preparation remains available.
  Tests exercise the actual loopback HTTP/UDP handshake, 40 FPS delivery, ownership and safety with fake
  physical adapters; real-adapter acceptance is explicitly separate below.

### 6. Immediate Room control

- [x] Make the configured Room look and controls available as soon as performance starts, before any song.
- [x] Preserve the desired Room behavior when a song stops/ends and respect manual changes.
- [x] Integrate with persistent DMX ownership; keep Room isolated from automatic lighting and show blackout.
- [x] Verify startup, no-song operation, first song, stopped song, rig changes and safety limits in automated tests.
  Live startup now announces the real rig without a fabricated song and initializes the configured Room look.
  Music starting fades the current Room look over the selected fade time; manual controls cancel an active fade.
  A live-loop test verifies Room output and control
  messages before any deck plays; further tests cover first music, stopping, master/group ceilings, incompatible
  hardware, automatic-show exclusion and Show Blackout. LED-wall-only behavior remains unchanged.
  The stopped Night sidebar now exposes the same Room controls without starting a show. The persistent owner
  and live/play preserve the manual look through handover. Rig changes retire old controls and delayed Room
  commands; master/group ceilings and incompatible-fixture darkness remain in force.

### 7. Special moments

- [x] Define durable per-song moments separately from ordinary form and disposable analysis caches.
- [x] Support a hit, pre-chorus drop, final hit/fade and hard section transition with validated times/durations.
- [x] Add a waveform lane with add/move/edit/delete, undo, save and unsaved-change protection.
- [x] Resolve moments into regular playback without rewriting section boundaries or prepared base lighting.
- [x] Define overlap, seeking, beatgrid, timecode compatibility and moved/shared/independent-copy behavior.
- [x] Test rendered output and retain all safety/blackout protections.
  Moments use a versioned SQLite store with optimistic revisions and the song's section-sharing scope.
  Dragging snaps to the displayed beatgrid or valid section boundaries. Overlaps compose deterministically
  on seeks; new hits default to a two-beat lead-up (one second if no beatgrid is available), with separate
  lead-up, hit and flash-end markers and a configurable dimming level (30% by default). Existing hit timings
  are unchanged. Select moments with click, Shift-click or Ctrl-click; copy or delete the selection, and
  right-click the lane to paste with relative timing preserved. Hard transitions snap to a section boundary;
  final fades stay in the last section and end with the song. Invalid pastes leave the timeline unchanged.
  Hits, pre-chorus drops and final fades use a
  single white flash on compatible show lights, including dark lights; drop fades hold until their independently
  positioned release. Final fades blend from white back to each fixture's show colour in the first 20%,
  then continue fading to black. The performance timeline marks the displayed song's moments, dimmed when
  the performance-wide switch is off.
  Room and DJ lights stay separate. Flash-free sets suppress
  the flash; the opt-in flash limit suppresses additional moment flashes because other live effects have
  independent flash timings. Mechanical color wheels, blinders, effect/laser fixtures and fixtures that are
  already strobing do not receive the forced flash. Fixture brightness, movement and blackout protections remain in force. Hard
  transitions disable only the local section crossfade. Right-click the lane to place a moment.
  Timecode/written programs remain unchanged. Shared, moved and independently tagged/copied songs retain
  explicit isolation/recovery behavior. Saved moments load into both DJ playback and audio-file playback;
  quiet prepared playback can refresh them without discarding live lighting choices or rewriting saved shows.
  The performance-wide Special moments switch applies to every deck and remembers its setting between sessions;
  disabling it leaves saved moments intact and does not alter timecode shows.

### 8. Live whole-song AI feedback

- [x] Add a text field above the Director view, available only for supported AI-directed regular shows.
- [x] Submit current lighting plus feedback to the selected AI director; disclose connection/model/API requirements.
- [x] Apply validated whole-song changes temporarily; keep the current engine playing during preparation.
- [x] Scope feedback to the displayed deck and exact load token; reject stale, unloaded or superseded replies.
- [x] Never overwrite prepared lighting; offer restore and preserve manual choices/safety constraints.
- [x] Test errors, rapid feedback, two decks, unloading, restore and actual rendered output with mocked AI providers.
  The stable editor keeps focus/caret while phrase and preparation status update. OpenAI and Ollama feedback
  uses the selected model, including prepared regular shows; manual saved edits and live overrides win over
  AI suggestions. Pending/revised state and Restore AI feedback are explicit. Connection/model/API-key and
  possible OpenAI charges are disclosed before submission.
  Replies require the exact file token and observed per-deck load generation, checked atomically at apply
  time. Different songs on two decks are independent. The same file on multiple decks is explicitly blocked,
  because its existing engine is shared; an unload/reload seen by the DJ source gets a new generation.
  An identical reload invisible to the DJ integration cannot be distinguished from an unchanged load.

### 9. Release and verification

- [x] Add bilingual release notes for each implemented user-visible change.
  Includes persistent output, special moments and whole-song feedback in English and es-419.
- [x] Run focused Python/native tests, localization checks and a Windows build for each completed batch.
  Repeated for the final integrated output/moments/feedback batch.
- [x] Record known baseline failures separately; publish a fresh test build without replacing a running app.
  First batch published as 0.1.1048 from `fa60087`; second batch as 0.1.1050 from `6fa75c14`.
  Both use fresh session output folders; no running application was replaced or interrupted.
- [x] Obtain user acceptance of the generation, preparation, editor, dialog and startup-Room batches.
- [ ] Operator acceptance of the final batch: real DMX adapters/unplug/reconnect, final GUI/keyboard/screen-reader
  use, and one request to the chosen real OpenAI/Ollama provider. Automated tests use isolated fake physical
  transports and mocked AI replies; they do not certify connected hardware, credentials, cost or accessibility.

## Current milestone

- The user accepted the generation-choice batch (build 0.1.1048). Continue on the same reviewable
  `feature-new-ideas-generation` branch; main remains untouched.
- The user also accepted the second batch (build 0.1.1050): modal preparation, grouped/scrollable lighting
  controls, shared confirmation footers and immediate Room operation before the first song.
- All remaining requested software features are now implemented together: persistent single-owner DMX,
  stopped/live Room handover, durable waveform moments and temporary whole-song AI feedback.
- 354 connected Python ownership/Room/saved-playback/moment/feedback/editor/source/release-note tests and
  117 native editor/protocol/localization checks pass. Runtime transport tests use a real isolated loopback
  HTTP/UDP service without lighting hardware. Ruff and the Windows build pass with zero compiler warnings/errors.
- Published development build 0.1.1052 from `02aefad` in a fresh session output folder. Its executable reports
  file version 0.1.1052.1052 and points to this checkout. Close the existing app before launching it; a second
  app was not launched by the agent because startup stops leftover engines.
- Only the explicit operator acceptance item above remains. Prior missing-wedding-fixture baseline failures
  are not fixed, hidden or weakened by this roadmap; main remains untouched.

## Original notes

Add text section to top of director view that allows the user to tell the ai what they want changed about the whole song while its playing and the director takes that feedback and alters the show (not for rules director obviously)

clean up the lighting editor window a bunch

change "also make a timecode show" button to a dropdown with "regular show", "make timecode show", and "make both regular and timecode show". make both regular and timecode makes two shows for the same file, just one of them is a timecode one and the other is a regular show

in menus, change the cancel button to be on the left side and not highlighted, and have the other option on the right and highlighted

add another row to the waveform allowing the user to add "special" moments (hits in the middle of songs, a drop right before the chorous, a large hit and fade out at the end of a song, a hard transition between the surrounding song sections (i think right now theres a small fade transition).

when loading anything in the song editor, lie analysing or generating a lightshow, rather then having a progress bar at the top, have a window open up that has a list of all the songs it needs to process and then the progress of the current song at the top and as songs get completed they get checked off the list. when the dialigue is open, nothing in the app can be clicked and at the bottom there is a cancel button and when it is complete a 'done' button lights up.

when starting the performance mode, the room lights and control over them should immediately be available to the user, right now this does happen, but the room lights dont turn on until a song is played, and then when the song ends/i stop the song the room lights stay on which is what i want. basically, the only thing to change is that when the performance mode starts, i need control over the room lights, currently they stay off and i want to have control over them.

BUG CHANGE : rather then only having dmx output when performance mode is active, i want it to be active all of the time. that way i can test stuff in the sets and rigs tab as well as have control over the room lights in the show tab, even when performance mode is not on.