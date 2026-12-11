"use strict";

const fmt = (v) => (typeof v === "number" ? v.toFixed(2) : "–");
const bust = (path) => `${path}?t=${Date.now()}`;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(c ?? ""));
  return node;
}

function audioCell(path) {
  if (!path) return el("td", { class: "muted" }, "—");
  return el("td", {}, el("audio", { controls: "", preload: "none", src: bust(path) }));
}

function statusBadge(r) {
  const status = r.status || "error";
  const badge = el("span", { class: `badge ${status}` }, status);
  if (r.error) badge.title = r.error;
  return badge;
}

function renderResults(data) {
  data = { ...data, engines: data.engines.filter((engine) => engine.key === "piper_tts") };
  document.getElementById("lyric").textContent = data.melody?.lyric_line ?? "";
  const m = data.machine || {};
  document.getElementById("meta").textContent =
    `Run ${data.generated_at} · ${m.processor || "CPU"} · ${m.logical_cpus ?? "?"} threads · ` +
    `Python ${m.python} · onnxruntime ${m.onnxruntime ?? "n/a"} · ${data.mode}` +
    (data.repeats > 1 ? ` · ${data.repeats} renders` : "");

  const tbody = document.querySelector("#results tbody");
  tbody.replaceChildren();
  const ok = data.engines.filter((r) => r.status === "ok" && typeof r.total_time_s === "number");
  const fastest = ok.length ? Math.min(...ok.map((r) => r.total_time_s)) : null;

  for (const r of data.engines) {
    const files = r.files || {};
    const nameCell = el("td", {}, el("div", { class: "eng-name" }, r.name || r.key), el("div", { class: "eng-key" }, r.key));
    const total = el("td", { class: "num" }, fmt(r.total_time_s));
    if (fastest !== null && r.total_time_s === fastest) total.classList.add("best");
    const render = el("td", { class: "num" }, fmt(r.render_time_s));
    if (typeof r.render_time_warm_median_s === "number") {
      render.append(el("div", { class: "sub" }, `warm ${fmt(r.render_time_warm_median_s)}`));
    }
    const statusCell = el("td", {}, statusBadge(r));
    if (r.error) statusCell.append(el("div", { class: "err" }, r.error));
    tbody.append(el("tr", {}, nameCell,
      el("td", { class: "num" }, fmt(r.load_time_s)), render, total,
      el("td", { class: "num" }, fmt(r.realtime_factor)), statusCell,
      audioCell(files.dry), audioCell(files.mix)));
  }

  const backing = document.getElementById("backing");
  if (data.backing) backing.src = bust(data.backing);

  const downloads = document.getElementById("downloads");
  downloads.replaceChildren();
  for (const r of data.engines) {
    for (const [kind, path] of Object.entries(r.files || {})) {
      if (kind === "dry" || kind === "mix") continue;
      downloads.append(el("a", { href: path, download: "" }, `Download ${path.split("/").pop()}`), " ");
    }
  }

  const mbody = document.querySelector("#melody tbody");
  mbody.replaceChildren();
  (data.melody?.syllables || []).forEach((s, i) => {
    mbody.append(el("tr", {}, el("td", {}, String(i + 1)), el("td", {}, s.text), el("td", {}, s.chord ?? "(pickup)"),
      el("td", {}, s.note), el("td", {}, String(s.midi)), el("td", {}, String(s.eighths))));
  });

  const details = document.getElementById("details");
  details.replaceChildren();
  for (const r of data.engines) {
    const box = el("details", { class: "detail" }, el("summary", {}, `${r.name || r.key} — ${r.status}`));
    if (r.description) box.append(el("p", {}, r.description));
    const notes = r.notes || [];
    if (notes.length) box.append(el("ul", {}, ...notes.map((n) => el("li", {}, n))));
    const facts = [
      ["Native sample rate", r.native_sample_rate ? `${r.native_sample_rate} Hz` : "–"],
      ["Audio duration", `${fmt(r.audio_duration_s)} s`],
      ["Post-process (resample/LUFS/mix, not timed in total)", `${fmt(r.postprocess_time_s)} s`],
      ["Dry loudness in → out", r.loudness?.dry ? `${r.loudness.dry.input_lufs} → ${r.loudness.dry.output_lufs} LUFS` : "–"],
    ];
    box.append(el("table", { class: "facts" }, ...facts.map(([k, v]) => el("tr", {}, el("th", {}, k), el("td", {}, v)))));
    if (r.error) box.append(el("pre", { class: "err" }, r.error));
    if (r.traceback) box.append(el("pre", { class: "trace" }, r.traceback));
    details.append(box);
  }
}

document.addEventListener("play", (e) => {
  stopPreview();
  for (const a of document.querySelectorAll("audio")) if (a !== e.target) a.pause();
}, true);

fetch(bust("results.json"), { cache: "no-store" })
  .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .then(renderResults)
  .catch((err) => {
    document.getElementById("lyric").textContent =
      `Could not load results.json (${err.message}). Run "python benchmark.py" first and serve this folder over HTTP.`;
  });

const generationStatus = document.getElementById("generation-status");
const generateButton = document.getElementById("generate");

async function jsonRequest(url, options = {}) {
  const response = await fetch(url, { cache: "no-store", ...options });
  const type = response.headers.get("content-type") || "";
  if (!type.includes("application/json")) {
    throw new Error(`HTTP ${response.status}: start app_server.py, not a static HTTP server.`);
  }
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(body.error || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return body;
}

function setInputs(data) {
  document.getElementById("lyrics").value = data.lyrics;
  document.getElementById("chords").value = data.chords;
  document.getElementById("bpm").value = data.bpm;
  document.getElementById("vocal-octave").value = data.vocal_octave;
}

function gridPosition(start, pickup) {
  if (start < 0) return `Pickup ${-start / 2} beats before bar 1`;
  if (start < pickup) return `Pickup +${start}`;
  const relative = start - pickup;
  return `Bar ${Math.floor(relative / 8) + 1}, beat ${1 + (relative % 8) / 2}`;
}

const roll = document.getElementById("piano-roll");
const ideaSelect = document.getElementById("idea-select");
const lineSelect = document.getElementById("line-select");
const editorStatus = document.getElementById("editor-status");
let ROW = 24;
let UNIT = 36;
const KEYS = 68;
const RULER = 58;
const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
let currentSession = null;
let custom = null;
let customRender = null;
let renderingVocals = false;
let selectedNote = -1;
let selectedPart = -1;
let lineDrafts = [];
let drag = null;
let audioContext = null;
let previewNodes = [];
let previewFrame = null;
let previewRequest = 0;
let navigationRequest = 0;

const pitchName = (midi) => `${NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;
const snap = (value) => Math.round(value * 2) / 2;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const isCustom = () => Boolean(custom);
const pitchRange = () => currentSession.input.vocal_octave === "alto" ? [60, 79] : [48, 67];
const editPitchRange = () => selectedPart < 0 ? pitchRange() : [0, 127];
const rollPitchRange = () => {
  const [low, high] = pitchRange();
  const pitches = displayedIdea().syllables.map((s) => s.midi);
  return [Math.min(low, ...pitches), Math.max(high, ...pitches)];
};
const partColor = (index) => index < 0 ? "#c0a8ef" : `hsl(${(160 - index * 137.508 % 360 + 360) % 360}, 65%, 75%)`;
const partName = (index, draft = custom) => index < 0 ? "Melody" : `${index + 1}. ${draft.harmonies[index].name}`;
function partNotes(draft, lineIndex, partIndex) {
  return draft.syllables.filter((s) => s.line_index === lineIndex).map((s, i) => ({
    ...s, midi: partIndex < 0 ? s.midi : draft.harmonies[partIndex].pitches[i],
    editor_index: draft.syllables.indexOf(s), part_index: partIndex, part_name: partName(partIndex, draft)
  }));
}
function selectedNotes() {
  if (selectedPart < 0) return custom.syllables;
  const notes = [];
  for (const note of partNotes(custom, Number(lineSelect.value), selectedPart)) notes[note.editor_index] = note;
  return notes;
}
function updateParts() {
  const selector = document.getElementById("part-select");
  selector.replaceChildren(el("option", { value: -1 }, "Melody"),
    ...(custom.harmonies || []).map((part, i) => el("option", { value: i }, partName(i))));
  selector.value = String(selectedPart);
  document.getElementById("part-legend").replaceChildren(
    ...[-1, ...(custom.harmonies || []).map((_, i) => i)].map((part) =>
      el("span", {}, el("i", { class: "swatch", style: `background:${partColor(part)}` }), partName(part))));
  document.getElementById("remove-harmony").disabled = selectedPart < 0;
  document.getElementById("roll-help").textContent = selectedPart < 0
    ? "Drag melody notes into the previous bar for a pickup, even on line 1 (up to four beats early). Drag the right edge to resize. Sixteenth-note snap; notes in this phrase cannot overlap. Arrow keys move; Shift + Left/Right resizes. Harmony timing follows the melody. Gray neighboring notes are read-only."
    : "Click any colored note to edit its part. Harmony pitches are independent: drag vertically, use Up/Down, or the Pitch field (MIDI 0-127). Lyrics, start times, and lengths are locked to the melody. Gray notes are read-only.";
  const [low, high] = editPitchRange();
  document.getElementById("note-pitch").replaceChildren(
    ...Array.from({ length: high - low + 1 }, (_, i) => el("option", { value: high - i }, pitchName(high - i))));
}
const selectedIdea = () => custom;
const storageKey = () => `phrasing-lab.lines.v2.${currentSession.id}`;
const timelineEnd = (idea) => Math.max(
  ...idea.chords.map((c) => c.start_eighth + c.eighths),
  ...idea.lines.map((line) => line.end_eighth),
  ...idea.syllables.map((s) => s.start_eighth + s.eighths)
);

function lineWindow(draft, index) {
  const source = currentSession.variations.find((v) => v.id === (draft.source_id || draft.id));
  const line = source.lines[index];
  return { start: line.start_eighth, end: line.end_eighth };
}

function lineLyrics(draft, index) {
  const notes = draft.syllables.filter((s) => s.line_index === index);
  return notes.map((s, i) => s.text.replace(/^-|-$/g, "") +
    (notes[i + 1]?.word_index === s.word_index ? "" : " ")).join("").trim();
}

function displayedIdea() {
  const index = Number(lineSelect.value);
  const window = lineWindow(custom, index);
  const clip = (items, start, end, offset = 0) => items
    .filter((item) => item.start_eighth < end && item.start_eighth + item.eighths > start)
    .map((item) => ({ ...item, start_eighth: Math.max(start, item.start_eighth) - start + offset,
      eighths: Math.min(end, item.start_eighth + item.eighths) - Math.max(start, item.start_eighth) }));
  const length = window.end - window.start;
  const pickup = 0;
  const barOrigin = 8;
  const activeStart = 8;
  const allNotes = (draft, line) => [-1, ...(draft.harmonies || []).map((_, i) => i)]
    .flatMap((part) => partNotes(draft, line, part));
  const syllables = clip(allNotes(custom, index), window.start - 8, window.end);
  const chords = clip(custom.chords, window.start, window.end, activeStart);
  if (lineDrafts[index - 1]) {
    const previous = lineDrafts[index - 1];
    const previousEnd = lineWindow(previous, index - 1).end;
    syllables.push(...clip(allNotes(previous, index - 1), previousEnd - barOrigin, previousEnd)
      .map((note) => ({ ...note, context_bar: "previous" })));
    chords.push(...clip(previous.chords, previousEnd - barOrigin, previousEnd - pickup));
  }
  const activeEnd = activeStart + length;
  const end = activeEnd + 8;
  if (lineDrafts[index + 1]) {
    const next = lineDrafts[index + 1];
    const nextWindow = lineWindow(next, index + 1);
    const nextStart = next.lines[index + 1].start_eighth;
    const nextEnd = Math.min(nextWindow.end, nextStart + 8);
    // The next line's pickup belongs just before the bar boundary.
    syllables.push(...clip(allNotes(next, index + 1),
      nextStart - 8, nextEnd, activeEnd - 8)
      .map((note) => ({ ...note, context_bar: "next" })));
    chords.push(...clip(next.chords, nextStart, nextEnd, activeEnd));
  }
  const unisons = new Map();
  for (const note of syllables) {
    const key = `${note.context_bar || "active"}:${note.editor_index}:${note.midi}`;
    if (!unisons.has(key)) unisons.set(key, []);
    unisons.get(key).push(note);
  }
  for (const group of unisons.values()) group.forEach((note, i) =>
    Object.assign(note, { stack_index: i, stack_count: group.length }));
  return { ...custom, syllables, preview_syllables: syllables, chords, lines: [{ end_eighth: end }],
    pickup_eighths: pickup, bar_origin: barOrigin, active_start: activeStart, active_end: activeEnd };
}

function editorMessage(message, error = false) {
  editorStatus.textContent = message;
  editorStatus.classList.toggle("error", error);
}

function pausePlayers() {
  for (const player of document.querySelectorAll("audio")) player.pause();
}

function showPage(page) {
  stopPreview();
  pausePlayers();
  if (page === "ideas" && !currentSession) page = "inputs";
  for (const name of ["inputs", "ideas", "templates", "render"]) {
    const active = page === name;
    document.getElementById(`${name}-page`).hidden = !active;
    const tab = document.getElementById(`${name}-tab`);
    tab.classList.toggle("active", active);
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (page === "render") openRenderWorkspace();
  if (page === "templates") openTemplateWorkspace();
}

function goToPage(page) {
  const hash = page === "templates" ? currentSession ? `templates/${currentSession.id}` : "templates" :
    page === "render" ? currentSession ? `render/${currentSession.id}` : "render" :
    page === "inputs" || !currentSession ? "inputs" : currentSession.id;
  if (location.hash.slice(1) === hash) showPage(page);
  else location.hash = hash;
  window.scrollTo({ top: 0 });
}

function showSession(manifest) {
  stopPreview();
  currentSession = manifest;
  lineDrafts = manifest.variations[0].lines.map(() => customFrom(manifest.variations[0]));
  custom = lineDrafts[0];
  customRender = null;
  document.getElementById("render-engine").value = "piper_tts";
  vocalMessage("");
  refreshIdeaOptions();
  lineSelect.replaceChildren(...custom.lines.map((line, index) =>
    el("option", { value: index }, `${index + 1}. ${line.lyrics}`)));
  lineSelect.value = "0";
  let storageError = "";
  try {
    const saved = localStorage.getItem(storageKey());
    if (saved) lineDrafts = validateLines(JSON.parse(saved));
    else {
      const legacy = localStorage.getItem(`phrasing-lab.custom.v1.${currentSession.id}`);
      if (legacy) {
        const restored = validateCustom(JSON.parse(legacy));
        lineDrafts = restored.lines.map(() => structuredClone(restored));
      }
    }
  } catch (error) {
    storageError = `Could not restore line edits: ${error.message}. Your saved data has not been overwritten.`;
  }
  custom = lineDrafts[0];
  ideaSelect.value = custom.template?.id || `source:${custom.source_id}`;
  document.getElementById("ideas-tab").disabled = false;
  const notes = document.getElementById("session-notes");
  notes.replaceChildren();
  if (manifest.tonality) {
    const key = manifest.tonality;
    notes.append(el("p", { class: "lyric" },
      `Inferred key: ${key.name} · relative: ${key.relative_key} · notes: ${key.scale_notes.join(" ")}`));
  } else {
    notes.append(el("p", { class: "warnings" },
      "This saved session predates progression-wide key awareness. Generate again for key-constrained melodies."));
  }
  if (manifest.warnings?.length) {
    notes.append(el("ul", { class: "warnings" }, ...manifest.warnings.map((w) => el("li", {}, w))));
  }
  const assumptions = el("details", {}, el("summary", {}, "Timing & musical assumptions"));
  assumptions.append(el("ul", {}, ...(manifest.assumptions || []).map((s) => el("li", {}, s))));
  notes.append(assumptions, el("a", { href: manifest.manifest_url, download: "" }, "Download session manifest"));
  generationStatus.classList.toggle("error", !["ok", "ready"].includes(manifest.status));
  generationStatus.textContent = manifest.status === "ready"
    ? `Ready to edit ${manifest.variations[0].lines.length} lines. Vocals render only when requested on Phrasing ideas.`
    : `Saved song: ${manifest.variations[0].lines.length} editable lines · ${manifest.status}. Start phrasing prepares notes only; render vocals on Phrasing ideas.`;
  selectIdea();
  if (storageError) editorMessage(storageError, true);
  if (custom?.vocal_render_id) restoreCustomRender();
}

function customFrom(source) {
  return { ...structuredClone(source), id: "custom", name: source.name, source_id: source.id, files: {}, harmonies: [] };
}

function customData() {
  return { version: 1, session_id: currentSession.id, source_id: custom.source_id, harmonies: structuredClone(custom.harmonies),
    ...(custom.vocal_render_id ? { vocal_render_id: custom.vocal_render_id } : {}),
    syllables: custom.syllables.map(({ text, midi, start_eighth, eighths }) => ({ text, midi, start_eighth, eighths })) };
}

function linesData() {
  return { version: 2, session_id: currentSession.id, lines: lineDrafts.map((draft) => ({
    version: 1, session_id: currentSession.id, source_id: draft.source_id,
    harmonies: draft.harmonies,
    ...(draft.vocal_render_id ? { vocal_render_id: draft.vocal_render_id } : {}),
    syllables: draft.syllables.map(({ text, midi, start_eighth, eighths }) => ({ text, midi, start_eighth, eighths }))
  })) };
}

function validateLines(data) {
  if (data?.version !== 2 || data.session_id !== currentSession.id ||
      !Array.isArray(data.lines) || data.lines.length !== currentSession.variations[0].lines.length) {
    throw new Error("Choose a line-editor JSON file saved for this song session.");
  }
  return data.lines.map((data, index) => {
    const draft = validateCustom(data, index);
    const window = lineWindow(draft, index);
    if (draft.syllables.some((s) => s.line_index === index &&
        (s.start_eighth < window.start - 8 || s.start_eighth + s.eighths > window.end))) {
      throw new Error(`Line ${index + 1}: notes must stay within this line.`);
    }
    return draft;
  });
}

function currentLineSignature() {
  const index = Number(lineSelect.value);
  const offset = Math.min(lineWindow(custom, index).start,
    custom.syllables.find((s) => s.line_index === index).start_eighth);
  return scoreSignature(custom.syllables.filter((s) => s.line_index === index)
    .map((s) => ({ ...s, start_eighth: s.start_eighth - offset })), custom.harmonies);
}

function scoreSignature(notes, harmonies = []) {
  return JSON.stringify([noteSignature(notes), harmonies.map(({ name, pitches }) => ({ name, pitches }))]);
}

function validateRenderedHarmonies(row, expected) {
  if (scoreSignature([], row.harmonies) !== scoreSignature([], expected)) {
    throw new Error("The server did not return the requested harmony parts. Restart the local app_server.py server to load harmony support, then render again. Your notes have not been changed.");
  }
}
function noteSignature(notes) {
  return JSON.stringify(notes.map(({ text, midi, start_eighth, eighths }) => ({ text, midi, start_eighth, eighths })));
}

function vocalMessage(message, error = false) {
  const status = document.getElementById("vocal-status");
  status.textContent = message;
  status.classList.toggle("error", error);
  status.hidden = !message || !isCustom();
}

function validateLineRender(result, draft, sessionId, lineIndex) {
  if (result.input.line_index === undefined) {
    throw new Error("This is a whole-song recording, not a line recording. Restart the local app_server.py server to load the line-editor update, then render vocals again. Your notes have not been changed.");
  }
  if (result.input.source_session !== sessionId || result.input.source_id !== draft.source_id ||
      result.input.line_index !== lineIndex || result.variations.length !== 1) {
    throw new Error("The vocal recording does not belong to this line.");
  }
}

async function restoreCustomRender() {
  const draft = custom;
  const sessionId = currentSession.id;
  const renderId = draft.vocal_render_id;
  try {
    const result = await jsonRequest(`/api/sessions/${renderId}`);
    if (custom !== draft || currentSession.id !== sessionId || draft.vocal_render_id !== renderId) return;
    validateLineRender(result, draft, sessionId, Number(lineSelect.value));
    customRender = result;
    if (isCustom()) renderMedia();
  } catch (error) {
    if (custom === draft && currentSession.id === sessionId && draft.vocal_render_id === renderId) {
      vocalMessage(`Could not restore vocal recording: ${error.message}. Render vocals again.`, true);
    }
  }
}

function validateCustom(data, lineIndex = Number(lineSelect.value)) {
  if (!data || data.version !== 1 || data.session_id !== currentSession.id) {
    throw new Error("Choose a note JSON file saved for this song session.");
  }
  const source = currentSession.variations.find((v) => v.id === data.source_id);
  if (!source || !Array.isArray(data.syllables) || data.syllables.length !== source.syllables.length) {
    throw new Error("The draft must retain the source idea's syllable count.");
  }
  const [low, high] = pitchRange();
  const previousEnds = new Map();
  const draft = customFrom(source);
  if (data.vocal_render_id !== undefined) {
    if (typeof data.vocal_render_id !== "string" || !/^session_[0-9a-f]{32}$/.test(data.vocal_render_id)) {
      throw new Error("Invalid saved vocal-render reference.");
    }
    draft.vocal_render_id = data.vocal_render_id;
  }
  draft.syllables = data.syllables.map((note, i) => {
    if (!note || typeof note.text !== "string" || !note.text.trim() || note.text.length > 80 ||
        !Number.isInteger(note.midi) || note.midi < low || note.midi > high ||
        !Number.isFinite(note.start_eighth) || !Number.isFinite(note.eighths) ||
        note.start_eighth !== snap(note.start_eighth) || note.eighths !== snap(note.eighths) ||
        note.start_eighth < (previousEnds.get(source.syllables[i].line_index) ??
          source.lines[source.syllables[i].line_index].start_eighth - 8) || note.eighths < 0.5 ||
        note.start_eighth + note.eighths > source.lines[source.syllables[i].line_index].end_eighth) {
      throw new Error(`Invalid note ${i + 1}: use the vocal range, sixteenth-note grid, and non-overlapping notes within the song.`);
    }
    previousEnds.set(source.syllables[i].line_index, note.start_eighth + note.eighths);
    return updateNoteMetadata({ ...source.syllables[i], text: note.text.trim(), midi: note.midi,
      start_eighth: note.start_eighth, eighths: note.eighths }, draft);
  });
  if (data.harmonies !== undefined) {
    const count = draft.syllables.filter((s) => s.line_index === lineIndex).length;
    if (!Array.isArray(data.harmonies) || data.harmonies.some((part) =>
      !part || !["Harmony above", "Harmony below"].includes(part.name) || !Array.isArray(part.pitches) ||
      part.pitches.length !== count || part.pitches.some((midi) => !Number.isInteger(midi) || midi < 0 || midi > 127))) {
      throw new Error("Harmony parts must have one MIDI pitch (0-127) per melody note in this line.");
    }
    draft.harmonies = structuredClone(data.harmonies);
  }
  return draft;
}

function saveDraft() {
  if (isCustom() && customRender) renderMedia();
  try {
    localStorage.setItem(storageKey(), JSON.stringify(linesData()));
    editorMessage("Line edits saved in this browser. Save JSON to keep a portable copy.");
  } catch (error) {
    editorMessage(`Edits are only in memory: browser save failed (${error.message}). Use Save JSON before leaving.`, true);
  }
}

async function generateLine() {
  if (!confirm("Fit this melody template? This will overwrite the notes and remove harmonies on the current line. Other lines and edited syllables will be kept.")) return;
  stopPreview();
  pausePlayers();
  const session = currentSession;
  const draft = custom;
  const index = Number(lineSelect.value);
  const signature = currentLineSignature();
  const chosen = ideaSelect.value;
  const button = document.getElementById("generate-line");
  button.disabled = true;
  editorMessage("Fitting the melody to this song...");
  try {
    let source;
    if (chosen.startsWith("source:")) source = session.variations.find((v) => v.id === chosen.slice(7));
    else {
      source = await jsonRequest(`/api/sessions/${session.id}/apply-template`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ template_id: chosen })
      });
      if (currentSession !== session) throw new Error("The song changed while fitting. Select the melody again.");
      session.variations.push(source);
    }
    if (!source) throw new Error("Choose a melody from the library.");
    if (custom !== draft || Number(lineSelect.value) !== index || signature !== currentLineSignature()) {
      throw new Error("The line changed while fitting. Your edits were kept; generate again when ready.");
    }
    const texts = draft.syllables.filter((s) => s.line_index === index).map((s) => s.text);
    custom = customFrom(source);
    let i = 0;
    for (const note of custom.syllables) if (note.line_index === index) note.text = texts[i++];
    lineDrafts[index] = custom;
    customRender = null;
    vocalMessage("");
    selectIdea();
    saveDraft();
  } catch (error) {
    editorMessage(`Could not fit melody: ${error.message}`, true);
  } finally {
    button.disabled = false;
  }
}

function selectIdea() {
  stopPreview();
  pausePlayers();
  drag = null;
  selectedNote = -1;
  selectedPart = -1;
  const idea = selectedIdea();
  const index = Number(lineSelect.value);
  document.getElementById("idea-title").textContent = `Line ${index + 1}: ${lineLyrics(idea, index)}`;
  for (const [i, option] of Array.from(lineSelect.options).entries()) {
    option.textContent = `${i + 1}. ${lineLyrics(lineDrafts[i], i)}`;
  }
  document.getElementById("idea-description").textContent =
    `Starting melody: ${idea.name}. ${idea.lines[index].fitting || ""} Edit any note below.`;
  const key = idea.tonality || currentSession.tonality;
  document.getElementById("song-key").textContent = key ? `${key.name} / ${key.relative_key}` : "Key unavailable in this older session";
  const [low, high] = pitchRange();
  document.getElementById("song-tempo").textContent =
    `${idea.tempo_bpm} BPM · 4/4 · ${pitchName(low)}-${pitchName(high)}`;
  document.getElementById("custom-vocal-controls").hidden = false;
  document.getElementById("vocal-status").hidden = !isCustom() || !document.getElementById("vocal-status").textContent;
  document.getElementById("save-custom").disabled = !custom;
  document.getElementById("save-melody").disabled = !custom;
  updateParts();
  renderRoll();
  renderMedia();
  updateInspector();
  editorMessage("Editing one line. Choose a melody template and Generate line to replace its notes.");
}

function appendStemMedia(media, row) {
  const parts = [["dry_melody", "Melody"],
    ...(row.harmonies || []).map((part, i) => [`dry_harmony_${i + 1}`, `Harmony ${i + 1}: ${part.name}`])]
    .filter(([kind]) => row.files[kind]);
  if (!parts.length) return;
  const players = el("div", { class: "players" });
  const links = el("div", { class: "download-links" });
  for (const [kind, label] of parts) {
    players.append(el("label", {}, label,
      el("audio", { controls: "", preload: "none", src: row.files[kind], "aria-label": `${label} dry stem` })));
    links.append(el("a", { href: row.files[kind], download: "" }, `${label} stem WAV`));
  }
  media.append(el("h4", {}, "Dry vocal stems"), players, links);
}

function renderMedia() {
  const media = document.getElementById("idea-media");
  let idea = selectedIdea();
  for (const player of media.querySelectorAll("audio")) player.pause();
  media.replaceChildren();
  if (isCustom()) {
    if (!customRender) {
      media.append(el("p", { class: "hint" }, "Render vocals to hear this line sung with your current notes and syllables. The instrumental Play button also includes the surrounding bars."));
      return;
    }
    idea = customRender.variations[0];
    if (scoreSignature(idea.syllables, idea.harmonies) !== currentLineSignature()) {
      if (!renderingVocals) vocalMessage("This line has changed since rendering. Render vocals again for the current notes.");
      media.append(el("p", { class: "warnings" }, "Your notes or syllables have changed since the last vocal render. Render vocals again to hear the current version."),
        el("a", { href: customRender.manifest_url, download: "" }, "Download previous render manifest"));
      return;
    }
    if (!renderingVocals && !document.getElementById("vocal-status").classList.contains("error")) {
      vocalMessage(idea.status === "ok" ? "Saved line vocals match the current notes. Press play below." :
        `Line vocal snapshot ${idea.status}: ${idea.error || "see engine notes"}.`, idea.status !== "ok");
    }
    media.append(el("p", { class: "hint" }, `This line only · engine: ${customRender.input.engine}. Render again after edits. Vocal recordings include count-in, not the gray surrounding bars.`));
    if (customRender.warnings?.length) media.append(el("ul", { class: "warnings" },
      ...customRender.warnings.map((w) => el("li", {}, w))));
  }
  media.append(el("strong", {}, "Rendered line vocals "), statusBadge(idea));
  if (idea.error) media.append(el("p", { class: "err" }, idea.error));
  const players = el("div", { class: "players" });
  for (const [kind, label] of [["mix", "Vocal + Chords"], ["dry", "Dry Vocal"]]) {
    if (idea.files[kind]) players.append(el("label", {}, label,
      el("audio", { controls: "", preload: "none", src: idea.files[kind], "aria-label": `${idea.name}: ${label}` })));
  }
  const links = el("div", { class: "download-links" });
  for (const [kind, label] of [["mix", "Accompanied WAV"], ["dry", "Dry WAV"], ["midi", "MIDI"],
    ["musicxml", "MusicXML"], ["melody", "Note data JSON"]]) {
    if (idea.files[kind]) links.append(el("a", { href: idea.files[kind], download: "" }, label));
  }
  media.append(players, links);
  appendStemMedia(media, idea);
  if (idea.notes?.length) media.append(el("details", { class: "detail" }, el("summary", {}, "Engine rendering notes"),
    el("ul", {}, ...idea.notes.map((n) => el("li", {}, n)))));
}

function renderRoll() {
  const idea = displayedIdea();
  ROW = Math.max(24, ...idea.syllables.map((s) => s.stack_count * 16));
  const [low, high] = rollPitchRange();
  const end = timelineEnd(idea);
  UNIT = Math.min(36, Math.max(18, (roll.clientWidth - KEYS - 16) / end));
  const width = end * UNIT;
  const stage = el("div", { class: "roll-stage", "data-high": high, style: `width:${KEYS + width}px;height:${RULER + (high - low + 1) * ROW}px` });
  const ruler = el("div", { class: "roll-ruler" }, el("div", { class: "ruler-corner" }, "PITCH"));
  const origin = idea.bar_origin;
  for (let t = 0; t < end; t += 8) {
    const label = t < origin ? "Previous bar" : t >= idea.active_end ? "Next bar" : `Bar ${(t - origin) / 8 + 1}`;
    ruler.append(el("span", { class: "bar-label", style: `left:${KEYS + t * UNIT}px;width:${Math.min(8, end - t) * UNIT}px` }, label));
  }
  for (const chord of idea.chords) {
    ruler.append(el("span", { class: "chord-label", style: `left:${KEYS + chord.start_eighth * UNIT}px;width:${chord.eighths * UNIT}px` }, chord.name));
  }
  stage.append(ruler);
  const scale = idea.tonality?.scale_tones || currentSession.tonality?.scale_tones || [];
  for (let midi = high; midi >= low; midi--) {
    const black = [1, 3, 6, 8, 10].includes(midi % 12);
    const inScale = scale.includes(midi % 12);
    const row = el("div", { class: `pitch-row${black ? " black-key" : ""}${inScale ? " in-scale" : ""}`,
      "data-midi": midi, style: `top:${RULER + (high - midi) * ROW}px;height:${ROW}px` });
    for (const chord of idea.chords) {
      if (chord.chord_tones.includes(midi % 12)) row.append(el("div", {
        class: "chord-shade", "data-chord": chord.name,
        style: `left:${KEYS + chord.start_eighth * UNIT}px;width:${chord.eighths * UNIT}px`
      }));
    }
    row.append(el("div", { class: `pitch-key${inScale ? " scale-key" : ""}` }, pitchName(midi)));
    stage.append(row);
  }
  const grid = el("div", { class: "beat-grid", style: `width:${width}px;background-position-x:${origin * UNIT}px;
    background-image:repeating-linear-gradient(to right, #d0d5e51c 0 1px, transparent 1px ${UNIT}px),
      repeating-linear-gradient(to right, #d0d5e538 0 1px, transparent 1px ${UNIT * 2}px)` });
  for (let t = 0; t < end; t += 8) grid.append(el("div", { class: "bar-line", style: `left:${t * UNIT}px` }));
  stage.append(grid);
  stage.append(el("div", { class: "context-bar-shade previous-bar-shade",
    style: `left:${KEYS}px;width:${idea.active_start * UNIT}px` }));
  if (end > idea.active_end) stage.append(el("div", { class: "context-bar-shade",
    style: `left:${KEYS + idea.active_end * UNIT}px;width:${(end - idea.active_end) * UNIT}px` }));
  idea.syllables.forEach((s) => {
    const note = el(s.context_bar ? "div" : "button", { ...(s.context_bar ? {} : { type: "button", "data-index": s.editor_index, "data-part": s.part_index }),
      style: `--part-color:${partColor(s.part_index)}`,
      class: `roll-note${s.part_index >= 0 ? " harmony" : ""}${s.context_bar ? " context-bar" : " editable"}` },
      el("span", { class: "syllable" }, s.text));
    if (!s.context_bar && s.part_index < 0) note.append(el("span", { class: "resize-handle", "aria-hidden": "true", title: "Drag to change length" }));
    stage.append(note);
    positionNote(note, s, true);
  });
  stage.append(el("div", { class: "playhead", hidden: "" }));
  roll.replaceChildren(stage);
  roll.scrollLeft = 0;
  roll.scrollTop = 0;
}

let rollWidth = 0;
new ResizeObserver(() => {
  if (!currentSession || !roll.clientWidth || rollWidth === roll.clientWidth) return;
  rollWidth = roll.clientWidth;
  stopPreview();
  renderRoll();
  updateInspector();
}).observe(roll);

function positionNote(node, note, local = false) {
  const high = Number(node.parentElement.dataset.high);
  const idea = displayedIdea();
  const start = local ? note.start_eighth : note.start_eighth - lineWindow(custom, Number(lineSelect.value)).start + idea.active_start;
  const laneHeight = ROW / (note.stack_count || 1);
  const height = Math.min(20, laneHeight - 4);
  node.style.left = `${KEYS + start * UNIT + 1}px`;
  node.style.top = `${RULER + (high - note.midi) * ROW + (note.stack_index || 0) * laneHeight + (laneHeight - height) / 2}px`;
  node.style.height = `${height}px`;
  node.style.lineHeight = `${height - 2}px`;
  node.style.fontSize = `${Math.min(11, height - 2)}px`;
  node.style.width = `${note.eighths * UNIT - 2}px`;
  const position = note.context_bar ? `${note.context_bar === "previous" ? "Previous" : "Next"} bar` :
    gridPosition(start - idea.active_start, idea.pickup_eighths);
  const label = `${note.part_name}, ${note.text}, ${pitchName(note.midi)}, ${position}, length ${note.eighths / 2} beats`;
  node.title = label;
  node.setAttribute("aria-label", label);
}

function updateInspector() {
  const note = custom ? selectedNotes()[selectedNote] : null;
  for (const id of ["note-syllable", "note-pitch", "note-start", "note-length", "apply-note"]) {
    document.getElementById(id).disabled = !note || !isCustom();
  }
  for (const id of ["note-syllable", "note-start", "note-length"]) {
    document.getElementById(id).disabled = !note || selectedPart >= 0;
  }
  document.getElementById("note-selection").textContent = note
    ? `${partName(selectedPart)} / ${note.text} / ${pitchName(note.midi)} / ${gridPosition(note.start_eighth - lineWindow(custom, Number(lineSelect.value)).start, displayedIdea().pickup_eighths)} / chord ${note.chord}`
    : "Select a note to inspect it.";
  document.getElementById("note-syllable").value = note?.text || "";
  document.getElementById("note-pitch").value = note?.midi ?? "";
  document.getElementById("note-start").value = note ? (note.start_eighth - lineWindow(custom, Number(lineSelect.value)).start) / 2 : "";
  document.getElementById("note-length").value = note ? note.eighths / 2 : "";
  for (const node of roll.querySelectorAll(".roll-note")) {
    const active = node.hasAttribute("data-index") && Number(node.dataset.index) === selectedNote &&
      Number(node.dataset.part) === selectedPart;
    node.classList.toggle("selected", active);
    node.setAttribute("aria-pressed", String(active));
  }
}

function updateNoteMetadata(note, idea) {
  note.note = pitchName(note.midi);
  note.duration_s = note.eighths * 30 / idea.tempo_bpm;
  note.chord = idea.chords.find((c) => note.start_eighth >= c.start_eighth &&
    note.start_eighth < c.start_eighth + c.eighths)?.name || "(no chord)";
  return note;
}

function noteBounds(index) {
  const notes = custom.syllables;
  const window = lineWindow(currentSession.variations.find((v) => v.id === custom.source_id), Number(lineSelect.value));
  return [Math.max(window.start - 8, index && notes[index - 1].line_index === notes[index].line_index
    ? notes[index - 1].start_eighth + notes[index - 1].eighths : window.start - 8),
    Math.min(window.end, notes[index + 1]?.line_index === notes[index].line_index
      ? notes[index + 1].start_eighth : window.end)];
}

function refreshNote(index) {
  updateNoteMetadata(custom.syllables[index], custom);
  for (const note of displayedIdea().syllables.filter((s) => !s.context_bar && s.editor_index === index)) {
    const node = roll.querySelector(`.roll-note[data-index="${index}"][data-part="${note.part_index}"]`);
    node.querySelector(".syllable").textContent = note.text;
    positionNote(node, note, true);
  }
  const lineIndex = Number(lineSelect.value);
  document.getElementById("idea-title").textContent = `Line ${lineIndex + 1}: ${lineLyrics(custom, lineIndex)}`;
  lineSelect.selectedOptions[0].textContent = `${lineIndex + 1}. ${lineLyrics(custom, lineIndex)}`;
  updateInspector();
}

function selectRollNote(node) {
  const part = Number(node.dataset.part);
  if (selectedPart !== part) {
    selectedPart = part;
    updateParts();
  }
  selectedNote = Number(node.dataset.index);
  updateInspector();
}

function setEditedPitch(index, midi) {
  if (selectedPart < 0) custom.syllables[index].midi = midi;
  else {
    const lineNotes = custom.syllables.filter((s) => s.line_index === Number(lineSelect.value));
    custom.harmonies[selectedPart].pitches[lineNotes.indexOf(custom.syllables[index])] = midi;
  }
}

function addHarmony(direction) {
  const index = Number(lineSelect.value);
  try {
    const pitches = partNotes(custom, index, -1).map((note) => {
      const chord = custom.chords.find((c) => c.start_eighth <= note.start_eighth &&
        c.start_eighth + c.eighths > note.start_eighth);
      if (!chord?.chord_tones?.length) throw new Error("No chord is available at a melody note.");
      for (let midi = note.midi + direction; midi >= 0 && midi <= 127; midi += direction) {
        if (chord.chord_tones.includes(midi % 12)) return midi;
      }
      throw new Error("No chord tone exists in that direction within MIDI pitch limits.");
    });
    stopPreview();
    pausePlayers();
    custom.harmonies.push({ name: direction > 0 ? "Harmony above" : "Harmony below", pitches });
    selectedPart = custom.harmonies.length - 1;
    selectedNote = -1;
    updateParts();
    renderRoll();
    updateInspector();
    saveDraft();
  } catch (error) {
    editorMessage(`Could not add harmony: ${error.message}`, true);
  }
}
document.getElementById("add-harmony-above").addEventListener("click", () => addHarmony(1));
document.getElementById("add-harmony-below").addEventListener("click", () => addHarmony(-1));
document.getElementById("part-select").addEventListener("change", (event) => {
  stopPreview();
  selectedPart = Number(event.target.value);
  selectedNote = -1;
  updateParts();
  updateInspector();
  editorMessage(selectedPart < 0 ? "Editing melody. Harmony timing follows your edits." :
    "Editing harmony pitches. Timing and lyrics are locked to the melody; drag vertically or use Up/Down.");
});
document.getElementById("remove-harmony").addEventListener("click", () => {
  if (selectedPart < 0) return;
  stopPreview();
  custom.harmonies.splice(selectedPart, 1);
  selectedPart = -1;
  selectedNote = -1;
  updateParts();
  renderRoll();
  updateInspector();
  saveDraft();
});

roll.addEventListener("pointerdown", (event) => {
  const node = event.target.closest(".roll-note[data-index]");
  if (!node || event.button !== 0) return;
  stopPreview();
  selectRollNote(node);
  if (!isCustom()) return;
  event.preventDefault();
  node.focus({ preventScroll: true });
  drag = { index: selectedNote, part: selectedPart, pointer: event.pointerId, x: event.clientX, y: event.clientY,
    scrollX: roll.scrollLeft, scrollY: roll.scrollTop, original: { ...selectedNotes()[selectedNote] },
    resize: Boolean(event.target.closest(".resize-handle")) };
  node.setPointerCapture(event.pointerId);
  node.classList.add("dragging");
});

roll.addEventListener("pointermove", (event) => {
  if (!drag || drag.pointer !== event.pointerId) return;
  const [min, max] = noteBounds(drag.index);
  const [low, high] = editPitchRange();
  const delta = snap((event.clientX - drag.x + roll.scrollLeft - drag.scrollX) / UNIT);
  const note = custom.syllables[drag.index];
  if (selectedPart >= 0) {
    setEditedPitch(drag.index, clamp(drag.original.midi -
      Math.round((event.clientY - drag.y + roll.scrollTop - drag.scrollY) / ROW), low, high));
  } else if (drag.resize) note.eighths = clamp(drag.original.eighths + delta, 0.5, max - note.start_eighth);
  else {
    note.start_eighth = clamp(drag.original.start_eighth + delta, min, max - note.eighths);
    note.midi = clamp(drag.original.midi - Math.round((event.clientY - drag.y + roll.scrollTop - drag.scrollY) / ROW), low, high);
  }
  refreshNote(drag.index);
});

function finishDrag(event) {
  if (!drag || drag.pointer !== event.pointerId) return;
  const node = roll.querySelector(`.roll-note[data-index="${drag.index}"][data-part="${drag.part}"]`);
  if (event.type === "pointercancel") {
    if (selectedPart < 0) custom.syllables[drag.index] = drag.original;
    else setEditedPitch(drag.index, drag.original.midi);
    refreshNote(drag.index);
    editorMessage("Drag cancelled; note restored.");
  } else saveDraft();
  node.classList.remove("dragging");
  drag = null;
  renderRoll();
  updateInspector();
  roll.querySelector(`.roll-note[data-index="${selectedNote}"][data-part="${selectedPart}"]`).focus();
}
roll.addEventListener("pointerup", finishDrag);
roll.addEventListener("pointercancel", finishDrag);
roll.addEventListener("click", (event) => {
  const note = event.target.closest(".roll-note[data-index]");
  if (!note) return;
  selectRollNote(note);
});
roll.addEventListener("focusin", (event) => {
  if (!event.target.matches(".roll-note[data-index]")) return;
  selectRollNote(event.target);
});
roll.addEventListener("keydown", (event) => {
  if (!event.target.matches(".roll-note") || !isCustom() ||
      !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  stopPreview();
  selectRollNote(event.target);
  const index = Number(event.target.dataset.index);
  const note = selectedNotes()[index];
  const [min, max] = noteBounds(index);
  const [low, high] = editPitchRange();
  if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    setEditedPitch(index, clamp(note.midi + (event.key === "ArrowUp" ? 1 : -1), low, high));
  } else if (selectedPart < 0) {
    const change = event.key === "ArrowRight" ? 0.5 : -0.5;
    if (event.shiftKey) note.eighths = clamp(note.eighths + change, 0.5, max - note.start_eighth);
    else note.start_eighth = clamp(note.start_eighth + change, min, max - note.eighths);
  }
  updateNoteMetadata(custom.syllables[index], custom);
  renderRoll();
  updateInspector();
  roll.querySelector(`.roll-note[data-index="${index}"][data-part="${selectedPart}"]`).focus();
  saveDraft();
});

document.getElementById("note-editor").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!isCustom() || selectedNote < 0) return;
  stopPreview();
  const note = custom.syllables[selectedNote];
  const text = document.getElementById("note-syllable").value.trim();
  const midi = Number(document.getElementById("note-pitch").value);
  if (selectedPart >= 0) {
    if (!Number.isInteger(midi) || midi < 0 || midi > 127) {
      editorMessage("Harmony pitch must be a MIDI note from 0 to 127.", true);
      return;
    }
    setEditedPitch(selectedNote, midi);
    renderRoll();
    updateInspector();
    saveDraft();
    return;
  }
  const offset = lineWindow(custom, Number(lineSelect.value)).start;
  const start = Number(document.getElementById("note-start").value) * 2 + offset;
  const length = Number(document.getElementById("note-length").value) * 2;
  const [min, max] = noteBounds(selectedNote);
  const [low, high] = pitchRange();
  if (!text || text.length > 80 || !Number.isInteger(midi) || midi < low || midi > high ||
      !Number.isFinite(start) || !Number.isFinite(length) || start !== snap(start) ||
      length !== snap(length) || length < 0.5 || start < min || start + length > max) {
    editorMessage(`Note must fit between beats ${(min - offset) / 2} and ${(max - offset) / 2}, use a nonempty syllable and the selected vocal range, and snap to quarter-beat steps.`, true);
    return;
  }
  Object.assign(note, { text, midi, start_eighth: start, eighths: length });
  refreshNote(selectedNote);
  renderRoll();
  updateInspector();
  saveDraft();
});

ideaSelect.addEventListener("change", () => {
  const idea = melodyTemplates.find((v) => v.id === ideaSelect.value) ||
    currentSession.variations.find((v) => `source:${v.id}` === ideaSelect.value);
  if (!idea) return;
  editorMessage(`${idea.name}: ${idea.description} Press Generate line to apply it.`);
});
document.getElementById("generate-line").addEventListener("click", generateLine);
lineSelect.addEventListener("change", () => {
  custom = lineDrafts[Number(lineSelect.value)];
  customRender = null;
  ideaSelect.value = custom.template?.id || `source:${custom.source_id}`;
  vocalMessage("");
  selectIdea();
  if (custom.vocal_render_id) restoreCustomRender();
});
document.getElementById("save-custom").addEventListener("click", () => {
  if (!custom) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(linesData(), null, 2)], { type: "application/json" }));
  const link = el("a", { href: url, download: `${currentSession.id}_lines.json` });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
document.getElementById("load-custom").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const sessionId = currentSession.id;
  try {
    if (file.size > 2 * 1024 * 1024) throw new Error("Line JSON must be smaller than 2 MB.");
    const data = JSON.parse(await file.text());
    if (currentSession.id !== sessionId) throw new Error("The song changed while loading. Select the file again.");
    const imported = data.version === 1 ? custom.lines.map((_, index) => validateCustom(data, index)) : validateLines(data);
    if (!confirm("Replace all your line edits with this file?")) return;
    lineDrafts = imported;
    custom = lineDrafts[Number(lineSelect.value)];
    customRender = null;
    ideaSelect.value = custom.template?.id || `source:${custom.source_id}`;
    vocalMessage("");
    selectIdea();
    saveDraft();
    if (custom.vocal_render_id) restoreCustomRender();
  } catch (error) {
    editorMessage(`Could not load line edits: ${error.message}`, true);
  } finally {
    event.target.value = "";
  }
});

document.getElementById("render-vocals").addEventListener("click", async () => {
  if (!isCustom() || renderingVocals) return;
  stopPreview();
  pausePlayers();
  renderingVocals = true;
  const button = document.getElementById("render-vocals");
  button.disabled = true;
  const draft = custom;
  const sourceSession = currentSession.id;
  const engine = document.getElementById("render-engine").value;
  const lineIndex = Number(lineSelect.value);
  const signature = currentLineSignature();
  const payload = { ...customData(), engine, line_index: lineIndex };
  const started = Date.now();
  const update = () => {
    if (custom === draft && currentSession.id === sourceSession) {
      vocalMessage(`Rendering line vocals locally with ${engine}... ${Math.floor((Date.now() - started) / 1000)} s. Keep this tab open.`);
    }
  };
  update();
  const timer = setInterval(update, 1000);
  try {
    const result = await jsonRequest(`/api/sessions/${sourceSession}/render-custom`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
    });
    validateLineRender(result, draft, sourceSession, lineIndex);
    validateRenderedHarmonies(result.variations[0], payload.harmonies);
    draft.vocal_render_id = result.id;
    if (currentSession.id === sourceSession) saveDraft();
    if (custom !== draft || currentSession.id !== sourceSession || Number(lineSelect.value) !== lineIndex) {
      vocalMessage(`Vocals saved for line ${lineIndex + 1}. Select that line to hear its recording.`);
      return;
    }
    customRender = result;
    custom.vocal_render_id = result.id;
    saveDraft();
    if (isCustom()) renderMedia();
    const row = result.variations[0];
    const changed = signature !== currentLineSignature();
    vocalMessage(row.status === "error" ? `Vocal render failed: ${row.error}. Score files were saved.` :
      row.status === "fallback" ? `Rendered with fallback: ${row.error || "see engine notes"}.` :
      changed ? "Vocal snapshot saved, but you edited notes while rendering. Render again for the current version." :
      "Vocals ready. Press play under Vocal + Chords or Dry Vocal below.",
    row.status !== "ok");
  } catch (error) {
    vocalMessage(`Vocal render failed: ${error.message}`, true);
  } finally {
    clearInterval(timer);
    renderingVocals = false;
    button.disabled = false;
  }
});

function previewVoice(midi, time, duration, wave, volume, attack) {
  const oscillator = audioContext.createOscillator();
  const gain = audioContext.createGain();
  oscillator.setPeriodicWave(wave);
  oscillator.frequency.value = 440 * 2 ** ((midi - 69) / 12);
  const release = Math.min(0.04, duration / 4);
  gain.gain.setValueAtTime(0, time);
  gain.gain.linearRampToValueAtTime(volume, time + Math.min(attack, duration / 4));
  gain.gain.setValueAtTime(volume * 0.85, time + duration - release);
  gain.gain.linearRampToValueAtTime(0, time + duration);
  oscillator.connect(gain).connect(audioContext.destination);
  oscillator.start(time);
  oscillator.stop(time + duration);
  previewNodes.push({ oscillator, gain });
}

function previewClick(time, duration, accented) {
  const oscillator = audioContext.createOscillator();
  const gain = audioContext.createGain();
  oscillator.frequency.value = accented ? 2500 : 1800;
  gain.gain.setValueAtTime(0, time);
  gain.gain.linearRampToValueAtTime(accented ? 0.28 : 0.2, time + Math.min(0.001, duration / 4));
  gain.gain.exponentialRampToValueAtTime(0.0001, time + duration);
  oscillator.connect(gain).connect(audioContext.destination);
  oscillator.start(time);
  oscillator.stop(time + duration);
  previewNodes.push({ oscillator, gain });
}

function stopPreview() {
  const wasPlaying = previewNodes.length > 0;
  previewRequest++;
  if (previewFrame !== null) cancelAnimationFrame(previewFrame);
  previewFrame = null;
  for (const { oscillator, gain } of previewNodes) {
    oscillator.stop();
    oscillator.disconnect();
    gain.disconnect();
  }
  previewNodes = [];
  roll.querySelector(".playhead")?.setAttribute("hidden", "");
  templateRoll.querySelector(".playhead")?.setAttribute("hidden", "");
  document.getElementById("preview").disabled = false;
  document.getElementById("stop-preview").disabled = true;
  document.getElementById("template-preview").disabled = false;
  document.getElementById("template-stop").disabled = true;
  if (wasPlaying) editorMessage("Flute + organ preview stopped.");
}

document.getElementById("preview").addEventListener("click", async () => {
  stopPreview();
  pausePlayers();
  const request = previewRequest;
  document.getElementById("preview").disabled = true;
  const idea = displayedIdea();
  const draft = custom;
  const lineIndex = lineSelect.value;
  try {
    audioContext ??= new AudioContext();
    await audioContext.resume();
    if (request !== previewRequest || custom !== draft || lineSelect.value !== lineIndex || document.getElementById("ideas-page").hidden) return;
    document.getElementById("stop-preview").disabled = false;
    const start = audioContext.currentTime + 0.08;
    const seconds = 30 / idea.tempo_bpm;
    const flute = audioContext.createPeriodicWave(new Float32Array(5), new Float32Array([0, 1, 0.15, 0.08, 0.035]));
    const organ = audioContext.createPeriodicWave(new Float32Array(7), new Float32Array([0, 1, 0.5, 0.3, 0.2, 0.1, 0.05]));
    for (const note of idea.preview_syllables) {
      previewVoice(note.midi, start + note.start_eighth * seconds, note.eighths * seconds, flute, 0.19 / Math.sqrt(1 + (custom.harmonies || []).length), 0.025);
    }
    for (const chord of idea.chords) {
      for (const midi of chord.voicing_midi) {
        previewVoice(midi, start + chord.start_eighth * seconds, chord.eighths * seconds,
          organ, 0.07 / Math.sqrt(chord.voicing_midi.length), 0.015);
      }
    }
    const playhead = roll.querySelector(".playhead");
    const end = timelineEnd(idea);
    if (document.getElementById("preview-click").checked) {
      const pickup = idea.bar_origin;
      for (let position = pickup % 2; position < end; position += 2) {
        previewClick(start + position * seconds, Math.min(0.06, (end - position) * seconds),
          (position - pickup) % 8 === 0);
      }
    }
    const tick = () => {
      const position = Math.max(0, (audioContext.currentTime - start) / seconds);
      if (position >= end) {
        stopPreview();
        editorMessage("Flute + organ preview finished.");
        return;
      }
      playhead.hidden = false;
      const x = KEYS + position * UNIT;
      playhead.style.left = `${x}px`;
      if (x > roll.scrollLeft + roll.clientWidth - 30 || x < roll.scrollLeft + KEYS) {
        roll.scrollLeft = Math.max(0, x - KEYS - 20);
      }
      previewFrame = requestAnimationFrame(tick);
    };
    editorMessage("Playing the displayed line and surrounding bars.");
    tick();
  } catch (error) {
    stopPreview();
    editorMessage(`Flute + organ preview failed: ${error.message}`, true);
  }
});
document.getElementById("stop-preview").addEventListener("click", () => {
  stopPreview();
  editorMessage("Flute + organ preview stopped.");
});
document.getElementById("preview-click").addEventListener("change", stopPreview);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopPreview();
});
document.getElementById("inputs-tab").addEventListener("click", () => goToPage("inputs"));
document.getElementById("back-to-inputs").addEventListener("click", () => goToPage("inputs"));
document.getElementById("ideas-tab").addEventListener("click", () => goToPage("ideas"));
document.getElementById("render-tab").addEventListener("click", () => goToPage("render"));
document.getElementById("render-back").addEventListener("click", () => goToPage("ideas"));

async function restoreRoute() {
  const request = ++navigationRequest;
  const route = location.hash.slice(1);
  const rendering = route === "render" || route.startsWith("render/");
  const templates = route === "templates" || route.startsWith("templates/");
  const id = rendering ? route.slice(7) : templates ? route.slice(10) : route;
  if (route === "templates") {
    showPage("templates");
    return;
  }
  if (route === "render") {
    showPage("render");
    return;
  }
  if (id === "inputs" || !id) {
    showPage("inputs");
    return;
  }
  if (!/^session_[0-9a-f]{32}$/.test(id)) {
    generationStatus.textContent = "Unknown page. Open Song inputs or a saved session URL.";
    generationStatus.classList.add("error");
    showPage("inputs");
    return;
  }
  try {
    if (currentSession?.id !== id) {
      const manifest = await jsonRequest(`/api/sessions/${id}`);
      if (request !== navigationRequest) return;
      setInputs(manifest.input);
      showSession(manifest);
    }
    showPage(rendering ? "render" : templates ? "templates" : "ideas");
  } catch (error) {
    generationStatus.classList.add("error");
    generationStatus.textContent = `Could not open session: ${error.message}`;
    showPage("inputs");
  }
}
window.addEventListener("hashchange", restoreRoute);

document.getElementById("generate-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  generateButton.disabled = true;
  generationStatus.classList.remove("error");
  generationStatus.textContent = "Preparing editable lines without audio rendering...";
  try {
    const body = {
      lyrics: document.getElementById("lyrics").value, chords: document.getElementById("chords").value,
      bpm: Number(document.getElementById("bpm").value),
      vocal_octave: document.getElementById("vocal-octave").value
    };
    const manifest = await jsonRequest("/api/prepare", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    });
    showSession(manifest);
    history.replaceState(null, "", `#${manifest.id}`);
    navigationRequest++;
    showPage("ideas");
    ideaSelect.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  } catch (error) {
    generationStatus.classList.add("error");
    generationStatus.textContent = `Could not prepare lines: ${error.message}`;
  } finally {
    generateButton.disabled = false;
  }
});

for (const [from, to] of [["lyrics", "chords"], ["chords", "lyrics"]]) {
  document.getElementById(from).addEventListener("scroll", (event) => {
    document.getElementById(to).scrollTop = event.target.scrollTop;
  });
}

(async () => {
  try {
    const data = await jsonRequest("/api/engines");
    await loadMelodyTemplates();
    const selector = document.getElementById("render-engine");
    selector.replaceChildren(...data.engines.map((engine) => {
      const option = el("option", { value: engine.key }, engine.name +
        (!engine.available ? engine.fallback_available ? " (guide-tone fallback)" : " (unavailable)" : ""));
      option.disabled = !engine.available && !engine.fallback_available;
      if (engine.missing.length) option.title = `Missing: ${engine.missing.join(", ")}`;
      return option;
    }));
    setInputs(data.defaults);
    generateButton.disabled = false;
    generationStatus.textContent = "Ready. Edit the aligned lines, then start phrasing.";
    await restoreRoute();
  } catch (error) {
    generationStatus.classList.add("error");
    generationStatus.textContent = `Server/session unavailable: ${error.message}`;
  }
})();

let dsProfiles = [];
let dsDefaults = {};
let dsRendering = false;
let dsExporting = false;
let dsPreferenceSession = null;
let dsLastTake = null;
let dsLastSignature = null;
let dsOpenRequest = 0;
const dsProfile = () => dsProfiles.find((p) => p.id === document.getElementById("ds-profile").value);
const dsStorageKey = (id) => `phrasing-lab.render.v1.${id}`;

function dsMessage(id, message, error = false) {
  const node = document.getElementById(id);
  node.textContent = message;
  node.classList.toggle("error", error);
}

function dsSettings() {
  return { ...Object.fromEntries(Array.from(document.querySelectorAll("[data-setting]"), (node) =>
    [node.dataset.setting, node.tagName === "SELECT" ? node.value : Number(node.value)])),
    mode: document.getElementById("ds-mode").value };
}

function dsScore() {
  return { version: 1, session_id: currentSession.id, lines: lineDrafts.map((draft, index) => ({
    source_id: draft.source_id,
    harmonies: structuredClone(draft.harmonies),
    syllables: draft.syllables.filter((s) => s.line_index === index)
      .map(({ text, midi, start_eighth, eighths }) => ({ text, midi, start_eighth, eighths }))
  })) };
}

function dsPayload() {
  const scope = document.getElementById("ds-scope").value;
  return { ...dsScore(), profile_id: document.getElementById("ds-profile").value, settings: dsSettings(),
    ...(scope === "song" ? {} : { line_index: Number(scope) }) };
}

function dsSignature() {
  return currentSession ? JSON.stringify(dsPayload()) : "";
}

function dsFreshness() {
  const node = document.getElementById("ds-freshness");
  node.hidden = !dsLastTake || dsLastSignature === dsSignature();
  node.textContent = "The notes, render scope, voice, or settings have changed. This is the previous saved take; render again for the current version.";
}

function saveDsPreferences() {
  if (!currentSession || dsPreferenceSession !== currentSession.id) return;
  const saved = { profile_id: document.getElementById("ds-profile").value, settings: dsSettings(),
    scope: document.getElementById("ds-scope").value,
    take_id: dsLastTake?.id, signature: dsLastSignature };
  try {
    localStorage.setItem(dsStorageKey(currentSession.id), JSON.stringify(saved));
  } catch (error) {
    dsMessage("ds-status", `Could not save render preferences: ${error.message}. Download the take manifest as a backup.`, true);
  }
}

function updateDsControls(resetMode = false) {
  const profile = dsProfile();
  const modes = document.getElementById("ds-mode");
  if (resetMode) modes.replaceChildren(...(profile?.modes || []).map((mode) =>
    el("option", { value: mode.id }, mode.name)));
  const pitch = document.getElementById("ds-pitch-mode");
  pitch.options[0].disabled = !profile?.pitch;
  if (!profile?.pitch) pitch.value = "score";
  const natural = pitch.value === "predicted";
  for (const [id, supported, neutral] of [
    ["ds-timbre", profile?.timbre, 0], ["ds-velocity", profile?.velocity, 1],
    ["ds-expression", profile?.expression && natural, 1],
  ]) {
    const field = document.getElementById(id);
    field.disabled = !supported;
    if (!supported) field.value = neutral;
  }
  document.getElementById("ds-pitch-steps").disabled = !(profile?.pitch && natural) && !profile?.variance;
  document.getElementById("ds-vibrato-depth").disabled = natural;
  document.getElementById("ds-vibrato-rate").disabled = natural;
  if (profile?.available) {
    const speed = document.getElementById("ds-velocity");
    [speed.min, speed.max] = profile.velocity_range;
    speed.value = clamp(Number(speed.value), Number(speed.min), Number(speed.max));
  }
  document.getElementById("ds-render").disabled = dsRendering || !currentSession || !profile?.available;
  document.getElementById("ds-export").disabled = dsExporting || !currentSession;
  document.getElementById("ds-capabilities").textContent = profile?.available ?
    `${profile.sample_rate / 1000} kHz voice. ${profile.duration ? "Learned phoneme timing" : "Heuristic phoneme timing"}; ` +
    `${profile.pitch ? "natural pitch available" : "score pitch only"}. Unsupported controls are disabled.` :
    profile?.error || "Load a compatible English voicebank to enable rendering.";
  document.getElementById("ds-notice").textContent = profile?.notice || "";
  document.getElementById("ds-readme").textContent = profile?.readme || "";
}

async function refreshDsProfiles(selected) {
  let data;
  try {
    data = await jsonRequest("/api/diffsinger");
  } catch (error) {
    if (error.status === 404) {
      throw new Error(`The server at ${location.origin} is running an older app version without DiffSinger. Restart app_server.py on this port, then reload this page. Your saved line edits will be kept.`);
    }
    throw error;
  }
  dsProfiles = data.profiles;
  dsDefaults = data.defaults;
  const selector = document.getElementById("ds-profile");
  const previous = selected || selector.value;
  selector.replaceChildren(...dsProfiles.map((p) => {
    const option = el("option", { value: p.id }, p.name + (p.available ? "" : " (unsupported)"));
    option.disabled = !p.available;
    option.title = p.error || p.path;
    return option;
  }));
  if (!dsProfiles.length) selector.append(el("option", { value: "" }, "No voice profiles loaded"));
  selector.value = dsProfiles.some((p) => p.id === previous && p.available) ? previous :
    dsProfiles.find((p) => p.available)?.id || "";
  updateDsControls(true);
}

function showDsTake(take) {
  const row = take.variations[0];
  const media = document.getElementById("ds-media");
  for (const player of media.querySelectorAll("audio")) player.pause();
  media.replaceChildren(el("p", { class: "hint" },
    `${take.input.voicebank} | ${take.created_at} | ${fmt(take.total_time_s)} s total`), statusBadge(row));
  if (row.error) media.append(el("p", { class: "err" }, row.error));
  const players = el("div", { class: "players" });
  for (const [kind, label] of [["mix", "Vocal + chords"], ["dry", "Dry vocal"]]) {
    if (row.files[kind]) players.append(el("label", {}, label,
      el("audio", { controls: "", preload: "none", src: row.files[kind], "aria-label": `DiffSinger ${label}` })));
  }
  const links = el("div", { class: "download-links" });
  for (const [kind, label] of [["dry", "Dry WAV"], ["mix", "Accompanied WAV"], ["midi", "MIDI"],
    ["musicxml", "MusicXML"], ["melody", "Score JSON"]]) {
    if (row.files[kind]) links.append(el("a", { href: row.files[kind], download: "" }, label));
  }
  links.append(el("a", { href: take.manifest_url, download: "" }, "Take & settings JSON"));
  media.append(players, links);
  appendStemMedia(media, row);
  if (take.warnings?.length) media.append(el("ul", { class: "warnings" },
    ...take.warnings.map((w) => el("li", {}, w))));
  dsFreshness();
}

async function openRenderWorkspace() {
  const request = ++dsOpenRequest;
  const sessionId = currentSession?.id;
  document.getElementById("ds-export").disabled = dsExporting || !currentSession;
  const summary = document.getElementById("ds-song-summary");
  const scope = document.getElementById("ds-scope");
  const previousScope = scope.value;
  scope.replaceChildren(el("option", { value: "song" }, "Whole edited song"));
  if (currentSession) {
    const lyrics = lineDrafts.map((draft, index) => lineLyrics(draft, index));
    document.getElementById("ds-song-title").textContent =
      `${currentSession.input.bpm} BPM | ${currentSession.tonality?.name || "Saved key"} | ${lyrics.length} lines`;
    summary.replaceChildren(el("ol", {}, ...lyrics.map((text) => el("li", {}, text))),
      el("p", { class: "hint" }, "Uses each line's latest edits and selected phrasing, not the unedited generated ideas. A bar is added only if needed to fit a pickup without overlapping notes."));
    scope.append(...lyrics.map((_, index) => el("option", { value: index }, `Line ${index + 1} only`)));
    if (Array.from(scope.options).some((o) => o.value === previousScope)) scope.value = previousScope;
  }
  document.getElementById("render-back").disabled = !currentSession;
  let saved = null;
  try {
    if (dsPreferenceSession !== sessionId) {
      saved = sessionId ? JSON.parse(localStorage.getItem(dsStorageKey(sessionId)) || "null") : null;
      dsPreferenceSession = sessionId;
      dsLastTake = null;
      dsLastSignature = null;
      document.getElementById("ds-media").replaceChildren(el("p", { class: "muted" },
        "Render a take to hear your edited score. Every recording is saved separately."));
    }
    if (!dsProfiles.length || saved) await refreshDsProfiles(saved?.profile_id);
    if (request !== dsOpenRequest || currentSession?.id !== sessionId) return;
    if (saved) {
      for (const node of document.querySelectorAll("[data-setting]")) {
        node.value = saved.settings?.[node.dataset.setting] ?? dsDefaults[node.dataset.setting];
      }
      if (saved.settings?.mode !== undefined) document.getElementById("ds-mode").value = saved.settings.mode;
      if (Array.from(scope.options).some((o) => o.value === saved.scope)) scope.value = saved.scope;
    }
    updateDsControls();
    if (!dsRendering) dsMessage("ds-status", !currentSession ? "Prepare a song on tab 1 first." :
      dsProfile()?.available ? "Ready. Render a snapshot of your edited score." : "Load an English DiffSinger voice profile to begin.");
    if (saved?.take_id) {
      if (!/^session_[0-9a-f]{32}$/.test(saved.take_id)) throw new Error("Invalid saved take reference.");
      const take = await jsonRequest(`/api/sessions/${saved.take_id}`);
      if (request !== dsOpenRequest || currentSession?.id !== sessionId) return;
      if (take.input.engine !== "diffsinger" || take.input.source_session !== sessionId) {
        throw new Error("Saved take does not belong to this song.");
      }
      dsLastTake = take;
      dsLastSignature = saved.signature;
      showDsTake(take);
    }
    dsFreshness();
  } catch (error) {
    dsMessage("ds-status", `Could not load DiffSinger workspace: ${error.message}`, true);
  }
}

document.getElementById("ds-profile").addEventListener("change", () => {
  updateDsControls(true);
  saveDsPreferences();
  dsFreshness();
});
document.getElementById("diffsinger-form").addEventListener("change", (event) => {
  if (event.target.id === "ds-profile") return;
  updateDsControls();
  saveDsPreferences();
  dsFreshness();
});
document.getElementById("ds-open-loader").addEventListener("click", () => {
  document.getElementById("ds-voices-panel").open = true;
  document.getElementById("ds-folder").focus();
});
document.getElementById("ds-load-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.getElementById("ds-load");
  button.disabled = true;
  dsMessage("ds-load-status", "Checking voicebank files and compatibility...");
  try {
    const profile = await jsonRequest("/api/diffsinger/profiles", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: document.getElementById("ds-folder").value })
    });
    await refreshDsProfiles(profile.id);
    saveDsPreferences();
    dsFreshness();
    dsMessage("ds-load-status", `Loaded ${profile.name}. Read its credits and terms before publishing.`);
  } catch (error) {
    dsMessage("ds-load-status", `Could not load profile: ${error.message}`, true);
  } finally {
    button.disabled = false;
  }
});
document.getElementById("ds-export").addEventListener("click", async () => {
  if (!currentSession || dsExporting) return;
  const sessionId = currentSession.id;
  const scope = document.getElementById("ds-scope").value;
  const payload = { ...dsScore(), ...(scope === "song" ? {} : { line_index: Number(scope) }) };
  dsExporting = true;
  updateDsControls();
  dsMessage("ds-export-status", "Exporting the edited vocal score...");
  try {
    const data = await jsonRequest(`/api/sessions/${sessionId}/export-openutau`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
    });
    const url = URL.createObjectURL(new Blob([data.content], { type: "application/octet-stream" }));
    const link = el("a", { href: url, download: data.filename });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    dsMessage("ds-export-status", `Downloaded ${data.filename}. Open it in OpenUtau and select a singer for each track.` +
      (data.warnings.length ? ` ${data.warnings.join(" ")}` : ""));
  } catch (error) {
    dsMessage("ds-export-status", `OpenUtau export failed: ${error.message}`, true);
  } finally {
    dsExporting = false;
    updateDsControls();
  }
});
document.getElementById("diffsinger-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!currentSession || dsRendering || !dsProfile()?.available) return;
  stopPreview();
  pausePlayers();
  const sessionId = currentSession.id;
  const payload = dsPayload();
  const signature = JSON.stringify(payload);
  const saved = { profile_id: payload.profile_id, settings: payload.settings,
    scope: document.getElementById("ds-scope").value };
  dsRendering = true;
  updateDsControls();
  const start = Date.now();
  const update = () => dsMessage("ds-status",
    `Rendering DiffSinger on CPU... ${Math.floor((Date.now() - start) / 1000)} s. Keep this browser tab open. Changes will not alter this snapshot.`);
  update();
  const timer = setInterval(update, 1000);
  try {
    const take = await jsonRequest(`/api/sessions/${sessionId}/render-diffsinger`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
    });
    if (take.input.source_session !== sessionId || take.input.engine !== "diffsinger") {
      throw new Error("The returned take does not match this render request.");
    }
    validateRenderedHarmonies(take.variations[0], payload.lines
      .filter((_, index) => payload.line_index === undefined || payload.line_index === index)
      .flatMap((line) => line.harmonies));
    if (currentSession?.id === sessionId) {
      dsLastTake = take;
      dsLastSignature = signature;
      showDsTake(take);
      saveDsPreferences();
    } else {
      localStorage.setItem(dsStorageKey(sessionId), JSON.stringify({ ...saved, take_id: take.id, signature }));
    }
    const row = take.variations[0];
    dsMessage("ds-status", row.status === "ok" ? "Take saved. Listen or download below." :
      `Render failed: ${row.error}. The failed take and score were saved.`, row.status !== "ok");
  } catch (error) {
    dsMessage("ds-status", `DiffSinger render failed: ${error.message}`, true);
  } finally {
    clearInterval(timer);
    dsRendering = false;
    updateDsControls();
  }
});
