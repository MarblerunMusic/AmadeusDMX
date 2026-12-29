# Lighting editor and pre-programmed shows

Working checklist for the next project. This is a plan, not a description of completed features. Keep the original
request below for context, update checkboxes as work is completed, and implement in small, independently reviewable
steps on a non-`main` branch.

## Goal and boundaries

Give fixtures meaningful roles, prepare a whole show's lighting before an event, and edit lighting decisions by song
section rather than programming individual fixture tracks. A saved show plays on the next song load; songs without
one keep the existing automatic performance behavior. An enabled show arc and live preference changes use the saved
show as their reference without changing it on disk.

Keep lighting edits and generated show data separate from disposable caches and from manual song-form and genre
edits. Never overwrite a user's saved lighting when generating, refreshing, applying a show arc, changing live
preferences or loading a song. The reserved space in the existing song editor is the intended editor surface.

## Existing foundations

- [`song-analysis-editor-plan.md`](song-analysis-editor-plan.md) records the current song browser, preparation,
  section and genre edits, VirtualDJ beatgrids, shared/independent identity and the user's prior decisions. Its
  future-lighting decision explicitly requires manual cues to be stored separately from generated shows.
- [`decision.py`](../amadeus/director/decision.py) already describes lighting decisions per analysed phrase,
  including movement, colour, effects and special fixtures; it is not an individual-fixture timeline. The
  vocabulary and existing rule and AI directors should be reviewed before designing the editor's dropdowns.
- [`prefs.py`](../amadeus/show/prefs.py) currently defines the Night card's movement, sequencing and ambience
  preferences. Other Night controls and director settings must also be inventoried with the user before defining
  exactly what a show's saved settings contain.
- [`arc.py`](../amadeus/show/arc.py) already shapes both plans and live output. Starting a night activates its
  evolving arc; the current standby behavior is not necessarily the requested explicit off-by-default behavior.
  Preserve existing shows while designing the new opt-in behavior.
- [`tracks.py`](../amadeus/show/tracks.py), [`pipeline.py`](../amadeus/pipeline.py), and
  [`timecode documentation`](timecode.md) cover existing generation, live loading and caches. A cached automatic
  show must not be mistaken for a deliberately pre-programmed show.
- The Windows and Mac apps are separate interfaces over the shared engine. Their existing song editors and the
  current Mac port need real-device testing; coordinate feature parity and release notes for each visible change.

## Phased checklist

### 0. Agree the first slices and unresolved behavior

- [ ] Review the current director controls, Night preferences, rig grouping and generated-show pipeline with the
  user. Agree which controls are lighting decision fields and which are fixture roles; don't conflate the two.
- [ ] Confirm the first platform and parity plan. Keep existing Windows and Mac behavior intact until the new
  workflow is available and validated on each.
- [ ] Agree how fixture roles are assigned, whether a fixture can have more than one, and how roles relate to
  existing physical groups, fixture capabilities and rigs. Define the behavior for unassigned, missing and
  unsupported fixtures; don't silently change existing rigs.
- [ ] Agree what the other roles' "self-explanatory" styles mean, how stage spotlights are aimed, how their
  steady look is configured, and what manual-only Room control means for live operation and blackout.
- [ ] Agree which settings are recorded with a show, when changing them asks for regeneration, and whether
  editor changes apply to one or multiple selected song sections. Preserve the requested song-specific behavior.
- [ ] Define how incomplete drafts behave when a song is played, how to handle changed form boundaries and rigs,
  and how per-song settings interact when two decks overlap. Ask before making consequential UX decisions.
- [ ] Decide whether filling with the AI director may use an online service, disclose that and any costs, and
  give a clear error or offer rules when it isn't available; do not describe AI generation as offline by default.

### 1. Fixture roles and director behavior

- [ ] Add persistent, editable fixture-role assignment to the rig workflow with compatibility for existing rigs,
  validation, capability-aware choices and a migration/default policy agreed in phase 0.
- [ ] Support primary, secondary and tertiary movers: prominent primary sweeps/circles/figure eights/fans;
  secondary following, mirroring, opposing or complementing with configurable range/speed/phase and occasional
  lead; tertiary slower, smaller, less competitive and optionally independent movement.
- [ ] Support primary, secondary and tertiary washes: dominant stage colour and major transitions; complementary
  or contrasting fill and independent effects; subtler backgrounds and slower atmospheric transitions.
- [ ] Support primary, secondary and tertiary spotlights: stable primary stage targets, more flexible secondary
  colour, and less prominent tertiary spots with occasional wash-like behavior.
- [ ] Add Effect, Default, Laser, Strobe, Blinder and Room roles with the agreed behavior. Room must never become
  part of an automatically generated or pre-programmed show; manual operation and safety controls still work.
- [ ] Connect roles to rule and AI decisions, actual rendering/DMX, fixture capabilities and physical grouping.
  Verify that priority, complementary movement, offsets, colour and aims affect real output rather than labels only.
- [ ] Preserve laser audience-exclusion/aiming, blackout, strobe, fog and other existing safety constraints in every
  automatic, manual, stored and live-adjusted path. Add role-specific tests and verify no regression without roles.

### 2. Durable pre-programmed show foundation

- [ ] Define a versioned, durable per-song/per-rig show record: explicit pre-programmed status, saved generation
  settings, selected section intervals, generated decisions and a separate user-edit layer. Specify validation,
  provenance and compatibility with the current song-ID/shared/independent-copy model.
- [ ] Distinguish blank/missing from a deliberately selected None/Off in every applicable field. Define completeness
  only for relevant, available roles and fields; do not turn an omitted value into an accidental blackout or success.
- [ ] Save atomically, reject stale concurrent edits, retain recoverable prior work and report missing, corrupt,
  incompatible or outdated shows. Never silently replace a user's saved show with cache data or a regenerated plan.
- [ ] Define and test matching, explicit recovery and invalidation for moved songs, shared and independent copies,
  changed sections or beatgrids, analysis, fixture roles, rigs, settings and application versions. Preserve manual
  edits and warn or request review when their timing or meaning no longer matches.
- [ ] Build a shared path that resolves a complete saved show to actual lighting decisions and output. Verify the
  complete saved show is available immediately on load, without waiting for show generation; report unavailable
  audio, data or unsupported settings rather than claiming instant playback.

### 3. Generate complete shows before the event

- [ ] Add a generate-show action for selected songs in the song list and for the open song in its editor. Reuse
  the agreed Night settings in a clear generation dialog and save the exact settings with each show.
- [ ] Use a bounded background queue with progress, per-song errors, cancellation/retry, duplicate handling,
  resource coordination with live performance and explicit prerequisites. A generated show is a deliberate action,
  not an automatic side effect of audio analysis or stem separation.
- [ ] Keep existing prepared shows safe: explicitly review replacement/merge behavior before regeneration, and
  preserve manually edited lighting even if the automatic base changes.
- [ ] Test batch and single-song generation, offline rules, missing analysis/models, optional AI availability,
  partial failures, cancellation, changed settings and saving/reopening.

### 4. Section lighting editor

- [ ] Populate the reserved area when sections are selected with capability-aware lighting decision fields and
  clear multi-selection. Show blank values distinctly; mark sections with required missing data using a red border
  and an accessible text/icon alternative. Provide explicit None/Off where the field supports it.
- [ ] Allow selecting fields and using **Fill with rules** or **Fill with director**. Limit changes to the chosen
  fields and sections, retaining all other values and manual work.
- [ ] When filling already populated fields, pass their values as guidance rather than blindly overwriting them or
  forcing them to remain unchanged; validate the returned choices and handle failures without losing the draft.
- [ ] Provide director settings next to the fill action using the same show-generation settings, so successive
  fills can stay cohesive. Explain when AI needs a connection, model, key or paid service.
- [ ] Provide draft editing, undo/redo, save and unsaved-change protection; apply edits only after saving. Define
  and test editing across split, merged, moved, reanalysed and reset song sections without losing user work.
- [ ] Show the resulting lighting decisions, distinguish generated and manual values, and allow explicit revision
  or reset without erasing unrelated choices. Exercise the saved result through the real lighting output.

### 5. Performance playback, arc and settings

- [ ] On loading a song, use its complete compatible pre-programmed show; otherwise retain existing live automatic
  generation and last-used settings. Never confuse an incomplete draft or ordinary cache with a complete show.
- [ ] Add a performance checkbox above the Night preferences to use each pre-programmed song's own settings. The
  exact saved settings use the saved show without regeneration. Live changes apply to that song only; the next
  pre-programmed song returns to its own settings. A song without a saved show uses the last used settings.
- [ ] For changed live settings, derive a temporary show using the saved show as its base; revert to the saved
  show when settings match. Do not write live changes to the saved show. Define responsiveness and behavior while
  any temporary recalculation is running, including two decks and rapid setting changes.
- [ ] Make show-arc use opt-in/off by default as agreed, with a safe migration for current users. When enabled on
  a pre-programmed song, adjust lighting directions around the saved reference without changing section timing or
  labels and without saving the temporary result. Discard temporary adaptations on unload.
- [ ] Expose the applicable director controls during live performance. Add a genre selector at the top of the
  director tab for correcting a song without a pre-programmed show; define persistence and deck scope with the
  user before implementation.
- [ ] Verify first load, next load, matching/different preferences, toggle behavior, arc on/off, deck overlap,
  unloading, live genre corrections, fallback and restart, including changes while a song is playing.

### 6. End-to-end validation and release

- [ ] Test real songs, rigs and supported fixture types on Windows and Mac, including offline preparation,
  generated and manually edited shows, VirtualDJ playback, show arc, genre changes, missing fixtures and recovery.
- [ ] Check performance and responsiveness on slower machines and large libraries, accessibility and localization.
  Do not advertise instant pre-programmed playback or mark platform parity complete without measuring/testing it.
- [ ] Add user-facing release notes in English and Latin American Spanish for each visible change when merged.

## Original request

> ok so the current lighting program i use, soundswitch allows you to view and edit the lighting tracks for each individual light, however because this program is built on a different methodology i was thinking something different that ill explain below:
>
> 1. first i want to start by allowing the user to group fixtures into different catagories such as the following: [primary, secondary and tirtiry movers], [prim sec and tir, washes], [prim sec and tir spotlights], effect, default, lazer, strobe, blinder and room. each of those catagories follows a different control sceme as follows:
>
> rimary movers
> - Control the main movement direction.
> - Generate large sweeping movements, circles, figure eights and fans.
> - Receive the most prominent movement effects.
> - Can synchronise with musical beats, drops and transitions.
> - Have priority when selecting the overall movement pattern.
> Secondary movers
> - Follow the primary movement but with configurable offsets.
> - Can mirror, oppose or complement primary movement.
> - Use smaller movement ranges by default.
> - Can have independent movement speed and phase.
> - Occasionally take over for variation.
> Tertiary movers
> - Provide additional movement and depth.
> - Prefer slow, continuous movement.
> - Use smaller movement areas.
> - Can operate independently of primary and secondary fixtures.
> - Avoid competing with the primary fixtures.
> Primary washes
> - Establish the dominant colour.
> - Handle major colour transitions.
> - Control the overall stage wash.
> - Can perform colour fades, chases and pulses.
> Secondary washes
> - Use complementary or contrasting colours.
> - Can alternate colours with primary washes.
> - Fill areas that primary washes don't cover.
> - Can run independent colour effects.
> Tertiary washes
> - Provide subtle background colour.
> - Use slower colour transitions.
> - Can provide atmospheric gradients.
> - Should generally avoid rapid colour changes.
> Primary spotlights
> - Used to light spesific things on stage (the dj etc) and should stay on pretty much the whole time at a fairly consistant colour
> Secondary spotlights
> - Complements the primary spots having more room to change colour
> Tertiary spotlights
> - Light less important things on stage and so doesnt have to be on the whole time and can change colour (kinda like a wash but less energetic)
> The other catagories get their own self-explanatory styles.
> Room is used only manually and isnt part of any programmed show
>
> 2. In the song editor, currently all that you can do offline is analyse the song and seperate its instruments, i want to now add a button that can actually generate a show for each. add this both to the song list screen (to program multiple songs at once) as well as the actual song editing screen along the top. when the button is clicked it should open a menu that allows you to select the settings for the lightshow (the settings are what is shown under the preferences catagory when a show is running, you are in the 'show' tab and you have selected the 'night' column on the right hand side)
>
> 3. as for the show arc feature, obviously pre-programming the whole thing beforehand would not allow for this feature, but i thought that the show arc can be off by default and if you turn it on and you play a show which has pre-programmed lighting, the director uses it as a sort of reference of what the song should look like, and then takes it up or down a couple notches depending on the arc. (it doesnt change the actual song sections that we added earlier but it only changes the actual lighting directions)
>
> 4. if a song doesnt have a pre-programmed show then just go back to the current method of making the lighting shows (aka done then and there while performing)
>
> 5. now onto the actual methods of making the lightshow. in the song editor that we made earlier, in the space that you left blank, when the user has selected a section of the song, it brings up the "director" settings, each of the differnt catagories has a dropdown for the user to manually select what they want. they are able to select multiple catagories and click one of two buttons at the top, the first is the fill with rule button, whuch uses the "rules" director to fill the selected catagories with values, and the other is the "fill with director" button which uses the ai director to choose what goes in the catagories. all of the catagories originally start blank and so if the user fills out some catagories and then selects the same catagories and presses the "fill wih director" button, rather then fully generating them, it uses the current values as a guide to choose a value (it can be the same value or a different value it just uses existing values as a guide)
>
> 6. next to that "fill with director" button is a settings button allowing the user to choose the settings the director uses whenever the button is pressed (these are the same settings shown to the user when scripting a whole track) that way the whole show can be cohesive
>
> 7. if any values are left blank the section of the song that value is in gets a red border to symbolise missing data, a "none" or "off" option will exist in each catagory to turn that fixture off so that the user doesnt have to use every light on every section
>
> 8. once a show has either been generted fully or manually edited and saved, when the song is loaded in performance mode, no loading or generating has to be done at first as there is a whole lighting track already and there is a full lighting program. again the show arc feature uses that pre-programmed show as a guide, however ti doesnt actually save the new show arc design to the file, it just gets rid of that show once the song is unloaded. this is also what i want to happen when the user changes the 'night' settings live, it should still generate a new show with the existing one as a base (if the same settings are selected for the settings as the users showfile then it just uses the existing one rather then making a new one).
>
> 9. add a checkbox when performing, just above the settings to use the pre-programmed show settings. when checked, this would then default to the settings used in that songs show without generating anything new. the user is still able to change the settings live but they only stick for that song and when the next song is loaded they return to that next songs settings.
>
> 10 a pre-programmed/"manual" show is then the user has either manually egnerated the show from the song lists or has actually gone into the show and made their own settings. if a song is loaded that doesnt have a 'pre-programmed' show, it just generated one with the last used settings (the last songs settings if the button from the previous point is selected.)
>
> 11. during the actual performance (in the live mode) any of the directors settings can be changed manually under the director tab. furthermore add a genre box at the top of the director tab that way if a song is loaded and it doesnt have a pre-programmed show, but it gets the genre wrong, the user can change it on the fly.
>
> I think thats all that i want for now, again make another checklist and add this prompt to the bottom, like we did for the last thing.
