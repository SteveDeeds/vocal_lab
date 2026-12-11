let melodyTemplates = [];
let templateDraft = null;
let templateDirty = false;
let templateSelectedNote = -1;
let templateDrag = null;
let templateUnit = 36;
let templateSaving = false;
const templateRoll = document.getElementById("template-roll");
const templateSelector = document.getElementById("template-select");

function templateMessage(message, error = false) {
  const status = document.getElementById("template-status");
  status.textContent = message;
  status.classList.toggle("error", error);
}

function refreshIdeaOptions() {
  if (!currentSession) return;
  const value = custom?.template?.id || `source:${custom?.source_id}`;
  const legacy = currentSession.variations.filter((row) => !row.template);
  ideaSelect.replaceChildren(
    ...melodyTemplates.map((row) => el("option", { value: row.id },
      `${row.name}${row.builtin ? "" : " (saved)"}`)),
    ...legacy.map((row) => el("option", { value: `source:${row.id}` }, `${row.name} (session idea)`))
  );
  ideaSelect.value = value;
}

function refreshTemplatePicker() {
  templateSelector.replaceChildren(el("option", { value: "", disabled: "" }, "Unsaved melody"),
    ...melodyTemplates.map((row) => el("option", { value: row.id },
      `${row.name}${row.builtin ? " (built-in)" : ""}`)));
  templateSelector.value = templateDraft?.id || "";
}

async function loadMelodyTemplates() {
  if (!document.getElementById("template-tonic").options.length) {
    document.getElementById("template-tonic").replaceChildren(
      ...NOTE_NAMES.map((name, pc) => el("option", { value: pc }, name)));
    document.getElementById("template-note-pitch").replaceChildren(
      ...Array.from({ length: 128 }, (_, midi) => el("option", { value: midi }, pitchName(midi))));
  }
  const data = await jsonRequest("/api/melody-templates");
  if (!Array.isArray(data.templates) || !data.templates.length) throw new Error("The melody library is empty or invalid.");
  melodyTemplates = data.templates;
  refreshTemplatePicker();
  refreshIdeaOptions();
}

function mayReplaceTemplate() {
  return !templateDirty || confirm("Discard the unsaved changes to this melody template?");
}

function openTemplate(row, dirty = false) {
  stopPreview();
  templateDraft = structuredClone(row);
  templateDirty = dirty;
  templateSelectedNote = -1;
  for (const [id, value] of Object.entries({
    "template-name": row.name, "template-tonic": row.tonic_pc, "template-mode": row.mode,
    "template-bars": row.length_eighths / 8, "template-description": row.description
  })) document.getElementById(id).value = value;
  refreshTemplatePicker();
  renderTemplateRoll();
  selectTemplateNote(-1);
  templateMessage(dirty ? "Unsaved melody. Review its notes, rules, and priorities, then Save melody." :
    row.builtin ? "Built-in melody. Saving edits creates your own reusable copy." : "Saved on this computer; available to every song.");
}

function openTemplateWorkspace() {
  if (!templateDraft && melodyTemplates.length) openTemplate(melodyTemplates[0]);
  else if (templateDraft) renderTemplateRoll();
}

function validateTemplateDraft(row) {
  if (!row.name.trim() || row.name.length > 80) throw new Error("Give the melody a name of 1-80 characters.");
  if (!Number.isInteger(row.length_eighths / 8) || row.length_eighths < 8 || row.length_eighths > 128) {
    throw new Error("Use 1-16 whole bars.");
  }
  if (!row.notes.length || row.notes.length > 256) throw new Error("A melody needs 1-256 notes.");
  let end = -8;
  for (const [index, note] of row.notes.entries()) {
    if (!Number.isInteger(note.midi) || note.midi < 0 || note.midi > 127 ||
        !Number.isFinite(note.start_eighth) || !Number.isFinite(note.eighths) ||
        note.start_eighth !== snap(note.start_eighth) || note.eighths !== snap(note.eighths) ||
        note.eighths < 0.5 || note.start_eighth < end || note.start_eighth + note.eighths > row.length_eighths) {
      throw new Error(`Note ${index + 1} must fit inside the melody or its one-bar pickup without overlaps, on the sixteenth-note grid.`);
    }
    end = note.start_eighth + note.eighths;
  }
}

function markTemplateChanged() {
  stopPreview();
  templateDirty = true;
  templateMessage("Unsaved changes. Save melody to keep them in the reusable library.");
}

function renderTemplateRoll() {
  if (!templateDraft) return;
  const left = templateRoll.scrollLeft, top = templateRoll.scrollTop;
  const notes = templateDraft.notes;
  const high = Math.max(79, ...notes.map((note) => note.midi));
  const low = Math.min(48, ...notes.map((note) => note.midi));
  const length = Math.max(8, templateDraft.length_eighths || 8);
  templateUnit = Math.min(48, Math.max(18, (templateRoll.clientWidth - 84) / (length + 8)));
  const width = (length + 8) * templateUnit;
  const stage = el("div", { class: "roll-stage", "data-high": high,
    style: `width:${68 + width}px;height:${32 + (high - low + 1) * 24}px` });
  const ruler = el("div", { class: "roll-ruler" }, el("div", { class: "ruler-corner" }, "PITCH"));
  for (let t = -8; t < length; t += 8) ruler.append(el("span", { class: "bar-label",
    style: `left:${68 + (t + 8) * templateUnit}px;width:${8 * templateUnit}px` },
    t < 0 ? "Pickup" : `Bar ${t / 8 + 1}`));
  stage.append(ruler);
  const scale = templateDraft.mode === "minor" ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11];
  for (let midi = high; midi >= low; midi--) {
    const black = [1, 3, 6, 8, 10].includes(midi % 12);
    const inScale = scale.includes((midi - templateDraft.tonic_pc + 12) % 12);
    stage.append(el("div", { class: `pitch-row${black ? " black-key" : ""}${inScale ? " in-scale" : ""}`,
      style: `top:${32 + (high - midi) * 24}px` },
      el("div", { class: "pitch-key" }, pitchName(midi))));
  }
  const grid = el("div", { class: "beat-grid", style: `width:${width}px;
    background-size:${templateUnit}px 100%;
    background-image:linear-gradient(to right,#d0d5e538 1px,transparent 1px)` });
  for (let t = 0; t < length + 8; t += 8) grid.append(el("div", { class: "bar-line", style: `left:${t * templateUnit}px` }));
  stage.append(grid);
  for (const [index, note] of notes.entries()) {
    stage.append(el("button", { type: "button", "data-index": index,
      class: `roll-note editable template-note priority-${note.priority}${index === templateSelectedNote ? " selected" : ""}${templateDrag?.moving && index === templateDrag.index ? " template-drop-target" : ""}`,
      "aria-pressed": String(index === templateSelectedNote),
      "aria-label": `Note ${index + 1}, ${pitchName(note.midi)}, beat ${note.start_eighth / 2}, length ${note.eighths / 2}, ${note.rule}, priority ${note.priority}`,
      style: `left:${68 + (note.start_eighth + 8) * templateUnit + 1}px;top:${34 + (high - note.midi) * 24}px;width:${note.eighths * templateUnit - 2}px` },
    el("span", { class: "syllable" }, `${note.priority} ${note.rule}`),
    el("span", { class: "resize-handle", "aria-hidden": "true", title: "Drag to change length" })));
  }
  if (templateDrag?.moving) {
    const note = notes[templateDrag.index];
    stage.append(el("div", { class: `roll-note template-drag-ghost priority-${note.priority}`, "aria-hidden": "true",
      style: `left:${templateDrag.ghostLeft}px;top:${templateDrag.ghostTop}px;width:${note.eighths * templateUnit - 2}px` },
    el("span", { class: "syllable" }, `${note.priority} ${note.rule}`)));
  }
  stage.append(el("div", { class: "playhead", hidden: "" }));
  templateRoll.replaceChildren(stage);
  templateRoll.scrollLeft = left;
  templateRoll.scrollTop = top;
  document.getElementById("template-summary").textContent =
    `${notes.length} target notes / up to ${notes.reduce((n, note) => n + note.eighths * 2, 0)} syllables at sixteenth-note resolution`;
}

function selectTemplateNote(index) {
  templateSelectedNote = index;
  const note = templateDraft?.notes[index];
  document.getElementById("template-note-selection").textContent = note
    ? `Target note ${index + 1}: ${pitchName(note.midi)}` : "New target note";
  document.getElementById("template-apply-note").textContent = note ? "Apply note" : "Add note";
  document.getElementById("template-remove-note").disabled = !note;
  const last = templateDraft?.notes.at(-1);
  const values = note || { midi: last?.midi ?? 60, start_eighth: last ? last.start_eighth + last.eighths : 0,
    eighths: 2, rule: "scale", priority: 2 };
  for (const [id, value] of Object.entries({
    "template-note-pitch": values.midi, "template-note-start": values.start_eighth / 2,
    "template-note-length": values.eighths / 2, "template-note-rule": values.rule,
    "template-note-priority": values.priority
  })) document.getElementById(id).value = value;
  for (const node of templateRoll.querySelectorAll(".template-note")) {
    const selected = Number(node.dataset.index) === index;
    node.classList.toggle("selected", selected);
    node.setAttribute("aria-pressed", String(selected));
  }
}

function putTemplateNote(note, index = templateSelectedNote) {
  if (!templateDraft) throw new Error("Create or select a melody first.");
  const notes = templateDraft.notes.filter((_, i) => i !== index);
  notes.push(note);
  notes.sort((a, b) => a.start_eighth - b.start_eighth);
  validateTemplateDraft({ ...templateDraft, name: templateDraft.name || "Untitled melody", notes });
  templateDraft.notes = notes;
  markTemplateChanged();
  templateSelectedNote = notes.indexOf(note);
  renderTemplateRoll();
  selectTemplateNote(templateSelectedNote);
}

function swapTemplateNotes(originalNotes, originalIndex, center) {
  const notes = structuredClone(originalNotes);
  let index = originalIndex;
  const held = notes[index];
  while (index < notes.length - 1 &&
      center >= originalNotes[index + 1].start_eighth + originalNotes[index + 1].eighths / 2) {
    const next = notes[index + 1];
    const gap = next.start_eighth - held.start_eighth - held.eighths;
    next.start_eighth = held.start_eighth;
    held.start_eighth = next.start_eighth + next.eighths + gap;
    notes[index] = next;
    notes[++index] = held;
  }
  while (index > 0 &&
      center <= originalNotes[index - 1].start_eighth + originalNotes[index - 1].eighths / 2) {
    const previous = notes[index - 1];
    const gap = held.start_eighth - previous.start_eighth - previous.eighths;
    held.start_eighth = previous.start_eighth;
    previous.start_eighth = held.start_eighth + held.eighths + gap;
    notes[index] = previous;
    notes[--index] = held;
  }
  return { notes, index };
}

document.getElementById("template-settings").addEventListener("input", (event) => {
  if (!templateDraft) return;
  const fields = { "template-name": "name", "template-tonic": "tonic_pc", "template-mode": "mode",
    "template-bars": "length_eighths", "template-description": "description" };
  const field = fields[event.target.id];
  if (!field) return;
  templateDraft[field] = field === "length_eighths" ? Number(event.target.value) * 8 :
    field === "tonic_pc" ? Number(event.target.value) : event.target.value;
  markTemplateChanged();
  if (["length_eighths", "tonic_pc", "mode"].includes(field)) renderTemplateRoll();
});

document.getElementById("template-settings").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!templateDraft || templateSaving) return;
  const draft = templateDraft;
  const signature = JSON.stringify(draft);
  let saved = null;
  try {
    validateTemplateDraft(draft);
    if (!draft.builtin && draft.id && !confirm("Update this saved melody? Existing song drafts keep their original snapshot.")) return;
    templateSaving = true;
    document.getElementById("template-save").disabled = true;
    templateMessage("Saving melody to the local library...");
    const payload = structuredClone(draft);
    if (payload.builtin) delete payload.id;
    saved = await jsonRequest("/api/melody-templates", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
    });
    await loadMelodyTemplates();
    if (templateDraft === draft && JSON.stringify(draft) === signature) {
      openTemplate(saved);
      templateMessage(`Saved "${saved.name}". Back to phrasing, choose the next Working line (or any line), select this Melody template, then Generate line.`);
    } else if (templateDraft === draft) {
      templateDraft.id = saved.id;
      templateDraft.builtin = false;
      refreshTemplatePicker();
      templateMessage("The saved snapshot is in the library. Your newer changes are still unsaved.");
    }
  } catch (error) {
    templateMessage(saved
      ? `Melody saved, but the library could not refresh: ${error.message}. Reload before saving another copy; your editor state is unchanged.`
      : `Could not save melody: ${error.message}`, true);
  } finally {
    templateSaving = false;
    document.getElementById("template-save").disabled = false;
  }
});

templateSelector.addEventListener("change", () => {
  if (!mayReplaceTemplate()) {
    templateSelector.value = templateDraft?.id || "";
    return;
  }
  const row = melodyTemplates.find((row) => row.id === templateSelector.value);
  if (row) openTemplate(row);
});
document.getElementById("template-new").addEventListener("click", () => {
  if (mayReplaceTemplate()) openTemplate({ name: "Untitled melody", description: "", tonic_pc: 0,
    mode: "major", length_eighths: 32, notes: [] }, true);
});
document.getElementById("template-copy").addEventListener("click", () => {
  if (!templateDraft) return;
  const copy = { ...structuredClone(templateDraft), name: `${templateDraft.name} copy`.slice(0, 80), builtin: false };
  delete copy.id;
  openTemplate(copy, true);
});
document.getElementById("template-add-note").addEventListener("click", () => selectTemplateNote(-1));
document.getElementById("template-remove-note").addEventListener("click", () => {
  if (!templateDraft || templateSelectedNote < 0) return;
  templateDraft.notes.splice(templateSelectedNote, 1);
  markTemplateChanged();
  templateSelectedNote = -1;
  renderTemplateRoll();
  selectTemplateNote(-1);
});
document.getElementById("template-note-editor").addEventListener("submit", (event) => {
  event.preventDefault();
  try {
    putTemplateNote({
      midi: Number(document.getElementById("template-note-pitch").value),
      start_eighth: Number(document.getElementById("template-note-start").value) * 2,
      eighths: Number(document.getElementById("template-note-length").value) * 2,
      rule: document.getElementById("template-note-rule").value,
      priority: Number(document.getElementById("template-note-priority").value)
    });
  } catch (error) {
    templateMessage(error.message, true);
  }
});

templateRoll.addEventListener("pointerdown", (event) => {
  if (!templateDraft || event.button !== 0) return;
  const node = event.target.closest(".template-note");
  if (!node) {
    const bounds = templateRoll.querySelector(".roll-stage")?.getBoundingClientRect();
    if (!bounds || event.clientX < bounds.left + 68 || event.clientY < templateRoll.getBoundingClientRect().top + 32) return;
    const high = Number(templateRoll.firstElementChild.dataset.high);
    const start = Math.floor((event.clientX - bounds.left - 68) / templateUnit * 2) / 2 - 8;
    const midi = high - Math.floor((event.clientY - bounds.top - 32) / 24);
    try {
      putTemplateNote({ midi, start_eighth: start, eighths: 2, rule: "scale", priority: 2 }, -1);
    } catch (error) {
      templateMessage(error.message, true);
    }
    return;
  }
  event.preventDefault();
  stopPreview();
  selectTemplateNote(Number(node.dataset.index));
  node.focus({ preventScroll: true });
  const bounds = node.getBoundingClientRect();
  templateDrag = { pointer: event.pointerId, index: templateSelectedNote, originalIndex: templateSelectedNote,
    notes: structuredClone(templateDraft.notes), x: event.clientX, y: event.clientY, moving: false,
    grabX: event.clientX - bounds.left, grabY: event.clientY - bounds.top,
    resize: Boolean(event.target.closest(".resize-handle")), original: { ...templateDraft.notes[templateSelectedNote] },
    wasDirty: templateDirty };
  templateRoll.setPointerCapture(event.pointerId);
});
templateRoll.addEventListener("pointermove", (event) => {
  if (!templateDrag || templateDrag.pointer !== event.pointerId) return;
  const { original, resize, originalIndex } = templateDrag;
  const delta = snap((event.clientX - templateDrag.x) / templateUnit);
  let notes = structuredClone(templateDrag.notes);
  let index = originalIndex;
  let note = notes[index];
  if (resize) {
    const max = notes[index + 1]?.start_eighth ?? templateDraft.length_eighths;
    note.eighths = clamp(original.eighths + delta, 0.5, max - original.start_eighth);
  } else {
    const center = original.start_eighth + original.eighths / 2 + delta;
    ({ notes, index } = swapTemplateNotes(templateDrag.notes, originalIndex, center));
    note = notes[index];
    if (index === originalIndex) {
      const min = index ? notes[index - 1].start_eighth + notes[index - 1].eighths : -8;
      const max = notes[index + 1]?.start_eighth ?? templateDraft.length_eighths;
      note.start_eighth = clamp(original.start_eighth + delta, min, max - original.eighths);
    }
    note.midi = clamp(original.midi - Math.round((event.clientY - templateDrag.y) / 24), 0, 127);
    const stage = templateRoll.firstElementChild.getBoundingClientRect();
    templateDrag.ghostLeft = event.clientX - stage.left - templateDrag.grabX;
    templateDrag.ghostTop = event.clientY - stage.top - templateDrag.grabY;
  }
  templateDraft.notes = notes;
  templateDrag.index = index;
  templateSelectedNote = index;
  templateDrag.moving = !resize && (event.clientX !== templateDrag.x || event.clientY !== templateDrag.y);
  if (JSON.stringify(notes) !== JSON.stringify(templateDrag.notes)) markTemplateChanged();
  else {
    if (templateDirty && !templateDrag.wasDirty) templateMessage("Drag returned to the original melody.");
    templateDirty = templateDrag.wasDirty;
  }
  renderTemplateRoll();
  selectTemplateNote(index);
});
for (const type of ["pointerup", "pointercancel"]) templateRoll.addEventListener(type, (event) => {
  if (!templateDrag || event.pointerId !== templateDrag.pointer) return;
  if (type === "pointercancel") {
    templateDraft.notes = templateDrag.notes;
    templateDirty = templateDrag.wasDirty;
    templateMessage("Drag cancelled; target note restored.");
  }
  templateRoll.releasePointerCapture(event.pointerId);
  templateDrag = null;
  renderTemplateRoll();
  selectTemplateNote(templateSelectedNote);
  templateRoll.querySelector(`[data-index="${templateSelectedNote}"]`)?.focus({ preventScroll: true });
});
templateRoll.addEventListener("focusin", (event) => {
  const node = event.target.closest(".template-note");
  if (node) selectTemplateNote(Number(node.dataset.index));
});
templateRoll.addEventListener("keydown", (event) => {
  if (!event.target.matches(".template-note") || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const index = Number(event.target.dataset.index);
  const note = { ...templateDraft.notes[index] };
  if (event.key === "ArrowUp" || event.key === "ArrowDown") note.midi += event.key === "ArrowUp" ? 1 : -1;
  else if (event.shiftKey) note.eighths += event.key === "ArrowRight" ? 0.5 : -0.5;
  else note.start_eighth += event.key === "ArrowRight" ? 0.5 : -0.5;
  try {
    putTemplateNote(note, index);
    templateRoll.querySelector(`[data-index="${templateSelectedNote}"]`).focus({ preventScroll: true });
  } catch (error) {
    templateMessage(error.message, true);
  }
});

document.getElementById("save-melody").addEventListener("click", () => {
  if (!custom || !mayReplaceTemplate()) return;
  const index = Number(lineSelect.value);
  const window = lineWindow(custom, index);
  const key = custom.tonality || currentSession.tonality;
  if (!key) {
    editorMessage("This older song has no reference key. Start phrasing again before saving a melody.", true);
    return;
  }
  const draft = { name: `Line ${index + 1} melody`, description: `Saved from: ${lineLyrics(custom, index)}`.slice(0, 500),
    tonic_pc: key.tonic_pc, mode: key.mode, length_eighths: Math.ceil((window.end - window.start) / 8) * 8,
    notes: custom.syllables.filter((note) => note.line_index === index).map((note) => ({
      midi: note.midi, start_eighth: note.start_eighth - window.start, eighths: note.eighths,
      rule: note.rule || "scale", priority: note.priority || 2
    })) };
  goToPage("templates");
  openTemplate(draft, true);
});
document.getElementById("templates-tab").addEventListener("click", () => goToPage("templates"));
document.getElementById("templates-back").addEventListener("click", () => goToPage(currentSession ? "ideas" : "inputs"));
window.addEventListener("beforeunload", (event) => {
  if (templateDirty) {
    event.preventDefault();
    event.returnValue = "";
  }
});

document.getElementById("template-preview").addEventListener("click", async () => {
  stopPreview();
  pausePlayers();
  const request = previewRequest;
  try {
    if (!templateDraft) throw new Error("Choose a melody first.");
    validateTemplateDraft(templateDraft);
    const bpm = Number(document.getElementById("template-bpm").value);
    if (!Number.isFinite(bpm) || bpm < 40 || bpm > 200) throw new Error("Preview BPM must be between 40 and 200.");
    audioContext ??= new AudioContext();
    await audioContext.resume();
    if (request !== previewRequest || document.getElementById("templates-page").hidden) return;
    document.getElementById("template-preview").disabled = true;
    document.getElementById("template-stop").disabled = false;
    const start = audioContext.currentTime + 0.08, seconds = 30 / bpm;
    const offset = Math.min(0, templateDraft.notes[0].start_eighth);
    const flute = audioContext.createPeriodicWave(new Float32Array(5), new Float32Array([0, 1, .15, .08, .035]));
    for (const note of templateDraft.notes) previewVoice(note.midi,
      start + (note.start_eighth - offset) * seconds, note.eighths * seconds, flute, .19, .025);
    const playhead = templateRoll.querySelector(".playhead");
    const tick = () => {
      const position = Math.max(0, (audioContext.currentTime - start) / seconds) + offset + 8;
      if (position >= templateDraft.length_eighths + 8) {
        stopPreview();
        templateMessage("Target melody preview finished.");
        return;
      }
      playhead.hidden = false;
      playhead.style.left = `${68 + position * templateUnit}px`;
      previewFrame = requestAnimationFrame(tick);
    };
    templateMessage("Playing the target exactly as written, before fitting to song chords or lyrics.");
    tick();
  } catch (error) {
    stopPreview();
    templateMessage(`Preview failed: ${error.message}`, true);
  }
});
document.getElementById("template-stop").addEventListener("click", () => {
  stopPreview();
  templateMessage("Target melody preview stopped.");
});
document.getElementById("template-bpm").addEventListener("input", () => stopPreview());
