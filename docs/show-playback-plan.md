# Prepared and saved shows in performance

Finish this before returning to the lighting editor ([lighting-editor-plan.md](lighting-editor-plan.md)).
Branch: `feature-groups-and-lighting-roles`. The framework branch was merged into it and deleted.

## How a song plays

| The song in the Songs tab | What performance does |
| --- | --- |
| Never opened | Analyse, separate, then the selected director (rules, OpenAI, Ollama). |
| Prepared (analysed and split) | Load them, then the selected director. No analysis or separation again. |
| Generated | Load the saved show. No director, no separation. |
| Generated and edited | Load the saved show with the edits. |
| Timecode ticked | Load the song's timecode show; write and save it first if there is none. |

## Checklist

### Saved shows in performance
- [x] Performance loads a song's saved show (found by its Amadeus ID, set and rig) instead of directing it.
- [x] Edits from the song editor play.
- [x] A rig or app update doesn't throw a saved show away.
- [x] A show generated or edited while the song is on a deck is picked up.
- [x] Turning timecode off returns to the saved show; changing the director doesn't replace it.

### Prepared songs
- [x] A prepared song doesn't say "Analysing" again.
- [x] Separating in the Songs tab also does any half-time re-analysis, so it doesn't happen live.

### Generating
- [x] *Generate* uses the selected director, not always the rules.
- [x] Option to also generate the timecode show.
- [x] Two more song list icons: regular show and timecode show (green when one exists).

### Section edits
- [x] Editing sections keeps the regular show (and its manual edits), updated to the new form.
- [x] Editing sections rewrites an existing timecode show.

### Live timeline and show arc
- [x] The live timeline shows where your sections start and end (8-bar phrases inside them stay subtle).
- [x] Show arc is off by default.
- [x] With the arc on, a saved show is the reference and the arc moves it up or down. Nothing is saved.

Out of scope: the experimental GPT-6.3 Astra director.

### Playback feedback fixes
- [x] Remove the global timecode switch from Windows and ignore its old persisted state on a new session.
- [x] File playback and DJ decks both prefer the regular saved show when timecode is off.
- [x] Never write a regular show from performance; adapt section changes in memory and report invalid shows.
- [x] Wait for the previous engine before restarting; discard stale rig/track feed data and keep the version on seek.
- [x] Mark the playing timecode title with `T-CODE`.
- [x] Update completed preparation/show icons immediately and stream checked statuses row by row.
- [x] Avoid unused signal-analysis imports and provenance hashing when opening lenient saved shows.
- [x] Load or write ordinary file-playback timecode once, rather than constructing a second engine first.

Verification includes per-rig show isolation, returning from timecode with manual lighting intact, read-only
playback, restart cancellation, title formatting, streamed status delivery and Windows builds.
The Windows x64 build, development publish and 65 focused C# tests pass. The related Python suite has 274
passing tests and two existing failures: the wedding test rig references an unavailable fixture, and a bare
engine test double lacks `room_ids`. The final file-playback/status checks pass (19 tests).

## The request

> ok i can see those edits in the gui but i have some issues that i want fixed before moving on with the rest of the
> lighting editor as i think they are crucial to getting it right. [...] so thing of a brand new song that hasnt been
> loaded and doesnt have a light show. if i load it straight into performance mode [...] it does the thing where it
> analyses and splits the instruments then and there and then gives that info to whatever director is selected (either
> rules, ai director or the local model). however, if before i load it in performance mode i open the file in the song
> tab i am able to pre-prepare the song. if i stop at this step and then load it into performance mode, it wont have to
> do any further analysing or instrument splitting (right now it still says it analyses the song when its loaded with a
> pre-prepared analysis) and it just hands the info off to whichever director is selected. HOWEVER, if the user also
> presses the genrate button in the song tab, that songs analysis and instrumnents get handed over to the ai then and
> there to generate its light show. AT THIS POINT if the song is loaded into the performance mode, NO FURTHER
> PROCESSING SHOULD TAKE PLACE. [...] if the user generates that show and then goes in and edits it in the song editor,
> and saves it. that saved version should write over the original director only show.
>
> 1. timecode shows. [...] for every song, it actually has two show files associated with it. one is the regular show and
> the other is a timecode show. if when performing with a pre-programmed show and the timecode show option is clicked,
> the program generated a timecode show how it does right now and it then saves that timecode show to a seperatr file to
> the regular show, STILL LINKED WITH THE SAME TAG, but marked as timecode, therefore the user can easily switch between
> the two shows by using that checkbox. SOMETHING TO ADD is an option when the user is pre-generating a lightshow in the
> song editor that allows the user to pre-program a timecode show. this will also require another two icons along with
> the analysis and then instrument ones on the song list page. they are of the regular show and the timecode show, where
> they get highlighted green if there is a valid showfile for that catagory that has the same tag as the song. WHEN
> EDITING THE ANALYSIS by adding sections/moving boundaries, BOTH of the shows get edited AT THE SAME TIME. (if timecode
> shows dont rely on the sections and do something else then the show just gets fully generated again if either the user
> clicks the generate show button again, or during live if the timecode option is ticked.)
>
> 2. Show arc, [...] obviously pre-programming the whole thing beforehand would not allow for this feature, but i thought
> that the show arc can be off by default and if you turn it on and you play a show which has pre-programmed lighting,
> the director uses it as a sort of reference of what the song should look like, and then takes it up or down a couple
> notches depending on the arc. (it doesnt change the actual song sections that we added earlier but it only changes the
> actual lighting directions)
>
> 3. the new experemental Astra GPT-6.3 director. [...] just ignore this whole feature.
>
> do you think you can maybe make a seperate smaller checklist with those points and tasks in it and work through that
> before going back to the lighting editor development? if possible can you make a branch off of this branch [...].
