"use strict";

const assert = require("node:assert/strict");
const {execFile} = require("node:child_process");
const {mkdir} = require("node:fs/promises");
const {join, resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {promisify} = require("node:util");

const fixture = require("./fixtures/shared_projection.json");
const root = resolve(__dirname, "..");
const legacyPath = "SKSE/Plugins/KeybindManager/viewer.json";
const projectionPath = "SKSE/Plugins/KeybindManager/projection.json";

async function preparePackage(folder) {
  await mkdir(folder, {recursive: true});
  const script = [
    "import sys",
    "from pathlib import Path",
    "from zipfile import ZipFile",
    "from tools.package_viewer import build",
    "folder = Path(sys.argv[1])",
    "archive, preview = build(folder)",
    "with ZipFile(archive) as package:",
    "    package.extractall(folder)"
  ].join("\n");
  await promisify(execFile)(process.env.KEYBIND_PYTHON || "python", ["-c", script, folder],
    {cwd: root, timeout: 30000, windowsHide: true});
}

async function gameAdapterSmoke(cdp, profile, waitFor) {
  const folder = join(profile, "packaged-game-adapter");
  await preparePackage(folder);
  await cdp.send("Emulation.setDeviceMetricsOverride", {width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false});
  const {identifier} = await cdp.send("Page.addScriptToEvaluateOnNewDocument", {source: `
    window.mockPublication = ${JSON.stringify({legacy: fixture.legacy, projection: fixture.projection})};
    window.mockReads = [];
    window.magelight = {files: {async read(path) {
      mockReads.push(path);
      const names = ${JSON.stringify({[legacyPath]: "legacy", [projectionPath]: "projection"})};
      if (!Object.prototype.hasOwnProperty.call(names, path)) throw Error("Unexpected file request");
      const value = mockPublication[names[path]];
      if (value === undefined) throw Object.assign(Error("Missing"), {code: "not-found"});
      return typeof value === "string" ? value : JSON.stringify(value);
    }}};
  `});
  const entry = pathToFileURL(join(folder, "Magelight", "KeybindManager", "index.html")).href;
  await cdp.send("Page.navigate", {url: entry});
  await waitFor(() => cdp.evaluate(`location.href === ${JSON.stringify(entry)} && document.querySelectorAll('[data-row]').length === ${fixture.projection.rows.length}`), "packaged game projection");
  const statusRow = fixture.projection.rows.find(row => !row.severity);
  assert.ok(statusRow);
  const fullStatus = await cdp.evaluate(`(() => {
    const marker = document.querySelector('[data-row="${statusRow.id}"] .status-icon');
    return [marker.title, marker.getAttribute('aria-label')];
  })()`);
  assert.deepEqual(fullStatus, [statusRow.status, statusRow.status]);
  const first = await cdp.evaluate(`({mode: document.getElementById('app').dataset.host,
    profile: document.getElementById('profile').textContent,
    time: document.getElementById('snapshotTime').textContent,
    coverage: document.getElementById('coverageText').textContent,
    noNative: document.getElementById('saveBrowse').hidden && document.getElementById('visibility').hidden &&
      document.getElementById('includeAssumed').hidden && document.getElementById('closeApp').hidden,
    paths: mockReads})`);
  assert.equal(first.mode, "game");
  assert.match(first.profile, /Synthetic profile.*Example\.ess/);
  assert.match(first.time, /Loaded save unknown/);
  assert.match(first.coverage, /23\/27 active/);
  assert.equal(first.noNative, true);
  assert.deepEqual(first.paths, [legacyPath, projectionPath]);

  async function refresh(expression, expected, description) {
    await cdp.evaluate(`${expression}; document.getElementById('refresh').click(); true`);
    await waitFor(() => cdp.evaluate(`!document.getElementById('refresh').disabled && (${expected})`), description);
  }

  await cdp.evaluate(`document.getElementById('query').value = 'mod:"Photo Mode"';
    document.getElementById('query').dispatchEvent(new Event('input', {bubbles: true})); true`);
  const filteredCount = await cdp.evaluate("document.querySelectorAll('[data-row]').length");
  assert.ok(filteredCount > 0 && filteredCount < fixture.projection.rows.length);
  const other = structuredClone({legacy: fixture.legacy, projection: fixture.projection});
  other.legacy.profile = other.projection.profile = "Other synthetic profile";
  other.legacy.publicationId = other.projection.publicationId = "f".repeat(32);
  await refresh(`mockPublication = ${JSON.stringify(other)}`,
    `document.getElementById('profile').textContent.includes('Other synthetic profile') &&
    document.getElementById('query').value === ''`, "profile-scoped preferences");
  const original = JSON.stringify({legacy: fixture.legacy, projection: fixture.projection});
  await refresh(`mockPublication = ${original}`,
    `document.getElementById('query').value === 'mod:"Photo Mode"' &&
    document.querySelectorAll('[data-row]').length === ${filteredCount}`, "restore original profile preferences");

  await refresh("mockPublication.legacy = '{'",
    `document.getElementById('snapshotStatus').textContent.includes('Showing previous snapshot. Invalid JSON') &&
    document.querySelectorAll('[data-row]').length === ${filteredCount}`, "malformed publication retains labeled previous snapshot");
  await refresh("mockPublication.legacy = {schema: 2, unavailable: true, reason: 'selection_changed'}",
    `document.getElementById('snapshotStatus').textContent.includes('selection changed') &&
    !document.querySelector('[data-row]')`, "authoritative unavailable marker clears obsolete rows");
  await refresh(`mockPublication = ${original}`, `document.querySelectorAll('[data-row]').length === ${filteredCount}`,
    "recover full projection");
  await cdp.evaluate("document.getElementById('reset').click(); true");
  await refresh("delete mockPublication.projection",
    `document.querySelectorAll('[data-row]').length === ${fixture.legacy.binds.length} &&
    document.getElementById('snapshotStatus').textContent.includes('legacy snapshot')`, "committed legacy fallback");
  const reduced = await cdp.evaluate(`document.querySelector('[data-row]').click(); ({
    metrics: !document.querySelector('[data-finding]') && document.getElementById('issuesOnly').hidden,
    coverage: document.getElementById('coverageText').textContent,
    inspector: document.getElementById('inspectorContent').textContent,
    profile: document.getElementById('profile').textContent,
    honestStatus: [...document.querySelectorAll('[data-row] .status-icon')].every(marker =>
      marker.title === 'Status unavailable' && marker.getAttribute('aria-label') === 'Status unavailable')})`);
  assert.equal(reduced.metrics, true);
  assert.match(reduced.coverage, /23\/27 active/);
  assert.match(reduced.inspector, /source layers are unavailable/i);
  assert.match(reduced.profile, /Example\.ess/);
  assert.equal(reduced.honestStatus, true, "Legacy status markers must report unavailable status");
  await refresh("mockPublication.legacy = {...mockPublication.legacy, schema: 1}; delete mockPublication.legacy.snapshot",
    `document.getElementById('coverageText').textContent === 'Coverage details unavailable' &&
    document.getElementById('profile').textContent.includes('Profile only')`, "schema 1 coverage unavailable");
  await refresh(`mockPublication = ${original}`, `document.querySelectorAll('[data-row]').length === ${fixture.projection.rows.length}`,
    "recover from reduced compatibility mode");
  assert.deepEqual(cdp.errors, [], "Uncaught packaged game exceptions");

  await cdp.send("Page.removeScriptToEvaluateOnNewDocument", {identifier});
  const preview = pathToFileURL(join(folder, "keybind-viewer-preview.html")).href;
  await cdp.send("Page.navigate", {url: preview});
  await waitFor(() => cdp.evaluate(`location.href === ${JSON.stringify(preview)} && Boolean(document.querySelector('[data-row]'))`), "standalone synthetic preview");
  const offline = await cdp.evaluate(`({mode: document.getElementById('app').dataset.host,
    title: document.title, profile: document.getElementById('profile').textContent,
    importInput: Boolean(document.querySelector('input[type="file"], #importButton')),
    noExternal: performance.getEntriesByType('resource').every(entry => !/^https?:/i.test(entry.name)),
    scriptsInline: !document.querySelector('script[src], link[rel="stylesheet"]')})`);
  assert.equal(offline.mode, "offline");
  assert.match(offline.title, /Browser preview/);
  assert.match(offline.profile, /sample profile/);
  assert.equal(offline.importInput, false);
  assert.equal(offline.noExternal, true);
  assert.equal(offline.scriptsInline, true);
  assert.deepEqual(cdp.errors, [], "Uncaught preview exceptions");
}

module.exports = {gameAdapterSmoke};
