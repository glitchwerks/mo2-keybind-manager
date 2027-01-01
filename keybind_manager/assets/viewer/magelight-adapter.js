"use strict";

// Read-only publications are the only data source in the game. Host access
// is restricted to the two committed files named by the projection contract.
const magelightAdapter = (() => {
  const commonJS = typeof module !== "undefined" && module.exports;
  const contract = commonJS ? require("./projection-contract.js") : projectionContract;
  const oldFormat = commonJS ? require("./legacy-snapshot.js") : legacySnapshot;
  const model = commonJS ? require("./browse-model.js") : browseModel;
  let legacyGeneration = 0;

  function options(rows, labels) {
    const counts = new Map();
    for (const row of rows) {
      for (const label of labels(row)) counts.set(label, (counts.get(label) || 0) + 1);
    }
    return Array.from(counts, ([label, count]) => ({label, count}));
  }

  function groups(rows, by) {
    const entries = new Map();
    for (const row of rows) {
      const identity = by === "Key" ? row.code : row.mod;
      if (!entries.has(identity)) entries.set(identity, {identity: [by, identity],
        title: by === "Key" ? row.keyLabel : row.mod, device: by === "Key" ? row.device || "" : "",
        sub: "", severity: null, rowIds: []});
      entries.get(identity).rowIds.push(row.id);
    }
    return Array.from(entries.values());
  }

  function scope(kind, context, mod, rows) {
    const rowIds = rows.map(row => row.id);
    return {kind, context, mod, rowIds, selectedRowIds: rowIds, count: rowIds.length, conflictCount: 0};
  }

  function scopes(rows) {
    const contexts = new Map();
    for (const row of rows) {
      if (!contexts.has(row.context)) contexts.set(row.context, new Map());
      const mods = contexts.get(row.context);
      if (!mods.has(row.mod)) mods.set(row.mod, []);
      mods.get(row.mod).push(row);
    }
    const entries = [scope("all", "All", null, rows)];
    for (const [context, mods] of contexts) {
      entries.push(scope("context", context, null, Array.from(mods.values()).flat()));
      for (const [mod, members] of mods) entries.push(scope("mod", context, mod, members));
    }
    return entries;
  }

  // Legacy rows have labels, not numeric chord codes or analyzed findings.
  // IDs below are local identities for browsing only. The legacy metadata
  // makes the unavailable analysis explicit and preserves original coverage.
  function legacyProjection(data, reducedReason) {
    const identities = new Map();
    function identity(device, label) {
      const key = JSON.stringify([device, label]);
      if (!identities.has(key)) identities.set(key, identities.size + 1);
      return identities.get(key);
    }
    const keyGroup = "Legacy keys";
    const rows = data.binds.map((bind, id) => {
      if (!["Keyboard", "Mouse", "Gamepad"].includes(bind.device)) {
        throw Error("Incompatible legacy input device. Update the MO2 exporter and relaunch.");
      }
      const device = bind.device;
      const keyLabel = bind.keys[bind.keys.length - 1];
      const modifierLabels = bind.keys.slice(0, -1);
      const modifierCodes = modifierLabels.map((_, index) => index + 1);
      const modifierNames = [...new Set(modifierLabels.map(label => model.casefold(label).replace(/^[lr](shift|ctrl|alt)$/, "$1"))
        .filter(name => ["shift", "ctrl", "alt"].includes(name)))];
      const code = identity(device, keyLabel);
      const keyText = bind.keys.join(" + ");
      const source = {kind: data.schema === 2 ? bind.source : "Unavailable (legacy)",
        setIn: data.schema === 2 ? bind.setIn : "Unavailable (legacy)", origin: ""};
      const folded = [bind.mod, bind.action, bind.context, source.kind, source.setIn].map(model.casefold);
      const [mod, action, context, sourceKind, setIn] = folded;
      return {id, mod: bind.mod, action: bind.action, context: bind.context, contextText: bind.context,
        contextKnown: false, status: "Set in game", counts: true, device, code, keyLabel, keyText, keyGroup,
        modifierCodes, modifierLabels, modifierNames, unpairedModifier: null, source, setIns: [source.setIn],
        setInText: source.setIn, layers: [], override: "", detectedContext: "", canStoreModifier: false,
        query: {key: model.normalizeKey(keyLabel), modifiers: modifierNames, mod, action,
          text: model.casefold([keyText, ...folded].join(" ")), source: sourceKind, setIn},
        sort: {key: [code, 0, id], mod, action, context, source: sourceKind, setIn},
        findingIds: [], markIds: [], severity: null};
    });
    const keys = options(rows, row => [row.keyLabel]);
    const legacy = {coverage: data.schema === 2 ? data.snapshot.coverage : null,
      notice: reducedReason, generatedUtc: data.generatedUtc};
    const saved = rows.filter(row => row.source.setIn === "Save game").length;
    const coverage = {total: rows.length, active: rows.length, unbound: 0, other: 0, saved,
      hidden: 0, unread: 0, partial: 0, skipped: 0, warnings: 0};
    const snapshot = {mode: data.snapshot?.mode || "profile", save: data.snapshot?.save || "",
      notice: data.snapshot?.notice || "", coverage};
    // The synthetic presentation has no source-layer or finding claims. Only
    // the separate legacy coverage contains the exporter's actual totals.
    const projection = {schema: 3, generation: ++legacyGeneration, profile: data.profile,
      generatedUtc: data.generatedUtc, snapshot, assumeDefaults: false, rows, findings: [],
      summary: {counts: {binds: rows.length, conflicts: 0, conflict_binds: 0, overlaps: 0, sources: 0,
        modifier_warnings: 0, unbound: 0, unpaired: 0, assumed: 0},
      rowIds: {conflicts: [], overlaps: [], modifier: [], unbound: [], unpaired: [], assumed: []}},
      facets: {devices: options(rows, row => row.device ? [row.device] : []),
        sources: options(rows, row => [row.source.kind]), setIns: options(rows, row => row.setIns), keys,
        modifiers: options(rows, row => row.modifierNames.length ?
          row.modifierNames.map(name => name[0].toUpperCase() + name.slice(1)) : ["None"]),
        keyGroups: [{label: keyGroup, count: rows.length, keys: keys.map(key => ({...key,
          codes: [...new Set(rows.filter(row => row.keyLabel === key.label).map(row => row.code))]}))}]},
      scopes: scopes(rows), groupings: {key: groups(rows, "Key"), mod: groups(rows, "Mod")}};
    return {projection: contract.validateProjection(projection), legacy};
  }

  function readError(error) {
    if (error?.code === "not-found") return Error("No export found. Launch SKSE through MO2 with Keybind Manager enabled.");
    if (["denied", "off", "not-declared"].includes(error?.code)) return Error("Allow KeybindManager file reads in Magelight.");
    if (error instanceof SyntaxError) return Error("Invalid JSON. Relaunch through MO2 to regenerate the export.");
    return error instanceof Error ? error : Error(error?.message || "Could not load the key list. Check Magelight.log.");
  }

  async function readSnapshot(host) {
    if (!host?.files || typeof host.files.read !== "function") {
      throw Error("This viewer needs Magelight UI 1.12 or newer.");
    }
    try {
      const result = await contract.readPublication(host, oldFormat.validate);
      if (result.capabilities.fullProjection) return {projection: result.data, legacy: null};
      return legacyProjection(result.data, result.reducedReason);
    } catch (error) {
      throw readError(error);
    }
  }

  function connect(host, startViewer, {storage} = {}) {
    const preferenceKey = profile => "keybind-manager.game.v2." + profile;
    function readPreferences(profile) {
      try {
        const saved = JSON.parse(storage.getItem(preferenceKey(profile)));
        return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : null;
      } catch (_) { return null; }
    }
    function onPreferences(preferences, profile) {
      try { storage.setItem(preferenceKey(profile), JSON.stringify(preferences)); }
      catch (_) { /* The game host may disable local storage. */ }
    }
    // The manifest's gamepad keys mode leaves Escape/B with the host, so the
    // host owns return to gameplay. Never request Escape capture or native actions.
    let pending = null;
    function refresh() {
      if (!pending) pending = readSnapshot(host).finally(() => { pending = null; });
      return pending;
    }
    const controller = startViewer({mode: "game", refresh, readPreferences, onPreferences});
    controller.setHostNotice("Reading snapshot…");
    const ready = refresh().then(({projection, legacy}) => controller.setSnapshot(projection, legacy))
      .catch(error => controller.setHostNotice(error.message, true));
    return {ready};
  }

  return {connect, readSnapshot};
})();

if (typeof module !== "undefined" && module.exports) module.exports = magelightAdapter;
else {
  let storage;
  try { storage = window.localStorage; } catch (_) { /* Optional host storage. */ }
  magelightAdapter.connect(window.magelight, unifiedViewer.start, {storage});
}
