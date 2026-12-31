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

- [ ] Reuse preparation jobs for analysis, instrument separation and lighting generation.
- [ ] Show a modal song list, current-song progress, completed checks and explicit failures instead of the top bar.
- [ ] Block other app actions while work runs; enable **Done** only when the queue has finished.
- [ ] Provide **Cancel**, accurately distinguishing stopping between songs from cancellable current operations.
- [ ] Preserve finished work, unsaved edits and failed-job details; verify close/cancel/retry and workspace changes.

### 3. Lighting-editor cleanup

- [ ] Review toolbar grouping, section selection, role controls and settings/recovery actions.
- [ ] Make the layout easier to scan at laptop sizes without hiding roles or losing scrolling and selection.
- [ ] Preserve multi-section edits, fills, undo, explicit saving and unsaved-change protection.
- [ ] Verify keyboard navigation, accessible names, readable warnings and English/es-419 wording.

### 4. Confirmation buttons

- [ ] Put unhighlighted **Cancel** on the left and the main action on the right.
- [ ] Reuse the shared dialog mechanism; handle three-button dialogs and non-destructive default actions consistently.
- [ ] Verify mouse, keyboard, Escape, Enter and screen-reader behavior without mirroring dialog content.

### 5. Persistent DMX output

- [ ] Trace current output ownership, rig selection, Test Bench and performance shutdown.
- [ ] Define one output owner outside performance, with explicit handover to/from the live show.
- [ ] Allow fixture testing in Sets/Rigs and manual Room control while performance is stopped.
- [ ] Keep live output authoritative; editing another venue must never silently reroute its output.
- [ ] Preserve brightness/aim/laser/strobe protections, blackout, disconnect and application-exit behavior.
- [ ] Test output-device failure, rig changes, duplicate senders, port conflicts and real-adapter operation.

### 6. Immediate Room control

- [ ] Make the configured Room look and controls available as soon as performance starts, before any song.
- [ ] Preserve the desired Room behavior when a song stops/ends and respect manual changes.
- [ ] Integrate with persistent DMX ownership; keep Room isolated from automatic lighting and show blackout.
- [ ] Verify startup, no-song operation, first song, stopped song, rig changes and safety limits.

### 7. Special moments

- [ ] Define durable per-song moments separately from ordinary form and disposable analysis caches.
- [ ] Support a hit, pre-chorus drop, final hit/fade and hard section transition with validated times/durations.
- [ ] Add a waveform lane with add/move/edit/delete, undo, save and unsaved-change protection.
- [ ] Resolve moments into regular playback without rewriting section boundaries or prepared base lighting.
- [ ] Define overlap, seeking, beatgrid, timecode compatibility and moved/shared/independent-copy behavior.
- [ ] Test rendered output and retain all safety/blackout protections.

### 8. Live whole-song AI feedback

- [ ] Add a text field above the Director view, available only for supported AI-directed regular shows.
- [ ] Submit current lighting plus feedback to the selected AI director; disclose connection/model/API requirements.
- [ ] Apply validated whole-song changes temporarily; keep the current engine playing during preparation.
- [ ] Scope feedback to the displayed deck and exact load token; reject stale, unloaded or superseded replies.
- [ ] Never overwrite prepared lighting; offer restore and preserve manual choices/safety constraints.
- [ ] Test errors, rapid feedback, two decks, unloading, restore and actual rendered output.

### 9. Release and verification

- [x] Add bilingual release notes for each implemented user-visible change.
  Done for generation modes; continue for subsequent batches.
- [x] Run focused Python/native tests, localization checks and a Windows build for each completed batch.
  Done for the first batch; repeat for subsequent batches.
- [x] Record known baseline failures separately; publish a fresh test build without replacing a running app.
  First batch published as 0.1.1048 from `fa60087`; repeat for subsequent batches.
- [ ] Obtain user verification before marking hardware/GUI acceptance complete.

## Current milestone

- Implemented the complete regular/timecode generation-choice batch on `feature-new-ideas-generation`.
- Published and verified test build 0.1.1048 in a fresh output folder; no running application was replaced.
- 177 connected Python preparation/playback/persistence tests pass; six worker-dispatch/failure cases were rerun
  after the final test update. All 76 native editor/protocol/batch/localization checks pass. Ruff and the Windows
  build pass, with no compiler warnings or errors. Six release-note checks also pass.
- Next: modal preparation progress, followed by editor/dialog cleanup. Persistent DMX/Room ownership, special
  moments and live AI feedback remain explicitly planned above, not implemented by this batch.
- Physical/GUI acceptance of the new mode chooser is still required. Prior missing-wedding-fixture failures from
  the completed lighting-editor work are not fixed or hidden by this roadmap.

## Original notes

Add text section to top of director view that allows the user to tell the ai what they want changed about the whole song while its playing and the director takes that feedback and alters the show (not for rules director obviously)

clean up the lighting editor window a bunch

change "also make a timecode show" button to a dropdown with "regular show", "make timecode show", and "make both regular and timecode show". make both regular and timecode makes two shows for the same file, just one of them is a timecode one and the other is a regular show

in menus, change the cancel button to be on the left side and not highlighted, and have the other option on the right and highlighted

add another row to the waveform allowing the user to add "special" moments (hits in the middle of songs, a drop right before the chorous, a large hit and fade out at the end of a song, a hard transition between the surrounding song sections (i think right now theres a small fade transition).

when loading anything in the song editor, lie analysing or generating a lightshow, rather then having a progress bar at the top, have a window open up that has a list of all the songs it needs to process and then the progress of the current song at the top and as songs get completed they get checked off the list. when the dialigue is open, nothing in the app can be clicked and at the bottom there is a cancel button and when it is complete a 'done' button lights up.

when starting the performance mode, the room lights and control over them should immediately be available to the user, right now this does happen, but the room lights dont turn on until a song is played, and then when the song ends/i stop the song the room lights stay on which is what i want. basically, the only thing to change is that when the performance mode starts, i need control over the room lights, currently they stay off and i want to have control over them.

BUG CHANGE : rather then only having dmx output when performance mode is active, i want it to be active all of the time. that way i can test stuff in the sets and rigs tab as well as have control over the room lights in the show tab, even when performance mode is not on.