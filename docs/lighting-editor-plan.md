# Lighting editor and pre-programmed shows

Working development checklist. Checked items describe completed features; unchecked items remain planned. Keep the original
request below for context, update checkboxes as work is completed, and implement in small, independently reviewable
steps on a non-`main` branch.

## Goal and boundaries

Give fixtures meaningful roles, prepare a whole show's lighting before an event, and edit lighting decisions by song
section rather than programming individual fixture tracks. A saved show plays on the next song load; songs without
one keep the existing automatic performance behavior. An enabled show arc and live preference changes use the saved
show as their reference without changing it on disk.

Keep lighting edits and generated show data separate from disposable caches and from manual song-form and genre
edits. Never overwrite a user's saved lighting during automatic refreshes, show-arc adjustments, live preference
changes or song loading. A user may explicitly confirm that regenerating a show replaces the entire saved show,
including manual lighting. The reserved space in the existing song editor is the intended editor surface.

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
  timeline; the evolving arc is now explicitly opt-in and off by default. Saved shows are its reference, not
  overwritten by its temporary adjustments.
- [`tracks.py`](../amadeus/show/tracks.py), [`pipeline.py`](../amadeus/pipeline.py), and
  [`timecode documentation`](timecode.md) cover existing generation, live loading and caches. A cached automatic
  show must not be mistaken for a deliberately pre-programmed show.
- The Director inspector shows and temporarily edits per-phrase choices, including palette, intensity, PAR effects,
  mover path, formation, aim, colour, beam and other rig-dependent effects. The Night card's
  Preferences are Movement, Sequencing and Ambience. Other Night controls, such as intensity, named shows and arc
  controls, are separate from those preferences. The inspector now offers temporary, displayed-deck/load-scoped
  lighting corrections and an optional remembered genre correction for automatic regular shows.
- Physical light groups are visible and editable in the rig editor's
  [`GroupTable`](../windows/AmadeusDMX/Rig/Editor/GroupTable.cs); they can be automatic or user-made. The new
  fixture roles are separate from those physical groups and describe the lights' job rather than their position.
- Revised direction: groups and roles work together. The director should know a fixture's physical group, location
  and role; its role refines its behavior within the group instead of replacing that group. A single truss can
  therefore contain primary, secondary and tertiary movers with distinct behavior.
- The AI directors receive group, position and role details when a behavioral role is assigned, and can choose
  independent capability-aware mover, wash and spotlight looks, alongside the shared phrase look. Changing relevant rig details
  invalidates affected AI plans and Astra answers, which can require another paid request.
- The Windows and Mac apps are separate interfaces over the shared engine. This checklist covers Windows;
  Mac support will be addressed separately later.

## Phase 0 inventory: what exists today

This is an inventory for discussion, not a final editor design. The existing director makes one shared decision per
analysed phrase. This initial inventory predates the independent role overrides now supported below.

### Controls at different levels

- **Per-show settings:** Night has Intensity (1–5), Movement (Auto, Flowing, On the beat), Sequencing (Auto,
  Boost), and Ambience (Off, On). These are the four settings already agreed for a pre-programmed show.
  Intensity changes the plan as well as output; Ambience runs its own slow-light program and overrides many ordinary
  look choices. See [`prefs.py`](../amadeus/show/prefs.py) and [`NightCard.cs`](../windows/AmadeusDMX/Show/NightCard.cs).
- **Other live controls:** Timecode Show, Named Show, Uncle Joe, haze, event, night length, show-arc stages and
  knobs are separate from those four settings. Timecode Show remains separate from the user's saved show.
- **Per-phrase lighting decisions:** the director chooses the look, timing and effects below. These are candidates
  for section editing, not fixture assignments. Section boundaries and section names belong to the existing song
  editor; the source, confidence, prompt and analysis drop score are information about a decision, not lighting
  controls. Operator intensity 1–5 is separate from the director's per-phrase intensity 0–3.
- **Per-rig fixture roles:** one role assigns each fixture a job. Physical groups separately describe where fixtures
  are and how they act together; automatic groups can be changed by hand, can have a lead, and have brightness
  ceilings. Mover roles refine behavior within physical grouping; Default retains existing grouping. Group ceilings
  and safety constraints still apply. Integration is in progress and not yet consistent across all show programs.

### Existing director choices

The current [director inspector](../windows/AmadeusDMX/Show/DirectorInspector.cs) displays these fields; the
[vocabulary](../amadeus/director/vocabulary.py) defines their meanings. Some choices are conditional on rig
capabilities or another field; this list does not promise every choice works with every fixture or program.

- **Overall:** section, palette, phrase intensity, dynamics (`steady`, `rise`, `impact`); optional separate
  brightness and pace are used by the show arc. Current palettes: `warm`, `cool`, `neon`, `fire`, `ice`, `sunset`,
  `ocean`, `ultraviolet`, `emerald`, `aurora`, `crimson`, `citrus`, `candy`, `miami`, `royal`, `rose`, `tungsten`,
  `contrast`, `gold`, `disco`, `rave`, `fiesta`, `tropical`, `lagos`, `jozi`, `toxic`, `stage`, `prydz`,
  `prydz_blue`, `prydz_green`.
- **PARs:** between hits (`off`, `dim`, `full`, `fade`, `sides`); on hits (`none`, `pulse`, `color_pop`, `chase`,
  `alternate`, `sparkle`, `run`, `melody`); trigger (`kick`, `backbeat`, `dembow`, `cumbia`, `afro`, `log`,
  `drums`, `dubstep`, `hats`, `accents`, `bars`, `eighths`, `sixteenths`, `roll`, `lead`, `synth`).
- **Moving heads:** light (`steady`, `pulse`, `flick`, `beat`, `alternate`, `strobe`, `hammer`, `random`, `run`,
  `accents`, `breathe`, `off`); path (`still`, `sweep`, `nod`, `circle`, `figure8`, `step_on_beat`, `bounce`,
  `swing`, `sway`, `ballyhoo`, `twister`, `tilt_wave`, `bed`, `pendulum`, `spiral`, `rose`, `knot`, `scissor`,
  `zigzag`, `pour`, `interleave`); formation (`sync`, `mirror`, `wave`, `fan`, `focus`, `cross`); aim (`crowd`,
  `stage`, `sky`); colour (`base`, `accent`, `white`, `cycle`, `sides`, `wave`, `wave_accent`); clock (`flow`,
  `flow_fast`, `beat`, plus `auto` for older plans). The heads can also use their own trigger (`same` or a trigger
  other than `lead`).
- **Head beam:** effect (`open`, `gobo`, `gobo_shake`, `gobo_spin`, `gobo_rotate`, `prism`, `prism_spin`, `frost`);
  gobo style (`dots`, `shapes`, `rings`, `curves`) matters only for gobo effects and compatible fixtures.
- **Head groups:** grouping (`unison`, `per_group`, `split`, `solo`, `chase`, `individual`); featured group; the
  other groups' path and formation for a split; layering (`none`, `alternate`, `inner_outer`, `high_low`, `featured`)
  and base glow (`low`, `medium`, `breathe`).
- **Other hardware:** laser look (`off`, `beams`, `fan`, `sheet`, `tunnel`, `cone`, `wave`), movement (`still`,
  `scan`, `rotate`, `wave`, `pulse`, `ripple`, `chase`, `melody`) and colour (`base`, `accent`, `white`, `cycle`,
  `multi`, `rainbow`); fog (`none`, `light`, `medium`, `heavy`, `burst`); LED wall (`off`, `ambient`, `figure`,
  `words`, `equalizer`, `psychedelic`). Wall uplighter cells have
  `auto`, `whole`, `fall`, `rise`, `bounce`, `out`, `in`, `split`, `halves`, `comet`, `scatter`, `dark`.
  Themed special is `off` or `stars`; sequencing is a structured pattern, not a simple on/off choice.
  Laser, haze, strobe, blackout and other safety protections remain authoritative.

### Roles and fixture capabilities

| Role | Intended job and current implementation |
| --- | --- |
| Default | Keeps the fixture's existing automatic behavior and physical grouping. |
| Primary mover | Leads supported mover paths; range, speed and phase are set per rig. Special programs retain their own choreography. |
| Secondary mover | Supports or occasionally leads, with automatic or selected relation to the primary; range, speed and phase are per rig. Special programs retain their own choreography. |
| Tertiary mover | Smaller, slower supporting movement with the same per-rig controls and optional independence. Special programs retain their own choreography. |
| Primary wash | Main wash, including wall uplighters; special shows retain their own choreography. |
| Secondary wash | Contrasting colour, including wall uplighters; special shows retain their own choreography. |
| Tertiary wash | Dimmer, slowly changing background and gradient; special shows retain their own choreography. |
| Primary spotlight | Steady stage target, with colour and brightness set on the rig. |
| Secondary spotlight | Supporting target with more colour variation. |
| Tertiary spotlight | Less prominent target with occasional wider beams. |
| Effect, Laser, Strobe | Organize fixtures without changing their existing behavior. Laser and flash safety still apply. |
| Blinder | Organizes fixtures without changing their existing behavior. Native blinders already play on major hits. |
| Room | Manual-only fixed lights, excluded from shows and controlled from the rig editor and Show page. They keep their manual look during Show Blackout. |

Controls must be filtered by the actual fixture and mode: a fixed light cannot pan or tilt, a monochrome light cannot
mix colour, and gobos, prisms, frost and zoom need the corresponding capability. Strobing may use a fixture's
strobe channel or its dimmer, subject to safety settings. A moving fixture used as a spotlight needs a selectable
aim; a fixed spotlight uses its rig position and rotation. Current role compatibility checks do not yet cover every
capability or every proposed behavior.

### How a show is made today

[`tracks.py`](../amadeus/show/tracks.py) normally first installs an analysis-and-rules show for a loaded song, then
separates instruments and may replace it with the selected director's plan. Timecode and cinematic programs follow
their own paths. [`pipeline.py`](../amadeus/pipeline.py) applies song choices and the enabled beatgrid, selects
rules, a model or a special program, and uses a disposable plan cache
keyed by relevant analysis and rig context. The live show then applies tonight's repertoire, intensity, preferences
and arc shaping before constructing an engine. Audible decks mix brightness and colour by volume; motion follows
the selected deck. This cache is not a user-made show and must never be treated as one.

## Phased checklist

### 0. Agree the first slices and unresolved behavior

- [x] Review the current director controls, Night preferences, rig grouping and generated-show pipeline with the
  user. Agree which controls are lighting decision fields and which are fixture roles; don't conflate the two.
  Agreed direction: provide common controls usable by roles alongside controls specific to particular roles.
  Map the existing director fields and each role's capabilities before finalizing the editor's exact controls.
  - [x] Inventory the existing choices, role capabilities, grouping and show-generation flow above.
  - [x] Use a shared look with optional per-role overrides. Support both turning an entire role off for a section
    and turning an individual applicable effect off. Keep blank, inherited and explicit Off distinct; safety
    controls remain authoritative.
- [x] Confirm Windows as the platform for this checklist. Preserve existing behavior while adding the new workflow.
- [x] Agree how fixture roles are assigned, whether a fixture can have more than one, and how roles relate to
  existing physical groups, fixture capabilities and rigs. Define the behavior for unassigned, missing and
  unsupported fixtures; don't silently change existing rigs.
  Agreed: one user-visible role per fixture, separate from physical groups. Roles belong to the fixture's placement
  on a rig, so the same fixture can have different roles at different venues. Fixtures without an assigned role use
  Default, preserving their existing automatic behavior. Add a Roles tab next to Inspector and Groups in the rig
  editor: list placed fixtures with address and name on the left and a role dropdown on the right. Allow changing
  multiple fixtures' roles at once using selection in either the 3D view or the Roles tab. Unplaced fixtures do not
  appear; do not add roles to the Sets page. Offer roles even when a fixture cannot perform them, with a warning.
  For mixed multi-selections, apply a role only to compatible fixtures and explain which ones were skipped.
  If a fixture definition is unavailable, keep the saved role and warn that compatibility cannot be checked.
  Revised: assigned roles work alongside physical groups and their lead behavior; a fixture on Default continues
  using existing automatic behavior. Configure mover range, speed and phase per role on each rig. Secondary and
  tertiary movement styles can be automatic or chosen by the user.
- [x] Agree what the other roles' "self-explanatory" styles mean, how stage spotlights are aimed, how their
  steady look is configured, and what manual-only Room control means for live operation and blackout.
  Agreed: non-moving spotlights use their fixture position and rotation in the 3D rig. A moving fixture assigned a
  spotlight role needs a user-selectable aim position. Default, Effect, Laser, Strobe and Blinder organize fixtures
  without changing existing behavior; native blinders already play on major musical hits. Room is manually controlled
  and remains on its manual setting when the live Show Blackout button is pressed. Room must never bypass relevant
  safety protections.
  Each moving spotlight's target is set individually. Primary spotlight colour and brightness are configured in
  the rig using a shared role look with optional per-fixture overrides. Manual Room controls belong on both the
  Show page and the rig editor, with shared settings and optional individual overrides. Room is for fixed lights,
  not moving heads or effects. Starting the night turns on the configured Room look; the first song fades it out
  over two seconds, and later changes remain manual.
  Existing controls: fixed lights already have rig-editor aim sliders; moving lights do not yet have a general
  spotlight target. The separate **Lights the DJ** setting automatically aims moving heads at the DJ and levels
  DJ spots, taking them out of ordinary looks. When **Lights the DJ** is enabled, it takes priority over an assigned
  spotlight role; otherwise the fixture follows its spotlight role. The **Test Bench** has a Blackout button, while
  stopping a live show sends an all-universe blackout. Add a live Show Blackout that leaves Room at its manual
  setting and preserves existing DJ spot behavior; releasing it restores the show. No separate software emergency
  action is planned: rely on independent emergency controls. Keep the existing all-universe shutdown blackout.
- [x] Agree which settings are recorded with a show, when changing them asks for regeneration, and whether
  editor changes apply to one or multiple selected song sections. Preserve the requested song-specific behavior.
  Agreed settings: Intensity, Movement, Sequencing and Ambience. Edits can apply to multiple selected song sections.
  Do not include   Timecode Show in these settings: its per-song performance switch remains separate. Timecode-generated
  shows are saved separately from user-made shows and used only when Timecode Show is on; they must never overwrite
  the user's main show. When editing saved settings, ask whether to keep the existing lighting, regenerate the
  whole show, or cancel. Confirm before replacing a whole show, and preserve the original show and settings on
  cancellation or generation failure. Settings chosen for a fill action are separate from the song's saved settings.
- [x] Define how incomplete drafts behave when a song is played, how to handle changed form boundaries and rigs,
  and how per-song settings interact when two decks overlap. Ask before making consequential UX decisions.
  Agreed: if a saved lighting draft has blanks, play its filled fields and use the offline rules director to fill
  the missing values. Preserve the saved draft and report failures explicitly. When a song-form
  boundary moves, its section's lighting follows the section rather than staying at the old timestamp. Both halves
  of a split inherit the original lighting; merging sections uses the first section's lighting.
  When decks overlap, each song uses its own settings before the existing volume-weighted lighting mix.
  For a different rig, use matching saved choices, fill missing values with rules and show a warning; the
  adaptation must not silently overwrite the original saved show.
- [x] Decide whether filling with the AI director may use an online service, disclose that and any costs, and
  give a clear error or offer rules when it isn't available; do not describe AI generation as offline by default.
  Agreed: **Fill with director** uses the existing online AI director's methodology, not an offline model.

### 1. Fixture roles and director behavior

- [x] Add persistent, editable fixture-role assignment to the Windows rig workflow with compatibility for existing rigs,
  validation, capability-aware warnings and a migration/default policy agreed in phase 0.
- [x] Support primary, secondary and tertiary movers: prominent primary sweeps/circles/figure eights/fans;
  secondary following, mirroring, opposing or complementing with configurable range/speed/phase and occasional
  lead; tertiary slower, smaller, less competitive and optionally independent movement.
  - [x] Ordinary shows: supporting movement styles, occasional secondary lead, and per-rig
    range/speed/phase controls on Windows.
  - [x] Apply mover-role controls to tilt waves outside bar rows, retaining the existing safety guards.
  - [x] Apply mover-role controls to ordinary figures in existing moving-bar rows, retaining their beat-linked
    lighting, motor limits and safety guards.
  - [x] Keep ordinary moving-bar figures in their physical rows while applying per-role movement settings.
    Default fixtures and the physical rows' beat-linked lighting patterns retain their existing behavior.
  - [x] Apply role settings to synchronized and blackout-controlled movements, moving-bar beds, and continuous
    movement in cinematic, lightshow, timecode and ambience programs. Keep blackout and cue timing intact; cap
    settings where needed for safe movement. Timecode retains its saved picture deck and cues.
  - [x] Reconcile ordinary non-bar mover grouping and lead selection with roles: physical groups retain their
    geometry, solo and split decisions, while roles supply the supporting movement and settings.
  - [x] Preserve physical row geometry when roles shape moving-bar figures, including single-bar groups, shared
    motors, cue timing and safety limits.
  - [x] Preserve existing physical positioning in special programs while role settings shape their continuous
    movement; their own choreography and cue timing remain unchanged.
  - [x] Give the AI and rules directors an accurate group-and-role description, including fixture positions and
    assignments, and update plan cache keys when this information affects decisions.
    - [x] Supply grouped moving fixtures' roles and positions to the AI directors, including a single group, and
      invalidate affected plan and Astra caches. This does not yet add separate role-specific director decisions.
    - [x] Describe other playable light families, including wash-only rigs, DJ spots and parts of composite
      fixtures, alongside their physical groups. Include effective mover-role movement settings. Changes to
      described roles, positions or settings invalidate affected plans and Astra answers.
    - [x] Explain assigned role behavior in director prompts, including roles that still follow the automatic show;
      update the affected plan and Astra cache signatures.
    - [x] Let the rules, OpenAI, Ollama and Astra directors choose separate supporting-mover paths where the rig's
      style permits it. Explicit styles, physical-group solo and coordinated figures retain priority.
    - [x] Extend rules, OpenAI and Ollama decisions to optional complete mover, wash and spotlight looks. Describe
      only placed, playable role fixtures and their mode-dependent fields; role/mode changes invalidate cached plans.
      Rules keep shared inheritance where suitable and choose supporting light, colour, movement and clock variants.
      Astra remains experimental and unchanged.
  - [x] Test mixed roles in a single group, the same role across different groups, group lead and Default fixtures,
    including rendered output, saved rigs, safety and unchanged behavior without assigned roles.
    - [x] Test ordinary moving heads and bars, special-show positioning, group lead, safety and neutral roles.
    - [x] Verify a saved mixed mover/wash rig retains its director context, mover settings, rendered DMX and
      group brightness limits after loading.
    - [x] Complete automated cross-family end-to-end testing.
- [x] Support primary, secondary and tertiary washes: dominant stage colour and major transitions; complementary
  or contrasting fill and independent effects; subtler backgrounds and slower atmospheric transitions.
  - [x] Ordinary shows: main, contrasting and slower background colours for PARs and moving heads.
  - [x] Ordinary shows: apply wash roles to wall uplighters while preserving the Uncle Joe safety floor.
  - [x] Apply wash roles to cinematic, lightshow, timecode and ambience programs, including wall uplighters and
    moving washes. Preserve their cue and blackout timing, mechanical colour-wheel changes and the Uncle Joe floor.
    Let roles determine base colours across physical groups while retaining group timing and brightness ceilings;
    keep tertiary washes subdued through momentary effects and retain wash colours on LED-tube patterns.
- [x] Support primary, secondary and tertiary spotlights: stable primary stage targets, more flexible secondary
  colour, and less prominent tertiary spots with occasional wash-like behavior.
  - [x] Add per-rig shared colour and brightness, optional per-fixture overrides and individually configurable
    moving targets in the Windows rig editor. Fixed lights keep their rig aim; **Lights the DJ** takes priority.
  - [x] Aim moving spots through the existing motion and eye-safety pipeline. Ordinary looks keep primary colour,
    let secondary spots vary and occasionally widen tertiary beams; special shows retain their cue and blackout
    timing. Group ceilings and the safety master remain authoritative.
  - [x] Test saved settings, undo, actual output, individual targets, group solo, shared motors, malformed settings,
    DJ priority and special-show dark cues.
- [x] Support Default, Effect, Laser, Strobe and Blinder as organizational roles without changing fixture behavior.
  Native blinders retain their existing major-hit behavior and safety controls.
- [x] Implement Room as manual-only: exclude it from automatic shows, while retaining safety.
  - [x] Add shared rig settings with optional individual overrides.
  - [x] Add live controls for shared and individual settings.
  - [x] Turn on the configured look at Start Night and fade it out over two seconds when the first song begins;
    subsequent changes remain manual. Preserve the manual look through Show Blackout and retain the shutdown blackout.
  - [x] Keep incompatible fixtures dark and preserve composite fixture safety and DJ spot priority.
- [x] Keep Room excluded from pre-programmed shows when those shows are implemented.
- [x] Add a live Show Blackout that leaves manual Room settings and existing DJ spot behavior unchanged; restore the
  show when released and preserve the existing all-universe shutdown blackout.
  - [x] Add a live Show Blackout control for show fixtures, preserving DJ spots, manual Room lights and haze.
    The LED wall is unaffected.
- [x] Connect roles to rule and AI decisions, actual rendering/DMX, fixture capabilities and physical grouping.
  Verify that priority, complementary movement, offsets, colour and aims affect real output rather than labels only.
  Independent looks reuse the existing scene and motion pipeline with the full physical groups. Shared choreography
  and cue timing remain common; role paths, clocks, palette, intensity, light and effects are independently resolved.
  Stage spotlights retain their per-rig targets and brightness ceilings; Room and DJ spots are excluded.
- [x] Preserve laser audience-exclusion/aiming, blackout, strobe, fog and other existing safety constraints in every
  automatic, manual, stored and live-adjusted path. Add role-specific tests and verify no regression without roles.

### 2. Durable pre-programmed show foundation

- [x] Define a versioned, durable per-song/per-rig show record: explicit pre-programmed status, saved generation
  settings, selected section intervals, generated decisions and a separate user-edit layer. Specify validation,
  provenance and compatibility with the current song-ID/shared/independent-copy model.
  - [x] Add an internal versioned show store, separate from analysis caches and Timecode Shows. It records the
    four agreed settings, section intervals, generated decisions, sparse manual edits and provenance tokens.
    A missing edit inherits; `null` is deliberately blank, while an explicit `off`, `none` or disabled role is
    retained as a choice. Room is not an editable show role.
  - [x] Copy shared records when the song editor makes a tagged or untagged copy independent, without replacing
    existing independent work. Tagged IDs follow moves; untagged independent records remain location-specific.
  - [x] Define unambiguous internal identifiers for a set on a rig and for a legacy combined rig file. Named sets
    and rigs acquire immutable identities on rename/delete, migrating current, historical and quarantined records
    without changing their payloads or revisions. Repeated renames keep the identity; deletion archives it so a
    recreated name does not inherit old shows. Filesystem failures and identity conflicts roll back.
    Combined-file paths still require explicit copying. Database schema 2 reads and upgrades schema 1; older apps
    reject the newer schema rather than writing inconsistent name-keyed records.
  - [x] Snapshot the actual audio bytes, analysis, beatgrid, rig, fixture definitions, application version and
    generation settings for the internal resolver. File paths are excluded so unchanged files can move. A tag
    rewrite changes the audio bytes and conservatively requires review; preserving playback through tagging still
    needs an audio-content identity independent of metadata.
  - [x] Connect the store to the editor and generation, define stable rig identifiers and calculate provenance
    from the actual analysis, form, beatgrid, rig and application version. Validate all generated decisions and
    map the final capability-aware role controls before using stored data for output.
    - [x] Connect durable records to generation, the Windows editor and performance. Version 4 records add optional
      role looks; versions 1, 2 and 3 remain readable with neutral defaults and unchanged output. Version 3 records
      distinguish the settings that shaped the retained source lighting from the current saved settings; versions
      1 and 2 remain readable. Named-rig identity now follows renames, and Windows offers explicit capability-aware
      copying with a pre-copy review. It never automatically chooses another venue's lighting.
- [x] Distinguish blank/missing from a deliberately selected None/Off in every applicable field. Define completeness
  only for relevant, available roles and fields; do not turn an omitted value into an accidental blackout or success.
  - [x] Shared editor fields distinguish generated inheritance, explicit blank and Off/None. Blank drafts play
    through temporary rules fallback without saving it. Gobo, split-group and base-glow completeness follows the
    corresponding shared choices rather than flagging inactive fields.
  - [x] Role fields distinguish restoring generated choices, explicit shared inheritance, rules-filled blanks and
    whole-role Off. Disabled roles do not require their other blank fields. Missing roles do not add controls.
    Laser Off also makes blank laser movement/colour non-required; undo restores the correct completeness state.
- [x] Save atomically, reject stale concurrent edits, retain recoverable prior work and report missing, corrupt,
  incompatible or outdated shows. Never silently replace a user's saved show with cache data or a regenerated plan.
  - [x] Use transactional revision-checked saves and retain prior revisions for explicit recovery. Invalid and
    unsupported records are reported instead of replaced; changed provenance is reported without modifying a show.
  - [x] Internally restore a valid earlier revision after inspecting a damaged current record. Check the damaged
    bytes again in the transaction, quarantine them intact, and reject newer formats or stale recovery requests.
  - [x] Add user-facing recovery, including damaged current records, and wire warnings to real provenance snapshots.
    - [x] On Windows, explicitly choose and restore a previous version for the selected song and rig. A valid
      current version remains in history; a damaged current version is quarantined intact. Concurrent changes
      reject the restore. Older versions can still need review against the current song or rig.
    - [x] Opening section lighting compares the actual current inputs with saved provenance and names changed
      inputs without discarding generated decisions, manual edits or prior revisions.
- [x] Define and test matching, explicit recovery and invalidation for moved songs, shared and independent copies,
  changed sections or beatgrids, analysis, fixture roles, rigs, settings and application versions. Preserve manual
  edits and warn or request review when their timing or meaning no longer matches.
  - [x] Provide internal, explicit recovery of an untagged copy's shows at a chosen old location, checking all
    source revisions and refusing destination conflicts atomically. Rig-identifier copies still require provenance
    validation against the destination rig before playback.
  - [x] Connect lighting-show recovery to the existing song-section recovery workflow and expose rig and damaged
    revision recovery in the UI; do not silently select a source or overwrite a show.
    Windows copy-edit recovery optionally recovers that chosen old location's lighting too. Source revisions are
    rechecked and destination conflicts reject the entire lighting copy. Section JSON and lighting SQLite recovery
    are separate transactions: partial/unconfirmed lighting recovery is explicitly reported, not called success.
    Empty editing venues also offer an explicitly chosen other-rig show. Unsupported beam effects become Open;
    unavailable featured groups become unison, and unavailable manual controls are removed from the copy only.
    The source remains intact and the UI previews affected choices before copying. Destination changes invalidate
    the preview; source revisions and destination conflicts are checked transactionally. Unsupported programs or
    unresolvable forms are shown as unavailable sources, never silently replaced by newly generated lighting.
- [x] Build a shared path that resolves a complete saved show to actual lighting decisions and output. Verify the
  complete saved show is available immediately on load, without waiting for show generation; report unavailable
  audio, data or unsupported settings rather than claiming instant playback.
  - [x] Add an internal resolver for shared decisions, with explicit incompatibility and missing-audio errors.
    Visible sections can span several analysed phrases and include the song edges; their shared edits reach each
    phrase without changing the saved draft. A displayed song-part label need not match the director's lighting
    classification. The caller must supply the independently loaded current form, so changes to section grouping
    are not missed even when the analysed phrases are otherwise identical. For explicitly blank applicable shared
    fields in an otherwise generated non-ambience show, the offline rules director supplies temporary values;
    explicit Off and other saved edits remain in place. The resolver still rejects boundaries inside a phrase,
    unsupported Ambience choreography edits, drafts without generated decisions, unsupported special programs
    and changed inputs. Saved Ambience supports palette, head Off/steady, PAR Off/fade, fog where present and
    whole-role enable/inheritance; other choices remain under the slow automatic program.
  - [x] Capture the generated plan after its saved intensity and preferences are shaped once. Exercise a stored and
    resolved plan through the existing engine and DMX, including Room, DJ priority and the safety master.
  - [x] Retain the original director decisions in newly generated records so temporary settings can be derived
    without reshaping an already-shaped plan or changing saved edits. Version 1 records remain readable and playable
    unchanged, but need regeneration for temporary settings changes. The internal engine loader can build with these
    temporary settings; per-song performance controls are now connected.
  - [x] Internally load a matching saved show into an engine without generating another plan or applying its saved
    settings twice. Re-read the current form and check the show revision again after building the engine. This is now
    available to live playback. File playback and DJ decks prefer saved lighting without directing or separating
    again; live adaptation is read-only. Engine construction still takes time, so instant playback is not promised.
  - [x] Connect this restricted resolver to live playback; support independent role looks, section
    boundaries inside a phrase, incomplete-draft fallback and the remaining safety and compatibility cases.
    - [x] Resolve and play role looks, including applicable blank rules fallback, explicit shared inheritance and
      whole-role Off, without changing the saved record. Source shaping also derives temporary role preferences;
      section-scoped Off cannot carry into another section when the arc holds a look.
    - [x] Prepare phrase-aligned analysis at the user's boundaries before resolution, without adding extra visible
      song sections. Incomplete-draft fallback stays offline and temporary; unsupported programs report errors.
- [x] Keep existing Timecode Show generation and storage separate from the user-made show; ensure enabling or
  regenerating timecode cannot overwrite the user's main show. The per-song switch selects the timecode path when on;
  when off, follow the normal pre-programmed-show/fallback rules.
  - [x] Regular and timecode shows coexist; the single per-song performance switch selects them. Timecode cannot
    overwrite the regular show, and timecode titles are marked T-CODE. See [show-playback-plan.md](show-playback-plan.md).

### 3. Generate complete shows before the event

- [x] Add an internal offline rules-generation operation for an analysed song and the active rig. Check the
  displayed form and song/rig snapshots, validate the resulting show, and save only against the revision the caller
  opened. Recheck analysis and genre before saving; failures and concurrent changes leave the previous show intact.
  Its limited resolver rejects unsupported shows rather than approximating them.
- [x] Add a generate-show action for selected songs in the song list and for the open song in its editor. Reuse
  the agreed Night settings in a clear generation dialog and save the exact settings with each show.
  - [x] Choose the set's director, Rules, OpenAI or a named local Ollama model in the generation dialog without
    changing the set. Explain online charges and local-model prerequisites; unavailable AI fails explicitly.
  - [x] On Windows, generate from the song editor, selected songs, a folder, or a supported VirtualDJ list, using
    the selected set and rig and four explicit settings. Unsaved song changes must be saved or undone first.
    The resulting show is available during performance.
- [x] Use a bounded background queue with progress, per-song errors, cancellation/retry, duplicate handling,
  resource coordination with live performance and explicit prerequisites. A generated show is a deliberate action,
  not an automatic side effect of audio analysis or stem separation.
  - [x] On Windows, inspect songs sequentially before confirming a batch, skip duplicate shared shows, report
    unavailable songs and existing shows, then generate one song at a time with progress and per-song errors.
    Stop waits for the current song to finish; a failed worker after generation starts has an unconfirmed outcome.
    Retrying failed songs repeats inspection and replacement confirmation rather than assuming an earlier write failed.
- [x] Before regenerating an existing show, ask for confirmation that the entire saved show, including manual
  lighting, will be replaced. If confirmed, replace it; if cancelled or generation fails, preserve the old show.
  Automatic regeneration and temporary live adjustments must not silently overwrite it.
  - [x] On Windows, the generation dialog explicitly confirms replacement of existing single or batch shows.
    Revision checks reject changes since inspection; on lost worker results, users are told to check before retrying.
- [x] When saved show settings change, offer to retain the lighting, regenerate the whole show or cancel. Preserve
  the original settings as well as the show if regeneration is cancelled or fails.
  On Windows, *Saved show settings* offers Keep lighting, Regenerate and Cancel. Keeping retains source and manual
  choices and prior settings in revision history; changing Ambience requires regeneration. Regeneration confirms
  replacement again, with the director selector. Retained source settings allow later temporary derivation.
- [x] Test batch and single-song generation, offline rules, missing analysis/models, optional AI availability,
  partial failures, cancellation, changed settings and saving/reopening.

### 4. Section lighting editor

- [x] On Windows, add a shared **Editing lighting** set/rig selector above the song list and in the song editor.
  Choosing a Show combination updates both selectors, including reselecting the active combination; song selectors
  never change Show, active preferences or output. Status icons, generation, editor fields and saved lighting use
  the editing combination. Preserve unsaved lighting when Show changes; save or discard before changing editing
  venues, or return to the draft's original combination. Existing manual lighting for another combination can be
  opened, edited and saved during performance. Active-combination editing, generation, director fills, recovery
  and song-form refresh still require stopping live playback. This does not copy or adapt shows between venues,
  and does not implement stable rig IDs. Explicit compatible-show copying, including renamed rig files, is now
  available separately; selecting an editing venue never copies lighting automatically.
- [x] Populate the reserved area when sections are selected with capability-aware lighting decision fields and
  clear multi-selection. Show blank values distinctly; mark sections with required missing data using a red border
  and an accessible text/icon alternative. Provide explicit None/Off where the field supports it.
  - [x] On Windows, select one or several sections and edit shared choices directly above the waveform, organized
    into Moment, PARs, Moving heads, Groups and More. These include beam, gobo, physical-group, wall-cell and smoke
    choices where the rig supports them, plus laser, LED wall and themed-special choices. Controls follow the
    actual fixture families/modes; generated, manual, mixed and explicitly blank values are distinct. A show must
    already exist and remain compatible with the selected rig and song form. Ambience exposes only its supported
    controls and explains that its other choreography is automatic; director fills are unavailable for Ambience.
  - [x] Start an explicit blank manual draft from the generation dialog, individually or in a batch. It uses
    offline rules underneath, makes no AI request, and preserves every applicable blank for later editing.
  - [x] Filter beam and colour controls by the actual moving-head modes, excluding Room and DJ-only fixtures.
    Hide unavailable gobos and plain-only beam controls; retain older unsupported choices visibly, but disable
    assigning them. Show red section borders and text for required blank shared choices.
  - [x] Add independent primary, secondary and tertiary controls for movers, washes/PARs and spotlights (three
    sets for each fixture family), alongside the existing shared choices. Lighting roles operate within and across
    physical groups; they must not replace the groups or their positions. Define per-role choice and inheritance
    behavior, account for fixture capabilities and spotlight/DJ-spot priority, and connect role-specific director
    generation, editing, resolution and playback before presenting the controls as functional.
    Windows displays a separate group for each role present on the rig, with mode-dependent beam/gobo/colour fields.
    Fixed fixtures have no mover controls; spotlight targets remain in the rig editor. Existing selected fills,
    undo/redo, targeted reset, revision-checked save and unsaved-change protection also cover role fields.
- [x] Allow selecting fields and using **Fill with rules** or **Fill with director**. Limit changes to the chosen
  fields and sections, retaining all other values and manual work.
- [x] When filling already populated fields, pass their values as guidance rather than blindly overwriting them or
  forcing them to remain unchanged; validate the returned choices and handle failures without losing the draft.
  The online fill receives current and unsaved choices as optional guidance and asks only one representative phrase
  per selected section, only for selected fields. Rules fill uses the existing offline rules. Fills update the
  draft as one undoable action; a failed or stale result changes nothing and neither fill saves automatically.
- [x] Provide director settings next to the fill action using the same setting options as show generation, so
  successive fills can stay cohesive. Keep fill settings separate from the song's saved show settings. Explain when
  AI needs a connection, model, key or paid service.
  Fill settings have Intensity, Movement and Sequencing. Ambience is excluded because it replaces the whole
  program, rather than filling chosen fields. Online fills require explicit confirmation about OpenAI charges.
- [x] Provide draft editing, undo/redo, save and unsaved-change protection; apply edits only after saving. Define
  and test editing across split, merged, moved, reanalysed and reset song sections without losing user work.
  - [x] Add an internal multi-section manual-value operation that keeps unrelated choices, distinguishes explicit
    blank, Off and inherited values, validates the whole change, and uses the existing revision-checked store.
    The Windows inline editor keeps changes across section selections, offers undo/redo and explicit Save, and checks
    the song, rig and show revision again before saving. Independent role controls use this same operation;
    final workflow acceptance is recorded below.
  - [x] Reset just selected fields on selected sections to their generated values, with one-step undo/redo.
  - [x] Add internal split, move and merge transformations that carry manual choices with their sections, copy
    choices to both halves of a split and keep the first section's choices on merge. Generated decisions and
    provenance remain unchanged until compatibility is reviewed; revision history preserves the original.
  - [x] Connect those transformations to song-form edits and handle reanalysis and reset without losing choices.
    - [x] Explicitly saved song-form changes refresh regular lighting and existing timecode shows. Splits copy
      manual choices; merged sections retain the first section's choices. Playback does any needed
      adaptation in memory without writing.
    - [x] Regression checks cover renamed/reclassified analysed sections retaining manual palette and Off choices
      on their original time interval without changing the source record. Retained timing edges take priority
      over labels; greatest overlap and the earliest tie resolve remaining ambiguity. A relabeled merged interval
      cannot take a later section's manual lighting just because its name matches. Opening a changed form captures
      review warnings before refresh, and saving changed form also reports when saved lighting was followed;
      earlier revisions retain both sections' original choices for recovery.
- [x] Show the resulting lighting decisions, distinguish generated and manual values, and allow explicit revision
  or reset without erasing unrelated choices. Exercise the saved result through the lighting output pipeline.
  Shared controls show the generated values beside the current override. Explicit revision recovery and targeted
  resets preserve other fields; saved shared choices are exercised through the engine and DMX tests.

### 5. Performance playback, arc and settings

- [x] On loading a song, use its complete compatible pre-programmed show; otherwise retain existing live automatic
  generation and last-used settings. For an incomplete saved draft, use its filled values and automatically fill
  the blanks for playback without silently saving over the draft. Never confuse an ordinary cache with a
  deliberately pre-programmed show.
  - [x] File playback and DJ decks use matching saved shows without directing; shared blanks use temporary rules,
    and the existing automatic path remains for songs without a saved show. Damaged saved shows report errors
    rather than generating replacements. Role looks and blanks also play without writing; cross-rig copying is
    explicit and reviewed rather than an automatic live source selection.
- [x] Add a performance checkbox above the Night preferences to use each pre-programmed song's own settings. The
  exact saved settings use the saved show without regeneration. Live changes apply to that song only; the next
  pre-programmed song returns to its own settings. A song without a saved show uses the last used settings.
  Windows live DJ performance has *Use each song's saved settings*, on by default and remembered between sessions.
  The Night card displays the deck/song the controls apply to, its saved or temporary status and any failed change.
  *Restore song settings* returns that song to its saved choices. Turning the checkbox off applies the displayed
  Night settings to all songs; turning it on resets prepared songs to their own settings. Timecode uses its own show
  and disables intensity/preference controls while it is preparing or playing. Automatic songs snapshot the
  last-used settings when their show is loaded, keeping them while another deck plays; live changes are scoped to them too.
  File playback still loads its saved settings directly.
- [x] For changed live settings, derive a temporary show using the saved show as its base; revert to the saved
  show when settings match. Do not write live changes to the saved show. Define responsiveness and behavior while
  any temporary recalculation is running, including two decks and rapid setting changes.
  - [x] Shared saved shows derive temporary intensity, movement and sequencing from retained source decisions,
    then keep manual choices and temporary rules fallback for blanks. Matching settings use the exact saved plan
    without shaping its preferences a second time. Each prepared song has independent settings before deck mixing.
    The last-used intensity is preserved even while Ambience rests it. Independent generated role looks use the
    same preference-shaping path, with manual role choices applied afterward and exact stored choices restored.
  - [x] Coalesce rapid changes into at most one queued/running preference job per song; obsolete builds do not take
    over. Keep the current show while the latest one is built, then use the existing next-phrase transition.
    Explicit failures keep the current engine and permit restoring/retrying settings. Unloaded songs do no further
    preference work; unloading clears live overrides, and reloading restores the song's own settings.
  - [x] Scope Windows intensity/preference messages to the displayed deck, title and unique load token.
    Reject messages from a replaced song, another copy with the same title, or an earlier load. Timecode remains
    independent, and live changes never add saved-show revisions. Older source-less shows remain playable unchanged
    but explicitly reject temporary settings changes.
  - [x] Support temporary Ambience on manually edited regular lighting. Resolve the manual reference first, then
    use the existing slow program, retaining palette, explicit shared Off and whole-role Off. Restoring settings
    returns the original manual show; neither switching nor rendering adds saved-show revisions. Unsupported
    saved Ambience choreography edits fail explicitly instead of pretending the program uses them.
- [x] Make show-arc use opt-in/off by default as agreed, with a safe migration for current users. When enabled on
  a pre-programmed song, adjust lighting directions around the saved reference without changing section timing or
  labels and without saving the temporary result. Discard temporary adaptations on unload.
- [x] Expose the applicable director controls during live performance. Add a genre selector at the top of the
  director tab for correcting a song without a pre-programmed show. Give the user a choice whether to remember a
  live correction for future performances; define deck scope with the user before implementation.
  Windows controls capture the displayed deck, track and unique load token, including every menu callback.
  The displayed plan carries that same token, so a same-title deck handover cannot pair old decisions with a new
  song's controls. As with Night settings, simultaneous decks playing the exact same file share its temporary
  look; different files remain isolated. Genre corrections retain an explicitly chosen night-wide named style.
  Shared and role looks are temporary and phrase-scoped, with individual/all-lighting restore and coalesced
  background work. The current engine keeps playing during preparation; corrections can take over in the final
  phrase. Direct lighting edits and restores now take over as soon as ready, before the current phrase ends.
  Preference-only changes retain their next-phrase handover, including after earlier direct edits. Rendered-DMX
  regression tests prove the edit and restoration affect output without adding saved-show revisions.
  A genre correction affects automatic regular shows only and is remembered only when explicitly chosen.
  Prepared, timecode, Ambience and other special programs reject unsupported live controls visibly. Unloading
  clears overrides; stale queued remembering cannot write a newly loaded song, and temporary genre analyses return
  to their original genre when restored/reused, including imported VirtualDJ lighting grids.
- [x] Verify first load, next load, matching/different preferences, toggle behavior, arc on/off, deck overlap,
  unloading, live genre corrections, fallback and restart, including changes while a song is playing.
  - [x] Automated coverage for exact saved playback, absolute temporary preferences, manual Off and rules-filled
    blanks, two independent deck engines and their rendered DMX mix, toggle/restore, coalesced mid-build changes,
    failures/retry, stale load tokens, unload/reload, last-used Ambience intensity and toggle persistence.
    Existing timecode and standalone saved-file playback regressions remain covered.
  - [x] Complete the live genre/director controls, including two-deck token isolation and unload/reload guards.
    Role output tests cover independent colours, paths and clocks, per-section Off, spotlight/DJ priority,
    shared physical groups, group ceilings, source-preserving temporary settings and older saved formats.
  - [x] Complete broader arc/cross-rig and physical performance validation.

### 6. End-to-end validation and release

- [x] Test the Windows workflow with supported fixture types, including offline preparation,
  generated and manually edited shows, VirtualDJ playback, show arc, genre changes, missing fixtures and recovery.
- [x] Check performance and responsiveness with large libraries, accessibility and localization.
  Do not advertise instant pre-programmed playback without measuring and testing it.
- [x] Add user-facing release notes in English and Latin American Spanish for each visible change when merged.
  Continue adding both languages for future user-visible work.

### Completion and acceptance

- On December 31, 2026, the user reported testing and verifying everything, confirmed that it all works, and
  requested closing the final checklist items. All items in this Windows lighting-editor plan are now accepted.
- The final workflow checks are closed on that user confirmation together with the recorded automated coverage,
  not a new exhaustive hardware, large-library or screen-reader audit. This is not a hardware-safety certification
  or a guarantee of performance on every laptop or venue. The known missing-fixture test failures remain recorded.
- Named identities and explicit reviewed cross-venue adaptation are implemented; live playback deliberately never
  chooses another rig's show automatically. Ambience retains its documented limited editing.
- Subsequent ideas are outside this completed plan. The user will merge the branch; no merge is part of this closeout.

### Latest validation note

- This finalization passes 377 connected Python checks, including legacy schema migration, current/history/
  quarantine identity preservation, collision rollback, copied venue DMX, ambiguous relabeled merges and immediate
  live edits/restoration. The 69 C# song-editor/protocol/localization checks pass; the Windows UI compiles without
  warnings or errors. Two schema tests were updated to construct a real schema-1 database and reject future schema 3,
  retaining their preservation assertions. No failing check was skipped or weakened.
- An additional beam/fog/laser/strobe/arc run passes 112 checks and fails two wedding cases because the unchanged
  fixture library lacks `chauvet-dj/freedom-h1`. This run does not certify hardware safety. A temporary 1000-venue
  identity registry measured 7.104 ms for its cold lookup and 0.0801 ms per cached lookup across 10,000 calls; this
  does not measure song-library GUI responsiveness. The copy picker now has an accessible name and its review
  changes are marked for polite screen-reader announcements. Final user acceptance is recorded above; these
  automated results do not certify every hardware or screen-reader combination.
- This milestone passes 245 connected Python checks for editor, live, saved playback, recovery and role rendering,
  plus 69 C# song-editor/protocol/localization checks. Ruff passes and the Windows application builds with no
  warnings or errors. An additional beam/fog/laser/strobe run passes 99 checks and finds three existing wedding
  cases blocked by the absent `chauvet-dj/freedom-h1` fixture; those fixture/library files are unchanged from HEAD.
  No failing test is skipped or weakened.
- A visualiser-only synthetic nine-role rig (30 fixtures) rendered and patched 600 measured frames after warm-up:
  median 8.02 ms, p95 15.99 ms, maximum 39.62 ms against a 25 ms frame budget. Cold engine construction was 3.68 s.
  This engine-only run does not establish GUI/loading latency, large-library responsiveness or sustained 40 FPS
  on every laptop/venue. At that milestone, hardware/accessibility checks still awaited user validation.
- Investigated the song editor's disabled Play button: the loaded waveform used valid 16-bit PCM audio, but
  Windows MediaPlayer returned `0xC00D4E85` (audio output controlled exclusively by another application).
  A muted, headless native-player probe reproduced that exact error using both the existing URI loader and
  StorageFile loading, so the speculative loader change was removed. Playback now explains the exclusive-audio
  conflict and retains error codes even when Windows supplies an empty message. No DJ or Windows audio settings
  were changed; use shared audio in the DJ software, or release the output device, then reopen the song.
  The existing 29 song-editor checks and eight focused error-detail/localization checks passed.
- Fixed the independent-role rendering regression reported after GUI testing: each PAR/head now renders its
  own look once per scene instead of rendering the entire rig again for every role. Physical fixture indices,
  groups and formations remain shared. Regression tests compare fixture states and DMX with the previous
  full-rig algorithm, including sequences, stars and multiple sections, and count moving-head renders.
  A larger synthetic rig (30 fixtures, 158 elements, nine roles) reproduced the slowdown. In a same-process
  comparison, median render-and-patch time fell from 41.72 ms to 11.60 ms; shared-only lighting measured 7.98 ms.
  Wheel look-ahead initialization still produced higher frame times (fixed p95 65.88 ms, previous p95 266.83 ms);
  these measurements are not a guarantee of 40 FPS on every laptop or rig.
  After warm-up, the same 158-element rig's fixed p95 was 18.08 ms (maximum 21.42 ms), versus 67.19 ms for the
  previous algorithm, meeting the 25 ms / 40 FPS frame budget in that test. The focused role suite passed all
  22 checks; the broader rendering/playback run passed 198 checks and hit three existing sequence-test failures
  from the missing wedding fixture below. The fixture library, wedding rig and sequence tests are unchanged.
- 333 connected Python checks and 58 C# controls/protocol/localization checks passed for independent roles,
  including section-scoped Off through arc holding and strobe-free/group safety. The Windows publish succeeds.
  A broader run passed 391 checks and found three existing group/arc failures from the missing
  `chauvet-dj/freedom-h1` wedding fixture. The unchanged HEAD fixture library reproduces that missing fixture.
  Those failures are not hidden or weakened.
  A nine-fixture, nine-role synthetic rig rendered and patched 600 frames at 40 Hz: median 3.05 ms, p95 4.65 ms,
  maximum 8.97 ms (25 ms frame budget). Cold engine construction was 1.05 s; with cached trajectories it was
  0.05 s. These are engine-only measurements on a small rig, not promises about GUI loading or large libraries.
  Three cinematic/model-only tests currently construct an incomplete `TrackShows`
  stub without `wall_only`; they fail identically on the pre-session commit. They are not disabled or weakened.
  GUI testing and final end-to-end acceptance were still pending at that milestone; they are now closed above.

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
