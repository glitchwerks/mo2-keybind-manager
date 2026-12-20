"use strict";

// Proof of concept. Keep the host boundary separate from DOM rendering.
function validate(data) {
  const string = x => typeof x === "string";
  if (data && data.unavailable) throw Error("The MO2 scan failed. Check the MO2 log and relaunch.");
  if (!data || data.schema !== 1 || !string(data.profile) || !string(data.generatedUtc)
      || !Array.isArray(data.binds) || !data.binds.every(b => b &&
        [b.mod, b.action, b.context, b.device].every(string) &&
        Array.isArray(b.keys) && b.keys.length && b.keys.every(string))) {
    throw Error("Incompatible key list. Update the MO2 exporter and relaunch.");
  }
  return data;
}

async function read(host) {
  if (!host || !host.files) throw Error("This viewer needs Magelight UI 1.12 or newer.");
  const text = await host.files.read("SKSE/Plugins/KeybindManager/viewer.json");
  return validate(JSON.parse(text));
}

function matches(row, query, device) {
  if (device !== "All" && row.device !== device) return false;
  const generic = row.keys.map(key => key.replace(/^[LR](Ctrl|Alt|Shift)$/, "$1"));
  const text = [row.mod, row.action, row.context, row.keys.join("+"), generic.join("+")].join(" ").toLowerCase();
  return query.toLowerCase().trim().replace(/\s*\+\s*/g, "+").split(/\s+/).every(t => text.includes(t));
}

function start() {
  const $ = selector => document.querySelector(selector);
  const input = $("#query"), nav = $("nav"), list = $("#list"), refresh = $("#refresh");
  let rows = [], selected = "", device = "All", message = "";

  function add(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  function select(mod) {
    selected = mod;
    render();
    const current = nav.querySelector('[aria-pressed="true"]');
    if (current) current.scrollIntoView({block: "nearest"});
  }

  function render() {
    $("#clear").hidden = !input.value;
    const visible = rows.filter(row => matches(row, input.value, device));
    const counts = new Map();
    for (const row of visible) counts.set(row.mod, (counts.get(row.mod) || 0) + 1);
    if (!counts.has(selected)) selected = "";
    const results = selected ? visible.filter(row => row.mod === selected) : visible;
    const scroll = nav.scrollTop;
    const hadFocus = nav.contains(document.activeElement);
    nav.textContent = "";
    for (const [name, count] of [["", visible.length], ...counts]) {
      const button = add(nav, "button", "");
      add(button, "span", name || "All mods");
      add(button, "small", count);
      button.setAttribute("aria-pressed", String(name === selected));
      button.onclick = () => select(name);
      if (name === selected && hadFocus) button.focus();
    }
    nav.scrollTop = scroll;
    list.textContent = "";
    const fragment = document.createDocumentFragment();
    for (const row of results) {
      const item = add(fragment, "div", "");
      item.className = "bind";
      const action = add(item, "div", row.action);
      add(action, "small", row.mod);
      add(item, "span", row.context);
      const keys = add(item, "div", "");
      row.keys.forEach((key, i) => {
        if (i) add(keys, "span", "+");
        add(keys, "kbd", key);
      });
    }
    list.appendChild(fragment);
    list.scrollTop = 0;
    if (!results.length) {
      add(list, "p", message || (rows.length ? "No matching keybinds" : "No bound keys in this profile."));
    }
    $("output").textContent = results.length + (results.length === 1 ? " binding" : " bindings")
      + "  /  " + (selected || (counts.size + (counts.size === 1 ? " mod" : " mods")));
  }

  async function load() {
    refresh.disabled = true;
    try {
      const data = await read(window.magelight);
      rows = data.binds;
      message = "";
      $("#profile").textContent = data.profile;
      $("#profile").title = "Exported " + data.generatedUtc;
    } catch (err) {
      rows = [];
      $("#profile").textContent = "Viewer unavailable";
      message = err.code === "not-found" ? "No export found. Launch SKSE through MO2 with Keybind Manager enabled."
        : ["denied", "off", "not-declared"].includes(err.code) ? "Allow KeybindManager file reads in Magelight."
        : err instanceof SyntaxError ? "Invalid JSON. Relaunch through MO2 to regenerate the export."
        : err.message || "Could not load the key list. Check Magelight.log.";
    } finally {
      refresh.disabled = false;
      render();
    }
  }

  input.oninput = () => { selected = ""; render(); };
  $("#clear").onclick = () => { input.value = ""; input.oninput(); input.focus(); };
  for (const button of $("#devices").children) {
    button.onclick = () => {
      device = button.textContent;
      for (const other of $("#devices").children) other.setAttribute("aria-pressed", String(button === other));
      render();
    };
  }
  document.addEventListener("keydown", event => {
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key === "/" && event.target !== input) {
      input.focus();
      input.select();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const current = nav.querySelector('[aria-pressed="true"]');
      if (!current) return;
      const next = event.key === "ArrowDown" ? current.nextElementSibling : current.previousElementSibling;
      if (next) next.click();
    } else if (event.key === "PageDown" || event.key === "PageUp") {
      list.scrollTop += (event.key === "PageDown" ? 1 : -1) * list.clientHeight * 0.9;
    } else return; // Escape belongs to Magelight, which restores game input.
    event.preventDefault();
  });
  refresh.onclick = load;
  load();
}

if (typeof module !== "undefined" && module.exports) module.exports = {read, validate, matches};
else start();
