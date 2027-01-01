"use strict";

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { access, copyFile, mkdir, mkdtemp, readFile, rm } = require("node:fs/promises");
const { resolve, join, delimiter, sep } = require("node:path");
const { pathToFileURL } = require("node:url");
const { setTimeout: delay } = require("node:timers/promises");
const { test } = require("node:test");
const { gameAdapterSmoke } = require("./game-adapter-dom.cjs");

const root = resolve(__dirname, "..");
const fixture = require("./fixtures/shared_projection.json");
const assets = resolve(root, "keybind_manager/assets");
const scratch = resolve(root, ".tmp");

async function chromePath() {
  if (process.env.KEYBIND_CHROME) {
    await access(process.env.KEYBIND_CHROME);
    return process.env.KEYBIND_CHROME;
  }
  const candidates = process.platform === "win32"
    ? ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"]
    : process.platform === "darwin"
      ? ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium"]
      : [];
  for (const path of (process.env.PATH || "").split(delimiter)) {
    for (const name of ["google-chrome", "chromium", "chromium-browser", "chrome"]) {
      candidates.push(join(path, process.platform === "win32" ? `${name}.exe` : name));
    }
  }
  for (const path of candidates) {
    try { await access(path); return path; } catch (_) { /* Try the next standard installation. */ }
  }
  throw Error("Install Chrome or Chromium, or set KEYBIND_CHROME to its executable path.");
}

async function waitFor(callback, description, timeout = 15000) {
  const end = Date.now() + timeout;
  do {
    const value = await callback();
    if (value) return value;
    await delay(100);
  } while (Date.now() < end);
  throw Error(`Timed out: ${description}`);
}

function devtools(socket) {
  let sequence = 0;
  const pending = new Map();
  const errors = [];
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.id !== undefined) {
      const item = pending.get(message.id);
      if (!item) return;
      pending.delete(message.id);
      clearTimeout(item.timer);
      if (message.error) item.reject(Error(JSON.stringify(message.error)));
      else item.resolve(message.result);
    } else if (message.method === "Runtime.exceptionThrown") {
      const details = message.params.exceptionDetails;
      errors.push(details.exception?.description || details.text);
    }
  });
  socket.addEventListener("close", () => {
    for (const item of pending.values()) {
      clearTimeout(item.timer);
      item.reject(Error("Browser connection closed"));
    }
    pending.clear();
  });
  function send(method, params = {}) {
    const id = ++sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(Error(`Browser command timed out: ${method}`));
      }, 90000);
      pending.set(id, { resolve, reject, timer });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const response = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (response.exceptionDetails) {
      throw Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
    }
    return response.result.value;
  }
  return { send, evaluate, errors };
}

// Each suite uses its own browser profile and ephemeral debugging port. Nothing touches a user profile.
async function withBrowser(action) {
  await mkdir(scratch, { recursive: true });
  const profile = await mkdtemp(join(scratch, "shared-browse-chrome-"));
  let child, socket;
  try {
    child = spawn(await chromePath(), [
      "--headless=new", "--disable-gpu", "--disable-background-networking", "--disable-extensions",
      "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0",
      `--user-data-dir=${profile}`, "about:blank"
    ], { windowsHide: true, stdio: ["ignore", "ignore", "pipe"] });
    let launchError = null, diagnostics = "";
    child.on("error", error => { launchError = error; });
    child.stderr.on("data", chunk => { diagnostics = (diagnostics + chunk).slice(-4000); });
    const target = await waitFor(async () => {
      if (launchError) throw launchError;
      if (child.exitCode !== null) throw Error(`Chrome exited (${child.exitCode}): ${diagnostics}`);
      try {
        const port = Number((await readFile(join(profile, "DevToolsActivePort"), "utf8")).split(/\r?\n/)[0]);
        if (!port) return false;
        const response = await fetch(`http://127.0.0.1:${port}/json/list`);
        return (await response.json()).find(candidate => candidate.type === "page");
      } catch (_) { return false; }
    }, "isolated Chromium startup", 30000);
    socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error("Browser connection timed out")), 10000);
      socket.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
      socket.addEventListener("error", () => { clearTimeout(timer); reject(Error("Browser connection failed")); }, { once: true });
    });
    const cdp = devtools(socket);
    await cdp.send("Runtime.enable");
    await cdp.send("Page.enable");
    try {
      await action(cdp, profile);
    } finally {
      // Browser.close exits the entire isolated child, including its renderer processes.
      try { await cdp.send("Browser.close"); } catch (_) { /* Socket closes during normal shutdown. */ }
    }
  } finally {
    if (socket) socket.close();
    if (child && child.exitCode === null) {
      try { await waitFor(() => child.exitCode !== null || child.signalCode !== null, "browser closure", 5000); }
      catch (_) { child.kill(); }
    }
    // Only remove the unique profile made above, underneath the verified scratch directory.
    assert(resolve(profile).startsWith(scratch + sep));
    await rm(profile, { recursive: true, force: true, maxRetries: 6, retryDelay: 200 });
  }
}

// Native Chromium input supplements the engine-neutral synthetic DOM scenarios.
async function clickControl(cdp, selector) {
  const point = await cdp.evaluate(`(() => {
    const control = document.querySelector(${JSON.stringify(selector)});
    if (!control) return null;
    const bounds = control.getBoundingClientRect();
    const x = bounds.left + bounds.width / 2;
    const y = bounds.top + bounds.height / 2;
    const hit = document.elementFromPoint(x, y);
    return hit && control.contains(hit) ? {x, y} : null;
  })()`);
  assert.ok(point, `${selector} is clipped or obscured`);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...point });
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", button: "left", clickCount: 1, ...point });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", button: "left", clickCount: 1, ...point });
}

async function nativeInputSmoke(cdp) {
  const selector = '#metrics [data-finding="conflicts"]';
  await clickControl(cdp, selector);
  // Selection rebuilds the metrics, so move the pointer onto the replacement control.
  const point = await cdp.evaluate(`(() => {
    const bounds = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();
    return {x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2};
  })()`);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 0, y: 0 });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...point });
  await waitFor(() => cdp.evaluate(`document.querySelector(${JSON.stringify(selector)}).matches(":hover")`),
    "Pointer must hover selected finding");
  const contrast = await cdp.evaluate(`(() => {
    const button = document.querySelector(${JSON.stringify(selector)});
    const style = getComputedStyle(button);
    const luminance = css => css.match(/\\d+/g).slice(0, 3).map(Number).map(value => {
      const c = value / 255;
      return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
    }).reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
    const fg = luminance(style.color), bg = luminance(style.backgroundColor);
    return { selected: button.getAttribute("aria-pressed"), hovered: button.matches(":hover"),
      ratio: (Math.max(fg, bg) + .05) / (Math.min(fg, bg) + .05),
      fits: button.scrollWidth <= button.clientWidth + 1 };
  })()`);
  assert.equal(contrast.selected, "true");
  assert.ok(contrast.hovered && contrast.fits && contrast.ratio >= 4.5,
    `Checked finding hover is unreadable or clipped: ${JSON.stringify(contrast)}`);
  await clickControl(cdp, selector);
  await clickControl(cdp, "#query");
  assert.equal(await cdp.evaluate("document.activeElement.id"), "query", "Pointer click did not focus search");
  await cdp.send("Input.insertText", { text: "mod:STRASSE" });
  await waitFor(() => cdp.evaluate(`Array.from(document.querySelectorAll("#rows [data-row]"), row => Number(row.dataset.row)).sort().join(",") === "20,21"`),
    "native text input filters rows");
  await clickControl(cdp, "#reset");
  await waitFor(() => cdp.evaluate('document.querySelectorAll("#rows [data-row]").length === 27 && !document.querySelector("#query").value'),
    "native reset click restores all rows");
}

async function desktopActionSmoke(cdp) {
  const result = await cdp.evaluate(`(async () => {
    const calls = [], prefs = [];
    let finishOpen;
    const controller = unifiedViewer.start({mode: 'mo2', snapshot: ${JSON.stringify(fixture.projection)},
      capabilities: {openSource: true, showFolder: true, copyPath: true, inspect: true,
        clearSave: true, scanWarnings: true, coverageDetails: true, selectSave: true},
      actions: {
        openSource: args => { calls.push(['open', args]); return new Promise(resolve => { finishOpen = () => resolve({}); }); },
        copyPath: args => calls.push(['copy', args]), showFolder: args => calls.push(['folder', args]),
        inspect: () => ({details: '<untrusted details>\\nAnother line'}),
        scanWarnings: () => { calls.push(['warnings']); return {notice: 'Warnings reviewed.'}; }, coverageDetails: () => calls.push(['coverage']),
        selectSave: () => calls.push(['selectSave']), clearSave: () => calls.push(['clearSave'])
      }, rowCapability: (action, row, layer) => layer !== 0 || action !== 'openSource',
      onPreferences: value => prefs.push(value) });
    controller.restorePreferences({grouping: 'Mod', sort: 'action', descending: true,
      facets: {devices: ['Mouse']}});
    const restored = controller.state.group === 'Mod' && controller.state.sort === 'action' &&
      controller.state.descending && controller.state.filters.devices[0] === 'Mouse';
    document.getElementById('reset').click();
    const row = ${JSON.stringify(fixture.projection.rows.find(row => row.layers.length > 0).id)};
    document.querySelector('[data-row="' + row + '"]').click();
    const layer = document.querySelector('[data-action="openSource"][data-source-index="1"]');
    const winner = document.querySelector('[data-action="openSource"][data-source-index="0"]');
    layer.click();
    const disabledDuringAction = document.getElementById('saveBrowse').disabled && layer.disabled;
    document.getElementById('saveBrowse').click();
    finishOpen();
    await Promise.resolve(); await Promise.resolve();
    const emptyActionOk = document.getElementById('snapshotStatus').dataset.error !== 'true';
    document.querySelector('[data-action="inspect"]').click();
    await Promise.resolve(); await Promise.resolve();
    const modal = document.getElementById('modalBody');
    const detailsAsText = modal.textContent.includes('<untrusted details>') && !modal.querySelector('untrusted');
    document.getElementById('modalDone').click();
    document.getElementById('warnings').click(); await Promise.resolve(); await Promise.resolve();
    document.getElementById('coverage').click(); await Promise.resolve(); await Promise.resolve();
    return {restored, winnerHidden: !winner, disabledDuringAction, calls, prefs, detailsAsText, emptyActionOk,
      notice: document.getElementById('snapshotStatus').textContent};
  })()`);
  assert.equal(result.restored, true, "Desktop preferences restored");
  assert.equal(result.winnerHidden, true, "Source capability evaluated for each layer");
  assert.equal(result.disabledDuringAction, true, "Concurrent native actions disabled");
  assert.equal(result.calls[0][1].sourceIndex, 1);
  assert.deepEqual(result.calls.map(call => call[0]), ["open", "warnings", "coverage"]);
  assert.ok(result.prefs.some(p => p.grouping === "Mod" && p.facets.devices.length === 0));
  assert.equal(result.detailsAsText, true, "Native details rendered as plain text");
  assert.equal(result.emptyActionOk, true, "Empty native action acknowledgement is accepted");
  assert.equal(result.notice, "Warnings reviewed.", "Native action notice displayed");
}

async function gameStateSmoke(cdp) {
  const result = await cdp.evaluate(`(async () => {
    const snapshot = ${JSON.stringify(fixture.projection)};
    const alternate = {...snapshot, profile: 'Other synthetic profile', generation: snapshot.generation + 1};
    const preferences = new Map([[snapshot.profile, {grouping: 'Mod', sort: 'action', descending: true,
      query: 'mod:STRASSE', facets: {devices: []}}]]);
    let response = alternate, failure = null;
    const controller = unifiedViewer.start({mode: 'game', snapshot,
      readPreferences: profile => preferences.get(profile),
      onPreferences: (saved, profile) => preferences.set(profile, saved),
      refresh: async () => { if (failure) throw failure; return response; }});
    const restored = controller.state.group === 'Mod' && controller.state.query === 'mod:STRASSE';
    const input = document.getElementById('query');
    input.value = 'key:f'; input.dispatchEvent(new Event('input', {bubbles:true}));
    const persisted = preferences.get(snapshot.profile).query === 'key:f';
    const refresh = async () => {
      document.getElementById('refresh').click();
      await new Promise(resolve => setTimeout(resolve, 30));
    };
    await refresh();
    const isolated = controller.state.query === '' && controller.state.group === 'Key';
    response = {projection: snapshot, legacy: {coverage: snapshot.snapshot.coverage,
      generatedUtc: snapshot.generatedUtc, notice: 'Legacy exporter. Full analysis unavailable.'}};
    await refresh();
    const legacy = document.getElementById('issuesOnly').hidden &&
      !document.querySelector('[data-finding]') && document.getElementById('snapshotStatus').textContent.includes('Legacy exporter') &&
      controller.state.query === 'key:f';
    document.getElementById('reset').click();
    document.querySelector('[data-row]').click();
    const reducedInspector = document.getElementById('inspectorContent').textContent.includes('source layers are unavailable');
    document.getElementById('addFilter').click();
    document.querySelector('[data-facet="scope"]').click();
    document.getElementById('pinScope').click();
    document.getElementById('filterDone').click();
    const scopePanel = document.getElementById('scopePanel');
    const scopeTree = document.getElementById('scopeTree');
    const pinnedBefore = !scopePanel.hidden && Boolean(scopeTree.querySelector('[data-option]'));
    failure = Error('Selection changed'); failure.unavailable = true;
    await refresh();
    const cleared = !document.querySelector('[data-row]') && document.getElementById('snapshotStatus').textContent === 'Selection changed';
    const clearedScope = scopePanel.hidden && !scopeTree.firstChild &&
      !document.getElementById('workspace').classList.contains('pinned');
    failure = null; response = snapshot;
    await refresh();
    const recovered = !document.getElementById('issuesOnly').hidden && Boolean(document.querySelector('[data-finding]'));
    const recoveredScope = !scopePanel.hidden && Boolean(scopeTree.querySelector('[data-option]'));
    const first = document.querySelector('[data-row]');
    const last = Array.from(document.querySelectorAll('[data-row]')).at(-1);
    last.click();
    response = {...snapshot, publicationId: '1'.repeat(32)};
    await refresh();
    const reselected = controller.state.selected === Number(first.dataset.row);
    return {restored, persisted, isolated, legacy, reducedInspector, pinnedBefore, cleared, clearedScope,
      recovered, recoveredScope, reselected};
  })()`);
  assert.deepEqual(result, {restored: true, persisted: true, isolated: true, legacy: true,
    reducedInspector: true, pinnedBefore: true, cleared: true, clearedScope: true, recovered: true,
    recoveredScope: true, reselected: true}, "Game preferences and reduced/unavailable snapshot behavior");
}

test("shared browsing DOM in real Chromium across hosts and viewport sizes", { timeout: 210000 }, async context => {
  const suite = await readFile(join(__dirname, "shared-browse-dom.cjs"), "utf8");
  await withBrowser(async (cdp, profile) => {
    const site = join(profile, "review-site");
    await mkdir(join(site, "fonts"), { recursive: true });
    for (const name of ["unified.html", "unified.css", "unified.js", "browse-model.js", "projection-contract.js"]) {
      await copyFile(join(assets, "viewer", name), join(site, name));
    }
    for (const name of ["Cinzel-Medium.ttf", "BarlowSemiCondensed-Medium.ttf"]) {
      await copyFile(join(assets, "fonts", name), join(site, "fonts", name));
    }
    const html = join(site, "unified.html");
    const matrix = [
      ["mo2", 1280, 860], ["mo2", 720, 860],
      ["game", 1920, 1080], ["game", 3440, 1440], ["game", 1280, 720],
      ["offline", 1280, 860]
    ];
    for (const [mode, width, height] of matrix) {
      await context.test(`${mode} · ${width}×${height}`, async () => {
        cdp.errors.length = 0;
        await cdp.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
        const url = pathToFileURL(html).href + `?case=${mode}-${width}-${height}`;
        await cdp.send("Page.navigate", { url });
        await waitFor(() => cdp.evaluate(`location.href === ${JSON.stringify(url)} && document.readyState === 'complete'`),
          "shared document load");
        await cdp.evaluate(suite);
        assert.equal(await cdp.evaluate("typeof sharedBrowseDom.run"), "function");
        const result = await cdp.evaluate(`sharedBrowseDom.run(${JSON.stringify({ snapshot: fixture.projection, mode })})`);
        assert.equal(result.viewport.width, width);
        assert.equal(result.viewport.height, height);
        assert.equal(result.passed, true,
          result.checks.filter(check => !check.passed).map(check => `${check.name}: ${check.detail}`).join("\n"));
        assert.equal(result.total, 15, "All scenario checks must run");
        for (const family of ["Cinzel", "Barlow"]) {
          assert.ok(result.metrics.fonts.some(face => face.family === family && face.status === "loaded"), `${family} font not loaded`);
        }
        await nativeInputSmoke(cdp);
        if (mode === "mo2" && width === 1280) await desktopActionSmoke(cdp);
        if (mode === "game" && width === 1920) await gameStateSmoke(cdp);
        assert.deepEqual(cdp.errors, [], "Uncaught browser exceptions");
        context.diagnostic(`${result.passedCount}/${result.total} checks, ${JSON.stringify(result.metrics)}`);
      });
    }
    await context.test("packaged Magelight and synthetic preview", async () => {
      cdp.errors.length = 0;
      await gameAdapterSmoke(cdp, profile, waitFor);
    });
  });
});
