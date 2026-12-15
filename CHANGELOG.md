# Changelog

*[Versione italiana](CHANGELOG.it.md)*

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
