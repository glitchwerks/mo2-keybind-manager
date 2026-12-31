"use strict";

const coverageFields = ["total", "active", "unbound", "other", "saved", "hidden",
  "unread", "partial", "skipped", "warnings"];
const string = value => typeof value === "string";
const hasText = value => string(value) && value.trim().length > 0;
function utcTime(value) {
  if (!string(value) || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$/.test(value)) return false;
  const timestamp = Date.parse(value);
  // Date.parse can normalize nonexistent dates. Require the original UTC calendar time.
  return Number.isFinite(timestamp)
    && new Date(timestamp).toISOString().slice(0, 19) === value.slice(0, 19);
}

function validBinding(row) {
  return row && [row.mod, row.action, row.context, row.device].every(string)
    && Array.isArray(row.keys) && row.keys.length > 0 && row.keys.every(hasText);
}

function validSnapshot(data) {
  const snapshot = data.snapshot;
  if (!snapshot || !string(snapshot.notice) || !string(snapshot.save)
      || !["profile", "save"].includes(snapshot.mode)
      || (snapshot.mode === "save" ? !hasText(snapshot.save) : snapshot.save !== "")
      || !data.binds.every(row => hasText(row.source) && hasText(row.setIn))) return false;

  const coverage = snapshot.coverage;
  if (!coverage || !coverageFields.every(key => Number.isSafeInteger(coverage[key])
      && coverage[key] >= 0)) return false;
  const activeSaved = data.binds.filter(row => row.setIn === "Save game").length;
  return coverage.active === data.binds.length
    && coverage.total - coverage.active - coverage.unbound === coverage.other
    && activeSaved <= coverage.saved && coverage.saved <= coverage.total
    && (snapshot.mode === "save" || coverage.saved === 0);
}

// Validate the exported snapshot before replacing the current view.
function validate(data) {
  if (data && data.unavailable === true) {
    if (data.schema === 2 && data.reason === "selection_changed") {
      throw Error("The MO2 save selection changed. Publish a snapshot or relaunch through MO2.");
    }
    if (data.schema === 1 || (data.schema === 2 && data.reason === "scan_failed")) {
      throw Error("The MO2 scan failed. Check the MO2 log and relaunch.");
    }
  }
  if (!data || ![1, 2].includes(data.schema) || !hasText(data.profile) || !utcTime(data.generatedUtc)
      || data.unavailable === true || !Array.isArray(data.binds) || !data.binds.every(validBinding)
      || (data.schema === 2 && !validSnapshot(data))) {
    throw Error("Incompatible key list. Update the MO2 exporter and relaunch.");
  }
  return data;
}

// Text for a validated snapshot. Profile-only legacy exports did not carry coverage totals.
function snapshotDetails(data) {
  const profile = "Profile: " + data.profile;
  const time = "Generated: " + new Date(data.generatedUtc).toISOString().slice(0, 19).replace("T", " ") + " UTC";
  if (data.schema === 1) {
    return {profile, time, mode: "Profile-only snapshot", coverage: "Coverage details unavailable (legacy export).", notice: ""};
  }
  const snapshot = data.snapshot, c = snapshot.coverage;
  const mode = snapshot.mode === "save"
    ? "Selected save snapshot: " + snapshot.save + " · Loaded save unknown"
    : "Profile-only snapshot";
  const coverage = `${c.active}/${c.total} active · ${c.unbound} unbound omitted · ${c.other} other inactive omitted · `
    + `${c.saved} save-backed · ${c.hidden} hidden · ${c.unread} mods unread · ${c.partial} partial mods · `
    + `${c.skipped} library binds skipped · ${c.warnings} warning${c.warnings === 1 ? "" : "s"}`;
  return {profile, time, mode, coverage, notice: snapshot.notice};
}

async function read(host) {
  if (!host || !host.files) throw Error("This viewer needs Magelight UI 1.12 or newer.");
  const text = await host.files.read("SKSE/Plugins/KeybindManager/viewer.json");
  return validate(JSON.parse(text));
}

function readBrowserSnapshot(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch (_) {
    throw Error("Invalid JSON. Choose a Keybind Manager snapshot.");
  }
  if (data && ![1, 2].includes(data.schema)) {
    throw Error("Unsupported snapshot schema. Export a new snapshot from Keybind Manager.");
  }
  try {
    return validate(data);
  } catch (_) {
    throw Error("Invalid key list. Export a new snapshot from Keybind Manager.");
  }
}

function genericKey(key) {
  return key.replace(/^[lr](ctrl|alt|shift)$/, "$1");
}

function matchesChord(keys, modifiers, main) {
  const available = keys.slice(0, -1);
  const key = keys[keys.length - 1];
  if (main !== key && main !== genericKey(key) && !key.startsWith(main + " ")) return false;

  // Reserve explicit sides first so a generic Ctrl can use whichever side remains.
  const wanted = modifiers.slice(0, -1).split("+");
  wanted.sort((a, b) => b.length - a.length);
  return wanted.every(modifier => {
    const i = available.findIndex(k => k === modifier || genericKey(k) === modifier);
    if (i < 0) return false;
    available.splice(i, 1);
    return true;
  });
}

function matches(row, query, device) {
  if (device !== "All" && row.device !== device) return false;
  const keys = row.keys.map(k => k.toLowerCase());
  const text = [row.mod, row.action, row.context].join(" ").toLowerCase();
  const labels = keys.join("+") + " " + keys.map(genericKey).join("+");
  const terms = query.toLowerCase().trim().replace(/\s*\+\s*/g, "+").split(/\s+/);
  return terms.every(term => {
    if (text.includes(term)) return true;
    const chord = term.match(/^((?:[^+]+\+)+)(.+)$/);
    return chord ? matchesChord(keys, chord[1], chord[2]) : labels.includes(term);
  });
}

const defaults = {mod: "", query: "", device: "All", context: ""};
const zones = ["mods", "list", "context", "devices", "reset"];

function nextZone(current, step) {
  return zones[(zones.indexOf(current) + step + zones.length) % zones.length];
}

function filtered(rows, state) {
  const counts = new Map(), binds = [];
  let total = 0;
  for (const row of rows) {
    if (state.context && row.context !== state.context) continue;
    if (!matches(row, state.query, state.device)) continue;
    total++;
    counts.set(row.mod, (counts.get(row.mod) || 0) + 1);
    if (!state.mod || row.mod === state.mod) binds.push(row);
  }
  return {counts, binds, total};
}

function remember(storage, profile, state) {
  try {
    storage.setItem("viewer.v1." + profile, JSON.stringify(state));
  } catch (_) { /* Storage is optional. */ }
}

function restore(storage, profile, rows) {
  const state = {...defaults};
  try {
    const saved = JSON.parse(storage.getItem("viewer.v1." + profile));
    if (!saved) return state;
    for (const key of ["device", "context", "mod"]) {
      if (rows.some(row => row[key] === saved[key])) state[key] = saved[key];
    }
    if (typeof saved.query === "string") state.query = saved.query;
  } catch (_) { return state; }
  const result = filtered(rows, state);
  if (!result.total) return {...defaults};
  if (!result.counts.has(state.mod)) state.mod = "";
  return state;
}

function add(parent, tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.appendChild(node);
  return node;
}

function start() {
  const $ = selector => document.querySelector(selector);
  const input = $("#query"), nav = $("#mods"), list = $("#list"), refresh = $("#refresh");
  const picker = $("#contextButton"), choices = $("#choices"), devices = $("#devices");
  const embedded = $("#browserSnapshot"), importInput = $("#importSnapshot");
  const importButton = $("#importButton");
  let browserText = embedded?.textContent;
  let storage;
  try { storage = window.localStorage; } catch (_) { /* File previews may lack storage. */ }
  let rows = [], state = {...defaults}, profile = null, message = "";
  let zone = "mods", contexts = [], mods = [];
  const labels = {mods: "Mods", list: "Scroll", context: "Context", devices: "Device", reset: "Enter to reset"};

  function moveTo(name, focus = false) {
    zone = name;
    $("#guide span").textContent = labels[name];
    for (const id of zones) $("#" + id).classList.toggle("active", focus && id === name);
    if (name !== "context") toggleMenu(false);
    if (!focus) return;
    const current = name === "context" ? picker :
      $("#" + name + ' [aria-pressed="true"]') || $("#" + name);
    current.focus({preventScroll: true});
  }

  function toggleMenu(open) {
    choices.hidden = !open;
    picker.setAttribute("aria-expanded", String(open));
    if (open) {
      const current = choices.querySelector('[aria-selected="true"]');
      if (current) current.scrollIntoView({block: "nearest"});
    }
  }

  function render() {
    const result = filtered(rows, state);
    mods = ["", ...result.counts.keys()];
    if (state.mod && !result.counts.has(state.mod)) {
      state.mod = "";
      return render();
    }
    if (profile !== null) remember(storage, profile, state);
    $("#clear").hidden = !state.query;
    for (const button of devices.children) {
      button.setAttribute("aria-pressed", String(button.textContent === state.device));
    }
    picker.firstElementChild.textContent = state.context || "All contexts";
    picker.title = picker.firstElementChild.textContent;
    for (const option of choices.children) {
      option.setAttribute("aria-selected", String(option.value === state.context));
    }
    const focused = nav.contains(document.activeElement);
    const scroll = nav.scrollTop;
    nav.textContent = "";
    for (const name of mods) {
      const button = add(nav, "button", "");
      add(button, "span", name || "All mods");
      add(button, "small", name ? result.counts.get(name) : result.total);
      button.setAttribute("aria-pressed", String(name === state.mod));
      button.tabIndex = name === state.mod ? 0 : -1;
      button.onclick = () => { state.mod = name; render(); };
      if (name === state.mod && focused) button.focus({preventScroll: true});
    }
    nav.scrollTop = scroll;
    nav.querySelector('[aria-pressed="true"]').scrollIntoView({block: "nearest"});

    const fragment = document.createDocumentFragment();
    for (const row of result.binds) {
      const item = add(fragment, "div", "");
      item.className = "bind";
      if (row.source && row.setIn) item.title = "Source: " + row.source + " · Set in: " + row.setIn;
      const action = add(item, "div", row.action);
      add(action, "small", row.mod);
      add(item, "span", row.context);
      const keys = add(item, "div", "");
      row.keys.forEach((key, i) => {
        if (i) add(keys, "span", "+");
        add(keys, "kbd", key);
      });
    }
    list.textContent = "";
    list.appendChild(fragment);
    list.scrollTop = 0;
    if (!result.binds.length) {
      add(list, "p", message || (rows.length ? "No matches. Reset the filters to see all keys."
        : "No visible keys. Check hidden contexts in MO2."));
    }
    const count = result.binds.length, owners = result.counts.size;
    $("output").textContent = count + (count === 1 ? " binding" : " bindings")
      + "  /  " + (state.mod || (owners + (owners === 1 ? " mod" : " mods")));
  }

  function showSnapshot(details) {
    $("#profile").textContent = details.profile;
    $("#snapshotMode").textContent = details.mode || "";
    $("#snapshotTime").textContent = details.time || "";
    $("#snapshotCoverage").textContent = details.coverage || "";
    $("#snapshotNotice").textContent = details.notice || "";
    $("#snapshotDetails").hidden = !details.coverage && !details.notice;
    $("#snapshotNotice").hidden = !details.notice;
  }

  function rebuildChoices() {
    input.value = state.query;
    contexts = ["", ...Array.from(new Set(rows.map(row => row.context))).filter(Boolean).sort()];
    choices.textContent = "";
    for (const context of contexts) {
      const option = add(choices, "button", context || "All contexts");
      option.setAttribute("role", "option");
      option.value = context;
      option.onclick = () => {
        state.context = context;
        toggleMenu(false);
        picker.focus();
        render();
      };
    }
    render();
  }

  async function load(file) {
    refresh.disabled = true;
    if (importButton) importButton.disabled = true;
    toggleMenu(false);
    // Refresh discards the last snapshot until the newly read data has been validated.
    rows = [];
    profile = null;
    state = {...defaults};
    message = "Reading snapshot…";
    showSnapshot({profile: message});
    rebuildChoices();
    try {
      if (file) {
        browserText = "";
        browserText = await file.text();
      }
      const data = embedded ? readBrowserSnapshot(browserText) : await read(window.magelight);
      rows = data.binds;
      profile = data.profile;
      state = restore(storage, profile, rows);
      message = "";
      showSnapshot(snapshotDetails(data));
    } catch (err) {
      rows = [];
      profile = null;
      state = {...defaults};
      showSnapshot({profile: "Viewer unavailable"});
      message = embedded ? err?.message || "Could not read the selected local snapshot."
        : err?.code === "not-found" ? "No export found. Launch SKSE through MO2 with Keybind Manager enabled."
        : ["denied", "off", "not-declared"].includes(err?.code) ? "Allow KeybindManager file reads in Magelight."
        : err instanceof SyntaxError ? "Invalid JSON. Relaunch through MO2 to regenerate the export."
        : err?.message || "Could not load the key list. Check Magelight.log.";
    } finally {
      refresh.disabled = false;
      if (importButton) importButton.disabled = false;
    }
    rebuildChoices();
  }

  input.oninput = () => { state.query = input.value; state.mod = ""; render(); };
  $("#clear").onclick = () => { input.value = ""; input.oninput(); input.focus(); };
  $("#reset").onclick = () => {
    input.value = "";
    state = {...defaults};
    render();
    moveTo("mods", true);
  };
  picker.onclick = () => toggleMenu(choices.hidden);
  for (const button of devices.children) {
    button.onclick = () => { state.device = button.textContent; render(); };
  }

  // Magelight's keys mode maps the D-pad to arrows and A to Enter. B/Esc stays with the host.
  for (const event of ["mousedown", "focusin"]) {
    document.addEventListener(event, e => {
      const target = zones.find(id => $("#" + id).contains(e.target));
      if (target !== zone || event === "mousedown") moveTo(target || "mods");
    });
  }
  document.addEventListener("keydown", event => {
    const key = event.key;
    if (event.altKey || event.metaKey) return;
    if ((key === "/" && event.target !== input) || (event.ctrlKey && key.toLowerCase() === "f")) {
      input.focus();
      input.select();
    } else if (event.ctrlKey) return;
    else if (key === "Enter" && event.target === input) moveTo("mods", true);
    else if (key === "ArrowLeft" || key === "ArrowRight") {
      if (event.target === input) return;
      moveTo(nextZone(zone, key === "ArrowRight" ? 1 : -1), true);
    } else if (key === "ArrowDown" || key === "ArrowUp") {
      const step = key === "ArrowDown" ? 1 : -1;
      if (zone === "list") {
        list.scrollTop += step * (list.querySelector(".bind")?.offsetHeight || 60);
      } else if (zone === "mods") {
        const next = mods[mods.indexOf(state.mod) + step];
        if (next !== undefined) { state.mod = next; render(); }
      } else if (zone === "context") {
        const i = contexts.indexOf(state.context);
        state.context = contexts[(i + step + contexts.length) % contexts.length];
        render();
        toggleMenu(true);
      } else if (zone === "devices") {
        const options = Array.from(devices.children);
        const i = options.findIndex(b => b.textContent === state.device);
        options[(i + step + options.length) % options.length].click();
      }
      moveTo(zone, true);
    } else if (key === "PageDown" || key === "PageUp") {
      list.scrollTop += (key === "PageDown" ? 1 : -1) * list.clientHeight * 0.9;
    } else if ((key === "Home" || key === "End") && event.target !== input) {
      if (zone === "mods") { state.mod = key === "Home" ? "" : mods[mods.length - 1]; render(); }
      else list.scrollTop = key === "Home" ? 0 : list.scrollHeight;
    } else return;
    event.preventDefault();
  });
  if (importInput) {
    importButton.onclick = () => importInput.click();
    importInput.onchange = () => {
      const file = importInput.files[0];
      importInput.value = "";
      if (file) load(file);
    };
  }
  refresh.onclick = () => load();
  load();
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {read, readBrowserSnapshot, validate, snapshotDetails, matches, filtered,
    remember, restore, nextZone};
} else start();
