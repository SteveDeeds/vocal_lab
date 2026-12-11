# Lyric & Chord Phrasing Lab (CPU, Windows 11)

Prepares editable melody phrasing from English lyrics and chords without rendering.
Quick line vocals use **Piper**; **Vocal render** renders edited songs with **DiffSinger ONNX**,
also locally on CPU. The benchmark renders the Piper reference line in
[melody_data.json](melody_data.json) and measures model load and render time separately.

## Quick start (PowerShell)

```powershell
.\setup.ps1                                      # creates .venv, installs dependencies, downloads Piper
.\setup_diffsinger_female.ps1                     # optional: LEONA beta, 536 MB download
.\setup_diffsinger_male.ps1                       # optional: A.I.CHI MM 1.1 + vocoder, 411 MB download
.\start.ps1                                      # open http://127.0.0.1:8766/
```

Run either, both, or neither of the optional DiffSinger scripts after base setup.
LEONA is an English-primary female soprano with normal/power/soft modes; A.I.CHI is a
masculine multilingual voice with English support. Installed sizes are about **578 MB**
and **464 MB**, respectively (decimal MB, including vocoders). Allow about 1.2 GB of free
space while each installer stages its download and extraction; temporary files are removed
afterwards. Both vocoders have **non-commercial** terms; read all included licences before
publishing. The scripts download from the original releases, verify SHA-256 checksums,
and validate the extracted files with the app's voice loader before installing under
`models/diffsinger/`. Re-runs validate and reuse an existing installation without
overwriting it. A damaged existing bank is reported, not silently replaced.
Refresh the app and select the installed voice on **Vocal render**. Setup checks files,
not synthesis compatibility; no test audio is rendered.

Install 64-bit Python 3.12 (with the `py` launcher) first. If PowerShell blocks the script,
run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` for that invocation.
The same invocation works with either optional script's filename.
Start the app with `.\start.ps1` (or `powershell -ExecutionPolicy Bypass -File .\start.ps1`
if scripts are blocked). Keep that PowerShell window open; press **Ctrl+C** there to stop
the server. The script uses the existing virtual environment, works from any current
directory when invoked by its path, and does not reinstall dependencies.
Use `.\start.ps1 -Port 8767` to choose another port. If the selected port is occupied,
the script forcibly stops its listening process before starting the server, even if it
is a different application. It reports an error if stopping fails or the port stays busy.
Base setup is safe to re-run: it reuses `.venv`, skips existing voice files, and checks that
Piper can load. Base setup downloads only the Ryan medium English voice (about 63 MB, plus its small JSON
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

The app has four pages: **Song inputs**, **Phrasing ideas**, **Melody templates**, and **Vocal render**. Song inputs has no vocal
model selector and does not load a voice or render audio or score files.
Enter English lyrics and chord progressions in the two text boxes; their line indices
correspond. Set BPM (40-200) and C3-G4 or C4-G5.
**Start phrasing** prepares three authored target melodies: **Gentle Arch** (a four-bar rise
and return), **Offbeat Answer** (an eight-bar call/response with breathing space), and
**Rising Resolve** (a four-bar minor-key climb and cadence). It then opens the ideas page with one editable
draft per lyric line. Choose the **Working line** dropdown to switch lines.
Preparation saves only the session's notes, lyrics, and chord timing, and works without
an installed vocal model. Piper is used only when **Render vocals** is requested.
Choose a **Melody template**, then **Generate line** and confirm the overwrite warning
to replace only that line's notes. Other lines and edited syllables are kept.
Selecting a melody alone does not change the notes or playback. Older sessions keep their
original ideas and can also use the new template library.
The engine benchmark and reference tools remain collapsed below the input form.

### Melody templates and lyric fitting

The separate **Melody templates** tab edits the musical idea without lyrics. Choose a built-in
or saved melody, or **New melody**. Edit its name, reference tonic/mode, and length (1-16 bars).
Click empty piano-roll space to add a note; select notes to edit pitch, start, duration,
harmonic rule, and priority. Drag notes or their right edges, or use the arrow keys
(Shift + Left/Right resizes). Dragging across another note swaps their positions live;
keep holding and drag back to swap again. Pitch, duration, rule and priority travel with
each note, and the rest between adjacent swapped notes is preserved. **New note** prepares the inspector for another note;
**Remove note** leaves a rest. **Play target melody** auditions the original pitches,
before adaptation to a song. Changing the reference key relabels the template; it does not
transpose the written notes.

- Priorities are **3 essential**, **2 supporting**, and **1 optional**. With fewer syllables,
  lower-priority notes are omitted first. Their original time remains a rest: neighboring
  notes are neither lengthened nor moved.
- With extra syllables, fitting prefers splitting longer notes, favoring a multi-syllable
  word within one original note. Splits stay inside that note, on the sixteenth-note grid.
  Impossible density is reported rather than dropping syllables or changing the phrase length.
- **Scale** notes must use the song's inferred scale; **Chord** notes must use the chord
  sounding at their onset, including borrowed/chromatic tones; **Locked** notes keep their
  target pitch after whole-phrase transposition and octave placement. Locked notes outside
  the vocal range are reported, not silently changed.
- Pitch fitting considers the whole phrase's target contour. A multi-syllable word uses
  repeated attacks at one pitch whenever its notes' harmonic constraints share a pitch.
  Conflicting constraints take precedence and are reported in the line's fitting summary.
- Use `|` or `-` to separate explicit 4/4 bars: `C G | Am F` (or `C G - Am F`) puts
  C and G on beats 1 and 3 of bar 1, then Am and F on beats 1 and 3 of bar 2.
  Any number of chords in a bar shares its four beats equally. Optional opening/closing
  separators are accepted; empty bars are rejected. The final chord holds through any
  remaining melody-template bars, without repeating the progression.
- Without separators, the existing timing is unchanged: chords occupy whole bars across
  the phrase. More entered bars (or individual chords without separators) than template
  bars add trailing resting bars so every chord is retained, without stretching the melody.

**Save melody** persists the template on this computer in `output/melody_templates.json`,
making it available in **Phrasing ideas** for current and future songs. Editing a built-in
saves a copy; updating a saved melody never changes existing song snapshots. **Make a copy**
creates an independent template. Unsaved template changes are marked and leaving/reloading
the browser warns before discarding them.

On **Phrasing ideas**, **Save melody as template...** beside **Generate line** copies the working line's edited melody (not its
harmonies) into the template editor, preserving pitches, durations, rests, rules, and priorities.
Name/review it, then **Save melody**. To apply it to the next phrase, go **Back to phrasing**,
choose the next **Working line**, select the saved **Melody template**, and **Generate line**.
Only that line is replaced; the source phrase is kept. The existing **Save JSON** remains a separate backup
of all edited lines for that song session.

### Line editor and playback

- Rows correspond to piano keys: black for accidentals, gray for white keys.
  Translucent blue marks the inferred scale across the timeline; translucent green
  marks chord tones only during that chord. Both layers remain visible together.
  Chord labels and bar numbers follow the idea's actual timing, including pickups.
- There is no separate Custom mode: each line has one set of editable notes and lyrics.
  The roll always shows the previous bar and the bar after the current phrase.
  Neighboring notes and harmonies are gray and read-only, using those lines' latest edits
  even when their templates have different lengths. The first line has an empty previous
  bar, and the final line has an empty following bar. Drag the current phrase's colored notes
  into the previous bar to create a pickup (up to four beats early), including on the first line.
  Only neighboring gray notes are read-only. Pickups stay before their bar boundary.
- Drag a note vertically for pitch or horizontally for timing; drag its right edge
  to change duration. Edits snap to sixteenth notes (a quarter beat), stay within
  the selected vocal range and phrase bounds (including its pickup bar), and cannot overlap or reorder syllables within the phrase.
  Select a note to edit its syllable, pitch, start, and length in the fields below.
  Keyboard: arrow keys move the focused note; Shift + Left/Right changes its length.
  Edited pitches may leave the scale; the blue/green guides show the harmonic context.
  Start times in the inspector are relative to bar 1: negative beats are pickups, down to -4.
  **Save melody as template...** preserves these negative starts, durations, and rests.
  The template editor also has an editable **Pickup** bar; its bar count excludes that bar.
  Applying the saved melody keeps its pickup before the destination phrase's bar 1.
  Whole-song renders insert a bar, with a warning, if a pickup would overlap the preceding vocals.
- **Add harmony above** / **Add harmony below** adds a part to the working line at
  the nearest strictly higher/lower chord tone at each melody note's onset (including
  seventh/extended chord tones). Melody and all harmony parts appear together on the
  same piano roll, each in its own color with a matching legend. Click any note to
  edit its part directly; **Selected part** follows your selection. Unison notes
  share the pitch row in separate clickable lanes, so no part hides another.
  Selection outlines the note without changing its part color.
  Harmony pitches can then move freely, including outside the chord, scale,
  or melody's vocal range; drag vertically, use Up/Down, or the Pitch field.
  Harmony lyrics, starts, and lengths always follow melody edits. Remove a selected
  part with **Remove harmony**. Generating new phrasing clears that line's harmonies.
  All parts play together in the instrumental preview and both Piper and DiffSinger
  vocal renders, and are included in JSON backups, MIDI tracks, and MusicXML parts.
  Vocal synthesis still depends on the selected voice's usable pitch range.
- **Play displayed notes** plays exactly the displayed line and gray surrounding bars,
  with flute-like melody and sustained organ chords, locally using Web Audio.
  Empty context bars play as silence unless the clave click is enabled.
  Notes and chords at the preview's boundaries are clipped to the displayed interval.
  Stop, switch lines, edit a note, generate a line, or leave the page to stop playback.
- Enable **Clave click** beside the preview controls for a wooden 4/4 metronome:
  a higher tick on beat 1 and lower tocks on beats 2-4, synced to the bar grid
  (including pickups and the gray surrounding bars). It is off by default and affects
  only the instrumental preview, not vocal renders or downloads. Changing the option
  stops playback; press **Play displayed notes** to hear the new setting.
- Choose **Render vocals** to sing only the working line with Piper, using its current
  notes and syllables. This provides **Vocal + Chords** and **Dry Vocal** players plus
  WAV/MIDI/MusicXML/JSON downloads. Vocal recordings do not include the gray preview.
- Every new Piper or DiffSinger vocal render also saves a separate **dry vocal stem**
  for the melody and each harmony, with individual players and WAV downloads.
  Stems reuse the same synthesized performances as the combined dry vocal; no extra
  synthesis is needed. They have identical start times and lengths, including silence
  where a part is absent, so import them at the same position in a DAW.
  Stems are mono 44.1 kHz, 32-bit float WAVs with the combined vocal's shared gain
  (not individually normalized), preserving balance and headroom. Their sum matches
  the combined dry vocal apart from its 16-bit quantization. Existing dry/accompanied
  WAVs are unchanged. Older saved renders need to be rendered again to gain stems.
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

The **Vocal render** tab takes a snapshot of the latest edited notes and lyrics from **each line**.
Choose **Whole edited song** (the default) or a single line, a voice profile, and a vocal
mode. **Render vocal take** saves a separate session with dry/accompanied WAV, MIDI,
MusicXML, score JSON, and a manifest recording the voice, settings, and edited source lines.
Your phrasing drafts and previous recordings are not overwritten. Settings and the latest
take reference are saved in this browser per song and restored on reload. Changed notes,
scope, voice, or settings label the old recording as out of date.

**Export to OpenUtau**, beside **Render vocal take**, downloads a native `.ustx` project
for the selected whole-song or single-line scope using the latest edits, without rendering
audio or requiring a voicebank. It includes melody and separate harmony tracks, tempo,
4/4 timing, rests, pickups, the MIDI export's count-in alignment, and English ARPABET
pronunciation hints alongside the lyric syllables. Open the file in OpenUtau, install/select
a singer for each track, and review its pronunciation with the DiffSinger English phonemizer.
Chord backing audio and DiffSinger performance settings are not included. Export does not
change the phrasing drafts, saved takes, or source session; any added pickup gap is reported.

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

For the optional installers above, see the official
[LEONA beta release](https://github.com/lottev1991/LotteV-Voicebank-Update-Repo/releases/tag/v0.0.1b-leona)
and [A.I.CHI MM 1.1 listing and creator terms](https://utaudb.cc/vb.php?id=140).
LEONA includes its custom vocoder, duration and pitch models. Credit **LEONA / Lotte V**,
and read its `readme.txt` and `__license/` files; the bundled vocoder is **CC BY-NC-SA 4.0**,
even though the voicebank itself has separate permissions.
The male installer also adds A.I.CHI's required log-E vocoder as described below.
Neither installer changes other voices, the profile registry, or saved recordings.

Download and extract an **English ARPABET-compatible OpenUtau DiffSinger ONNX voicebank**
from its creator. On **Vocal render**, **Find more voices (UtauDB)** beside the voice profile selector
opens the [community DiffSinger directory](https://utaudb.cc/search.php?software=diffsinger&view=list);
each voice's page has a Downloads section. The loader also links the broader
[OpenUtau SVS Index](https://openutau.github.io/svs-index/) (search for DiffSinger).
These are community listings, not a catalogue of banks tested with this app: English
support or OpenUtau compatibility alone does not guarantee compatibility here.
Choose **Load local voice** to open the loader, enter its full local folder path (the folder containing
`dsconfig.yaml`), then choose **Load profile**. The loaded voice is selected automatically.
Alternatively, folders directly under `models/diffsinger/` are discovered automatically.
Packages with singer folders one level below that are also discovered when each singer
has `character.yaml` and `dsconfig.yaml`. For a package containing one singer, the loader
accepts either the package folder or the singer folder. Shared model paths are allowed
only within the singer folder or its sibling `0_CORE/`; keep the extracted layout intact.
Registered external paths are saved in `models/diffsinger/profiles.json`; loading does
not copy, upload, or modify the voicebank. Only load models from trusted sources.

The voicebank must include a compatible vocoder at `dsvocoder/vocoder.yaml` and its ONNX
file. Acoustic/vocoder timing and declared mel specifications must agree. Optional
`dsdur/` and `dspitch/` models provide learned phoneme timing and natural pitch.
The adapter supports float32, 256-dimensional speaker embeddings and ARPABET phone
symbols (plain or `en/`-prefixed), including single-symbol replacements from a bank's
`dsdict-en.yaml` (in the bank root or `dsdur/`). Predictor models use their own token IDs;
they must cover the English phonemes and dictionary replacements used by the app,
but need not include unused training tokens or other languages' phonemes.
It uses the app's pronunciation data, not OpenUtau's complete language-specific
phonemizers or word-dictionary overrides. Unknown pronunciations remain flagged;
unsupported phonemes fail explicitly. Required energy, breathiness, voicing, and tension
are generated by the bank's matching `dsvariance/` models, not filled with neutral
constants. The **Pitch / vocal-detail step target** controls both pitch and variance
sampling, including variance in score-pitch mode. Multilingual models can use their
declared language-ID mappings: English `en/` phones receive the model's English ID,
while unprefixed shared symbols such as `SP` receive ID 0. Each acoustic/predictor
model uses its own language and token mappings. This does not add non-English lyric parsing.
A profile
passing file checks is not a guarantee of inference compatibility; graph errors are
shown and saved without substituting Piper or guide tones.

For a larger male pop alternative, **TIGER DS v110**, by tigermeat, can be loaded manually.
The creator links its ZIP in the
[previous-release downloads](https://drive.google.com/drive/folders/14CZJ8429IYnefayetGCC8bA2TswEXJem)
on the [official TIGER page](https://tigermeat.xyz/cast/tiger/).
Extract `TIGER_DS_v110.zip` into `models/diffsinger/TIGER_DS_v110/`.
It includes its acoustic, duration, pitch, and custom vocoder models; no extra
dependencies or modified voicebank files are needed. Start with **01 Fresh** for pop.
Other modes are Disco, Electric, Vinyl, Mystic, Glam, and Royal. Predictor speaker
embeddings are matched by name when available, even when their order differs.

**A.I.CHI DIFFSINGER MM VER 1.1** is also supported with its supplied duration, pitch,
and variance models. Its English dictionary replacements distinguish English consonants
from the shared multilingual symbols; its tension curve is predicted by `dsvariance/`.
This bank does not bundle its vocoder. Download the official
[2024.02 NSF-HiFiGAN log-E dependency](https://github.com/openvpi/vocoders/releases/download/nsf-hifigan-44.1k-hop512-128bin-2024.02/nsf_hifigan_44.1k_hop512_128bin_2024.02_logE.oudep)
(about 50 MiB), treat the `.oudep` file as a ZIP archive, and extract its contents into
the bank's `dsvocoder/` folder. That folder must directly contain `vocoder.yaml`, the ONNX
file, and the included notices. Use the **log-E** package, not the older log10 package
or another voicebank's custom vocoder. The acoustic/vocoder mel configurations must match.
Keep the bank's original terms and credits: published work must identify the
**A.I.CHI MM / Megamodel** version and follow the included Terms of Service.
The downloaded community vocoder is **CC BY-NC-SA 4.0**, regardless of the voicebank's
separate commercial-use permission. Do not redistribute the voicebank.

**Licences:** credit TIGER / tigermeat and read the included `extra/LICENSE.md`,
shown in **Selected voice: credits & terms**. Commercial usage requires a licence
from the rights holder. Review the separate vocoder documents as well as the
individual model, vocoder, and creator terms for every profile.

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
