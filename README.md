<div align="center">

<img src="docs/logo/amadeus-dmx-256.png" alt="Amadeus DMX" width="128">

# Amadeus DMX

**English** · [Español](README.es.md)

### Your AI lighting director, the whole night long.

## THIS IS AN EXPEREMENTAL BRANCH USED FOR TESTING NEW FEATURES AND GENERAL SHENENIGANS IT MIGHT NOT WORK

Amadeus DMX listens to the music you play and runs your lights like a lighting designer would:
from a gentle warm-up to the final party bangers, beat-exact, phrase by phrase.

[![Download for Mac](https://img.shields.io/badge/Download_for_Mac-Apple_Silicon-7c5cff?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/mathijs-b2m/AmadeusDMX/releases/latest)
&nbsp;
[![Download for Windows](https://img.shields.io/badge/Download_for_Windows-x64-0078d4?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/mathijs-b2m/AmadeusDMX/releases/latest)
&nbsp;
[![Setup guide](https://img.shields.io/badge/Setup_guide-step_by_step-2ea44f?style=for-the-badge&logo=bookstack&logoColor=white)](docs/mac-setup.md)

![macOS 26](https://img.shields.io/badge/macOS-26%2B-555?style=flat-square)
![Windows 10 22H2 · 11](https://img.shields.io/badge/Windows-10_22H2_·_11-555?style=flat-square)
![Free, source available](https://img.shields.io/badge/free,_source_available-PolyForm_Shield-2ea44f?style=flat-square)
![Art-Net · sACN · USB DMX](https://img.shields.io/badge/Art--Net_·_sACN_·_USB_DMX-555?style=flat-square)
![Status: beta](https://img.shields.io/badge/status-beta-orange?style=flat-square)

<br><br>

<img src="docs/screenshots/show-drop.png" alt="Amadeus DMX on the drop, seen from the side of the stage: 60 moving heads fire over the crowd, the lasers fan out and the LED wall reads DROP!, with the AI director's choices for this phrase on the right" width="100%">

<sub>The drop, live in the app: 60 moving heads, 10 lasers and an LED wall that counted it in. On the right, what the AI director chose for this phrase.</sub>

<br><br>

<a href="https://www.youtube.com/watch?v=g1pZq18wwTw"><img src="https://img.youtube.com/vi/g1pZq18wwTw/maxresdefault.jpg" alt="Watch Amadeus DMX run a real rig on YouTube" width="100%"></a>

[![Watch Amadeus DMX run a real rig on YouTube](https://img.shields.io/badge/Watch_on_YouTube-first_video-ff0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/watch?v=g1pZq18wwTw)

</div>

---

> [!IMPORTANT]
> ### 🎛️ Beta testers wanted
>
> **We need enthusiasts with real rigs to test our software and give feedback.** The 3D stage shows what
> Amadeus DMX *thinks* your lights do. Only real fixtures, real venues and real crowds show what they *actually* do.
>
> **You're the right tester if you have:**
> - **real DMX lights**: moving heads, pars, bars, strobes, lasers, smoke… any brand, any size of rig;
> - **a way to send DMX**: an Art-Net or sACN node, or a USB DMX interface;
> - **a Mac with Apple Silicon or a Windows PC** (Windows testers are especially welcome: it's brand new);
> - ideally **VirtualDJ, djay Pro or Mixxx**, and gigs or rehearsals to try it at: club nights, weddings,
>   parties, Latin nights, bands.
>
> **What we ask:** set up your rig in the app, run a show (a rehearsal in your living room counts), and tell us
> what you saw. Which fixtures worked straight away and which didn't, whether the lights hit the beat, whether
> the night felt right, and what confused you along the way. A short phone video says more than a page of text.
>
> **[Send a beta report →](https://github.com/mathijs-b2m/AmadeusDMX/issues/new?template=beta-report.yml)**
> &nbsp;·&nbsp; [How feedback works](#beta-testing-and-feedback)

---

> **A note from the maker**
>
> I created Amadeus DMX because it's the software I always missed in my career as a mobile DJ. There is
> nothing like it on the (free) market: a fully AI-powered lighting director that assists you the entire
> evening of a gig. From the easy build-up to the final party bangers, the show evolves with the night and
> the music.
>
> Setting up your rigs and fixtures has never been this easy. And afterwards? Press play!
>
> Oh, and: integrations for **djay Pro**, **VirtualDJ** and **Mixxx**, and even **Spotify** as a music source.
> For the power users: run Amadeus DMX on a separate lighting laptop. And now on **Mac and Windows**.
>
> — Mathijs

---

## New in 1.10

The biggest release yet. Highlights:

- 🎧 **djay Pro 6 support.** The live show follows **djay Pro 6** on the Mac just as it did djay Pro 5: which
  deck plays, where in the track, how fast, with its new per-deck *Time* clock read whether it shows elapsed or
  remaining time. djay Pro 5 keeps working.
- 🎼 **Timecode shows replace the Lightshow.** A show written ahead of time for one song on your set and rig,
  every part you can hear (kick, snare, bass, the riff, the voice) with lights of its own, saved so it plays
  the same to the frame every time. The washes fade with the song, the full-band hits hit the whole rig, and a
  violin or a voice plays as slow swells. Switch it on for a track, or in a live show for every track on the
  DJ software's decks: the app shows it being written step by step, and that it's saved for next time.
- 📺 **LED Wall Output over HDMI.** Put the LED wall's picture on any display, up to 4K, on Mac and Windows.
  The wall strobes with the lights (through a VJ's overlay layer too) and has new scenes: lines and ridges for
  techno, wolves, claws and spikes for the hard styles.
  Choose **Start › Start LED Wall Only** to follow the selected DJ software without sending DMX. Configure the
  display in **LED Wall Output**. This mode skips instrument separation and the 3D stage, but still analyses
  tracks and uses the selected director. Instrument-specific details require previously cached separation;
  flashes following the lights are unavailable. The equivalent command is `amadeus live --wall-only`.
  The wall rotates through music-reactive scenes during a song, including kaleidoscopes, particles, rain, rings,
  waves, orbits, spirals, spokes, diamonds, checker, bubbles, lattice, lightning and prism.
  The music's style and the director's scene are preferences; during energetic sections the wall also gives
  less recently shown scenes from outside those groups a turn. Explicit off decisions remain off.
  Choose a scene from the wall controls; by default it returns to **Director's Choice** at the next phrase. Uncheck **Return to
  director at next phrase** to keep the manual scene. In energetic sections the beat overlay rises gently and fades
  out over the beat. On Windows, the down-arrow button at the right of the toolbar hides the main window in the
  notification area without stopping the show or wall output; click the tray icon to restore it.
  VirtualDJ pads can also select scenes using OS2L; see [VirtualDJ LED wall pads](#virtualdj-led-wall-pads).
- ⚡ **Strobes like an operator.** Lights strobe on their own strobe channel in short stretches, a build-up
  climbs from 1/4 to 1/32, and the base layer keeps the kick going underneath. The flash limit is now yours to
  set (Settings › General, or per set) for venues that need it.
- 🎶 **More music heard right:** dubstep by its sound (the main heads play the growl), half-time tracks at half
  the tempo, tempo ramps that speed up or slow down off the grid, a big-room kick no longer mistaken for a
  breakdown, and bands no longer played at two thirds of their tempo.
- 💡 **New ways to play the rig:** the *bed*, moving heads swept like lasers in one sheet of beams over the
  crowd; a row of moving bars playing as one with tilt figures and the kick as a line of light; waves and
  twisters stepping head by head along each row; RGBW white emitters playing the white looks.
- 🌙 **Start the night when you're ready.** In Headliner the show arc stands by until you press **Start
  Night**, and the night card's stage and intensity are right there without opening it.
- 🛠️ **For the crew:** a spare fixture can *play as* the model it stands in for, beams stop on the DJ booth
  instead of shining through it, calibrating one head no longer overwrites its differently calibrated
  siblings, the ENTTEC Open DMX USB plays (through FTDI's own driver on Windows), and **Trace DMX** shows every
  value that goes out, with its time, fixture and channel.

---

## VirtualDJ LED wall pads

1. In the Show page's LED wall controls, enable **VirtualDJ OS2L control**. It is off by default; the status
   shows whether it is waiting, connected or reporting an error. Allow local-network access or the firewall prompt
   if needed. VirtualDJ and Amadeus must be on the same local network (or the same computer).
2. In VirtualDJ, open the **DMX** pad page and its Pad Editor. Set a pad's action to, for example,
   `os2l_button "Amadeus Spiral"`. Use `Amadeus ` followed by any scene name from the LED wall menu.
   Names are case-insensitive. `os2l_button "Amadeus Off"` turns the wall off;
   `os2l_button "Amadeus Auto"` immediately returns control to the director.
3. By default a manually triggered scene returns to the director at the next phrase. Uncheck **Return to director
   at next phrase** to keep it. Pad releases, OS2L beat and command messages do not change the scene.

OS2L has no authentication: **anyone who can reach the listener can trigger these scenes while it is enabled**.
Disable it on untrusted networks.

### Using the standalone OS2L splitter

The Windows `OS2LSplitter.exe` provides a tray interface; it does not require Python to be installed. Enter
the two receivers' listening addresses as `host:port` (one output may be blank), and press **Start / Apply**.
Automatic source detection is checked by default: the splitter advertises itself for VirtualDJ to find and
listens on all IPv4 interfaces at port `50555`. Set VirtualDJ's `os2l` to `auto` and clear `os2lDirectIp`.
The activity log reports receiver connections, sender connections, missed messages and errors. A connected
sender is not authenticated as VirtualDJ.

For manual source mode, uncheck automatic detection and enter the **splitter computer's local listening
address** and port, e.g. `127.0.0.1:50555` when VirtualDJ runs on the same computer. Set VirtualDJ's
`os2lDirectIp` to that address. For separate computers, use the splitter computer's local-network IP;
`127.0.0.1` always refers to the computer running the program.

Closing the window hides it while forwarding continues. Use **Open** on the tray icon to restore the window,
or **Exit** to stop forwarding and close the app. Settings are saved in
`%LOCALAPPDATA%\OS2L Splitter\settings.json`; if forwarding was running when you exited, it starts again on
the next launch. Press **Stop** before exiting if you do not want that.

To build the executable on Windows with Python 3.12 or newer:

```powershell
py -3 -m pip install pyinstaller pystray Pillow zeroconf
py -3 -m PyInstaller --onefile --windowed --name OS2LSplitter --icon windows\AmadeusDMX\Assets\AmadeusDMX.ico --distpath windows\build tools\os2l_splitter_gui.py
```

The separate command-line [OS2L splitter](tools/os2l_splitter.py) is still available as a single Python file.
Automatic discovery needs the `zeroconf` package; direct-IP mode uses only the standard library.
It accepts one VirtualDJ connection, forwards complete OS2L JSON messages to multiple receivers, and forwards
their feedback back to VirtualDJ. It reconnects disconnected receivers; messages missed while a receiver is
disconnected are reported in the console, not replayed.

For an example with everything on one computer:

1. In Amadeus, enable **VirtualDJ OS2L control**, open **OS2L connection settings**, and check **Use direct
   address instead of automatic discovery**. Set the local listening IP to `127.0.0.1` and port to `10001`,
   then Apply. The status shows when the listener is ready or reports a bind error. Direct mode does not
   advertise Amadeus through OS2L discovery.
2. In VirtualDJ, set `os2l` to `auto` and clear `os2lDirectIp` if previously set. The splitter advertises
   an OS2L service for VirtualDJ to find; it does not scan for VirtualDJ.
3. Configure the other program's OS2L receiver address and port. Install the discovery dependency once, then
   run the splitter from this repository with Python 3.12 or newer:

   ```powershell
   py -3 -m pip install zeroconf
   py -3 tools\os2l_splitter.py --target 127.0.0.1:10001 --target 127.0.0.1:10002
   ```

   Replace `127.0.0.1:10002` with the **actual listening address and port** of the other OS2L receiver; the
   example does not configure SoundSwitch. The splitter prints its advertised service, each target's
   connection state, errors and missed messages. `Sender connected` means a sender connected, but does not
   authenticate it as VirtualDJ. Leave it running while performing; Ctrl+C stops it.
4. Wait for both targets to connect, then test VirtualDJ's beat and pad controls. Configure a pad with
   `os2l_button "Amadeus Spiral"` as described above.

By default, discovery listens on all IPv4 interfaces on port `50555` and advertises local IPv4 addresses.
**Anyone who can reach the splitter can send OS2L messages to both receivers.** Use only a trusted network;
OS2L has no authentication. To advertise on one interface instead, use `--listen LOCAL_IP:50555` with the
splitter computer's non-loopback IPv4 address. Allow the firewall connections.

For direct-IP mode instead, omit the dependency and use `--no-discovery --listen 127.0.0.1:50555`; set
VirtualDJ's `os2lDirectIp` to `127.0.0.1:50555`. On separate computers, use the appropriate computer's
local-network IP instead: loopback always refers to the computer running that particular program.
Automatic discovery requires a usable local IPv4 interface. If VirtualDJ does not find the splitter, check the
firewall and restart VirtualDJ; another advertising OS2L receiver may still be selected instead.

This forwards OS2L JSON traffic only. SoundSwitch's VirtualDJ integration may use additional track information
or connections; its compatibility through this splitter, its receiver address/port, and VirtualDJ's behavior
when other OS2L services are discoverable **have not been verified**.

## Why DJs love it

<table>
<tr>
<td width="50%" valign="top">
<h3>🧠 An AI director for the whole night</h3>
<p>It decides the look for every musical phrase: which lights play, the colours, how the moving heads move. Use OpenAI, a free local model, or the rule-based director that works fully offline.</p>
</td>
<td width="50%" valign="top">
<h3>🌙 A night with a story</h3>
<p>The <b>show arc</b> follows your night from the music: a cosy warm-up while the room fills, building the floor, peaks, breathers, the finale. The big guns stay in the box until the moments that earn them. One hour or ten, club night, wedding, party or Latin night, in whatever order <i>you</i> play it.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>⚡ Exact to the beat</h3>
<p>Every track is analysed ahead of time: beats, bars, phrases, build-ups, drops, snare rolls. The kick leads, the drop lands with a hard cut and a flash, and the moving heads' moves land on the beat, because they come from the music itself, not from a guess.</p>
</td>
<td valign="top">
<h3>🎶 It hears the music, not just the beat</h3>
<p>Every genre gets its own house style: techno in ice and fire, reggaeton's boom-tac, cumbia dancing on the beat and its "and" in all the fiesta's colours, a mirror ball for disco, hardstyle hammering its climaxes and isolating one twister of beams in the break, happy hardcore's rave colours and piano breaks, dubstep's growl on the main heads, rock lit like a drum kit with the guitar's strums, film scores played hit by hit like an orchestra. Pop songs get verses and choruses, not fake EDM drops.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🛠️ Set up in minutes</h3>
<p>A set-up assistant walks you through your fixtures, the venue and where everything hangs. Drag fixtures onto straight or round trusses in the 3D rig editor, or let it hang them for you. About <b>3,000 fixtures from 270 brands</b> are built in, offline, and a maker's GDTF file can be imported. Something unusual? Map its channels by hand with the <b>DMX mapper</b>, trying them on the real light.</p>
</td>
<td valign="top">
<h3>📋 From the app to the truss</h3>
<p>Designed it in the app? Print a <b>hang sheet</b> for the crew: a plot from above, where every fixture goes, its DMX address and labels for the cases. After hanging, the <b>check</b> lights them one by one, and a swapped or turned fixture is put right in the app with one click.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🎧 Plays along with your DJ software</h3>
<p>Follows your mix live in <b>VirtualDJ</b>, <b>djay Pro</b> (5 and 6) and <b>Mixxx</b>: which deck plays, the crossfades, the drops. Switch on <b>Timecode</b> for one song or every track and each gets a show written for it, saved for the next time it plays. Even <b>Spotify</b> tracks in djay Pro and VirtualDJ can light up (opt-in). A track loaded at the last second plays a groove on its tempo until its own show is ready.</p>
</td>
<td valign="top">
<h3>💻 A lighting laptop, if you want one</h3>
<p>Keep your DJ laptop for the music. <b>Amadeus Link</b> on the DJ laptop pairs with the lighting computer through a 4-digit code, and the show follows your mix over the network. Mac and Windows, in any combination.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🎛️ Live knobs</h3>
<p>Take over at any moment: how many lights play, special effects, the LED wall, smoke, movement, colour variety, drop size, flashes, intensity. Give a knob back and the show arc takes over again. Smoke machines are played too, sized to the machine and the room.</p>
</td>
<td valign="top">
<h3>🛡️ Safe by default</h3>
<p>Strobes come in short stretches on the beat grid, never the whole rig, and a flash limit (for example 3 Hz) caps every flash where a venue asks for one. Laser zones, keep-out zones and eye-safety rules keep beams where they belong. While you set up, a brightness limiter caps every light (and tells you it's on).</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>📄 From the venue's paperwork</h3>
<p>Playing a venue with its own house rig? <b>Import from Documents</b> builds the set and the rig from what the venue sends: an MVR scene, patch sheets (CSV, Excel), or the rider's PDFs and light plots, read with AI on your own OpenAI key. The plans lie under the rig in the editor, lined up with two clicks, and the report says what to check.</p>
</td>
<td valign="top">
<h3>🤖 Your own AI assistant</h3>
<p>Let <b>Claude</b> or <b>Codex</b> set up your gear: describe your rig or your venue and it makes the rigs, adds and mounts the fixtures and checks the result, with undo. A fixture no library has? It builds one from the DMX chart in the maker's manual. One switch in Settings › Integrations connects Claude Desktop.</p>
</td>
</tr>
</table>

**See it before you rig it:** a live 3D stage shows every beam, so you can plan and try a show without a
single light connected, and fly through the room for any point of view. When you're ready, the same show goes
out over Art-Net, sACN or a USB DMX interface.

<table>
<tr>
<td width="50%" valign="top">
<img src="docs/screenshots/show-buildup.png" alt="The build-up: warm beams sweep over the crowd while the LED wall counts down 3 to the drop">
<p align="center"><sub>The build-up: the LED wall counts down to the drop</sub></p>
</td>
<td width="50%" valign="top">
<img src="docs/screenshots/show-crowd.png" alt="The drop from the dance floor: rows of moving heads and rainbow lasers overhead, the LED wall behind the DJ">
<p align="center"><sub>The same drop from the dance floor</sub></p>
</td>
</tr>
<tr>
<td colspan="2" valign="top">
<img src="docs/screenshots/rig-editor.png" alt="The rig editor: a concert stage with three trusses and two towers, all 70 fixtures mounted, with the venue settings on the right">
<p align="center"><sub>The rig editor: your venue, with every fixture where it hangs</sub></p>
</td>
</tr>
</table>

## Get started

> [!TIP]
> **Switch everything on.** The **[Mac setup guide](docs/mac-setup.md)** (with screenshots) or the
> **[Windows setup guide](docs/windows-setup.md)** walks you through every step: the AI director's OpenAI key, the instrument analysis models, lighting Spotify tracks, your DJ
> software, your rig and your lights. Fifteen minutes that make the difference.

1. **[Download Amadeus DMX](https://github.com/mathijs-b2m/AmadeusDMX/releases/latest)** from the latest release.
   - **Mac** (Apple Silicon, macOS 26 or later): open the disk image and drag the app to Applications. It's
     signed and notarized by Apple, so it opens like any other app.
   - **Windows** (Windows 10 22H2 or 11, x64): run the installer. Until our Windows certificate is in place,
     SmartScreen may say *Windows protected your PC*: click *More info* › *Run anyway*. You only do this once.
2. **Switch on the extras** in Settings: your OpenAI key for the AI director, the optional packs
   (instrument analysis and streamed tracks) and *Light streamed tracks*. See the
   setup guide for [Mac](docs/mac-setup.md) or [Windows](docs/windows-setup.md).
3. **Follow the set-up assistant:** your fixtures, your venue, done. Or import the venue's documents (Rigs ›
   Import from Documents…). No lights yet? Open one of the examples (a showcase, a 60-head concert stage, the
   Melkweg Max in Amsterdam) and watch the 3D stage.
4. **Press play.** Play a track, or start a live show and DJ as usual.

Using a separate lighting laptop? Put **Amadeus Link** (on the same download page) on the DJ laptop.

Updates install themselves when you allow them, never in the middle of a show.

### System requirements

| | Mac | Windows |
|---|---|---|
| **Minimum** | Apple Silicon (M1 or later), macOS 26, 8 GB memory | x64, 4 cores, Windows 10 22H2 or 11, 8 GB memory, DirectX 10 graphics |
| **Recommended** | M1 Pro / M2 or later, 16 GB memory, wired Ethernet to the DMX node | 6+ cores, 16 GB memory, an NVIDIA GeForce GTX 16 / RTX 20 or newer, wired Ethernet to the DMX node |
| **Big rigs** (50+ heads, lasers, in 3D) | a Pro or Max chip | a recent NVIDIA card |

You'll also need:
- **a way to send DMX**: an Art-Net or sACN node, or a USB DMX interface;
- **any DMX fixtures**: about 3,000 are built in, a maker's GDTF file can be imported, and others can be mapped by hand;
- **optionally**, VirtualDJ, djay Pro or Mixxx, and an OpenAI key for the AI director (or a free local
  model with Ollama).

What each part uses, measured, and the details per system: [system requirements](docs/system-requirements.md).

## Beta testing and feedback

Amadeus DMX is in **beta**: it runs real shows, but every rig is different, and we can only test on the rigs
we have. All feedback goes through **GitHub Issues**, in the open, so other testers can add to a report
instead of writing the same one again. You need a free GitHub account.

1. **Look first.** [Search the open issues](https://github.com/mathijs-b2m/AmadeusDMX/issues): if your fixture,
   DJ software or problem is already there, give it a 👍 and add your own details.
2. **Open an issue** with one of the forms:
   - **[🎛️ Beta report](https://github.com/mathijs-b2m/AmadeusDMX/issues/new?template=beta-report.yml)**:
     you ran a show (or a rehearsal) on a real rig. What you have, what worked, what didn't, how it felt.
   - **[🐞 Bug report](https://github.com/mathijs-b2m/AmadeusDMX/issues/new?template=bug-report.yml)**: something
     is broken: a crash, a fixture doing the wrong thing, lights out of sync.
   - **[💡 Idea](https://github.com/mathijs-b2m/AmadeusDMX/issues/new?template=idea.yml)**: something you'd love
     the software to do.
3. **Attach what helps us see it.** A short phone video of the lights with the music audible is gold. Add the
   app's version (Settings › General), your fixtures and DMX interface, and when it matters the files from your
   data folder: your set and rig (`config/sets/`, `config/rigs/`) and the live show's log (`.cache/live.log`;
   earlier runs, after a restart, are in `.cache/logs/`). The data folder is
   `~/Library/Application Support/Amadeus DMX` on a Mac and `%LOCALAPPDATA%\Amadeus DMX` on Windows. Drag the
   files into the issue.
4. **We reply on the issue**, label it (`fixture`, `sync`, `windows`, `safety`, …) and may ask you to try
   something. Fixes ship in the next release and the app updates itself; when it's fixed, we close the issue
   with the version that has it.

**Anything that could hurt someone** (a strobe faster than it should be, a laser beam where it shouldn't be)
gets the highest priority: start the title with **Safety**. Questions that aren't a bug or an idea are welcome
as an issue too.

---

## For developers

Everything below is for people who want to build Amadeus DMX themselves, look under the hood or contribute.
To use the software, the [installers](https://github.com/mathijs-b2m/AmadeusDMX/releases/latest) are all you need.

### How it works

Tracks are analysed (beats, bars, phrases, drops, build-ups, snare rolls, synth stutters and riffs, the
song's form), a **decision model** designs a layered light show per musical phrase, the **show arc** shapes the
whole night, and a real-time engine drives moving heads, pars, bars, strobes, lasers and smoke at 40 frames a
second, beat-locked.

```
                      ┌─────────────── per track, ahead of time ───────────────┐
 audio (WAV/MP3/M4A) ─► analysis ─────────► director ─────────────► plan per phrase
                        beats, bars,         decision model picks     section + palette +
                        phrases, drops,      section, palette and     look layers
                        rolls, form, riffs   look layers (+ safety nets)
                      └────────────────────────────────────────────────────────┘
 position in the track ─► engine (40 fps) ─► show arc ─────► DMX ─► node / USB ─► fixtures
 (audio clock, VirtualDJ,   kick-led light,    the night's      └► 3D stage (Mac, Windows, browser)
  djay, Mixxx, Amadeus Link) beat-landed moves  stage + knobs
```

**The AI chooses the look; it never triggers individual hits.** Choices are made once per phrase (4–16 bars).
Everything time-critical (the kick, flashes, beat-locked head moves, the drop hit, snare rolls) comes from the
analysis, so it's exact to the beat.

The engine is Python (`amadeus/`). The apps are native front ends that start it and read its feed: Swift and
Metal on the Mac (`mac/`), C#, WinUI 3 and Direct3D 11 on Windows (`windows/`). There is also a browser
visualiser and setup page (`web/`).

### Build from source

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[openai]"         # add ",ml" for instrument separation, ",usb" for USB DMX outside Windows
.venv/bin/amadeus play "track.mp3"           # the 3D visualiser: http://localhost:8080
.venv/bin/amadeus play "track.mp3" --dmx     # … and the real lights
```

- **Mac app:** `cd mac && ./build-app.sh --install` ([mac/README.md](mac/README.md)).
- **Windows app:** `cd windows && ./build.ps1` ([windows/README.md](windows/README.md)).
- **VirtualDJ plugin:** `./vdj/build.sh --install` (Mac) or `vdj\build.ps1` (Windows).

### Documentation

| | |
|---|---|
| [Mac setup guide](docs/mac-setup.md) | Installing and switching on every feature, step by step with screenshots |
| [Windows setup guide](docs/windows-setup.md) | The same on Windows: installing and switching on every feature |
| [System requirements](docs/system-requirements.md) | Minimum and recommended hardware for Mac and Windows, and what each part uses |
| [How it works](docs/how-it-works.md) | The analysis, the director and decision models, genres and house styles, the show arc, the engine |
| [Command line](docs/command-line.md) | Every `amadeus` command, VirtualDJ live mode, the sync test, sets and rigs, the hardware checklist |
| [Architecture](docs/architecture.md) | The code map: which package does what, and which way the dependencies go |
| [Sets and rigs](docs/rig-format.md) | The file formats, trusses, auto-mount, importing a venue's documents, the hang sheet |
| [Your own AI assistant](docs/ai-assistants.md) | Claude Desktop, Claude Code or Codex sets up your sets and rigs and makes missing fixtures (`amadeus mcp`) |
| [Connect your DJ software](docs/dj-setup/README.md) | Step-by-step install guides: VirtualDJ, Mixxx, djay Pro 5 and 6, on macOS and Windows, and which are tested |
| [DJ software](docs/dj-software.md) | Each integration: what it reads, what it needs, what it's tested on |
| [Protocols](docs/protocols.md) | The engine's feed, the VirtualDJ plugin, Amadeus Link |
| [Fixture catalogue](docs/fixture-catalog.md) · [Fixture sources](docs/fixture-sources.md) · [Fixture twin](docs/fixture-twin.md) | QLC+ / OFL / DDF conversion, GDTF import, gobos and zoom, the DMX mapper; which libraries we ship and why; checking head motion against the real fixture |
| [Safety](docs/safety.md) | Flash limits, strobe-free, eye safety, zones and the laser guard |

### Project layout

| Path | What's there |
|---|---|
| `amadeus/` | The engine (Python): `audio/`, `director/`, `engine/`, `show/`, `rig/`, `library/`, `dmx/`, `setup/`, `web/`, `mcp/`, `cli/` |
| `mac/` | The Mac app and Amadeus Link for Mac |
| `windows/` | The Windows app and Amadeus Link for Windows |
| `web/` | Browser UI: 3D visualiser, setup page, mobile rig setup |
| `vdj/` | The AmadeusLink VirtualDJ plugin |
| `mixxx/` | The Mixxx controller mapping |
| `fixtures/` | The fixture library, and every QLC+ / OFL fixture already converted |
| `examples/` | Example sets and rigs; your own go to `config/` (not in git) |
| `tests/` | Golden-master and unit tests |

### Contributing and license

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Amadeus DMX is free to use, gigs
included, under the [PolyForm Shield License 1.0.0](LICENSE): you may use, change and share it, but not offer a
product that competes with it (versions up to 1.12.1 stay MIT); fixture definitions converted from QLC+ are Apache-2.0, from the Open Fixture Library MIT
and from the DMXControl DDF library CC BY-SA 4.0 (a data file of its own), and the optional instrument models
are non-commercial, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Lighting can hurt people: strobes and flashes can trigger seizures, and lasers can blind. The safety
features here are aids, not guarantees; you are responsible for your rig and your audience.
