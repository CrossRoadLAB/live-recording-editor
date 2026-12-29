# Live Recording Editor

*[Versione italiana](README.it.md)*

Version 1.9.0 · open source software (MIT license) · © 2026 CrossRoad LAB

Record, edit, mix and master multitrack live concert recordings. Record straight from a digital
mixer or audio interface, cut and align the tracks, mix them with a template built for live bands
(panning, levels, EQ and compressors for drums, bass, guitars, keys and vocals) and master the
result for streaming, download, CD or vinyl.

![Mixer](docs/screenshots/mixer.png)

The interface is available in Italian, English, Spanish, French, German, Portuguese, Russian,
Chinese and Japanese.

## Getting started

**Install** (from the [Releases](../../releases) page)
- **Windows:** `Live-Recording-Editor-<version>-Windows-Setup.exe` installs the app in Program Files,
  with Start menu entry, optional desktop icon, `.lrep` files opening with a double-click and an
  uninstaller. `…-Windows-Portable.exe` is the same app as a single file that runs without installing.
- **Mac:** `…-Mac-AppleSilicon.pkg` (M1/M2/M3/M4) or `…-Mac-Intel.pkg` installs the app in
  Applications. The `.dmg` contains the same app to drag to Applications by hand. The app is not
  signed by Apple: if macOS blocks it, System Settings > Privacy & Security > Open Anyway.

**Updates:** a few seconds after starting, the app checks GitHub for a newer version (one request to
the public GitHub API, nothing is sent; it can be turned off in Preferences, and CHECK FOR UPDATES, in Preferences
and in the FILE menu, checks right away). If there is one, it shows what is new and with UPDATE NOW downloads it:
the Windows installer and the Mac `.pkg` close the app, update it in place and keep settings and
recordings. The portable version downloads the new `.exe` to the Downloads folder.

**Run from source**
- **Windows:** double-click `run.bat`. The first time it creates the `.venv` environment and installs
  the dependencies (Python 3.10 or newer, from python.org).
- **macOS / Linux:** `./run.sh`
- By hand: `pip install -r requirements.txt`, then `python main.py [audio files...]`

**Build it yourself**
- **Windows (.exe):** `build_exe.bat` creates a single file, `dist\Live Recording Editor.exe`.
  `build_exe_folder.bat` creates the folder version instead, which starts faster.
- **Windows installer:** `build_installer.bat` builds the folder version and packs it into
  `dist\Live-Recording-Editor-<version>-Windows-Setup.exe` with [Inno Setup 6.3+](https://jrsoftware.org/isdl.php)
  (free; the script is `installer\windows.iss`).
- **Mac (.app + .dmg):** on the Mac, double-click `build_mac_app.command` (or run
  `bash build_mac_app.command` in Terminal). Requires Python 3.10 or newer (python.org or
  `brew install python@3.12`). It creates `dist/Live Recording Editor.app` and a `.dmg` to distribute,
  for the architecture of the Mac you build on (Apple Silicon or Intel), plus a `.pkg` installer. The app asks for microphone
  permission on the first recording and opens `.lrep` projects with a double-click in the Finder.
  Since it is not signed by Apple, on another Mac the first launch needs right-click > Open.

## Workflow

1. **FILE > Add tracks** (Ctrl+I), or drop files on the window: WAV, FLAC, AIFF, OGG, MP3.
   Each file becomes a track. The instrument tag is recognized from the file name
   (kick, snare, oh l/r, tom, floor, bass, gtr, keys, vox, choir… also in Italian)
   and can be changed from the strip menu.
2. **1 ANALYZE**: for each track it measures peak, robust peak, RMS, loudness (LUFS,
   BS.1770), loudness range (LRA), crest factor, noise floor, clipping and DC offset.
   It flags where a compressor is needed: the orange **COMP!** badge means recommended.
   - Lead and backing vocals: always, as the template says.
   - Bass, guitars, keys and drums: when the dynamics (LRA) exceed the group threshold,
     or when the peaks are very high compared to the average.
   - Overheads: only with very wide dynamics, and very lightly (they are the room sound).
3. **2 NORMALIZE**: brings every track to the same peak (0 dBFS by default). "Robust peak" mode
   ignores isolated hits (a bumped microphone, clicks) that are common in live recordings.
4. **3 AUTO MIX**: applies the template:
   - faders in the middle of the meter range;
   - pan (guitars in HARD 100/100 or CLUB 80/100 mode);
   - basic EQ;
   - stereo keys narrowed to 50%;
   - compressors where needed, with threshold, ratio, attack, release and makeup taken from the analysis;
   - master set so that the mix peaks at -4.5 dBFS (the template asks for -6 to -3).

   **Compressor per instrument.** Ratio, attack and release start from the middle of each instrument's
   range (rock/punk/live starting points); the threshold is computed on your recording so that the loud
   parts get the target gain reduction:

   | Instrument | Ratio | Attack | Release | Target reduction |
   |---|---|---|---|---|
   | Kick | 4–6:1 | 15–30 ms | 50–100 ms | 3–6 dB |
   | Snare | 4–6:1 | 10–20 ms | 50–120 ms | 3–6 dB |
   | Overheads | 2–3:1 | 10–20 ms | 100–200 ms | 1–3 dB |
   | Tom / Floor tom | 3–4:1 | 15–25 ms | 100–150 ms | 2–4 dB |
   | Bass | 4–8:1 | 10–20 ms | 80–150 ms | 4–8 dB |
   | Distorted guitars | 2–3:1 | 15–30 ms | 100–150 ms | 1–3 dB (or none) |
   | Keys (stereo) | 2–3:1 | 10–20 ms | 150–250 ms | 2–4 dB |
   | Lead vocal | 4–6:1 | 5–10 ms | 50–100 ms | 4–8 dB |
   | Backing vocals | 5–8:1 | 3–8 ms | 50–100 ms | 5–8 dB |

   These values are prepared on every track, even where the compressor stays off: turning COMP on by
   hand gives the right settings for that instrument. The compressor panel shows the guide's ranges.
   EQ comes before the compressor: the compressor listens to the signal after the template high-pass
   filter, so rumble does not make it work for nothing.

   If you skip steps 1 and 2, AUTO MIX runs them itself.
5. Fine-tune by hand. Each strip has volume fader, pan, mute, solo and polarity (Ø). Select a strip to see,
   in the bottom panel:
   - the 10-band graphic EQ (±12 dB, 0.5 dB steps) with its response curve;
   - the compressor, with live gain reduction;
   - manual normalization, stereo width and drive.
6. **EXPORT**:
   - formats: WAV 16/24 bit, FLAC 16/24 bit, MP3 128/256/320 kbps;
   - content: single mixed track, individual processed tracks, or both.
     The individual tracks include pan and master, so summed together they give back the mix.

## Recording (REC button or F4)

![Recording](docs/screenshots/rec.png)

Record the concert straight from the digital mixer or audio interface, one track per input.

- **Detection**: when the screen opens, all input devices are listed, grouped by driver
  (ASIO, WASAPI, MME on Windows; Core Audio on Mac). Known mixers and interfaces
  (Soundcraft, Behringer X32/XR, Midas, Allen & Heath, Yamaha, PreSonus, Focusrite, MOTU, RME,
  Zoom, Tascam...) are marked with ★ and picked first. If you plug the mixer in later, press
  **DETECT DEVICES**.
- **ASIO** (Windows): enabled automatically when a mixer or audio interface ASIO driver is installed
  (PREFERENCES > AUDIO: mixer drivers only / all / off). Use the
  manufacturer's ASIO driver when there is one (e.g. the Soundcraft driver for the Signature MTK
  and Ui24R): it is the only way to get every channel. **ASIO4ALL** is only for interfaces without
  their own ASIO driver; with WASAPI/MME you often see just 2 channels. Generic ASIO drivers
  (ASIO4ALL, Realtek ASIO...) take exclusive control of the PC sound card, silencing Windows audio while
  open, so they are never picked automatically and only open when you press REC. WDM-KS is not listed
  for the same reason.
- **Mac**: most USB mixers (X32, Qu/SQ/CQ, Signature, Ui24R...) need no driver and show up as
  Core Audio devices.
- **Inputs**: each channel has an arm checkbox, name, instrument (the same tag used by the mixer,
  with the template's pan and settings) and a meter with peak and CLIP. Every input is recorded as
  its own mono file: a keyboard with two outputs (L/R) becomes two tracks.
- **Soundcraft Ui24R**: USB channels 1-10 are the mixer's Main L/R and Aux 1-8 (processed mixes, a few
  ms late), the inputs 1-22 are on USB 11-32. The rows are named MAIN L, MAIN R, AUX 1-8, IN 01-22,
  ARM ALL arms only the inputs, and REC warns before recording a mix together with the microphones. Names and choices are remembered for each device.
- **DECLIP** repairs the recorded tracks that clipped: it rebuilds the clipped peaks (in a copy, see
  *Declip* below) and turns off the CLIP lights and the red marks on the waveform. It works whether or
  not the tracks are loaded in the project; if you continue the recording with REC, it goes on in the
  repaired files. While recording it only turns off the lights.
- **DELETE TRACK**: click the IN number (or the waveform) of a recorded channel to select it, then press
  DELETE TRACK. After a confirmation the recorded file goes to the Recycle Bin (Trash on Mac), its
  waveform disappears and its progress and level go back to zero (the meter comes back if you arm the input again), the track is removed from the project and the input is disarmed, so REC can still continue the recording with the
  other tracks.
- **Waveform**: while recording, each input draws its own waveform as it builds up
  (dB scale, so quiet channels are visible too; yellow above -6 dBFS, red where it clips).
  The view starts at 1 minute and doubles when it fills up, so the whole concert is always visible.
  Unarmed channels are grey. After STOP it stays visible until the next recording.
- **Quality**: 44.1 / 48 / 88.2 / 96 kHz (only those the device supports), 16 / 24 bit / 32 bit float,
  WAV (recommended) or FLAC.
- **Destination**: folder + session name (date and time filled in automatically). Files are named
  `01 Kick.wav`, `02 Snare.wav`... and are never overwritten. Free space and remaining recording
  time are shown.
- **Safety**: disk writing runs in a separate thread with a large buffer, and the files are saved
  every few seconds: after a power cut you lose at most a few seconds. Audio dropouts are counted.
  If the disk cannot keep up for 2 minutes or a write fails, the recording stops cleanly and the files
  stay valid. Recorded WAV files get a classic header that every audio program opens; files over 4 GB
  automatically become RF64. FILE > REPAIR RECORDED WAVS fixes recordings made with earlier versions. `registrazione.log` in the session folder
  records start, stop, errors and one status line per minute. If the interface ever stops responding for
  20 seconds, `blocchi.log` in the recordings folder records where the program was stuck.
  Recording keeps going if you switch to MIXER/EDITOR; the space bar does nothing on the REC screen.
- **Automatic device log**: every time devices are detected the app updates `dispositivi.txt`
  (and `dispositivi.json`) in the recordings folder: system, PortAudio version, ASIO on/off, and
  for every interface/mixer ever seen its driver, exact name, inputs, supported sample rates, when
  it was seen and the last error. Handy for support.
- **After STOP** the tracks are loaded into the project (if a project is already open you can
  choose new project / add / don't load) and the `.lrep` project is saved in the session folder. The
  REC screen stays open, ready to continue; the tracks are in MIXER and EDITOR.
- **STOP and REC again** continues the same recording from where it stopped: same files, time and
  waveform carry on, and the tracks already in the project get longer. **NEW SESSION** starts again from
  zero with new files. If you change the armed inputs, the quality or the device, REC starts a new
  recording (continuing is possible with WAV; FLAC files cannot be reopened to add audio).

## Editor (EDITOR button or F2)

![Editor](docs/screenshots/editor.png)

Tracks are stacked on the same timeline, as in Audacity. Editing is **non-destructive**: the
original files are never touched. Mixer, mastering (with UPDATE MIX) and export use the edited
audio right away.

**Tools**

| Command | What it does |
|---|---|
| Drag over the tracks | Selects a range; drag vertically to include more tracks |
| Shift+click | Extends the selection |
| Double-click the waveform | Selects the whole track or clip |
| Click the ruler | Moves the playhead |
| **DELETE** (Del) | Removes the selection and closes the gap |
| **SILENCE** (Ctrl+L) | Replaces the selection with silence |
| **TRIM** (Ctrl+T) | Keeps only the selection, without losing sync |
| **SPLIT** (Ctrl+B) | Splits the tracks at the cursor, or at the selection edges, into separate clips |
| **MOVE** | Drags a track in time; if it is split, moves only the clip under the mouse, within the empty space, without covering other audio |
| **AUTO ALIGN** | Aligns the other tracks to the selected one, see below |
| **PHASE ALIGN** | Puts microphones on the same source in phase (delay + polarity), see below |
| **DECLIP** | Rebuilds the peaks cut off by clipping, in the selected tracks or in all of them, see below |
| **UNDO / REDO** (Ctrl+Z / Ctrl+Y) | Up to 100 steps |
| Double-click the name | Renames the track, in the mixer too |

**ON ALL TRACKS** is on by default: cuts apply to every track so they stay in sync.
Turn it off to edit only the selected tracks.

**AUTO ALIGN** looks for the offset within ±30 seconds with a sample-accurate cross-correlation.
It shows delay and confidence for each track. Only offsets above 20 ms are preselected, i.e.
recorders started at different times. Below that it is usually the acoustic delay between
microphones, which is part of the sound.

**DECLIP** repairs digital clipping: when an input overloads, the converter flattens the peaks (several
samples in a row at the maximum value). Each flattened stretch is rebuilt from the healthy samples before
and after it, redrawing the peak that was cut off. Only flat stretches at the top of the track are touched:
a rounded peak of a low note is not mistaken for clipping, and the rest of the audio stays bit-identical.
It is **non-destructive**: the result is written next to the original as `<name> declip.wav`
(32-bit float, so rebuilt peaks above 0 dBFS are kept), the track switches to that file and UNDO
(Ctrl+Z) switches back. Short clipping (up to a few milliseconds) is repaired very well; long, heavy
overload is reduced but cannot be fully recovered. On the REC screen the same button repairs the
tracks of the last recording that clipped.

**PHASE ALIGN** handles exactly those small delays. Two microphones on the same source at different
distances arrive a few milliseconds apart (34 cm = 1 ms), sometimes with opposite polarity (snare
bottom, kick in/out): summed, they cancel some frequencies and the sound gets thin. For each track it
looks, within ±20 ms of the reference, for the shift and polarity that sum best, and shows the
correlation before and after. The reference is the overheads (or the selected track); kick, snare and
toms are preselected against the overheads, and bass DI against bass amp. The time difference between
left and right overheads is the stereo image, so it is left alone. Everything can be undone.
Polarity can also be flipped by hand with the **Ø** button on the mixer strip or the track header.

<img src="docs/screenshots/phase.png" width="620" alt="Phase align">

**Zoom and scrolling**
- Ctrl+wheel or the − and + keys to zoom; Ctrl+1 / Ctrl+3 to zoom in and out;
- SEL (Ctrl+E) zooms to the selection, ALL (Ctrl+F) shows the whole project;
- Shift+wheel scrolls horizontally;
- ↕− and ↕+ change the lane height;
- at maximum zoom you see the individual samples.

Cuts, moves and names are saved in the `.lrep` project.

**Open projects with a double-click:** on Windows the program associates `.lrep` files with itself
on first launch, only for your user and without administrator rights. From then on projects show the
program icon and open with a double-click. If you move the exe, the association is updated on the
next launch. On Mac the association is part of the app.

## Mastering (MASTER button or F3)

![Mastering](docs/screenshots/master.png)

The **MASTER** button, next to MIXER and EDITOR, opens the mastering screen in the same window.
The first time it renders the stereo mix with the current settings; UPDATE MIX renders it again
after changes. The screen is laid out left to right like the mastering chain:

1. **Cleanup and stereo.** 25–30 Hz high-pass, mono bass (high-pass on the Side, 100–120 Hz),
   stereo width, correlation meter.
2. **Graphic EQ.** 10 bands ±6 dB in 0.25 dB steps, with response curve and live spectrum.
   **AUTO EQ** corrects towards a "full band" curve, or towards the track loaded with
   **REFERENCE**, by at most ±2 dB. Beyond ±3 dB a band turns orange: that is when it is better
   to go back to the mix.
3. **Glue and saturation.** 2:1 bus compressor, 25 ms attack, 80 ms release, 90 Hz sidechain HPF,
   gain reduction meter; tape saturation; soft clip before the limiter.
4. **Limiter and loudness.**
   - genre presets (see below), which also set the LUFS target;
   - ceiling in dBTP;
   - automatic gain towards the target;
   - momentary, short-term, integrated, true peak and LRA meters;
   - preview of how much each platform will turn the track down.

**Genre presets:** Rock, Metal/Hardcore, Punk/Garage, Pop, Indie/Alternative, Hip-hop/Trap,
Electronic/EDM, Reggae/Ska, Jazz/Blues, Acoustic/Folk, Classical, Natural live.
Each preset sets:
- the LUFS target;
- the glue compressor (ratio, attack, release and target reduction);
- saturation, soft clip, stereo width and mono bass;
- the curve used by AUTO EQ.

Compressor threshold and EQ are computed on your mix. The values are starting points.

**AUTO MASTER** sets the whole chain from the chosen preset and reaches the LUFS target. **A/B**
compares mix and master at the same perceived loudness.

**EXPORT MASTER** produces:

| Destination | Format |
|---|---|
| Streaming | WAV 24 bit, -1 dBTP |
| Download | WAV 24 bit + 16 bit with dither |
| CD | 16 bit / 44.1 kHz with dither, -0.3 dBTP |
| Vinyl | -12 LUFS, mono bass below 150 Hz |
| MP3 | 320 kbps |

Options: 150 ms of leading silence, fade in and fade out.

Every file is checked: if the true peak goes over the limit it is rendered again with more
headroom. At the end there is a quality report with LUFS, true peak and leading silence.

## More

**Playback:** Space = play/pause, Home = stop. Click the waveform to move. Fader, pan, EQ and
compressor changes are heard immediately.

**Channel order and removal:** the ◀ ▶ buttons under the name move the channel; or drag it by the
name or the ⠿ handle. The ✕ button removes the track after confirmation. The order also applies to
exported individual tracks and is saved in the project.

**Double-click** faders, pan and EQ bands to reset them to 0.

**BI-AMP** (on the bass strip): creates the template's "fake bi-amping", a copy of the bass with a
300 Hz HPF and overdrive, mixed lower.

**FILE menu:**

| Item | Shortcut |
|---|---|
| Add tracks | Ctrl+I |
| New project | Ctrl+N |
| Open project | Ctrl+O |
| Recent projects | the last 10 |
| Save | Ctrl+S |
| Save as | Ctrl+Shift+S |
| Preferences | Ctrl+, |
| Quit | Ctrl+Q |

<img src="docs/screenshots/preferences.png" width="480" alt="Preferences">

**Preferences:** open in the middle of the window and block the other screens until closed.
- **Language:** the 9 languages above. On first launch the program uses the system language, if
  available. Pick a language and press SAVE: it changes right away, without restarting. Project,
  playback and undo history are kept.
- **Audio** (Windows): turn the ASIO drivers on or off.
- **About:** version, MIT license (open source), © CrossRoad LAB, third-party components.

**Projects:** projects are `.lrep` files (JSON) containing the track paths and all the settings;
the original audio files are never modified.

## Signal chain (per track)

normalization → drive → compressor → template EQ (HPF + bells) → 10-band graphic EQ → fader → pan/width → sum → master

## Performance

- **Import:** reading, waveform and analysis happen in a single pass over the file, several tracks
  in parallel, so ANALYZE is instant.
- **Processing:** tracks and master are processed in parallel on all cores. Compressors and
  limiters are computed without Python loops, and EQ bands at 0 dB are skipped.
- **Mastering:**
  - the mix is rendered, analyzed and drawn in a single pass;
  - export destinations are computed in parallel;
  - the limiter already handles the true peak, so one render per file is usually enough.

## Notes

- Tracks are streamed from disk, so even concerts of 2 hours or more stay light on memory.
- If a file has a different sample rate from the first track loaded, it is resampled once into a
  temporary cache folder.
- MP3 export uses `lameenc`; if it is missing, it uses `ffmpeg` when installed.
- Playback and recording use `sounddevice` (PortAudio).

## Project structure

```
main.py              startup
lre/templates.py     mixing template: tags, pan, levels, EQ, compressor rules
lre/dsp.py           biquads, pan, compressor, overdrive, K-weighting, dither
lre/analyzer.py      analysis and compressor recommendation
lre/engine.py        mix engine, auto mix, real-time playback
lre/exporter.py      WAV / FLAC / MP3 export
lre/mastering.py     mastering chain, loudness, auto master, per-destination export
lre/master_player.py real-time master playback
lre/track.py         track model, cache, project save
lre/edl.py           non-destructive editing (segment list per track)
lre/align.py         automatic alignment
lre/phase.py         phase alignment (delay + polarity)
lre/declip.py        declip (rebuilds clipped peaks)
lre/recorder.py      audio interface/mixer detection, multitrack recording, device log
lre/i18n.py          translations
lre/ui/              interface (PySide6): main window, editor, REC, mastering, preferences
lre/locales/         translations (generated from tools/)
tools/               translation sources and build_tr.py (see tools/README.md)
assets/              icon
.github/workflows/   automatic exe and dmg builds on GitHub
run.bat / run.sh     run from source
build_exe.bat        Windows single-file exe
build_exe_folder.bat Windows folder build
build_mac_app.command Mac .app + .dmg
```

## Releasing a version (GitHub)

1. Update `__version__` in `lre/__init__.py` (the workflow stops with an error if it does not match the tag) and add a `## <version>` section to `CHANGELOG.md` and
   `CHANGELOG.it.md`: it becomes the text of the GitHub Release (English, with the Italian version
   in a collapsible block), followed by the install notes and the license note.
2. `git commit -am "Version 1.9.0"`, then `git tag v1.9.0 && git push origin main v1.9.0`
3. GitHub Actions builds the Windows installer (`…-Windows-Setup.exe`) and portable exe
   (`…-Windows-Portable.exe`) and the Mac `.pkg` and `.dmg` files (Apple Silicon and Intel) and
   attaches them to the Release. Apps already installed find the new version by themselves. You can also start it by hand from
   **Actions > Build and release > Run workflow** (nothing is published: the files stay in the
   run's Artifacts).

If you make the first commit from Windows, mark the Mac script as executable:
`git update-index --chmod=+x build_mac_app.command run.sh`

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Translations

See [tools/README.md](tools/README.md) to fix a translation or add a language.

## License

The source code is released under the **MIT** license — see [LICENSE](LICENSE).

The **Windows executables** also contain the Steinberg ASIO SDK (needed to record every channel of
USB mixers), which is used under the **GNU GPL v3**: as a whole, the Windows `.exe` is distributed
under GPLv3 ([LICENSE-GPL-3.0.txt](LICENSE-GPL-3.0.txt)). The Mac builds and the source code are MIT only.
ASIO is a trademark and software of Steinberg Media Technologies GmbH.
