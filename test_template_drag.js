const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const element = { addEventListener() {} };
const context = vm.createContext({
  document: { getElementById: () => element },
  window: { addEventListener() {} },
  structuredClone,
  snap: (value) => Math.round(value * 2) / 2,
});
vm.runInContext(readFileSync(join(__dirname, "templates.js"), "utf8"), context);
const swap = (notes, index, center) =>
  JSON.parse(JSON.stringify(context.swapTemplateNotes(notes, index, center)));
const fixture = () => [
  { midi: 60, start_eighth: 0, eighths: 2, priority: 3, rule: "chord" },
  { midi: 64, start_eighth: 3, eighths: 4, priority: 1, rule: "scale" },
  { midi: 67, start_eighth: 8, eighths: 1, priority: 2, rule: "locked" },
];

test("adjacent swaps keep note properties, durations, rests, and total span", () => {
  const input = fixture();
  const result = swap(input, 0, 5);
  assert.equal(result.index, 1);
  assert.deepEqual(result.notes, [
    { ...input[1], start_eighth: 0 },
    { ...input[0], start_eighth: 5 },
    input[2],
  ]);
  assert.deepEqual(input, fixture());
});

test("dragging across several notes and back restores their original order and timing", () => {
  const notes = fixture();
  const right = swap(notes, 0, 8.5);
  assert.equal(right.index, 2);
  assert.deepEqual(right.notes.map((note) => [note.midi, note.start_eighth, note.eighths]),
    [[64, 0, 4], [67, 5, 1], [60, 7, 2]]);
  assert.deepEqual(swap(notes, 0, 1).notes, notes);
  const left = swap(notes, 2, 1);
  assert.equal(left.index, 0);
  assert.deepEqual(left.notes.map((note) => [note.midi, note.start_eighth, note.eighths]),
    [[67, 0, 1], [60, 2, 2], [64, 5, 4]]);
});

test("touching notes with different durations swap without overlap", () => {
  const notes = fixture().slice(0, 2);
  notes[1].start_eighth = 2;
  assert.deepEqual(swap(notes, 0, 2.5).notes, notes);
  assert.deepEqual(swap(notes, 0, 4).notes.map((note) => [note.midi, note.start_eighth, note.eighths]),
    [[64, 0, 4], [60, 4, 2]]);
});

test("template validation accepts one-bar pickups and rejects notes before it", () => {
  context.draft = { name: "Pickup", length_eighths: 8, notes: [
    { midi: 60, start_eighth: -8, eighths: 2 },
    { midi: 64, start_eighth: 0, eighths: 2 },
  ] };
  assert.doesNotThrow(() => vm.runInContext("validateTemplateDraft(draft)", context));
  context.draft.notes[0].start_eighth = -8.5;
  assert.throws(() => vm.runInContext("validateTemplateDraft(draft)", context), /one-bar pickup/);
});
