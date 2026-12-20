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
