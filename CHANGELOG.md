# Changelog

*[Versione italiana](CHANGELOG.it.md)*

## 1.9.0

### New
- **Windows installer** (`…-Windows-Setup.exe`): installs the app in Program Files with Start menu
  entry, optional desktop icon, `.lrep` files opening with a double-click and an uninstaller. Running
  the setup of a newer version updates the installed app in place, keeping settings and recordings.
  The single-file version is still there as `…-Windows-Portable.exe`.
- **Mac installer** (`…-Mac-AppleSilicon.pkg` / `…-Mac-Intel.pkg`): installs or updates the app in
  Applications. The `.dmg` is still available.
- **Automatic updates**: a few seconds after starting, the app checks GitHub for a newer version and
  shows what is new. UPDATE NOW downloads it and, with the installer (Windows) or the `.pkg` (Mac),
  closes the app, updates it and reopens it. SKIP THIS VERSION and LATER are there too, the check can
  be turned off in Preferences, and CHECK FOR UPDATES (in Preferences and in the FILE menu) checks right away. It never interrupts a
  recording.
- GitHub Actions builds installer, portable exe, `.pkg` and `.dmg` for every release.

## 1.8.3

### Fixed
- **Recorded WAV files would not open in other audio programs.** To survive recordings over 4 GB the
  files are written as RF64 that turns into WAV, and that left an unusual header: a JUNK chunk before
  "fmt ", the "extensible" format even for mono files, an unneeded "fact" chunk (and a "PAD " chunk
  after resuming). It is allowed by the standard, but many players and programs refuse it. At STOP the
  header is now rewritten in the classic form (fmt first, plain PCM or float); only the first ~100
  bytes change, the audio stays where it is, so it is instant even on files of hours. Files over 4 GB
  stay RF64.
- Recordings interrupted by a crash kept a zero length in the header, so they looked empty: the
  length is now taken from the file itself.

### New
- **FILE > REPAIR RECORDED WAVS**: fixes the header of every WAV in a folder (recordings made with
  earlier versions or interrupted). Tracks opened in a project are also fixed automatically.

## 1.8.2

### Fixed
- **Long recordings (several hours) could freeze the app.** Three causes, all fixed:
  - the live waveform was recalculated from the start of the recording several times per second, so
    after hours on many channels it took more and more CPU away from writing the audio; it is now
    updated incrementally (at 3 hours on 32 channels: from about 14 ms to 0.1 ms per update);
  - audio was written to disk in hundreds of tiny pieces per second (one per ASIO buffer, for every
    file); it is now written in half-second chunks, about 3 times less CPU;
  - if the disk could not keep up, audio waiting to be written kept piling up in memory until the
    computer froze.
- If the disk cannot keep up for 2 minutes, or a write fails (disk full, drive removed), the
  recording now **stops cleanly** with a message: the files recorded up to that point are saved and
  valid.
- WAV files over 4 GB (very long recordings or 32-bit float) no longer break: they automatically
  become RF64 (a WAV for large files); below 4 GB they stay normal WAV files.
- After NEW SESSION the waveform could reuse calculations from the previous session.
- Several sessions in a row with many channels (e.g. 32): after STOP the app loads and analyses the
  tracks just recorded, which with hours of audio takes minutes and uses the disk heavily. If the next
  session started meanwhile, recording and analysis fought over the disk. Now loading and analysis
  pause by themselves while recording and resume at STOP. Tracks recorded while an earlier load is
  still running wait their turn instead of being lost.

### New
- `blocchi.log` in the recordings folder: if the interface stops responding for 20 seconds, the app
  writes where each part of the program was at that moment, plus the last recording events. It does not
  change how the app works; it is there to find the cause of a freeze.
- `registrazione.log` in the session folder: start, stop, errors and one status line per minute
  (time, audio waiting to be written, dropouts, memory used), to find the cause if something goes wrong.

### Changed
- REC with a **Soundcraft Ui24R**: the 32 USB channels are not all inputs. Channels 1-10 carry the
  mixer's Main L/R and Aux 1-8 (mixes already processed by the DSP, a few ms late), the inputs 1-22
  are on channels 11-32. The rows are now named **MAIN L, MAIN R, AUX 1-8, IN 01-22** (also in the
  file names), Main/Aux are shown in italics, ARM ALL arms only the inputs, and REC warns if Main or
  Aux are armed together with the inputs (recording them with the microphones makes the mix sound
  out of phase).
- REC: removed the **ST** box that joined two inputs into one stereo file. Every input is now always
  recorded as its own mono file: a keyboard with two outputs (L/R) becomes two separate tracks, to pan
  left and right in the mixer.

## 1.8.1

### New
- **Recording continues after STOP**: pressing REC again carries on the same recording from where it
  stopped (same files, time and waveform go on) and the tracks already in the project get longer.
  **NEW SESSION** starts again from zero with new files. Works with WAV; with FLAC, or after changing
  inputs, quality or device, REC starts a new recording and the screen says so.
- **DECLIP** (editor and REC screen): rebuilds the peaks cut off by digital clipping. Only flat
  stretches at the top of the track are touched; the rest of the audio stays identical. Non-destructive:
  writes `<name> declip.wav` next to the original, and UNDO goes back to it.
- On the REC screen **DECLIP replaces RESET CLIP**: one button repairs the recorded tracks that clipped
  (loaded in the project or not) and turns off the CLIP lights and red marks; while recording it only
  turns off the lights. Continuing the recording after a repair goes on in the repaired files.
- After STOP the app **stays on the REC screen** instead of jumping to the mixer.
- **DELETE TRACK** on the REC screen: select a recorded channel (click its IN number or waveform) and
  delete its file. After a confirmation the file goes to the Recycle Bin/Trash, its waveform disappears,
  its progress and level go back to zero, the track is removed from the project and the input is disarmed,
  so the recording can still continue with the other tracks.
- Release notes are now taken from this changelog.

### Fixed
- The CLIP lights, peak readings and red marks are now really turned off, even when the input is
  closed (after STOP or with a generic ASIO driver).
- Recorded channels without a name were all saved as `01 CH.wav`, `02 CH.wav`...: the file name now
  includes the input number (`01 CH 01.wav`).
- Toolbars no longer cut off their labels (e.g. "ON ALL TRACKS" and "NORMALIZED WAVE" in the editor,
  the mixer buttons on 1366-pixel screens): when there is not enough room, the editor toolbar and the
  top bar wrap onto a second line.
- The folder button on the REC screen showed only a dot.

## 1.8.0

First public release.

### Recording (REC)
- Multitrack recording from digital mixers and audio interfaces, with automatic device detection
  (Soundcraft, Behringer/Midas, Allen & Heath, Yamaha, PreSonus, Zoom...). Choose the inputs, give each
  channel a name and an instrument, join stereo pairs.
- Quality 44.1–96 kHz, 16/24-bit or 32-bit float, WAV or FLAC; destination folder and session name,
  with free space and remaining recording time.
- Live waveform for every input, meters with peak hold and CLIP lights.
- Safe disk writing (separate thread, periodic saves) and a dropout counter; recording continues on the
  other screens. After STOP the tracks are loaded into the project.
- ASIO on Windows only when a mixer/interface ASIO driver is installed: generic drivers (ASIO4ALL,
  Realtek ASIO) are never opened automatically, so the PC's headphones and speakers keep working.
- Automatic device log (`dispositivi.txt`) to help with support.

### Mixer
- Mixing template for live bands: pan, levels, EQ and stereo width per instrument, AUTO MIX.
- **Compressor per instrument** (kick, snare, overheads, toms, bass, distorted guitars, keys, lead
  vocal, backing vocals): ratio, attack, release and target gain reduction; the threshold is computed on
  the recording. EQ before compressor.
- **Ø** polarity button on every strip.
- Export WAV 16/24, FLAC, MP3 128/256/320, as a single mix or individual tracks.

### Editor
- Non-destructive editing: delete, silence, trim, split into clips, move, auto align, undo/redo.
- **PHASE ALIGN**: puts microphones on the same source in phase (drums with the overheads, snare
  top/bottom, bass DI/amp), with sub-millisecond delays and polarity.

### Mastering
- Mastering chain with graphic EQ (auto or manual), glue compressor, saturation and true-peak limiter;
  12 genre presets, AUTO MASTER, A/B at the same loudness, reference track.
- Export for streaming, download, CD, vinyl and MP3 with a quality report.

### Other
- Interface in 9 languages (Italian, English, Spanish, French, German, Portuguese, Russian, Chinese,
  Japanese), switchable without restarting.
- Windows `.exe` and Mac `.dmg` (Apple Silicon and Intel); `.lrep` projects open with a double-click.
