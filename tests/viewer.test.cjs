const test = require('node:test');
const assert = require('node:assert/strict');
const viewer = require('../keybind_manager/assets/viewer/legacy-snapshot.js');
const contract = require('../keybind_manager/assets/viewer/projection-contract.js');
const row = {mod: 'Photo Mode', action: 'Take screenshot', keys: ['LCtrl', 'F12'],
             context: 'Global', device: 'Keyboard'};
const payload = {schema: 1, profile: 'Test', generatedUtc: '2026-12-20T00:00:00Z', binds: [row]};
const saved = {
  schema: 2, profile: 'Example Profile', generatedUtc: '2026-12-30T12:34:56+00:00',
  binds: [{...row, source: 'Papyrus keymap', setIn: 'Save game'}],
  snapshot: {mode: 'save', save: 'Example save', notice: '', coverage: {
    total: 5, active: 1, unbound: 2, other: 2, saved: 3, hidden: 1,
    unread: 4, partial: 2, skipped: 3, warnings: 1
  }}
};

test('reads the actual Magelight file contract and accepts an empty scan', async () => {
  const host = {files: {read: async path => {
    assert.equal(path, 'SKSE/Plugins/KeybindManager/viewer.json');
    return JSON.stringify(payload);
  }}};
  assert.deepEqual((await contract.readPublication(host, viewer.validate)).data, payload);
  assert.deepEqual(viewer.validate({...payload, binds: []}).binds, []);
});

test('rejects unsupported, incomplete, stale and malformed exports', async () => {
  for (const value of [null, {...payload, schema: 2}, {schema: 1, unavailable: true},
    {...payload, binds: [{}]}, {...payload, binds: [{...row, keys: []}]}]) {
    assert.throws(() => viewer.validate(value));
  }
  await assert.rejects(contract.readPublication({}, viewer.validate), /file access unavailable/);
  await assert.rejects(contract.readPublication({files: {read: async () => '{'}}, viewer.validate));
});

test('schema 2 reads save and profile-only snapshots with explicit coverage', async () => {
  assert.deepEqual((await contract.readPublication({files: {read: async () => JSON.stringify(saved)}}, viewer.validate)).data, saved);
  const profile = {...saved, binds: [{...saved.binds[0], setIn: 'Mod file'}],
    snapshot: {...saved.snapshot, mode: 'profile', save: '', notice: 'Selected save unavailable.',
      coverage: {...saved.snapshot.coverage, saved: 0}}};
  assert.deepEqual(viewer.validate(profile), profile);

});

test('schema 2 rejects missing or contradictory identity, rows and coverage', () => {
  const coverage = saved.snapshot.coverage;
  for (const invalid of [
    {...saved, profile: ''}, {...saved, generatedUtc: 'not a timestamp'},
    {...saved, schema: 3}, {...saved, snapshot: null},
    {...saved, snapshot: {...saved.snapshot, mode: 'loaded'}},
    {...saved, snapshot: {...saved.snapshot, save: ''}},
    {...saved, snapshot: {...saved.snapshot, mode: 'profile'}},
    {...saved, snapshot: {...saved.snapshot, mode: 'profile', save: ''}},
    {...saved, snapshot: {...saved.snapshot, notice: 123}},
    {...saved, binds: [row]}, {...saved, binds: [{...saved.binds[0], source: 5}]},
    {...saved, snapshot: {...saved.snapshot, coverage: null}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, warnings: -1}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, partial: 0.5}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, skipped: '1'}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, active: 2}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, total: 8}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, saved: 0}}},
    {...saved, snapshot: {...saved.snapshot, coverage: {...coverage, saved: 6}}}
  ]) assert.throws(() => viewer.validate(invalid), /Incompatible key list/);
});

test('rejects impossible UTC calendar dates in both export schemas', () => {
  for (const base of [payload, saved]) {
    for (const generatedUtc of ['2026-02-30T00:00:00Z', '2026-02-29T00:00:00+00:00',
      '2026-04-31T00:00:00Z', '2026-12-30T24:00:00Z', '2026-12-30T12:00:00-05:00',
      '2026-12-30T12:00:00']) {
      assert.throws(() => viewer.validate({...base, generatedUtc}), /Incompatible key list/, generatedUtc);
    }
    for (const generatedUtc of ['2024-02-29T12:34:56Z', '2024-02-29T12:34:56.123456+00:00']) {
      const data = {...base, generatedUtc};
      assert.deepEqual(viewer.validate(data), data);
    }
  }
});

test('unavailable markers explain a failed scan or changed selection', async () => {
  for (const [reason, message] of [['scan_failed', /scan failed/], ['selection_changed', /selection changed/]]) {
    const host = {files: {read: async () => JSON.stringify({schema: 2, unavailable: true, reason})}};
    await assert.rejects(contract.readPublication(host, viewer.validate), message);
  }
  assert.throws(() => viewer.validate({schema: 2, unavailable: true, reason: 'unknown'}), /Incompatible/);
});

// The portable schema 3 reader is independent of the released renderer.
const publicationId = '0123456789abcdef0123456789abcdef';
const legacyPath = 'SKSE/Plugins/KeybindManager/viewer.json';
const currentPath = 'SKSE/Plugins/KeybindManager/projection.json';

function emptyPair() {
  const snapshot = {mode: 'profile', save: '', notice: '', coverage: {
    total: 0, active: 0, unbound: 0, other: 0, saved: 0, hidden: 0,
    unread: 0, partial: 0, skipped: 0, warnings: 0
  }};
  const legacy = {schema: 2, profile: 'Synthetic', generatedUtc: '2026-12-31T00:00:00+00:00',
    binds: [], publicationId, snapshot};
  const projection = {schema: 3, profile: legacy.profile, generatedUtc: legacy.generatedUtc,
    generation: 0, publicationId, snapshot: structuredClone(snapshot), assumeDefaults: false,
    rows: [], findings: [], summary: {counts: {binds: 0, conflicts: 0, conflict_binds: 0,
      overlaps: 0, sources: 0, modifier_warnings: 0, unbound: 0, unpaired: 0, assumed: 0},
      rowIds: {conflicts: [], overlaps: [], modifier: [], unbound: [], unpaired: [], assumed: []}}, facets: {
      devices: [], sources: [], setIns: [], keys: [], keyGroups: [], modifiers: []
    }, scopes: [], groupings: {key: [], mod: []}};
  return {legacy, projection};
}

function publicationHost(legacy, projection, paths = []) {
  const files = new Map([[legacyPath, legacy], [currentPath, projection]]);
  return {files: {read: async path => {
    paths.push(path);
    if (!files.has(path) || files.get(path) === undefined) throw Error('File not found');
    return typeof files.get(path) === 'string' ? files.get(path) : JSON.stringify(files.get(path));
  }}};
}

test('portable publication accepts a matching dual export and never grants native actions', async () => {
  const {legacy, projection} = emptyPair(), paths = [];
  const result = await contract.readPublication(publicationHost(legacy, projection, paths), viewer.validate);
  assert.deepEqual(result.data, projection);
  assert.deepEqual(paths, [legacyPath, currentPath]);
  assert.equal(result.reducedReason, null);
  assert.equal(result.capabilities.fullProjection, true);
  assert.equal(result.capabilities.nativeActions, false);
  assert.equal(result.capabilities.readOnly, true);
  // The v1.8 reader accepts the same marker-bearing legacy commit file.
  assert.deepEqual(viewer.validate(legacy), legacy);
});

test('portable publication falls back to the committed legacy snapshot during interruption or downgrade', async () => {
  const {legacy, projection} = emptyPair();
  for (const current of [undefined, '{', {...projection, publicationId: 'f'.repeat(32)},
    {...projection, profile: 'Other'}, {...projection, generatedUtc: '2026-12-31T01:00:00Z'},
    {...projection, snapshot: {...projection.snapshot, notice: 'different'}},
    {...projection, snapshot: {...projection.snapshot,
      coverage: {...projection.snapshot.coverage, hidden: 1}}}]) {
    const result = await contract.readPublication(publicationHost(legacy, current), viewer.validate);
    assert.deepEqual(result.data, legacy);
    assert.ok(result.reducedReason);
    assert.equal(result.capabilities.fullProjection, false);
    assert.equal(result.capabilities.coverage, true);
    assert.equal(result.capabilities.nativeActions, false);
  }
  const oldExporter = {...legacy};
  delete oldExporter.publicationId;
  for (const old of [payload, oldExporter]) {
    const paths = [];
    const result = await contract.readPublication(publicationHost(old, projection, paths), viewer.validate);
    assert.deepEqual(result.data, old);
    assert.ok(result.reducedReason);
    assert.deepEqual(paths, [legacyPath]);
    assert.equal(result.capabilities.coverage, old.schema === 2);
  }
});

test('portable publication requires a valid legacy commit marker file even if projection exists', async () => {
  const {projection} = emptyPair();
  for (const legacy of [undefined, '{', {schema: 2, unavailable: true, reason: 'scan_failed'},
    {schema: 2, unavailable: true, reason: 'selection_changed'}]) {
    const paths = [];
    await assert.rejects(contract.readPublication(publicationHost(legacy, projection, paths), viewer.validate));
    assert.deepEqual(paths, [legacyPath]);
  }
});

test('portable offline import accepts independent schema 3 and legacy snapshots, always read-only', () => {
  const {projection} = emptyPair();
  delete projection.publicationId;
  for (const input of [projection, saved, payload]) {
    const imported = contract.readPortable(JSON.stringify(input), viewer.validate);
    assert.deepEqual(imported.data, input);
    assert.equal(imported.capabilities.nativeActions, false);
    assert.equal(imported.capabilities.fullProjection, input.schema === 3);
    assert.equal(imported.capabilities.coverage, input.schema >= 2);
  }
  for (const invalid of [null, {...projection, schema: 4}, {...projection, generation: -1},
    {...projection, generatedUtc: '2026-02-30T00:00:00Z'},
    {...projection, snapshot: {...projection.snapshot, mode: 'save'}},
    {...projection, snapshot: {...projection.snapshot, coverage: {...projection.snapshot.coverage, total: 1}}},
    {...projection, capabilities: {nativeActions: true}}]) {
    assert.throws(() => contract.readPortable(JSON.stringify(invalid), viewer.validate));
  }
  assert.throws(() => contract.readPortable('{', viewer.validate), /Invalid JSON/);
});

test('schema 3 rejects malformed rows, duplicate IDs and dangling or contradictory references', () => {
  const {projection} = require('./fixtures/shared_projection.json');

  for (const mutate of [
    value => { value.rows[0].code = '30'; },
    value => { value.rows[1].id = value.rows[0].id; },
    value => { value.rows[0].source.path = 'private'; },
    value => { value.rows[0].sourceHandle = 'opaque'; },
    value => { value.rows[0].modifierCodes.push(42); },
    value => { value.rows[0].markIds = [9999]; },
    value => { value.findings[0].rowIds.push(9999); },
    value => { value.findings[0].rowIds.pop(); },
    value => { value.summary.rowIds.conflicts.push(9999); },
    value => { value.summary.counts.conflicts = 9999; },
    value => { value.groupings.key[0].identity[1] = 9999; },
    value => { value.groupings.key[0].rowIds.push(value.groupings.key[1].rowIds[0]); },
    value => { value.facets.devices = [{label: 'Keyboard', count: -1}]; },
    value => { value.scopes[0].selectedRowIds.push(9999); }
  ]) {
    const invalid = structuredClone(projection);
    mutate(invalid);
    assert.throws(() => contract.validateProjection(invalid), /Invalid shared projection/);
  }
});

test('schema 3 requires exact conflict summary membership regardless of order', () => {
  const {projection} = require('./fixtures/shared_projection.json');

  const reordered = structuredClone(projection);
  reordered.summary.rowIds.conflicts.reverse();
  assert.deepEqual(contract.validateProjection(reordered), reordered);

  const empty = structuredClone(projection);
  empty.summary.rowIds.conflicts = [];
  empty.summary.counts.conflict_binds = 0;
  assert.throws(() => contract.validateProjection(empty), /Invalid shared projection: summary/);

  const substituted = structuredClone(projection);
  const nonConflict = projection.rows.find(row => !projection.summary.rowIds.conflicts.includes(row.id));
  substituted.summary.rowIds.conflicts[0] = nonConflict.id;
  assert.throws(() => contract.validateProjection(substituted), /Invalid shared projection: summary/);
});

test('both readers accept their actual Python publications and preserve the v1.8 parity corpus', async () => {
  const fixture = require('./fixtures/shared_projection.json');
  const {legacy, projection} = fixture;
  const host = publicationHost(legacy, projection);
  assert.deepEqual(viewer.validate(legacy), legacy);
  const current = await contract.readPublication(host, viewer.validate);
  assert.equal(current.reducedReason, null);
  assert.deepEqual(current.data.summary.counts, fixture.summary);
  assert.deepEqual(current.data.summary.rowIds, fixture.summaryRowIds);
  assert.deepEqual(current.data.rows.map(value => ({id: value.id, key: value.keyText,
    context: value.contextText, source: value.source.kind, setIn: value.setInText, status: value.status})), fixture.rowLabels);
  for (const [kind, groups] of Object.entries(fixture.groups)) {
    assert.deepEqual(current.data.groupings[kind.toLowerCase()].map(group => ({identity: group.identity,
      title: group.title, device: group.device, rowIds: group.rowIds})), groups);
  }
  assert.deepEqual(current.data.groupings.key.filter(group => group.title === 'A').map(group => group.device),
    ['Keyboard', 'Gamepad']);
  assert.deepEqual(current.data.rows.filter(value => value.query.mod === 'strasse').map(value => value.id),
    fixture.cases.find(value => value.name === 'unicode-casefold').rowIds);
  assert.deepEqual(contract.readPortable(JSON.stringify(projection), viewer.validate).data, projection);
});

test('Magelight adapter installs the exact full projection in read-only mode', async () => {
  const adapter = require('../keybind_manager/assets/viewer/magelight-adapter.js');
  const {legacy, projection} = require('./fixtures/shared_projection.json');
  const calls = [], paths = [];
  const host = publicationHost(legacy, projection, paths);
  let options;
  const controller = {
    setSnapshot: (...args) => calls.push(args),
    setHostNotice() {}
  };
  const session = adapter.connect(host, value => { options = value; return controller; });
  await session.ready;
  assert.equal(options.mode, 'game');
  assert.equal(options.actions, undefined);
  assert.equal(options.capabilities, undefined);
  assert.deepEqual(calls, [[projection, null]]);
  assert.deepEqual(paths, [legacyPath, currentPath]);
  assert.deepEqual(await options.refresh(), {projection, legacy: null});
});

test('Magelight legacy fallback preserves only available label rows and honest coverage', async () => {
  const adapter = require('../keybind_manager/assets/viewer/magelight-adapter.js');
  for (const legacy of [payload, saved]) {
    const result = await adapter.readSnapshot(publicationHost(legacy));
    assert.ok(result.legacy.notice.includes('Full projection unavailable'));
    assert.deepEqual(result.legacy.coverage, legacy.snapshot?.coverage || null);
    assert.equal(result.legacy.generatedUtc, legacy.generatedUtc);
    assert.equal(result.projection.profile, legacy.profile);
    assert.equal(result.projection.snapshot.save, legacy.snapshot?.save || '');
    assert.equal(result.projection.rows.length, legacy.binds.length);
    assert.equal(result.projection.rows[0].keyText, 'LCtrl + F12');
    assert.equal(result.projection.rows[0].mod, legacy.binds[0].mod);
    assert.deepEqual(result.projection.findings, []);
    assert.doesNotThrow(() => contract.validateProjection(result.projection));
  }
  const sameLabels = {...payload, binds: [row, {...row, device: 'Gamepad'}, {...row, action: 'Other'}]};
  const result = await adapter.readSnapshot(publicationHost(sameLabels));
  assert.equal(result.projection.groupings.key.length, 2);
  assert.deepEqual(result.projection.groupings.key.map(group => group.rowIds.length), [2, 1]);
});

test('Magelight failures are specific and authoritative unavailability is signaled', async () => {
  const adapter = require('../keybind_manager/assets/viewer/magelight-adapter.js');
  const {projection} = emptyPair();
  for (const [reason, message] of [['selection_changed', /selection changed/], ['scan_failed', /scan failed/]]) {
    await assert.rejects(adapter.readSnapshot(publicationHost({schema: 2, unavailable: true, reason}, projection)),
      error => error.unavailable === true && message.test(error.message));
  }
  await assert.rejects(adapter.readSnapshot({files: {read: async () => {
    throw Object.assign(Error('Missing'), {code: 'not-found'});
  }}}), /No export found/);
  await assert.rejects(adapter.readSnapshot({files: {read: async () => {
    throw Object.assign(Error('Disabled'), {code: 'denied'});
  }}}), /Allow KeybindManager file reads/);
  await assert.rejects(adapter.readSnapshot(publicationHost('{')), /Invalid JSON/);
  await assert.rejects(adapter.readSnapshot(publicationHost({...payload, binds: [{...row, device: 'Unknown'}]})),
    /Incompatible legacy input device/);
});

test('Magelight adapter persists browsing choices per profile and handles optional storage', async () => {
  const adapter = require('../keybind_manager/assets/viewer/magelight-adapter.js');
  const {legacy, projection} = emptyPair();
  const store = new Map();
  const storage = {getItem: key => store.get(key), setItem: (key, value) => store.set(key, value)};
  let options;
  const session = adapter.connect(publicationHost(legacy, projection), value => {
    options = value; return {setSnapshot() {}, setHostNotice() {}};
  }, {storage});
  await session.ready;
  const prefs = {query: 'sprint', issues: false, grouping: 'Mod', facets: {devices: ['Mouse']}};
  options.onPreferences(prefs, 'A');
  assert.deepEqual(options.readPreferences('A'), prefs);
  assert.equal(options.readPreferences('B'), null);
  options.onPreferences({grouping: 'Key'}, 'B');
  assert.deepEqual(options.readPreferences('A'), prefs);
  for (const value of store.keys()) store.set(value, '{');
  assert.equal(options.readPreferences('A'), null);
  const denied = adapter.connect(publicationHost(legacy, projection), value => {
    options = value; return {setSnapshot() {}, setHostNotice() {}};
  }, {storage: {getItem() { throw Error('Denied'); }, setItem() { throw Error('Denied'); }}});
  await denied.ready;
  assert.equal(options.readPreferences('A'), null);
  assert.doesNotThrow(() => options.onPreferences(prefs, 'A'));
});

test('Magelight initial and concurrent refresh requests share one file read', async () => {
  const adapter = require('../keybind_manager/assets/viewer/magelight-adapter.js');
  const {legacy, projection} = emptyPair();
  const paths = [];
  let release, options;
  const blocked = new Promise(resolve => { release = resolve; });
  const host = {files: {read: async path => {
    paths.push(path);
    if (path === legacyPath) await blocked;
    return JSON.stringify(path === legacyPath ? legacy : projection);
  }}};
  const session = adapter.connect(host, value => {
    options = value; return {setSnapshot() {}, setHostNotice() {}};
  });
  const refresh = options.refresh();
  release();
  await session.ready;
  assert.deepEqual(await refresh, {projection, legacy: null});
  assert.deepEqual(paths, [legacyPath, currentPath]);
});
