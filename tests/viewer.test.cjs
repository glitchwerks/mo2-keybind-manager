const test = require('node:test');
const assert = require('node:assert/strict');
const viewer = require('../Magelight/KeybindManager/viewer.js');
const row = {mod: 'Photo Mode', action: 'Take screenshot', keys: ['LCtrl', 'F12'],
             context: 'Global', device: 'Keyboard'};
const payload = {schema: 1, profile: 'Test', generatedUtc: '2026-12-20T00:00:00Z', binds: [row]};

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
  viewer.remember(store, 'NAC', saved);
  assert.deepEqual(viewer.restore(store, 'NAC', [row]), saved);
  assert.deepEqual(viewer.restore(store, 'Stock', [row]), empty);
  assert.deepEqual(viewer.restore(store, 'NAC', [{...row, mod: 'Other', context: 'Menu', device: 'Mouse'}]),
    {...empty, query: 'shot'});
  viewer.remember(store, 'NAC', {...saved, query: 'unmatched'});
  assert.deepEqual(viewer.restore(store, 'NAC', [row]), empty);
});

test('storage restrictions or damaged state never prevent browsing', () => {
  for (const store of [null, {getItem: () => '{'}, {getItem: () => '{"query":123}'}]) {
    assert.equal(viewer.restore(store, 'NAC', [row]).query, '');
    assert.doesNotThrow(() => viewer.remember(store, 'NAC', {}));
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
