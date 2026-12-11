const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

function source(id, bars, pickup = 0) {
  const lines = Array.from({ length: 3 }, (_, i) => ({
    start_eighth: pickup + i * bars * 8,
    end_eighth: pickup + (i + 1) * bars * 8,
  }));
  return {
    id, name: id, lines, harmonies: [],
    chords: lines.map((line) => ({
      start_eighth: line.start_eighth, eighths: bars * 8, name: id,
    })),
    syllables: lines.flatMap((line, i) => [
      { line_index: i, midi: 60, text: `${id} start`, start_eighth: line.start_eighth - pickup, eighths: 2 },
      { line_index: i, midi: 64, text: `${id} end`, start_eighth: line.end_eighth - 10, eighths: 10 },
    ]),
  };
}

function editor(sources, drafts, index) {
  const elements = new Map();
  const document = {
    addEventListener() {},
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, { addEventListener() {} });
      return elements.get(id);
    },
  };
  const context = vm.createContext({
    document, window: { addEventListener() {} }, structuredClone,
    ResizeObserver: class { observe() {} },
    fetch: () => new Promise(() => {}),
  });
  vm.runInContext(readFileSync(join(__dirname, "app.js"), "utf8"), context);
  context.fixture = { sources, drafts, index };
  vm.runInContext(`
    currentSession = { variations: fixture.sources };
    lineDrafts = fixture.drafts;
    custom = lineDrafts[fixture.index];
    lineSelect.value = String(fixture.index);
  `, context);
  return JSON.parse(JSON.stringify(vm.runInContext("displayedIdea()", context)));
}

test("first and final phrases retain full empty context bars", () => {
  const row = source("short", 2);
  const drafts = row.lines.map(() => structuredClone(row));
  const first = editor([row], drafts, 0);
  assert.equal(first.active_start, 8);
  assert.equal(first.active_end, 24);
  assert.equal(first.lines[0].end_eighth, 32);
  assert.ok(first.syllables.every((note) => note.start_eighth >= 8));
  assert.equal(first.syllables.find((note) => !note.context_bar).start_eighth, 8);
  assert.equal(first.syllables.find((note) => note.context_bar === "next").start_eighth, 24);
  const last = editor([row], drafts, 2);
  assert.equal(last.lines[0].end_eighth - last.active_end, 8);
  assert.ok(last.syllables.every((note) => note.start_eighth + note.eighths <= last.active_end));
});

test("neighboring bars use latest edits and their own template timelines, clipped at both edges", () => {
  const short = source("short", 2), long = source("long", 4);
  const previous = structuredClone(long);
  previous.syllables[1].midi = 67;
  previous.harmonies = [{ name: "Harmony above", pitches: [72, 79] }];
  const next = structuredClone(long);
  next.syllables[4].text = "edited next";
  const result = editor([short, long], [previous, short, next], 1);
  const previousNotes = result.syllables.filter((note) => note.context_bar === "previous");
  assert.deepEqual(previousNotes.map((note) => [note.midi, note.start_eighth, note.eighths]),
    [[67, 0, 8], [79, 0, 8]]);
  const nextNotes = result.syllables.filter((note) => note.context_bar === "next");
  assert.deepEqual(nextNotes.map((note) => [note.text, note.start_eighth, note.eighths]),
    [["edited next", 24, 2]]);
  assert.deepEqual(result.chords.map((chord) => [chord.name, chord.start_eighth, chord.eighths]),
    [["short", 8, 16], ["long", 0, 8], ["long", 24, 8]]);
});

test("pickups remain before the downbeat without shifting inspector-relative timing", () => {
  const row = source("pickup", 2, 1);
  const result = editor([row], row.lines.map(() => structuredClone(row)), 1);
  assert.equal(result.bar_origin, 8);
  assert.equal(result.pickup_eighths, 0);
  assert.equal(result.active_start, 8);
  assert.equal(result.active_end, 24);
  assert.equal(result.lines[0].end_eighth, 32);
  assert.equal(result.syllables.find((note) => !note.context_bar).start_eighth, 7);
  assert.equal(result.syllables.find((note) => note.context_bar === "next").start_eighth, 23);
  assert.ok(result.syllables.every((note) =>
    note.start_eighth >= 0 && note.start_eighth + note.eighths <= 32));
});

test("edited pickups in the first phrase retain editable note indices", () => {
  const row = source("short", 2);
  const draft = structuredClone(row);
  draft.syllables[0].start_eighth = -2;
  const result = editor([row], [draft, row, row], 0);
  const pickup = result.syllables.find((note) => !note.context_bar);
  assert.equal(pickup.start_eighth, 6);
  assert.equal(pickup.editor_index, 0);
  assert.equal(pickup.eighths, 2);
});
