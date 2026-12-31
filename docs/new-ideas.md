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

- [x] Reuse preparation jobs for analysis, instrument separation and lighting generation.
- [x] Show a modal song list, current-song progress, completed checks and explicit failures instead of the top bar.
- [x] Block other app actions while work runs; enable **Done** only when the queue has finished.
- [x] Provide **Cancel**, accurately distinguishing stopping between songs from cancellable current operations.
- [ ] Preserve finished work, unsaved edits and failed-job details; verify close/cancel/retry and workspace changes.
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
  final mouse/keyboard/workspace GUI acceptance remains open.

### 3. Lighting-editor cleanup

- [x] Review toolbar grouping, section selection, role controls and settings/recovery actions.
- [x] Make the layout easier to scan at laptop sizes without hiding roles or losing scrolling and selection.
- [x] Preserve multi-section edits, fills, undo, explicit saving and unsaved-change protection.
- [ ] Verify keyboard navigation, accessible names, readable warnings and English/es-419 wording.
  Save/Undo/Redo stay in the fixed header. Shorter fill rows, warnings and every fixture-role group scroll
  together; saved settings, recovery, discard, reload and cross-rig copy are grouped in an expander.
  Existing field/section selection and draft callbacks are unchanged. New progress labels include accessible
  names and live announcements; visible new wording is translated into es-419. Laptop/keyboard GUI acceptance
  still needs the user.

### 4. Confirmation buttons

- [x] Put unhighlighted **Cancel** on the left and the main action on the right.
- [x] Reuse the shared dialog mechanism; handle three-button dialogs and non-destructive default actions consistently.
- [ ] Verify mouse, keyboard, Escape, Enter and screen-reader behavior without mirroring dialog content.
  Only the native footer is reversed; labels and dialog content retain their original direction. Tab order
  follows Cancel / secondary / primary. The main action uses the accent style, while destructive confirmations
  focus Cancel without making it the highlighted default action. Non-destructive Enter defaults are preserved.
  An unsupported native footer is logged rather than silently accepted. Native GUI acceptance remains open.
  Rig/fixture editors, New Rig, DJ linking, OS2L settings and main-window dialogs now use the shared mechanism too.

### 5. Persistent DMX output

- [ ] Trace current output ownership, rig selection, Test Bench and performance shutdown.
- [ ] Define one output owner outside performance, with explicit handover to/from the live show.
- [ ] Allow fixture testing in Sets/Rigs and manual Room control while performance is stopped.
- [ ] Keep live output authoritative; editing another venue must never silently reroute its output.
- [ ] Preserve brightness/aim/laser/strobe protections, blackout, disconnect and application-exit behavior.
- [ ] Test output-device failure, rig changes, duplicate senders, port conflicts and real-adapter operation.

### 6. Immediate Room control

- [x] Make the configured Room look and controls available as soon as performance starts, before any song.
- [x] Preserve the desired Room behavior when a song stops/ends and respect manual changes.
- [ ] Integrate with persistent DMX ownership; keep Room isolated from automatic lighting and show blackout.
- [ ] Verify startup, no-song operation, first song, stopped song, rig changes and safety limits.
  Live startup now announces the real rig without a fabricated song and initializes the configured Room look.
  Starting performance does not arm the optional Start Night music fade; explicit Start Night keeps that existing
  behavior. Manual controls cancel pending automatic fades. A live-loop test verifies Room output and control
  messages before any deck plays; further tests cover first music, stopping, master/group ceilings, incompatible
  hardware, automatic-show exclusion and Show Blackout. LED-wall-only behavior remains unchanged.
  Physical adapters and rig-change GUI acceptance still need verification. No second DMX sender was introduced:
  always-on output outside performance remains a separate, unfinished dependency.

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
  Done for generation modes and the modal/editor/dialog/Room batch; continue for subsequent batches.
- [x] Run focused Python/native tests, localization checks and a Windows build for each completed batch.
  Done for both implementation batches; repeat for subsequent batches.
- [x] Record known baseline failures separately; publish a fresh test build without replacing a running app.
  First batch published as 0.1.1048 from `fa60087`; second batch as 0.1.1050 from `6fa75c14`.
  Both use fresh session output folders; no running application was replaced or interrupted.
- [ ] Obtain user verification before marking hardware/GUI acceptance complete.

## Current milestone

- The user accepted the generation-choice batch (build 0.1.1048). Continue on the same reviewable
  `feature-new-ideas-generation` branch; main remains untouched.
- The second batch implements modal preparation, grouped/scrollable lighting controls, shared confirmation
  footers and immediate Room operation before the first song.
- 91 native queue/editor/batch/protocol/localization checks pass. The connected Python live/Room/LED-wall/
  director/prepared-playback/release-note run passes (82 tests), including a real no-song live-loop test.
  After the final startup-look update, all 40 focused Room/LED-wall/release-note checks and five localization
  checks pass. Ruff and the Windows build pass with no compiler warnings or errors.
- Published and verified development build 0.1.1050 from `6fa75c14` in a fresh session output folder.
  Its executable reports file version 0.1.1050.1050 and its engine configuration points to this checkout.
  Close the existing app before launching the new build; neither it nor any live engine was started by the agent.
- Next: persistent single-owner DMX outside performance, then durable special moments and whole-song AI
  feedback. These are still genuinely unfinished, not checked off as part of the UI batch.
- Final GUI/hardware acceptance of this batch remains open. Prior missing-wedding-fixture failures from the
  completed lighting-editor work are not fixed or hidden by this roadmap. A second app was not launched for
  GUI testing because its startup stops leftover engines, which could interrupt the user's running application.

## Original notes

Add text section to top of director view that allows the user to tell the ai what they want changed about the whole song while its playing and the director takes that feedback and alters the show (not for rules director obviously)

clean up the lighting editor window a bunch

change "also make a timecode show" button to a dropdown with "regular show", "make timecode show", and "make both regular and timecode show". make both regular and timecode makes two shows for the same file, just one of them is a timecode one and the other is a regular show

in menus, change the cancel button to be on the left side and not highlighted, and have the other option on the right and highlighted

add another row to the waveform allowing the user to add "special" moments (hits in the middle of songs, a drop right before the chorous, a large hit and fade out at the end of a song, a hard transition between the surrounding song sections (i think right now theres a small fade transition).

when loading anything in the song editor, lie analysing or generating a lightshow, rather then having a progress bar at the top, have a window open up that has a list of all the songs it needs to process and then the progress of the current song at the top and as songs get completed they get checked off the list. when the dialigue is open, nothing in the app can be clicked and at the bottom there is a cancel button and when it is complete a 'done' button lights up.

when starting the performance mode, the room lights and control over them should immediately be available to the user, right now this does happen, but the room lights dont turn on until a song is played, and then when the song ends/i stop the song the room lights stay on which is what i want. basically, the only thing to change is that when the performance mode starts, i need control over the room lights, currently they stay off and i want to have control over them.

BUG CHANGE : rather then only having dmx output when performance mode is active, i want it to be active all of the time. that way i can test stuff in the sets and rigs tab as well as have control over the room lights in the show tab, even when performance mode is not on.