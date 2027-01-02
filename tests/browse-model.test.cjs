"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const fixture = require("./fixtures/shared_projection.json");
const data = fixture.projection;
const model = require("../keybind_manager/assets/viewer/browse-model.js");

const ids = rows => rows.map(row => row.id).sort((a, b) => a - b);
const counts = options => Object.fromEntries(options.map(({label, count}) => [label, count]));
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

for (const example of fixture.cases) {
  test("Python browse parity: " + example.name, () => {
    assert.equal(typeof model.project, "function");
    const output = model.project(data, stateFor(example.filter));
    assert.equal(output.error, null);
    assert.deepEqual(ids(output.rows), example.rowIds);
    for (const name of ["device", "source", "setIn", "modifier", "key"]) {
      assert.deepEqual(counts(output.facets[name + "s"]), example[name + "Counts"]);
    }
    const grouped = output.facets.keyGroups.map(({label, count, keys}) =>
      ({label, count, keys: counts(keys)}));
    assert.deepEqual(grouped, example.keyGroupCounts);
  });
}

test("query grammar preserves quoting, precedence, negation, field names and casefold", () => {
  assert.equal(typeof model.project, "function");
  for (const [query, expected] of [
    ['action:"toggle casting mode" OR (key:mouse4 AND NOT mod:wheeler)', [1, 4, 19]],
    ['key:"Mouse 4" OR source:"SKSE plugin" -modifier:alt', [4, 7, 16, 17, 18, 19]],
    ["(key:d OR key:a) AND NOT modifier:shift", [20, 21]],
    ["mod:Straße OR mod:STRASSE", [20, 21]],
    ["mod:STRAẞE", [20, 21]],
    ["key:a or key:g", []],
    ["setin:overwrite action:toggle", [1, 2, 3]],
    ["key:a -modifier:none", [22, 23]],
    ["key:a AND modifier:CTRL AND modifier:SHIFT", [23]]
  ]) {
    const state = stateFor({text: query});
    const output = model.project(data, state);
    assert.equal(output.error, null, query);
    assert.deepEqual(ids(output.rows), expected, query);
  }
});

test("malformed query reports its position and does not discard valid facet choices", () => {
  assert.equal(typeof model.project, "function");
  for (const [query, position] of [
    ["key:a OR", 8], ["foo:bar", 0], ["key:a )", 6], ['action:"open', 7],
    ["(key:a", 0], ["modifier:left", 0], ["key:", 0], ["()", 1]
  ]) {
    const output = model.project(data, stateFor({text: query, devices: ["Mouse"]}));
    assert.equal(output.error.pos, position, query);
    assert.ok(output.error.message);
    assert.deepEqual(ids(output.rows), [4, 7, 19]);
  }
});

test("invalid search edits retain the prior valid filter and its marginal counts", () => {
  const state = stateFor({text: "key:a OR"});
  state.lastValidQuery = "mod:strasse";
  const output = model.project(data, state);
  assert.equal(output.error.pos, 8);
  assert.deepEqual(ids(output.rows), [20, 21]);
  assert.deepEqual(counts(output.facets.devices), {Keyboard: 1, Mouse: 0, Gamepad: 1});
});

test("query casefold retains dotless I, folds Cherokee and Greek sigma, and expands ligatures", () => {
  const examples = [
    ["mod:ı", "ı", true],
    ["mod:I", "ı", false],
    ["mod:ꭰ", "Ꭰ", true],
    ["mod:Σ", "σ", true],
    ["mod:ς", "σ", true],
    ["mod:ﬃ", "ffi", true]
  ];
  for (const [text, mod, expected] of examples) {
    const parsed = model.parseQuery(text);
    assert.equal(parsed.error, null, text);
    assert.equal(parsed.matches({mod}), expected, text);
  }
});

test("default group ordering and numeric identity exactly match the Python fixture", () => {
  assert.equal(typeof model.project, "function");
  for (const group of ["Key", "Mod"]) {
    const state = stateFor();
    state.group = group;
    const output = model.project(data, state);
    const groups = output.groups.map(({identity, title, device, rowIds}) =>
      ({identity, title, device, rowIds}));
    assert.deepEqual(groups, fixture.groups[group]);
  }
  const state = stateFor({keys: ["A"]});
  const output = model.project(data, state);
  assert.deepEqual(output.groups.map(({identity, title, rowIds}) => ({identity, title, rowIds})), [
    {identity: ["Key", 30], title: "A", rowIds: [20, 22, 23]},
    {identity: ["Key", 276], title: "A", rowIds: [21]}
  ]);
});

test("column sorting reorders rows within each group and retains v1.8 tie order", () => {
  assert.equal(typeof model.project, "function");
  const state = stateFor({keys: ["A"]});
  state.sort = "action";
  state.descending = true;
  assert.deepEqual(model.project(data, state).groups[0].rowIds, [22, 23, 20]);
  state.group = "None";
  assert.deepEqual(model.project(data, state).groups[0].rowIds, [22, 23, 20, 21]);
  state.sort = "key";
  state.descending = false;
  assert.deepEqual(model.project(data, state).groups[0].rowIds, [20, 22, 23, 21]);
});

test("grouping by each additional column partitions bindings by the displayed value", () => {
  const sample = {...data, rows: data.rows.filter(row => [1, 2, 4, 6, 9, 13].includes(row.id))};
  const expected = {
    Action: {"Toggle casting mode": [1], "Toggle HUD": [2], "Cycle target": [4],
      "Toggle head tracking": [6], Activate: [9], Accept: [13]},
    Context: {"Gameplay (assumed)": [1, 2, 4, 6], Gameplay: [9], "Menu Mode": [13]},
    Source: {"MCM hotkey": [1, 2], "MCM keymap": [4, 6], "controlmap.txt": [9, 13]},
    "Set in": {Overwrite: [1, 2, 4], "Mod default": [6], "Mod file": [9, 13]}
  };
  for (const [group, groups] of Object.entries(expected)) {
    const state = stateFor();
    state.group = group;
    state.sort = "action";
    state.descending = true;
    const output = model.project(sample, state);
    assert.deepEqual(Object.fromEntries(output.groups.map(bucket => [bucket.title, ids(bucket.rows)])), groups, group);
    for (const bucket of output.groups) {
      const actions = bucket.rows.map(row => row.sort.action);
      assert.deepEqual(actions, actions.slice().sort().reverse(), group);
    }
  }
});

test("scope includes published Global rows while marginal counts describe direct scope", () => {
  assert.equal(typeof model.project, "function");
  const state = stateFor();
  state.filters.scope = [JSON.stringify(["Gameplay", "Alias"])];
  const output = model.project(data, state);
  assert.deepEqual(ids(output.rows), [22, 23, 24]);
  assert.equal(output.facets.scope.find(item => item.value === state.filters.scope[0]).count, 2);
  state.filters.scope.push(JSON.stringify(["Menu Mode", "Better Control Map"]));
  assert.deepEqual(ids(model.project(data, state).rows), [13, 22, 23, 24]);
  state.filters.scope = [JSON.stringify(["Global", null])];
  assert.deepEqual(ids(model.project(data, state).rows), [24]);
});

test("finding filters use published membership and preserve authoritative analysis", () => {
  assert.equal(typeof model.project, "function");
  const state = stateFor();
  state.filters.findings = ["conflicts", "unbound"];
  const snapshot = JSON.stringify(data);
  const output = model.project(data, state);
  assert.deepEqual(ids(output.rows), [1, 2, 4, 5, 7, 10, 14, 15, 18, 19, 26]);
  assert.equal(counts(output.facets.findings).conflicts, 9);
  assert.equal(JSON.stringify(data), snapshot);
});

test("selection retains a visible row and falls back when a filter excludes it", () => {
  assert.equal(typeof model.project, "function");
  const state = stateFor();
  state.selected = 15;
  assert.equal(model.project(data, state).selected.id, 15);
  state.filters.devices = ["Mouse"];
  assert.equal(model.project(data, state).selected.id, 4);
  state.query = "never-matches";
  assert.equal(model.project(data, state).selected, null);
});
