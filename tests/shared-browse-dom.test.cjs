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

async function columnDragSmoke(cdp, mode) {
  const defaultOrder = ["key", "mod", "action", "context", "source", "setIn"];
  const expectedOrder = ["key", "action", "context", "mod", "source", "setIn"];
  await cdp.evaluate(`(() => {
    const snapshot = ${JSON.stringify(fixture.projection)};
    window.tablePreferences = null;
    window.tableController = unifiedViewer.start({mode: ${JSON.stringify(mode)}, snapshot,
      onPreferences: value => { window.tablePreferences = value; }});
    document.querySelector('#rows [data-row="1"]').click();
  })()`);
  const order = () => cdp.evaluate(`Array.from(document.querySelectorAll('thead th'), th =>
    th.querySelector('[data-sort]').dataset.sort)`);
  assert.deepEqual(await order(), defaultOrder);
  const drag = await cdp.evaluate(`(() => {
    const from = document.querySelector('th[data-column="mod"] button');
    const to = document.querySelector('th[data-column="context"]');
    if (!from || !to) return null;
    const start = from.getBoundingClientRect(), end = to.getBoundingClientRect();
    const source = {x: start.left + start.width / 2, y: start.top + start.height / 2};
    const target = {x: end.right - 5, y: end.top + end.height / 2};
    return from.contains(document.elementFromPoint(source.x, source.y)) &&
      to.contains(document.elementFromPoint(target.x, target.y)) ? {source, target} : null;
  })()`);
  assert.ok(drag, "Table header button is a visible drag source");
  await cdp.evaluate(`(() => {
    window.nativeHeaderDrags = 0;
    document.addEventListener('dragstart', event => {
      window.nativeHeaderDrags++;
      event.preventDefault();
      event.stopImmediatePropagation();
    }, true);
  })()`);
  // Ultralight cannot initiate native HTML drag and drop. Only send mouse input,
  // suppress any native dragstart in Chromium, and require the viewer to reorder.
  try {
    await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...drag.source});
    await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", button: "left", clickCount: 1, ...drag.source});
    for (const distance of [3, 12, 25]) {
      await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1,
        x: drag.source.x + distance, y: drag.source.y});
    }
    await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, ...drag.target});
  } finally {
    await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", button: "left", clickCount: 1, ...drag.target});
  }
  assert.deepEqual(await order(), expectedOrder, `${mode}: pointer-only header drag reorders columns without native drag events`);
  assert.equal(await cdp.evaluate("nativeHeaderDrags"), 0, "Column reordering never starts a native HTML drag");
  assert.equal(await cdp.evaluate("tableController.state.sort"), "key", "Dragging a header does not trigger sorting");
  assert.equal(await cdp.evaluate("Object.hasOwn(tablePreferences, 'inspectorWidth')"), false,
    "Reordering columns does not lock the responsive default inspector width");
  const outsideDrag = await cdp.evaluate(`(() => {
    const source = document.querySelector('th[data-column="mod"] button').getBoundingClientRect();
    const target = document.querySelector('th[data-column="action"]').getBoundingClientRect();
    const outside = document.querySelector('#query').getBoundingClientRect();
    const center = bounds => ({x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2});
    return {source: center(source), target: center(target), outside: center(outside)};
  })()`);
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...outsideDrag.source});
  await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", button: "left", clickCount: 1, ...outsideDrag.source});
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, ...outsideDrag.target});
  assert.ok(await cdp.evaluate("document.querySelector('thead .drop-before, thead .drop-after') !== null"),
    "A pointer drag highlights a valid drop target before release");
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, ...outsideDrag.outside});
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", button: "left", clickCount: 1, ...outsideDrag.outside});
  assert.deepEqual(await order(), expectedOrder, "Releasing outside the header row cancels the reorder");
  assert.equal(await cdp.evaluate("tableController.state.sort"), "key", "A cancelled drag does not sort");
  assert.equal(await cdp.evaluate("document.querySelectorAll('thead .dragging, thead .drop-before, thead .drop-after').length"), 0,
    "A cancelled drag clears all drag decoration");
  await cdp.evaluate(`document.addEventListener('pointerdown', event => {
    window.headerPointer = event.pointerId;
  }, {capture: true, once: true})`);
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...outsideDrag.source});
  await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", button: "left", clickCount: 1, ...outsideDrag.source});
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, ...outsideDrag.target});
  await cdp.evaluate(`document.querySelector('th[data-column="mod"] button').dispatchEvent(
    new PointerEvent('pointercancel', {bubbles: true, pointerId: headerPointer, pointerType: 'mouse', isPrimary: true}))`);
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", button: "left", clickCount: 1, ...outsideDrag.target});
  assert.deepEqual(await order(), expectedOrder, "A cancelled pointer gesture cannot reorder on release");
  assert.equal(await cdp.evaluate("tableController.state.sort"), "key", "Pointer cancellation does not sort");
  assert.equal(await cdp.evaluate("document.querySelectorAll('thead .dragging, thead .drop-before, thead .drop-after').length"), 0,
    "Pointer cancellation clears drag decoration");
  await cdp.evaluate("document.querySelector('thead [data-sort=mod]').focus()");
  for (const [key, expected] of [
    ["ArrowLeft", ["key", "action", "mod", "context", "source", "setIn"]],
    ["ArrowRight", expectedOrder]
  ]) {
    await cdp.send("Input.dispatchKeyEvent", {type: "rawKeyDown", key, modifiers: 1});
    await cdp.send("Input.dispatchKeyEvent", {type: "keyUp", key, modifiers: 1});
    assert.deepEqual(await order(), expected, "Alt+Arrow reorders the focused header");
    assert.equal(await cdp.evaluate("document.activeElement.dataset.sort"), "mod", "Reordering retains focus");
  }
  const row = await cdp.evaluate(`Array.from(document.querySelectorAll('#rows [data-row="1"] td'), cell =>
    cell.dataset.column === 'key' ? cell.dataset.column : cell.title)`);
  const first = fixture.projection.rows.find(row => row.id === 1);
  assert.deepEqual(row, ["key", first.action, first.contextText, first.mod, first.source.kind, first.setInText],
    "Binding cell values move with their headers");
  await clickControl(cdp, 'thead [data-sort="action"]');
  assert.equal(await cdp.evaluate('tableController.state.sort'), "action", "Header button still sorts");
  return {defaultOrder, expectedOrder, order};
}

async function tableUsabilitySmoke(cdp) {
  const {defaultOrder, expectedOrder, order} = await columnDragSmoke(cdp, "mo2");
  const width = () => cdp.evaluate('document.querySelector("#inspector").getBoundingClientRect().width');
  const beforeWidth = await width();
  const grip = await cdp.evaluate(`(() => {
    const divider = document.querySelector('#inspectorDivider');
    if (!divider) return null;
    const bounds = divider.getBoundingClientRect();
    const point = {x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2};
    return bounds.width && bounds.height && divider.contains(document.elementFromPoint(point.x, point.y)) ? point : null;
  })()`);
  assert.ok(grip, "Resizable inspector exposes a visible divider");
  await cdp.evaluate(`document.querySelector('#inspectorDivider').addEventListener('pointerdown',
    event => { window.resizePointer = event.pointerId; }, {once: true})`);
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...grip});
  await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", button: "left", buttons: 1, clickCount: 1, ...grip});
  assert.ok(await cdp.evaluate("document.querySelector('#inspectorDivider').hasPointerCapture(window.resizePointer)"),
    "Pressing the visible inspector divider captures the pointer");
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, x: grip.x - 50, y: grip.y});
  assert.ok(await cdp.evaluate("document.querySelector('#inspectorDivider').hasPointerCapture(window.resizePointer)"),
    "Active resize captures the pointer even outside the divider");
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", button: "left", clickCount: 1, x: grip.x - 50, y: grip.y});
  const resized = await width();
  assert.ok(resized > beforeWidth + 25, `Dragging the divider should widen the inspector (${beforeWidth} -> ${resized})`);
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", x: grip.x - 100, y: grip.y});
  assert.ok(Math.abs(await width() - resized) < 2, "Moving the released pointer does not keep resizing");
  await clickControl(cdp, "#closeInspector");
  assert.equal(await width(), 0, "Collapsing the inspector hides the pane");
  await clickControl(cdp, "#inspectorToggle");
  assert.ok(Math.abs(await width() - resized) < 2, "Reopening the inspector restores its previous width");
  await cdp.evaluate("document.querySelector('#inspectorDivider').focus()");
  for (const [key, expected] of [["ArrowLeft", resized + 16], ["ArrowRight", resized]]) {
    await cdp.send("Input.dispatchKeyEvent", {type: "rawKeyDown", key});
    await cdp.send("Input.dispatchKeyEvent", {type: "keyUp", key});
    assert.ok(Math.abs(await width() - expected) < 2, "Arrow keys resize focused inspector divider");
  }
  const saved = await cdp.evaluate("tablePreferences");
  assert.deepEqual(saved.columns, expectedOrder);
  assert.ok(Math.abs(saved.inspectorWidth - resized) < 2, "Inspector width is saved");
  const reopened = await cdp.evaluate(`(() => {
    const restored = unifiedViewer.start({mode: 'mo2', snapshot: ${JSON.stringify(fixture.projection)}});
    restored.restorePreferences(tablePreferences);
    document.querySelector('#rows [data-row="1"]').click();
    return document.querySelector('#inspector').getBoundingClientRect().width;
  })()`);
  assert.deepEqual(await order(), expectedOrder, "Column order survives reopening");
  assert.ok(Math.abs(reopened - resized) < 2, "Inspector width survives reopening");
  await cdp.send("Emulation.setDeviceMetricsOverride", {width: 720, height: 860, deviceScaleFactor: 1, mobile: false});
  try {
    await waitFor(() => cdp.evaluate("document.getElementById('app').classList.contains('is-compact')"), "compact layout after narrowing");
    assert.deepEqual(await order(), defaultOrder, "Compact layout presents fixed columns");
    assert.equal(await cdp.evaluate("document.getElementById('inspectorDivider').getClientRects().length"), 0,
      "Responsive compact inspector has no divider");
  } finally {
    await cdp.send("Emulation.setDeviceMetricsOverride", {width: 1280, height: 860, deviceScaleFactor: 1, mobile: false});
  }
  await waitFor(() => cdp.evaluate("!document.getElementById('app').classList.contains('is-compact')"), "wide layout after expanding");
  assert.deepEqual(await order(), expectedOrder, "Wide layout restores the chosen column order");
  if (await width() === 0) await clickControl(cdp, "#inspectorToggle");
  assert.ok(Math.abs(await width() - resized) < 2, "Wide layout restores the chosen inspector width");
}

async function inspectorProfileSwitchSmoke(cdp) {
  const snapshot = fixture.projection;
  const alternate = {...snapshot, profile: "Other synthetic resize profile", generation: snapshot.generation + 1};
  await cdp.evaluate(`(() => {
    const snapshot = ${JSON.stringify(snapshot)}, alternate = ${JSON.stringify(alternate)};
    window.resizePreferences = new Map([[snapshot.profile, {inspectorWidth: 360}],
      [alternate.profile, {inspectorWidth: 500}]]);
    unifiedViewer.start({mode: 'game', snapshot,
      readPreferences: profile => resizePreferences.get(profile),
      onPreferences: (saved, profile) => resizePreferences.set(profile, saved),
      refresh: () => new Promise(resolve => { window.finishProfileRefresh = () => resolve(alternate); })});
    document.getElementById('refresh').click();
  })()`);
  const width = () => cdp.evaluate(`document.getElementById('inspector').getBoundingClientRect().width`);
  const grip = await cdp.evaluate(`(() => {
    const bounds = document.getElementById('inspectorDivider').getBoundingClientRect();
    return {x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2};
  })()`);
  assert.ok(Math.abs(await width() - 360) < 2, "Starting profile restores its inspector width");
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...grip});
  await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", button: "left", clickCount: 1, ...grip});
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, x: grip.x - 40, y: grip.y});
  const previousWidth = await width();
  assert.ok(Math.abs(previousWidth - 400) < 2, "Divider drag changes the original profile width");
  await cdp.evaluate("finishProfileRefresh()");
  await waitFor(async () => Math.abs(await width() - 500) < 2, "refresh loads the new profile width");
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", button: "left", buttons: 1, x: grip.x - 80, y: grip.y});
  await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", button: "left", clickCount: 1, x: grip.x - 80, y: grip.y});
  const saved = await cdp.evaluate(`({old: resizePreferences.get(${JSON.stringify(snapshot.profile)}).inspectorWidth,
    current: resizePreferences.get(${JSON.stringify(alternate.profile)}).inspectorWidth})`);
  assert.ok(Math.abs(await width() - 500) < 2, "Old drag cannot resize the newly loaded profile");
  assert.equal(saved.current, 500, "Old drag cannot overwrite the new profile's saved width");
  assert.ok(Math.abs(saved.old - previousWidth) < 2, "Profile switch saves the old drag width to the original profile");
  assert.equal(await cdp.evaluate("document.getElementById('workspace').classList.contains('resizing')"), false,
    "Profile switch ends the active inspector drag");
}

async function gameStateSmoke(cdp) {
  const result = await cdp.evaluate(`(async () => {
    const snapshot = ${JSON.stringify(fixture.projection)};
    const alternate = {...snapshot, profile: 'Other synthetic profile', generation: snapshot.generation + 1};
    const columns = ['mod', 'action', 'key', 'context', 'setIn', 'source'];
    const preferences = new Map([[snapshot.profile, {grouping: 'Mod', sort: 'action', descending: true,
      columns, inspectorWidth: 430, query: 'mod:STRASSE', issues: true, facets: {devices: []}}]]);
    let response = alternate, failure = null;
    const controller = unifiedViewer.start({mode: 'game', snapshot,
      readPreferences: profile => preferences.get(profile),
      onPreferences: (saved, profile) => preferences.set(profile, saved),
      refresh: async () => { if (failure) throw failure; return response; }});
    const order = () => [...document.querySelectorAll('thead [data-sort]')].map(el => el.dataset.sort).join(',');
    const restored = controller.state.group === 'Mod' && controller.state.query === 'mod:STRASSE' &&
      order() === columns.join(',') && Math.abs(document.getElementById('inspector').getBoundingClientRect().width - 430) < 2;
    const oldIssuesIgnored = [...document.querySelectorAll('#rows [data-row]')].map(row => Number(row.dataset.row)).sort().join(',') === '20,21';
    const input = document.getElementById('query');
    input.value = 'key:f'; input.dispatchEvent(new Event('input', {bubbles:true}));
    const persisted = preferences.get(snapshot.profile).query === 'key:f';
    const refresh = async () => {
      document.getElementById('refresh').click();
      await new Promise(resolve => setTimeout(resolve, 30));
    };
    await refresh();
    const isolated = controller.state.query === '' && controller.state.group === 'Key' &&
      order() === 'key,mod,action,context,source,setIn';
    input.value = 'key:a'; input.dispatchEvent(new Event('input', {bubbles:true}));
    const responsiveDefault = preferences.get(alternate.profile).query === 'key:a' &&
      !Object.hasOwn(preferences.get(alternate.profile), 'inspectorWidth');
    response = {projection: snapshot, legacy: {coverage: snapshot.snapshot.coverage,
      generatedUtc: snapshot.generatedUtc, notice: 'Legacy exporter. Full analysis unavailable.'}};
    await refresh();
    const legacy = !document.getElementById('issuesOnly') &&
      !document.querySelector('[data-finding]') && document.getElementById('snapshotStatus').textContent.includes('Legacy exporter') &&
      controller.state.query === 'key:f' && order() === columns.join(',');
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
    const recovered = !document.getElementById('issuesOnly') && Boolean(document.querySelector('[data-finding]'));
    const recoveredScope = !scopePanel.hidden && Boolean(scopeTree.querySelector('[data-option]'));
    const first = document.querySelector('[data-row]');
    const last = Array.from(document.querySelectorAll('[data-row]')).at(-1);
    last.click();
    response = {...snapshot, publicationId: '1'.repeat(32)};
    await refresh();
    const reselected = controller.state.selected === Number(first.dataset.row);
    return {restored, oldIssuesIgnored, persisted, isolated, responsiveDefault, legacy, reducedInspector, pinnedBefore, cleared, clearedScope,
      recovered, recoveredScope, reselected};
  })()`);
  assert.deepEqual(result, {restored: true, oldIssuesIgnored: true, persisted: true, isolated: true, responsiveDefault: true, legacy: true,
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
        if (mode === "mo2" && width === 1280) {
          await tableUsabilitySmoke(cdp);
          await desktopActionSmoke(cdp);
        }
        if (mode === "game" && width === 1920) {
          const {expectedOrder, order} = await columnDragSmoke(cdp, mode);
          await cdp.evaluate(`(() => {
            unifiedViewer.start({mode: 'game', snapshot: ${JSON.stringify(fixture.projection)},
              readPreferences: () => tablePreferences});
          })()`);
          assert.deepEqual(await order(), expectedOrder, "In-game column order survives reopening");
          await inspectorProfileSwitchSmoke(cdp);
          await gameStateSmoke(cdp);
        }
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
