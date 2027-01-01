"use strict";

// Measure the actual shared model in Node, independently of any host or DOM.
const fs = require("node:fs");
const { performance } = require("node:perf_hooks");
const model = require("../keybind_manager/assets/viewer/browse-model.js");
const { validateProjection } = require("../keybind_manager/assets/viewer/projection-contract.js");

const fixture = JSON.parse(fs.readFileSync(0, "utf8"));
const data = validateProjection(fixture.projection);
const iterations = Number(process.argv[2]);
if (!Number.isSafeInteger(iterations) || iterations < 1) throw Error("Invalid iterations");

function stateFor(filter = {}) {
  const state = model.createState();
  state.query = filter.text || "";
  state.issues = filter.conflicts_only || false;
  for (const [old, current] of [
    ["devices", "devices"], ["keys", "keys"], ["key_groups", "keyGroups"],
    ["modifiers", "modifiers"], ["sources", "sources"], ["set_ins", "setIns"]
  ]) {
    if (filter[old]) state.filters[current] = filter[old];
  }
  return state;
}

const counts = options => Object.fromEntries(options.map(({label, count}) => [label, count]));
const groups = output => output.groups.map(({identity, title, device, rowIds}) =>
  ({identity, title, device, rowIds}));

function browse() {
  const cases = fixture.cases.map(({name, filter}) => {
    const output = model.project(data, stateFor(filter));
    if (output.error) throw Error(`Unexpected query error in ${name}`);
    const facets = output.facets;
    return {
      name, filter,
      rowIds: output.rows.map(row => row.id).sort((a, b) => a - b),
      deviceCounts: counts(facets.devices),
      sourceCounts: counts(facets.sources),
      setInCounts: counts(facets.setIns),
      modifierCounts: counts(facets.modifiers),
      keyCounts: counts(facets.keys),
      keyGroupCounts: facets.keyGroups.map(({label, count, keys}) =>
        ({label, count, keys: counts(keys)})),
      groups: groups(output)
    };
  });
  const defaultGroups = {};
  for (const kind of ["Key", "Mod"]) {
    const state = stateFor();
    state.group = kind;
    defaultGroups[kind] = groups(model.project(data, state));
  }
  return {
    cases,
    summary: data.summary,
    findings: data.findings.map(({severity, ignored, rowIds}) => ({severity, ignored, rowIds})),
    groups: defaultGroups,
    rowLabels: data.rows.map(row => ({id: row.id, key: row.keyText,
      context: row.contextText, source: row.source.kind, setIn: row.setInText, status: row.status}))
  };
}

browse();
const durations = [];
let results;
for (let i = 0; i < iterations; i++) {
  const start = performance.now();
  results = browse();
  durations.push(performance.now() - start);
}
durations.sort((a, b) => a - b);
const middle = Math.floor(durations.length / 2);
const median = durations.length % 2 ? durations[middle] : (durations[middle - 1] + durations[middle]) / 2;
process.stdout.write(JSON.stringify({results, median_ms: Number(median.toFixed(6)), node_version: process.version}));
