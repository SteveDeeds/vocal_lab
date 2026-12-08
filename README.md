# Lyric & Chord Phrasing Lab (CPU, Windows 11)

Prepares editable melody phrasing from English lyrics and chords without rendering.
Quick line vocals use **Piper**; the third tab renders edited songs with **DiffSinger ONNX**,
also locally on CPU. The benchmark renders the Piper reference line in
[melody_data.json](melody_data.json) and measures model load and render time separately.

## Quick start (PowerShell)

```powershell
.\setup.ps1                                      # creates .venv, installs dependencies, downloads Piper
.\.venv\Scripts\python.exe app_server.py            # open http://127.0.0.1:8766/
```

Install 64-bit Python 3.12 (with the `py` launcher) first. If PowerShell blocks the script,
run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` for that invocation.
Setup is safe to re-run: it reuses `.venv`, skips existing voice files, and checks that
Piper can load. Only the Ryan medium English voice (about 63 MB, plus its small JSON
configuration) is downloaded to `models/piper/`; no other voice models or GPU runtime
are needed. Internet access is needed for setup, not for rendering.

To download just the voice again: `.\.venv\Scripts\python.exe setup_voicebanks.py`.
For an existing installation, a fresh virtual environment avoids retaining unused
packages from the old engines. Setup does not uninstall existing packages or delete
old downloads; obsolete `models/kokoro/` directories can be
removed manually. Saved sessions in `output/` are left untouched.

Optional benchmark: `.\.venv\Scripts\python.exe benchmark.py` writes `output\*.wav`
and `results.json`. Options: `--repeats 3` (adds warm render median), `--in-process`.

## Interactive phrasing

The app has three pages: **Song inputs**, **Phrasing ideas**, and **Vocal render**. Song inputs has no vocal
model selector and does not load a voice or render audio or score files.
Enter English lyrics and chord progressions in the two text boxes; their line indices
correspond. Set BPM (40-200) and C3-G4 or C4-G5.
**Start phrasing** prepares Anchor & Run, Syncopated Push, Delayed Entry,
Tresillo, and a final-line Pattern Break, then opens the ideas page with one editable
draft per lyric line. Choose the **Working line** dropdown to switch lines.
Preparation saves only the session's notes, lyrics, and chord timing, and works without
an installed vocal model. Piper is used only when **Render vocals** is requested.
Choose a **Phrasing idea**, then **Generate line** and confirm the overwrite warning
to replace only that line's notes. Other lines and edited syllables are kept.
Selecting a phrasing idea alone does not change the notes or playback.
The engine benchmark and reference tools remain collapsed below the input form.

### Line editor and playback

- Rows correspond to piano keys: black for accidentals, gray for white keys.
  Translucent blue marks the inferred scale across the timeline; translucent green
  marks chord tones only during that chord. Both layers remain visible together.
  Chord labels and bar numbers follow the idea's actual timing, including pickups.
- There is no separate Custom mode: each line has one set of editable notes and lyrics.
  The roll shows the current line and the next line's first bar (including any pickup)
  in gray, read-only, using that next line's latest edits.
- Drag a note vertically for pitch or horizontally for timing; drag its right edge
  to change duration. Edits snap to sixteenth notes (a quarter beat), stay within
  the selected vocal range and line boundaries, and cannot overlap or reorder syllables.
  Select a note to edit its syllable, pitch, start, and length in the fields below.
  Keyboard: arrow keys move the focused note; Shift + Left/Right changes its length.
  Edited pitches may leave the scale; the blue/green guides show the harmonic context.
  Start times in the inspector are relative to the beginning of the displayed line.
- **Play displayed notes** plays exactly the displayed line and gray next-bar preview,
  with flute-like melody and sustained organ chords, locally using Web Audio without
  count-in. Notes and chords at the preview's end are clipped to the displayed interval.
  Stop, switch lines, edit a note, generate a line, or leave the page to stop playback.
- Choose **Render vocals** to sing only the working line with Piper, using its current
  notes and syllables. This provides **Vocal + Chords** and **Dry Vocal** players plus
  WAV/MIDI/MusicXML/JSON downloads. Vocal recordings do not include the gray preview.
- Each vocal render is saved as a separate session snapshot, linked from its line
  draft and restored after a reload. Editing notes or syllables marks that recording
  out of date; render again to hear the current version. Editing during rendering
  does not alter the in-progress snapshot. Failed/fallback renders are labelled.
  Changed words receive fresh pronunciation data and must keep their original number
  of syllables. WAVs use the existing vocal/chord backing mix and count-in; flute/organ
  timbres are for the instant instrumental preview only.
- Line edits are automatically saved in this browser for the current session.
  **Save JSON** exports all line drafts; **Load JSON** restores a compatible file for that
  same session, including each line's phrasing and chord timing. Older Custom drafts
  are imported into the line editor without deleting the original browser data.
  Keep JSON backups if browser storage is unavailable or might be cleared.
  Invalid files are rejected without replacing the drafts.

All work stays local. No API keys, cloud calls, or CUDA are used. Sessions are kept in
`output/session_<id>/`; the URL hash reopens a completed session after a browser reload.
The page must be served by `app_server.py` for generation, not `http.server`.
The server binds only to loopback; `--port 8766` changes its port.

### DiffSinger vocal render

The third tab takes a snapshot of the latest edited notes and lyrics from **each line**.
Choose **Whole edited song** (the default) or a single line, a voice profile, and a vocal
mode. **Render vocal take** saves a separate session with dry/accompanied WAV, MIDI,
MusicXML, score JSON, and a manifest recording the voice, settings, and edited source lines.
Your phrasing drafts and previous recordings are not overwritten. Settings and the latest
take reference are saved in this browser per song and restored on reload. Changed notes,
scope, voice, or settings label the old recording as out of date.

Whole-song assembly keeps line lengths, rests, notes, and bar-aligned chord changes.
Pickups can precede their line's first bar. If a pickup from a different phrasing idea
would overlap the previous edited line, assembly inserts a whole-bar gap and reports it;
it never silently moves or truncates individual notes. The preceding chord holds through
that gap. Each lyric line is synthesized separately with the voice loaded once per take.

Controls:

- **Vocal mode** selects a voicebank's speaker/style embedding (e.g. normal, power, soft).
- **Natural pitch** uses the bank's pitch model; pitch expressiveness is available when
  that model supports it. **Score pitch + vibrato** uses the written notes with adjustable
  vibrato depth/rate. Neither option transposes the written score.
- **Model timbre shift** and **articulation speed** use the acoustic model's trained
  controls, without changing tempo. Unsupported controls are disabled and rejected by the API.
- Acoustic/pitch step targets trade rendering time against potential detail. Older
  discrete diffusion graphs round up to a valid schedule. Rendering is CPU-only,
  synchronous, and may take minutes: keep the browser tab open.

#### Loading voices

Run setup again (or install the updated requirements) to add PyYAML. There is no PyTorch,
CUDA, OpenUtau application, or additional inference toolkit dependency.

Download and extract an **English ARPABET-compatible OpenUtau DiffSinger ONNX voicebank**
from its creator. On tab 3, **Find more voices (UtauDB)** beside the voice profile selector
opens the [community DiffSinger directory](https://utaudb.cc/search.php?software=diffsinger&view=list);
each voice's page has a Downloads section. The loader also links the broader
[OpenUtau SVS Index](https://openutau.github.io/svs-index/) (search for DiffSinger).
These are community listings, not a catalogue of banks tested with this app: English
support or OpenUtau compatibility alone does not guarantee compatibility here.
Choose **Load local
voice** to open the loader, enter its full local folder path (the folder containing
`dsconfig.yaml`), then choose **Load profile**. The loaded voice is selected automatically.
Alternatively, folders directly under `models/diffsinger/` are discovered automatically.
Registered external paths are saved in `models/diffsinger/profiles.json`; loading does
not copy, upload, or modify the voicebank. Only load models from trusted sources.

The voicebank must include a compatible vocoder at `dsvocoder/vocoder.yaml` and its ONNX
file. Acoustic/vocoder timing and declared mel specifications must agree. Optional
`dsdur/` and `dspitch/` models provide learned phoneme timing and natural pitch.
The adapter supports float32, 256-dimensional speaker embeddings and ARPABET phone
symbols (plain or `en/`-prefixed). It uses the app's pronunciation data, not OpenUtau's
complete language-specific phonemizers. Unknown pronunciations remain flagged; unsupported
phonemes fail explicitly. Banks requiring language-ID inputs or additional energy,
breathiness, tension, or voicing variance prediction are not supported yet. A profile
passing file checks is not a guarantee of inference compatibility; graph errors are
shown and saved without substituting Piper or guide tones.

An initial local voice for this workspace is
[LEONA -Ubasti- AI beta, by Lotte V](https://github.com/lottev1991/LotteV-Voicebank-Update-Repo/releases/tag/v0.0.1b-leona)
(approximately 511 MiB download). It offers Core, CatNip, and CatNap modes and English-primary
training. It is not redistributed as part of this source. Creator downloads are linked
from the app; additional downloads are manual, not automatic.

**Licences:** credit Lotte V when using LEONA and read its included terms. The voicebank's
voice licence and its bundled custom vocoder licence differ: the bundled vocoder is
labelled **CC BY-NC-SA 4.0**, despite general commercial-use permission for the voicebank.
Do not assume commercial clearance for that combination. The app shows this warning.
Review the individual model, vocoder, and creator terms for every profile.

### Musical choices and limits

- Each chord token receives a 4/4 bar. Dense lyrics extend that chord into additional bars.
  Word boundaries guide allocation; chord positions are inferred, not character-aligned.
- Extra chord lines are ignored with warnings; missing lines reuse the last progression.
  A single chord holds throughout the line. Trailing blank lines are discarded; internal
  blank lines are rejected to avoid accidentally shifting alignment.
- `parser.py` uses CMUdict phones/stress and Pyphen spelling boundaries, with a vowel-cluster
  fallback. Unknown pronunciations are flagged; Piper still speaks unknown words.
  "Wire" is one sung syllable as in the benchmark.
- Root, minor/major, sevenths, ninths, suspended, diminished, augmented and slash chords
  (e.g. `Em7 Cmaj7 D G/B F#m Bb`) are supported. Unsupported qualities cause a clear error.
- `harmony.py` scores all 24 major/natural-minor keys against the chord tones across
  **all input lines**, then uses tonic emphasis and phrase-ending cadences to choose
  a tonal center. `Em7 C D Em` is inferred as **E minor**, with **G major** shown as
  its relative alternative (both use E F# G A B C D). A line starting on C does not
  change the song to C major. Relative-key ambiguity is reported, not hidden.
- Every melody strategy, including syncopated leaps and the final pattern-break leap,
  stays in the inferred scale and selected vocal range. Leap targets favor chord tones;
  interval shapes adapt to the key instead of adding arbitrary chromatic semitones.
  Non-diatonic/borrowed chords are flagged; accompaniment retains them as entered,
  while the melody remains in the best-fit major/natural-minor scale. This does not
  yet model modulations or harmonic/melodic minor. MIDI and MusicXML include the key signature.
  Existing saved sessions are unchanged; generate again to apply key awareness.
  Composition is still deterministic, not a trained melody-composition model.
- Anchor uses unstressed pickups where needed. Syncopation anticipates stressed beats;
  held notes crossing chord/bar boundaries are exported as ties. Conversational entry
  includes real rests/sixteenths. Tresillo prioritizes stressed syllables at 0/3/6.
  The fifth strategy breaks on the final line, even with fewer/more than four input lines.
- At most 16 lines, 64 syllables per line, 256 total syllables. One session renders at a time
  (another receives HTTP 429). Rendering is synchronous; keep the tab open. Piper reuses
  spoken syllable slices across the five melodies. Piper loads once per session.
- Each variation persists its status/errors and exports independently. If Piper is unavailable,
  downloadable scores are still saved; no other vocal engine is used as a fallback.
- WAVs target -16 LUFS with a -1 dBFS peak guard; peak limiting may prevent exactly -16 LUFS.
  Count-in and vocal placement agree between accompanied WAV and MIDI; MusicXML starts at
  the written pickup/first bar without the count-in. Dry vocals have 0.15 s of pre-roll.

### API and checks

- `GET /api/engines`: package/model-file availability, benchmark results, default inputs.
  Availability is a prerequisite check, not a guarantee of inference success.
- `POST /api/generate`: `{lyrics, chords, bpm: 95, engine: "piper_tts", vocal_octave: "tenor"}`.
  Returns a persisted session manifest with five variation entries and file URLs.
  `vocal_octave` is `"tenor"` or `"alto"`.
- `POST /api/prepare`: `{lyrics, chords, bpm: 95, vocal_octave: "tenor"}`.
  Used by Song inputs. Returns a persisted `ready` session with editable notes/chords
  and five `not_rendered` variations, without loading a model or creating audio/score
  files. Preparation does not use the audio render lock. The legacy `/api/generate`
  endpoint still renders all five variations for API callers.
- `GET /api/sessions/<id>`: reopen a saved manifest.
- `POST /api/sessions/<id>/render-custom`: the saved Custom JSON format
  `{version: 1, session_id: "<id>", source_id, syllables: [{text, midi, start_eighth, eighths}], engine}`.
  Validates edits against the saved source's vocal range, timing bounds and syllable
  count, then returns a new persisted session manifest containing one edited variation.
  The original session is not modified. It shares the generation render lock (HTTP 429
  when busy); invalid notes or incompatible word syllable counts return HTTP 400.
- `GET /api/diffsinger`: discovered/registered profiles, compatibility errors, supported
  controls, creator terms, and render defaults.
- `POST /api/diffsinger/profiles`: `{path: "C:\\Voices\\My Voice"}` validates and registers
  an extracted local bank; existing registrations survive a rejected load.
- `POST /api/sessions/<id>/render-diffsinger`: `{version: 1, session_id, profile_id,
  settings, lines: [{source_id, syllables: [{text, midi, start_eighth, eighths}]}]}`.
  Supply only the matching line's notes in each line entry. Optional `line_index` renders
  that line alone. Validates against saved source ideas and shares the existing render
  lock (HTTP 429 when busy). Returns a new persisted render manifest; inference failures
  are labelled as errors and retain score downloads.
  The line editor additionally sends `line_index` (a zero-based integer): only that line
  is rendered, with notes and chords rebased to its local timeline and pickup preserved.
  Notes outside the selected line are rejected. Omitting `line_index` retains the
  legacy whole-song render behavior. Browser exports use version 2 with a `lines` array
  of version 1 drafts; each line retains its own `source_id` and optional vocal snapshot.
  After updating the app, restart `app_server.py` and refresh the browser: the server
  does not hot-reload Python changes. Whole-song recordings from an older server are
  explicitly identified rather than incorrectly reported as changed notes.

```powershell
.\.venv\Scripts\python.exe -m unittest test_phrasing -v
# With app_server.py running, also render and verify all five real Piper ideas:
$env:VOCAL_TEST_URL = "http://127.0.0.1:8766"
.\.venv\Scripts\python.exe -m unittest test_phrasing.LiveApiTests -v
```

`generator.py` implements the five strategies using `patterns.json`. `session_render.py`
handles per-line synthesis, audio assembly, normalization, mixing and session persistence.
`app_server.py` provides the Flask API; HTML/CSS/JavaScript remain separate.

## Piper (`engines/engine_phonon_tts.py`)

The API key remains `piper_tts`. Piper speaks each whole line with phoneme alignments;
syllable slices are re-pitched and stretched to the melody using WORLD (`pyworld`).
NumPy, SciPy, librosa and the other audio/score libraries remain necessary; they are
not additional voice models. Piper's ONNX alignment support is included in setup.
Voice details and licensing: [Ryan medium voice card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ryan/medium/MODEL_CARD).

Benchmark timing: Piper runs in a fresh subprocess by default. **Load** covers module
import and model/session setup. **Render** covers inference and pitch/time processing.
Resampling, loudness normalization (−16 LUFS) and mixing are timed separately and
aren't included in the total. Old non-Piper benchmark rows are hidden; run the benchmark
again to replace the saved results. Existing session files remain available, including
recordings made with removed engines; new Custom vocal renders always use Piper.
