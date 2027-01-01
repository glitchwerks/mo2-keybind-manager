"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const fixture = require("./fixtures/shared_projection.json");
const adapterPath = "../keybind_manager/assets/viewer/mo2-adapter.js";

function signal() {
  const listeners = [];
  return {
    connect(listener) { listeners.push(listener); },
    emit(value) { for (const listener of listeners) listener(JSON.stringify(value)); }
  };
}

function envelope(generation, capabilities = {rescan: true, inspect: true, openSource: true}) {
  const snapshot = {...fixture.projection, generation};
  const handles = Object.fromEntries(snapshot.rows.map(row => [row.id, {
    rowHandle: `row-${generation}-${row.id}`,
    sourceHandles: Array.from({length: row.layers.length + 1}, (_, index) => ({
      sourceHandle: `source-${generation}-${row.id}-${index}`, canOpen: index === 0, canLocate: true
    }))
  }]));
  return {snapshot, stamp: {session: "session", profile: snapshot.profile, saveRevision: "revision", generation},
    handles, capabilities};
}

function setup() {
  const requests = [], applied = [], notices = [];
  const host = {
    published: signal(), replied: signal(),
    ready() {}, dispatch(wire) { requests.push(JSON.parse(wire)); }
  };
  const mock = {setSnapshot(value) { applied.push(value); return true; },
    render() {}, restorePreferences() {}, setHostNotice(value) { notices.push(value); }};
  let config;
  const adapter = require(adapterPath).connect(host, options => { config = options; return mock; });
  const reply = (request, result, error = "") => host.replied.emit({requestId: request.requestId, result, error});
  return {host, adapter, requests, applied, notices, config, reply};
}

test("MO2 bridge bootstraps a stamped snapshot and uses only opaque source handles", async () => {
  const {adapter, requests, applied, config, reply} = setup();
  try {
    assert.equal(requests[0].operation, "bootstrap");
    assert.deepEqual(Object.keys(requests[0]).sort(), ["operation", "requestId"]);
    const initial = envelope(3);
    reply(requests[0], initial);
    await adapter.ready;
    assert.equal(applied[0].generation, 3);
    assert.equal(config.capabilities.openSource, true);
    const rowId = initial.snapshot.rows[0].id;
    const open = config.actions.openSource({generation: 3, rowId, sourceIndex: 0});
    const request = requests.at(-1);
    assert.deepEqual(request, {...initial.stamp, requestId: request.requestId, operation: "openSource",
      rowHandle: `row-3-${rowId}`, sourceHandle: `source-3-${rowId}-0`});
    reply(request, null);
    await open;
    await assert.rejects(config.actions.openSource({generation: 3, rowId, sourceIndex: 99}), /source/i);
    await assert.rejects(config.actions.inspect({generation: 2, rowId}), /changed|stale/i);
    assert.equal(requests.length, 2);
  } finally { adapter.dispose(); }
});

test("retired external browser operations are ignored even if an older host advertises them", async () => {
  const {adapter, requests, config, reply} = setup();
  try {
    reply(requests[0], envelope(3, {publish: true, openBrowser: true, exportHtml: true}));
    await adapter.ready;
    for (const operation of ["openBrowser", "exportHtml"]) {
      assert.equal(config.actions[operation], undefined);
      assert.equal(config.capabilities[operation], undefined);
    }
    assert.equal(config.capabilities.publish, true);
    const published = config.actions.publish({generation: 3});
    assert.equal(requests.at(-1).operation, "publish");
    reply(requests.at(-1), {});
    await published;
  } finally { adapter.dispose(); }
});

test("new publication invalidates outstanding row operations and older publications", async () => {
  const {host, adapter, requests, applied, config, reply} = setup();
  try {
    reply(requests[0], envelope(3));
    await adapter.ready;
    const rowId = fixture.projection.rows[0].id;
    const inspect = config.actions.inspect({generation: 3, rowId});
    const oldRequest = requests.at(-1);
    host.published.emit(envelope(4));
    reply(oldRequest, {details: "stale detail"});
    await assert.rejects(inspect, /changed|stale/i);
    host.published.emit(envelope(2));
    assert.equal(applied.at(-1).generation, 4);
    const invalid = envelope(5);
    invalid.stamp.session = "another window";
    host.published.emit(invalid);
    assert.equal(applied.at(-1).generation, 4);
  } finally { adapter.dispose(); }
});

test("failed scan disables stale native actions but keeps retry available", async () => {
  const {host, adapter, requests, applied, notices, config, reply} = setup();
  try {
    reply(requests[0], envelope(3));
    await adapter.ready;
    host.published.emit({...envelope(4, {rescan: true, close: true}), snapshot: null, handles: {}, notice: "Scan failed"});
    assert.equal(applied.at(-1).generation, 3);
    assert.equal(config.capabilities.openSource, undefined);
    assert.equal(notices.at(-1), "Scan failed");
    const refresh = config.refresh();
    const request = requests.at(-1);
    assert.equal(request.generation, 4);
    assert.equal(request.operation, "rescan");
    reply(request, envelope(5));
    assert.equal((await refresh).generation, 5);
    assert.equal(applied.at(-1).generation, 5, "Bridge applies authoritative mutation replies itself");
  } finally { adapter.dispose(); }
});

test("a null publication invalidates pending row replies and late snapshots at the same stamp", async () => {
  const {host, adapter, requests, config, reply, applied} = setup();
  try {
    const initial = envelope(3);
    reply(requests[0], initial);
    await adapter.ready;
    const inspect = config.actions.inspect({generation: 3, rowId: initial.snapshot.rows[0].id});
    const pending = requests.at(-1);
    host.published.emit({...initial, snapshot: null, handles: {}, capabilities: {rescan: true}});
    reply(pending, {details: "old data"});
    await assert.rejects(inspect, /changed|stale/i);
    host.published.emit(initial);
    assert.equal(config.capabilities.inspect, undefined);
    assert.equal(applied.length, 1);
  } finally { adapter.dispose(); }
});

test("preference writes serialize latest choices before closing the web dialog", async () => {
  const {adapter, requests, config, reply} = setup();
  try {
    reply(requests[0], envelope(3, {rescan: true, close: true, saveBrowsePreferences: true}));
    await adapter.ready;
    config.onPreferences({grouping: "Mod"});
    config.onPreferences({grouping: "Key"});
    config.onPreferences({grouping: "None"});
    const closing = config.close();
    assert.equal(requests.length, 2);
    assert.equal(requests[1].preferences.grouping, "Mod");
    reply(requests[1], {});
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(requests.length, 3);
    assert.equal(requests[2].preferences.grouping, "None");
    reply(requests[2], {});
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(requests.at(-1).operation, "close");
    reply(requests.at(-1), {});
    await closing;
  } finally { adapter.dispose(); }
});

test("latest preference write retries on a newer generation after a stale request error", async () => {
  const {host, adapter, requests, config, reply} = setup();
  const capabilities = {rescan: true, saveBrowsePreferences: true};
  try {
    reply(requests[0], envelope(3, capabilities));
    await adapter.ready;
    config.onPreferences({grouping: "Mod"});
    const sent = requests.at(-1);
    reply(sent, null, "Desktop projection identity changed");
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(requests.length, 2);
    host.published.emit(envelope(4, capabilities));
    assert.equal(requests.length, 3);
    assert.equal(requests[2].generation, 4);
    assert.equal(requests[2].preferences.grouping, "Mod");
    reply(requests[2], {});
    await new Promise(resolve => setImmediate(resolve));
  } finally { adapter.dispose(); }
});

test("late response to a timed-out refresh still installs current data", async context => {
  context.mock.timers.enable({apis: ["setTimeout"]});
  const {adapter, requests, config, reply, applied} = setup();
  try {
    reply(requests[0], envelope(3));
    await adapter.ready;
    const refresh = config.refresh();
    const old = requests.at(-1);
    context.mock.timers.tick(300000);
    await assert.rejects(refresh, /timed out/i);
    reply(old, envelope(4));
    assert.equal(applied.at(-1).generation, 4);
  } finally { adapter.dispose(); }
});

test("copy and folder capabilities follow trusted source location flags", async () => {
  const {adapter, requests, config, reply} = setup();
  try {
    const initial = envelope(3, {copyPath: true, showFolder: true, openSource: true});
    const row = initial.snapshot.rows.find(row => row.layers.length > 0);
    initial.handles[row.id].sourceHandles[0].canLocate = false;
    reply(requests[0], initial);
    await adapter.ready;
    assert.equal(config.rowCapability("openSource", row.id, 1), false);
    assert.equal(config.rowCapability("copyPath", row.id, 0), false);
    assert.equal(config.rowCapability("showFolder", row.id, 1), true);
    const folder = config.actions.showFolder({generation: 3, rowId: row.id, sourceIndex: 1});
    const request = requests.at(-1);
    assert.equal(request.sourceHandle, `source-3-${row.id}-1`);
    reply(request, null);
    await folder;
  } finally { adapter.dispose(); }
});
