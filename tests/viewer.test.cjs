const test = require('node:test');
const assert = require('node:assert/strict');
const viewer = require('../keybind_manager/assets/viewer/viewer.js');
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
  assert.deepEqual(await viewer.read(host), payload);
  assert.deepEqual(viewer.validate({...payload, binds: []}).binds, []);
});

test('rejects unsupported, incomplete, stale and malformed exports', async () => {
  for (const value of [null, {...payload, schema: 2}, {schema: 1, unavailable: true},
    {...payload, binds: [{}]}, {...payload, binds: [{...row, keys: []}]}]) {
    assert.throws(() => viewer.validate(value));
  }
  await assert.rejects(viewer.read({}), /1\.12/);
  await assert.rejects(viewer.read({files: {read: async () => '{'}}));
});

test('schema 2 reads save and profile-only snapshots with explicit coverage', async () => {
  assert.deepEqual(await viewer.read({files: {read: async () => JSON.stringify(saved)}}), saved);
  const profile = {...saved, binds: [{...saved.binds[0], setIn: 'Mod file'}],
    snapshot: {...saved.snapshot, mode: 'profile', save: '', notice: 'Selected save unavailable.',
      coverage: {...saved.snapshot.coverage, saved: 0}}};
  assert.deepEqual(viewer.validate(profile), profile);
  const details = viewer.snapshotDetails(saved);
  assert.match(details.profile, /Example Profile/);
  assert.match(details.mode, /Selected save snapshot: Example save/);
  assert.match(details.mode, /Loaded save unknown/);
  assert.match(details.time, /2026-12-30 12:34:56 UTC/);
  assert.match(details.coverage, /1\/5 active/);
  assert.match(details.coverage, /2 unbound/);
  assert.match(details.coverage, /2 other inactive omitted/);
  for (const value of ['3 save-backed', '1 hidden', '4 mods unread', '2 partial mods', '3 library binds skipped', '1 warning']) {
    assert.ok(details.coverage.includes(value), value);
  }
  assert.equal(viewer.snapshotDetails(profile).mode, 'Profile-only snapshot');
  assert.equal(viewer.snapshotDetails(profile).notice, 'Selected save unavailable.');
  assert.match(viewer.snapshotDetails(payload).mode, /Profile-only snapshot/);
  assert.match(viewer.snapshotDetails(payload).coverage, /Coverage details unavailable/);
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
      assert.equal(viewer.snapshotDetails(data).time, 'Generated: 2024-02-29 12:34:56 UTC');
    }
  }
});

test('unavailable markers explain a failed scan or changed selection', async () => {
  for (const [reason, message] of [['scan_failed', /scan failed/], ['selection_changed', /selection changed/]]) {
    const host = {files: {read: async () => JSON.stringify({schema: 2, unavailable: true, reason})}};
    await assert.rejects(viewer.read(host), message);
  }
  assert.throws(() => viewer.validate({schema: 2, unavailable: true, reason: 'unknown'}), /Incompatible/);
});

test('combines mod, action, context, and chord search with device selection', () => {
  for (const query of ['photo shot', 'GLOBAL', 'ctrl+f12', 'LCtrl + F12', '']) {
    assert.ok(viewer.matches(row, query, 'All'));
  }
  assert.ok(viewer.matches(row, 'F12', 'Keyboard'));
  assert.ok(!viewer.matches(row, 'photo sprint', 'All'));
  assert.ok(!viewer.matches(row, '', 'Gamepad'));
});

test('multi-modifier shortcuts match without specifying left and right', () => {
  const chord = {...row, keys: ['LCtrl', 'RShift', 'F12']};
  assert.ok(viewer.matches(chord, 'ctrl+shift+f12', 'All'));
  assert.ok(viewer.matches(chord, 'LCtrl+RShift+F12', 'All'));
  assert.ok(!viewer.matches(chord, 'LCtrl+LShift+F12', 'All'));
});

test('chord search ignores modifier order while respecting explicit sides and the main key', () => {
  const chord = {...row, keys: ['LShift', 'RCtrl', 'F12']};
  for (const query of ['Ctrl+Shift+F12', 'photo RCtrl + Shift + F12', 'ctrl+LShift+F12',
    'RCtrl+LShift+F12', 'LShift+RCtrl+F12']) {
    assert.ok(viewer.matches(chord, query, 'Keyboard'), query);
  }
  for (const query of ['LCtrl+Shift+F12', 'Ctrl+RShift+F12', 'ctrl+ctrl+F12',
    'Ctrl+Shift+F1', 'LShift+RCtrl+F1', 'F12+Shift+Ctrl']) {
    assert.ok(!viewer.matches(chord, query, 'All'), query);
  }
});

test('unordered search also handles controller buttons and reserves explicit sides first', () => {
  const pad = {...row, device: 'Gamepad', keys: ['LB', 'RB', 'X']};
  assert.ok(viewer.matches(pad, 'RB+LB+X', 'Gamepad'));
  assert.ok(!viewer.matches(pad, 'X+LB+RB', 'Gamepad'));
  const both = {...row, keys: ['LCtrl', 'RCtrl', 'K']};
  assert.ok(viewer.matches(both, 'Ctrl+LCtrl+K', 'Keyboard'));
  assert.ok(!viewer.matches(both, 'LCtrl+LCtrl+K', 'Keyboard'));
});

test('chord search keeps literal plus keys and multi-word labels', () => {
  assert.ok(viewer.matches({...row, keys: ['LShift', 'RCtrl', '+']}, 'Ctrl+Shift++', 'All'));
  assert.ok(viewer.matches({...row, keys: ['LShift', 'RCtrl', 'Mouse 1']}, 'Ctrl+Shift+Mouse 1', 'All'));
});

test('context filter intersects device, text and selected mod', () => {
  const rows = [row, {...row, mod: 'Other'}, {...row, context: 'Gameplay'},
    {...row, device: 'Gamepad'}, {...row, action: 'Toggle menu'}];
  const result = viewer.filtered(rows, {context: 'Global', query: 'shot', device: 'Keyboard', mod: 'Photo Mode'});
  assert.deepEqual(result.binds, [row]);
  assert.deepEqual([...result.counts], [['Photo Mode', 1], ['Other', 1]]);
  assert.equal(result.total, 2);
});

test('restore selections separately per profile and forget unavailable filters', () => {
  const map = new Map();
  const store = {setItem: (k,v) => map.set(k,v), getItem: k => map.get(k)};
  const saved = {query: 'shot', device: 'Keyboard', mod: 'Photo Mode', context: 'Global'};
  const empty = {query: '', device: 'All', mod: '', context: ''};
  viewer.remember(store, 'Profile A', saved);
  assert.deepEqual(viewer.restore(store, 'Profile A', [row]), saved);
  assert.deepEqual(viewer.restore(store, 'Profile B', [row]), empty);
  assert.deepEqual(viewer.restore(store, 'Profile A', [{...row, mod: 'Other', context: 'Menu', device: 'Mouse'}]),
    {...empty, query: 'shot'});
  viewer.remember(store, 'Profile A', {...saved, query: 'unmatched'});
  assert.deepEqual(viewer.restore(store, 'Profile A', [row]), empty);
});

test('storage restrictions or damaged state never prevent browsing', () => {
  for (const store of [null, {getItem: () => '{'}, {getItem: () => '{"query":123}'}]) {
    assert.equal(viewer.restore(store, 'Profile A', [row]).query, '');
    assert.doesNotThrow(() => viewer.remember(store, 'Profile A', {}));
  }
});

test('controller navigation reaches filters, scrolling and reset without a mouse', () => {
  assert.equal(viewer.nextZone('mods', 1), 'list');
  assert.equal(viewer.nextZone('list', 1), 'context');
  assert.equal(viewer.nextZone('context', 1), 'devices');
  assert.equal(viewer.nextZone('devices', 1), 'reset');
  assert.equal(viewer.nextZone('reset', 1), 'mods');
  assert.equal(viewer.nextZone('mods', -1), 'reset');
});

test('offline import accepts the current and legacy schemas and explains invalid files', () => {
  assert.deepEqual(viewer.readBrowserSnapshot(JSON.stringify(saved)), saved);
  assert.deepEqual(viewer.readBrowserSnapshot(JSON.stringify(payload)), payload);
  assert.throws(() => viewer.readBrowserSnapshot('{'), /Invalid JSON/);
  assert.throws(() => viewer.readBrowserSnapshot(JSON.stringify({...saved, schema: 7})), /Unsupported/);
  assert.throws(() => viewer.readBrowserSnapshot(JSON.stringify({...saved, binds: null})), /Invalid key list/);
});
