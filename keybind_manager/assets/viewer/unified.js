"use strict";

// The shared application is started by its host. Native operations are injected;
// the projection and its metadata can never confer host capabilities.
window.unifiedViewer = (() => {
  const tabs = [["scope", "Scope"], ["keys", "Keys"], ["devices", "Device"],
    ["sources", "Source"], ["setIns", "Set in"], ["findings", "Findings"]];
  const facetLabels = {scope: "Scope", keys: "Key", keyGroups: "Key group", modifiers: "Modifier",
    devices: "Device", sources: "Source", setIns: "Set in", findings: "Finding"};
  const findingLabels = {conflicts: "Conflicts", overlaps: "Overlaps", modifier: "Modifier warnings",
    unbound: "Unbound", unpaired: "Unpaired", assumed: "Assumed"};
  const severity = {
    CONFLICT: ["⚠", "Conflict", "severity-conflict"],
    OVERLAP: ["◆", "Overlap", "severity-overlap"],
    MODIFIER_WARNING: ["•", "Modifier warning", "severity-modifier"],
    UNPAIRED: ["!", "Unpaired modifier", "severity-unpaired"],
    ASSUMED: ["?", "Assumed conflict", "severity-assumed"],
    SAME_MOD: ["•", "Same mod", "muted"]
  };
  const coverageLabels = {total: "Total visible bindings", active: "Active bindings", unbound: "Unbound entries",
    other: "Other inactive entries", saved: "From selected save", hidden: "Hidden entries", unread: "Mods unread",
    partial: "Partial mods", skipped: "Skipped library binds", warnings: "Warnings"};
  const toolActions = [["publish", "Publish snapshot to game"], ["contextRules", "Context rules"],
    ["viewerShortcut", "Viewer shortcut"]];
  const sortLabels = {key: "Key", mod: "Mod", action: "Action", context: "Context", source: "Source", setIn: "Set in"};
  const defaultColumns = Object.keys(sortLabels);
  const groupingChoices = [...Object.values(sortLabels), "None"];
  const persistentFacets = ["devices", "keys", "keyGroups", "sources", "setIns", "modifiers"];

  function element(tag, text = "", attributes = {}) {
    const node = document.createElement(tag);
    node.textContent = text;
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
    return node;
  }

  function button(text, attributes = {}) {
    return element("button", text, {type: "button", ...attributes});
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function describeSeverity(value, fallbackLabel = "") {
    return severity[value] || ["·", fallbackLabel, "muted"];
  }

  function mark(value, fallbackLabel) {
    const [symbol, label, css] = describeSeverity(value, fallbackLabel);
    return element("span", symbol, {class: "status-icon " + css, title: label, "aria-label": label});
  }

  function keycaps(row, includeKey) {
    const chips = element("div", "", {class: "key-chips"});
    for (const modifier of row.modifierLabels) chips.appendChild(element("span", modifier, {class: "keycap"}));
    if (includeKey) {
      chips.appendChild(element("span", row.keyLabel || row.keyText || "—", {class: "keycap"}));
    } else if (row.modifierLabels.length === 0) {
      chips.appendChild(element("span", "No modifiers", {class: "no-mod"}));
    }
    return chips;
  }

  function details(values) {
    const list = element("dl", "", {class: "detail-grid"});
    for (const [name, value] of values) {
      list.appendChild(element("dt", name));
      list.appendChild(element("dd", value == null || value === "" ? "—" : value));
    }
    return list;
  }

  function detailSection(title, content) {
    const section = element("section", "", {class: "detail-section"});
    section.appendChild(element("h4", title));
    section.appendChild(content);
    return section;
  }

  let active = null;

  function start({mode = "offline", snapshot = null, legacy = null, capabilities = {}, actions = {}, refresh, close,
    rowCapability, readPreferences, onPreferences} = {}) {
    if (!["mo2", "game", "offline"].includes(mode)) throw Error("Unknown viewer host");
    if (active) active.destroy();
    const $ = id => document.getElementById(id);
    const app = $("app");
    app.dataset.host = mode;
    document.documentElement.dataset.host = mode;
    const state = browseModel.createState();
    const collapsed = new Set();
    const popups = [["filterPanel", "addFilter"], ["groupMenu", "groupButton"], ["sortMenu", "sortButton"],
      ["toolsMenu", "toolsButton"], ["searchHelp", "help"]];
    const listeners = [];
    let data = null, legacyInfo = null, view = null, tab = "scope", pinned = false, inspectorOpen = false;
    let modalReturn = null, compact = false, busy = false, destroyed = false, revision = 0;
    let rowIndex = new Map(), findingIndex = new Map();
    let columns = [...defaultColumns], inspectorWidth = null, columnDrag = null, resizeDrag = null;
    let suppressColumnClick = false;
    const can = action => mode === "mo2" && capabilities[action] === true && typeof actions[action] === "function";
    const canRow = (action, row, index = 0) => can(action) &&
      (typeof rowCapability !== "function" || rowCapability(action, row.id, index));

    const preferenceFacets = mode === "game" ? [...persistentFacets, "scope", "findings"] : persistentFacets;

    function preferences() {
      const saved = {grouping: state.group, sort: state.sort, descending: state.descending,
        columns: [...columns],
        facets: Object.fromEntries(preferenceFacets.map(name => [name, [...state.filters[name]]]))};
      // An untouched inspector follows the responsive default rather than
      // becoming a fixed pixel width after unrelated preference changes.
      if (inspectorWidth !== null) saved.inspectorWidth = inspectorWidth;
      if (mode === "game") saved.query = state.query;
      return saved;
    }

    function applyPreferences(saved) {
      if (!saved || typeof saved !== "object") return;
      if (groupingChoices.includes(saved.grouping)) state.group = saved.grouping;
      if (Object.prototype.hasOwnProperty.call(sortLabels, saved.sort)) state.sort = saved.sort;
      if (typeof saved.descending === "boolean") state.descending = saved.descending;
      if (Array.isArray(saved.columns) && saved.columns.length === defaultColumns.length &&
          defaultColumns.every(column => saved.columns.includes(column))) columns = [...saved.columns];
      if (Number.isFinite(saved.inspectorWidth) && saved.inspectorWidth >= 120 && saved.inspectorWidth <= 4096) {
        inspectorWidth = saved.inspectorWidth;
      }
      if (saved.facets) {
        for (const name of preferenceFacets) {
          if (Array.isArray(saved.facets[name]) && saved.facets[name].every(value => typeof value === "string")) {
            state.filters[name] = [...new Set(saved.facets[name])];
          }
        }
      }
      if (mode === "game") {
        if (typeof saved.query === "string") state.query = saved.query;
      }
      if (legacyInfo) {
        state.filters.findings = [];
        state.issues = false;
      }
    }

    function restorePreferences(saved) {
      applyPreferences(saved);
      collapsed.clear();
      render();
    }

    function notifyPreferences() {
      if (typeof onPreferences === "function" && (mode !== "game" || data)) {
        onPreferences(preferences(), data ? data.profile : null);
      }
    }

    function on(target, type, handler) {
      target.addEventListener(type, handler);
      listeners.push(() => target.removeEventListener(type, handler));
    }

    function status(message, error = false) {
      const node = $("snapshotStatus");
      node.textContent = message;
      node.hidden = !message;
      node.dataset.error = String(error);
    }

    function snapshotNotice() {
      return [legacyInfo && legacyInfo.notice, data && data.snapshot.notice].filter(Boolean).join(" ");
    }

    function setSnapshot(snapshotValue, reduced = null) {
      let next;
      try {
        next = projectionContract.validateProjection(snapshotValue);
      } catch (error) {
        status((data ? "Showing previous snapshot. " : "") + error.message, true);
        return false;
      }
      // Row handles only identify this generation. Do not select a different
      // binding on a refreshed generation just because it has the same ID.
      const switched = !data || data.profile !== next.profile || data.snapshot.save !== next.snapshot.save ||
        Boolean(legacyInfo) !== Boolean(reduced);
      legacyInfo = mode === "game" ? reduced : null;
      if (switched) {
        // Finish the old drag while its profile still owns the preferences.
        endInspectorDrag();
        endColumnDrag();
        const retained = mode === "mo2" && data && data.profile === next.profile ? preferences().facets : null;
        clearBrowse();
        if (retained) Object.assign(state.filters, retained);
        if (mode === "game") {
          state.group = "Key";
          state.sort = "key";
          state.descending = false;
          columns = [...defaultColumns];
          inspectorWidth = null;
          if (typeof readPreferences === "function") applyPreferences(readPreferences(next.profile));
        }
      }
      const scopeKeys = new Set(next.scopes.map(scope => JSON.stringify([scope.context, scope.mod])));
      state.filters.scope = state.filters.scope.filter(value => scopeKeys.has(value));
      if (legacyInfo) {
        const groups = new Set(next.facets.keyGroups.map(group => group.label));
        state.filters.keyGroups = state.filters.keyGroups.filter(value => groups.has(value));
        if (tab === "findings") tab = "scope";
        if (!legacyInfo.coverage) {
          state.filters.sources = [];
          state.filters.setIns = [];
          if (["sources", "setIns"].includes(tab)) tab = "scope";
        }
      }
      if (switched || data.generation !== next.generation || data.publicationId !== next.publicationId) {
        state.selected = null;
        collapsed.clear();
      }
      data = next;
      rowIndex = new Map(next.rows.map(row => [row.id, row]));
      findingIndex = new Map(next.findings.map(finding => [finding.id, finding]));
      revision++;
      status(snapshotNotice());
      render();
      return true;
    }

    function clearSnapshot() {
      endInspectorDrag();
      endColumnDrag();
      clearBrowse();
      state.selected = null;
      data = null;
      legacyInfo = null;
      rowIndex.clear();
      findingIndex.clear();
      revision++;
      render();
    }

    function clearBrowse() {
      state.query = "";
      state.lastValidQuery = "";
      state.issues = false;
      for (const name of Object.keys(state.filters)) state.filters[name] = [];
      collapsed.clear();
    }

    function reset() {
      clearBrowse();
      render();
      notifyPreferences();
    }

    function setFilter(facet, value) {
      const previous = state.filters[facet];
      if (!previous) return;
      if (facet === "scope" && value === JSON.stringify(["All", null])) state.filters.scope = [];
      else if (previous.includes(value)) state.filters[facet] = previous.filter(entry => entry !== value);
      else if (facet === "modifiers") state.filters[facet] = value === "None" ? [value] : [...previous.filter(entry => entry !== "None"), value];
      else state.filters[facet] = [...previous, value];
      collapsed.clear();
      render();
      if (preferenceFacets.includes(facet)) notifyPreferences();
    }

    function toggleKeyGroup(value) {
      const group = view.facets.keyGroups.find(option => option.label === value);
      if (!state.filters.keyGroups.includes(value) && group) {
        const children = new Set(group.keys.map(key => key.label));
        state.filters.keys = state.filters.keys.filter(label => !children.has(label));
      }
      setFilter("keyGroups", value);
    }

    function toggleKey(value, groupName) {
      if (state.filters.keyGroups.includes(groupName)) {
        const group = view.facets.keyGroups.find(option => option.label === groupName);
        state.filters.keyGroups = state.filters.keyGroups.filter(label => label !== groupName);
        const remaining = group ? group.keys.map(key => key.label).filter(label => label !== value) : [];
        state.filters.keys = Array.from(new Set([...state.filters.keys.filter(label => label !== value), ...remaining]));
        collapsed.clear();
        render();
        notifyPreferences();
      } else setFilter("keys", value);
    }

    function formatScope(value) {
      const option = view.facets.scope.find(item => item.value === value);
      return option ? (option.mod ? option.context + " / " + option.mod : option.label) : value;
    }

    function renderIdentity() {
      $("readOnly").hidden = mode === "mo2" && (typeof rowCapability === "function" || Object.keys(actions).some(can));
      $("refresh").textContent = mode === "mo2" ? "Rescan" : "Refresh";
      $("refresh").disabled = busy || typeof refresh !== "function" ||
        (typeof rowCapability === "function" && capabilities.rescan !== true);
      $("closeApp").hidden = typeof close !== "function";
      $("saveBrowse").hidden = !can("selectSave");
      $("saveBrowse").textContent = "Select save ▾";
      $("includeAssumed").hidden = !can("setAssumedDefaults");
      $("visibility").hidden = !can("setVisibility");
      $("gameCloseHint").hidden = mode !== "game" || typeof close === "function";
      for (const id of ["saveBrowse", "includeAssumed", "visibility"]) $(id).disabled = busy;
      if (!data) {
        $("profile").textContent = "No snapshot available";
        $("snapshotTime").textContent = "";
        $("portableSettings").textContent = "";
        return;
      }
      const info = data.snapshot;
      $("profile").textContent = data.profile + " · " + (info.save || "Profile only");
      const generated = legacyInfo ? legacyInfo.generatedUtc : data.generatedUtc;
      const datetime = generated ? new Date(generated).toISOString().slice(0, 16).replace("T", " ") + " UTC" : "Time unavailable";
      $("snapshotTime").textContent = datetime + (mode !== "mo2" && info.mode === "save" ? " · Loaded save unknown" : "");
      $("includeAssumed").setAttribute("aria-checked", String(data.assumeDefaults));
      $("portableSettings").textContent = mode === "mo2" ? "" : legacyInfo ?
        "Legacy analysis unavailable" : `${info.coverage.hidden} hidden · Assumed ${data.assumeDefaults ? "included" : "excluded"}`;
    }

    function updateNativeControls() {
      for (const control of app.querySelectorAll("[data-action]")) control.disabled = busy;
      $("warnings").disabled = busy && can("scanWarnings");
      $("coverage").disabled = busy && can("coverageDetails");
    }

    function renderMetrics() {
      const metrics = $("metrics");
      clear(metrics);
      if (!data) return;
      if (legacyInfo) {
        metrics.appendChild(element("span", `${data.rows.length} published active binds`, {class: "metric info"}));
        return;
      }
      const c = data.summary.counts;
      const counts = element("div", "", {class: "metric-counts"});
      counts.appendChild(element("span", `${c.binds} binds`, {class: "metric info"}));
      counts.appendChild(element("span", `${c.sources} sources`, {class: "metric info"}));
      metrics.appendChild(counts);
      const definitions = [
        ["conflicts", `${c.conflicts} conflicts · ${c.conflict_binds} binds`, "severity-conflict"],
        ["overlaps", `${c.overlaps} overlaps`, "severity-overlap"],
        ["modifier", `${c.modifier_warnings} modifier warnings`, "severity-modifier"],
        ["unbound", `${c.unbound} unbound`, ""],
        ["unpaired", `${c.unpaired} unpaired`, "severity-unpaired"],
        ["assumed", `${c.assumed} assumed`, "severity-assumed"]
      ];
      for (const [name, label, css] of definitions) {
        metrics.appendChild(button(label, {class: "metric " + css, "data-finding": name,
          "aria-pressed": state.filters.findings.includes(name)}));
      }
    }

    function renderChips() {
      const chips = $("chips");
      clear(chips);
      function chip(facet, value, text) {
        const label = facetLabels[facet] || "Search";
        const control = button("", {class: "chip", "data-remove-facet": facet, "data-value": value,
          "aria-label": "Remove " + label + ": " + text});
        control.appendChild(element("b", label + ":"));
        control.appendChild(element("span", text));
        control.appendChild(element("span", "×", {"aria-hidden": "true"}));
        chips.appendChild(control);
      }
      if (state.query) chip("query", state.query, state.query);
      for (const [facet, values] of Object.entries(state.filters)) {
        for (const value of values) chip(facet, value, facet === "scope" ? formatScope(value) :
          facet === "findings" ? findingLabels[value] || value : value);
      }
      chips.hidden = !chips.childElementCount;
      const count = Object.values(state.filters).reduce((sum, values) => sum + values.length, 0);
      $("filterCount").textContent = count ? `(${count})` : "";
    }

    function displayedColumns() {
      // Compact rows use fixed Key and Binding columns to retain all details.
      return compact ? defaultColumns : columns;
    }

    function renderGrouping() {
      const order = displayedColumns();
      for (const parent of $("tableWrap").querySelectorAll("colgroup, thead tr")) {
        const nodes = Array.from(parent.children);
        if (nodes.some((node, index) => node.dataset.column !== order[index])) {
          for (const column of order) parent.appendChild(nodes.find(node => node.dataset.column === column));
        }
      }
      for (const heading of $("tableWrap").querySelectorAll("th[data-column]")) {
        const control = heading.querySelector("button");
        if (compact) {
          control.removeAttribute("title");
          control.removeAttribute("aria-keyshortcuts");
        } else {
          control.title = `${sortLabels[heading.dataset.column]} · Drag to reorder or use Alt+Left/Right`;
          control.setAttribute("aria-keyshortcuts", "Alt+ArrowLeft Alt+ArrowRight");
        }
      }
      $("groupValue").textContent = state.group;
      for (const control of $("groupMenu").querySelectorAll("[data-group]")) {
        control.setAttribute("aria-selected", String(control.dataset.group === state.group));
      }
      const arrow = state.descending ? " ↓" : " ↑";
      $("sortValue").textContent = sortLabels[state.sort] + arrow;
      for (const control of app.querySelectorAll("[data-sort]")) {
        const selected = control.dataset.sort === state.sort;
        control.textContent = sortLabels[control.dataset.sort] + (selected ? arrow : "");
        const heading = control.closest("th");
        if (heading) heading.setAttribute("aria-sort", selected ? (state.descending ? "descending" : "ascending") : "none");
        else control.setAttribute("aria-selected", String(selected));
      }
    }

    function renderRows() {
      const body = $("rows");
      clear(body);
      const rows = document.createDocumentFragment();
      const selected = state.selected;
      for (const group of view.groups) {
        const groupKey = JSON.stringify(group.identity);
        if (group.identity !== null) {
          const header = element("tr");
          const cell = element("td", "", {colspan: "6", class: "group-cell"});
          const toggle = button("", {class: "group-toggle", "data-group-key": groupKey,
            "aria-expanded": !collapsed.has(groupKey), "aria-label": `${group.title}, ${group.rows.length} binds`});
          toggle.appendChild(element("span", collapsed.has(groupKey) ? "▸" : "▾", {"aria-hidden": "true"}));
          toggle.appendChild(mark(group.severity));
          toggle.appendChild(element("span", group.title, {class: "group-name"}));
          toggle.appendChild(element("span", `${group.rows.length} binds`, {class: "group-sub"}));
          if (group.device) toggle.appendChild(element("span", group.device, {class: "device-tag"}));
          cell.appendChild(toggle);
          header.appendChild(cell);
          rows.appendChild(header);
        }
        if (collapsed.has(groupKey)) continue;
        for (const row of group.rows) {
          const tr = element("tr", "", {class: "bind-row", "data-row": row.id,
            "aria-selected": row.id === selected, tabindex: row.id === selected ? 0 : -1,
            "aria-label": `${row.keyText}, ${row.mod}, ${row.action}, ${row.contextText}${legacyInfo ? "" : ", " + row.status}`});
          const key = element("td", "", {"data-column": "key"});
          const keyCell = element("div", "", {class: "key-cell", title: row.keyText + (legacyInfo ? "" : " · " + row.status)});
          keyCell.appendChild(mark(row.severity, legacyInfo ? "Status unavailable" : row.status));
          keyCell.appendChild(keycaps(row, state.group !== "Key"));
          key.appendChild(keyCell);
          const mod = element("td", "", {title: row.mod, "data-column": "mod"});
          mod.appendChild(element("span", row.mod, {class: "desktop-mod"}));
          const compactDetails = element("span", "", {class: "compact-secondary"});
          compactDetails.appendChild(element("strong", row.action));
          compactDetails.appendChild(element("span", row.mod + " · " + row.contextText));
          compactDetails.appendChild(element("small", row.source.kind + " · " + row.setInText));
          mod.appendChild(compactDetails);
          const cells = {key, mod};
          for (const [column, value] of Object.entries({action: row.action, context: row.contextText,
            source: row.source.kind, setIn: row.setInText})) {
            cells[column] = element("td", value, {title: value, "data-column": column});
          }
          for (const column of displayedColumns()) tr.appendChild(cells[column]);
          rows.appendChild(tr);
        }
      }
      if (!view.rows.length) {
        const tr = element("tr");
        tr.appendChild(element("td", data ? "No bindings match the current filters." : "No snapshot available.",
          {class: "empty", colspan: "6"}));
        rows.appendChild(tr);
      }
      body.appendChild(rows);
      // Keep the binding list keyboard-reachable even if the chosen group is collapsed.
      if (!body.querySelector('[data-row][tabindex="0"]')) {
        const first = body.querySelector("[data-row]");
        if (first) first.tabIndex = 0;
      }
    }

    function sourceDetails(source) {
      return details([["Kind", source.kind], ["Set in", source.setIn], ["Origin", source.origin]]);
    }

    function addSourceActions(container, row, index) {
      if (typeof rowCapability !== "function") return;
      const controls = element("div", "", {class: "source-actions"});
      for (const [action, label] of [["openSource", "Open source"], ["showFolder", "Show folder"], ["copyPath", "Copy path"]]) {
        if (canRow(action, row, index)) controls.appendChild(button(label,
          {"data-action": action, "data-source-index": index}));
      }
      if (controls.childElementCount) {
        for (const control of controls.children) control.disabled = busy;
        container.appendChild(controls);
      }
    }

    function renderInspector() {
      const content = $("inspectorContent");
      clear(content);
      clear($("inspectorActions"));
      $("inspectorActions").hidden = true;
      const row = rowIndex.get(state.selected);
      $("inspector").hidden = !inspectorOpen;
      $("inspectorDivider").hidden = !inspectorOpen || compact;
      $("workspace").classList.toggle("no-inspector", !inspectorOpen);
      $("inspectorToggle").setAttribute("aria-expanded", String(inspectorOpen));
      updateInspectorWidth();
      if (!row) {
        content.appendChild(element("p", "Select a binding to inspect it.", {class: "muted"}));
        return;
      }
      const title = element("div", "", {class: "inspector-title"});
      title.appendChild(keycaps(row, true));
      const heading = element("div");
      heading.appendChild(element("h3", row.action));
      heading.appendChild(element("p", row.mod));
      title.appendChild(heading);
      content.appendChild(title);
      if (legacyInfo) {
        content.appendChild(detailSection("Binding", details([["Key", row.keyText], ["Device", row.device],
          ["Modifier", row.modifierLabels.join(" + ") || "None"], ["Context", row.contextText],
          ["Source", row.source.kind], ["Set in", row.setInText]])));
        content.appendChild(element("p", "Legacy export. Findings, binding status and source layers are unavailable.", {class: "muted"}));
        return;
      }
      content.appendChild(detailSection("Binding", details([["Key", row.keyText], ["Device", row.device],
        ["Modifier", row.modifierLabels.join(" + ") || "None"], ["Status", row.status], ["Source state", row.setInText]])));
      const findings = element("div");
      for (const id of row.findingIds) {
        const finding = findingIndex.get(id);
        if (!finding) continue;
        const [, label, css] = describeSeverity(finding.severity);
        const card = element("div", "", {class: "finding-card " + css});
        card.appendChild(element("strong", label + (finding.ignored ? " (ignored)" : "")));
        card.appendChild(element("p", finding.summary));
        for (const peerId of finding.rowIds) {
          if (peerId === row.id) continue;
          const peer = rowIndex.get(peerId);
          if (peer) card.appendChild(button(`${peer.mod} · ${peer.action} ↗`, {class: "peer-link", "data-peer": peer.id}));
        }
        findings.appendChild(card);
      }
      if (!findings.childElementCount) findings.appendChild(element("p", "No findings for this binding.", {class: "muted"}));
      content.appendChild(detailSection("Findings", findings));
      content.appendChild(detailSection("Context", details([["Effective", row.contextText], ["Detected", row.detectedContext || (row.contextKnown ? row.context : "Assumed from analysis")], ["Override", row.override]])));
      const sources = element("div");
      sources.appendChild(sourceDetails(row.source));
      addSourceActions(sources, row, 0);
      for (const [index, layer] of row.layers.entries()) {
        const description = element("div", "", {class: "layer"});
        description.appendChild(sourceDetails(layer));
        addSourceActions(description, row, index + 1);
        sources.appendChild(description);
      }
      if (!row.layers.length) sources.appendChild(element("p", "No overridden layers.", {class: "muted"}));
      content.appendChild(detailSection("Source", sources));
      const actionsNode = $("inspectorActions");
      const inspectorActions = [["inspect", "View native details"], ["setContext", "Edit context"]];
      if (typeof rowCapability !== "function") inspectorActions.unshift(["openSource", "Open source"]);
      for (const [action, label] of inspectorActions) {
        if (canRow(action, row)) {
          const control = button(label, {"data-action": action});
          control.disabled = busy;
          actionsNode.appendChild(control);
        }
      }
      actionsNode.hidden = !actionsNode.childElementCount;
    }

    function filterOption(facet, value, label, count, child = false, groupName = "", partial = false) {
      const checked = facet === "scope" && value === JSON.stringify(["All", null]) ?
        !state.filters.scope.length : state.filters[facet].includes(value) ||
          (facet === "keys" && state.filters.keyGroups.includes(groupName));
      const option = button("", {class: "filter-option" + (child ? " child" : ""), role: "checkbox",
        "aria-checked": !checked && partial ? "mixed" : checked, "data-option": facet, "data-value": value, "data-count": count});
      if (groupName) {
        option.dataset.keyGroup = groupName;
        option.title = "Matches the key label across devices";
      }
      option.appendChild(element("span", "", {class: "check-mark", "aria-hidden": "true"}));
      option.appendChild(element("span", label, {class: "choice"}));
      option.appendChild(element("span", count, {class: "option-count"}));
      return option;
    }

    function scopeOptions(container) {
      clear(container);
      for (const option of view.facets.scope) {
        container.appendChild(filterOption("scope", option.value, option.label, option.count, option.kind === "mod"));
      }
    }

    function renderFilterOptions() {
      const bar = $("filterTabs");
      clear(bar);
      for (const [name, label] of tabs) {
        if (legacyInfo && name === "findings") continue;
        if (legacyInfo && !legacyInfo.coverage && ["sources", "setIns"].includes(name)) continue;
        bar.appendChild(button(label, {role: "tab", "data-facet": name, "aria-selected": name === tab,
          "aria-controls": "filterOptions", id: "tab-" + name}));
      }
      const options = $("filterOptions");
      clear(options);
      options.setAttribute("aria-labelledby", "tab-" + tab);
      if (!view) return;
      function grid(facet, list, title) {
        if (title) options.appendChild(element("h3", title, {class: "filter-title"}));
        const grid = element("div", "", {class: "option-grid"});
        for (const option of list) {
          grid.appendChild(filterOption(facet, option.label, facet === "findings" ? findingLabels[option.label] : option.label, option.count));
        }
        options.appendChild(grid);
      }
      if (tab === "scope") {
        const scope = element("div", "", {class: "scope-options"});
        scopeOptions(scope);
        options.appendChild(scope);
      } else if (tab === "keys") {
        grid("modifiers", view.facets.modifiers, "Modifiers");
        options.appendChild(element("h3", "Key groups", {class: "filter-title"}));
        for (const group of view.facets.keyGroups) {
          const section = element("div", "", {class: "key-filter-group"});
          const partial = group.keys.some(key => state.filters.keys.includes(key.label));
          section.appendChild(filterOption("keyGroups", group.label, group.label, group.count, false, "", partial));
          const keys = element("div", "", {class: "option-grid key-filter-children"});
          for (const key of group.keys) keys.appendChild(filterOption("keys", key.label, key.label, key.count, false, group.label));
          section.appendChild(keys);
          options.appendChild(section);
        }
      } else grid(tab, view.facets[tab]);
      $("filterMatches").textContent = `${view.rows.length} matching bindings`;
      $("pinScope").hidden = tab !== "scope" || compact;
      $("pinScope").textContent = pinned ? "Unpin scope" : "Pin scope";
    }

    function renderScope() {
      const visible = Boolean(view) && pinned && !compact;
      $("scopePanel").hidden = !visible;
      $("workspace").classList.toggle("pinned", visible);
      updateInspectorWidth();
      if (!view) clear($("scopeTree"));
      else if (visible) scopeOptions($("scopeTree"));
    }

    function renderTools() {
      const menu = $("toolsMenu");
      clear(menu);
      for (const [action, label] of toolActions) {
        if (can(action)) menu.appendChild(button(label, {"data-action": action}));
      }
      if (can("clearSave")) menu.appendChild(button("Clear selected save", {"data-action": "clearSave"}));
      menu.appendChild(button("Reset browsing", {"data-reset": "true"}));
      updateNativeControls();
    }

    function render() {
      renderIdentity();
      renderTools();
      $("query").value = state.query;
      view = data ? browseModel.project(data, state) : null;
      if (!view) {
        clear($("rows"));
        clear($("metrics"));
        clear($("chips"));
        $("chips").hidden = true;
        $("queryError").hidden = true;
        $("filterCount").textContent = "";
        $("shownText").textContent = "No snapshot available";
        $("coverageText").textContent = "";
        $("warnings").textContent = "Warnings";
        renderGrouping();
        renderScope();
        renderInspector();
        updateNativeControls();
        return;
      }
      if (!view.error) state.lastValidQuery = state.query;
      $("queryError").hidden = !view.error;
      $("queryError").textContent = view.error ? `${view.error.message} (position ${view.error.pos + 1})` : "";
      $("query").setAttribute("aria-invalid", String(Boolean(view.error)));
      state.selected = view.selected ? view.selected.id : null;
      renderMetrics();
      renderChips();
      renderGrouping();
      renderRows();
      renderScope();
      renderInspector();
      if (!$("filterPanel").hidden) {
        renderFilterOptions();
        positionFilter();
      }
      const coverage = legacyInfo ? legacyInfo.coverage : data.snapshot.coverage;
      $("shownText").textContent = `Showing ${view.rows.length} of ${data.rows.length}` +
        (legacyInfo ? " published active binds" : ` · ${coverage.hidden} hidden`);
      $("coverageText").textContent = coverage ? `Coverage · ${coverage.active}/${coverage.total} active · ${coverage.saved} saved · ${coverage.unread} unread · ${coverage.partial} partial · ${coverage.skipped} skipped` : "Coverage details unavailable";
      $("warnings").textContent = coverage ? `${coverage.warnings} warnings` : "Warnings unavailable";
      updateNativeControls();
    }

    function syncWidth() {
      const previous = compact;
      const fontSize = rootFontSize();
      compact = app.clientWidth < fontSize * 66;
      app.classList.toggle("is-compact", compact);
      $("compactSort").hidden = !compact;
      if (!compact && !$("sortMenu").hidden) closePopups();
      if (compact && !previous) inspectorOpen = false;
      if (compact !== previous) {
        endColumnDrag();
        renderGrouping();
        if (view) renderRows();
      }
      renderScope();
      renderInspector();
      if (!$("filterPanel").hidden) positionFilter();
    }

    function rootFontSize() {
      return parseFloat(getComputedStyle(document.documentElement).fontSize);
    }

    function inspectorLimits() {
      const unit = rootFontSize();
      const minimum = Math.round(12 * unit);
      const scopeWidth = $("workspace").classList.contains("pinned") ? 14 * unit : 0;
      const maximum = Math.max(minimum, Math.min(4096, Math.floor(
        $("workspace").clientWidth - scopeWidth - 22 * unit - .45 * unit)));
      return {minimum, maximum};
    }

    function clampInspectorWidth(width) {
      const {minimum, maximum} = inspectorLimits();
      return Math.round(Math.max(minimum, Math.min(maximum, width)));
    }

    function updateInspectorWidth() {
      const {minimum, maximum} = inspectorLimits();
      const width = clampInspectorWidth(inspectorWidth ?? 21 * rootFontSize());
      $("workspace").style.setProperty("--inspector-width", `${width}px`);
      const divider = $("inspectorDivider");
      divider.setAttribute("aria-valuemin", String(minimum));
      divider.setAttribute("aria-valuemax", String(maximum));
      divider.setAttribute("aria-valuenow", String(width));
    }

    function setInspectorWidth(width) {
      inspectorWidth = clampInspectorWidth(width);
      updateInspectorWidth();
    }

    function positionFilter() {
      const panel = $("filterPanel");
      const header = app.querySelector(".app-head");
      const unit = parseFloat(getComputedStyle(document.documentElement).fontSize);
      // Keep the panel's Done button within the app even when chips enlarge the header.
      const top = Math.max(0, Math.min(header.offsetHeight, app.clientHeight - 17 * unit));
      panel.style.top = top + "px";
      panel.style.maxHeight = Math.max(0, Math.min(32 * unit, app.clientHeight - top - unit)) + "px";
    }

    function visibleRows() {
      return Array.from($("rows").querySelectorAll("[data-row]"));
    }

    function selectRow(id, open = false, focus = false) {
      if (!rowIndex.has(id)) return;
      state.selected = id;
      if (open) inspectorOpen = true;
      for (const row of visibleRows()) {
        const selected = Number(row.dataset.row) === id;
        row.setAttribute("aria-selected", String(selected));
        row.tabIndex = selected ? 0 : -1;
        if (selected && focus) row.focus();
      }
      renderInspector();
      if (open && compact) $("closeInspector").focus();
    }

    function closeInspector() {
      inspectorOpen = false;
      delete $("inspectorContent").dataset.scrollFocus;
      renderInspector();
      (visibleRows().find(row => Number(row.dataset.row) === state.selected) || $("inspectorToggle")).focus();
    }

    function jumpPeer(id) {
      if (!view.rows.some(row => row.id === id)) {
        clearBrowse();
        // Moving to a related binding must be possible even if the old filters hid it.
        status("Cleared browsing filters to show related binding.");
        notifyPreferences();
      }
      collapsed.clear();
      state.selected = id;
      render();
      selectRow(id, true, !compact);
      const target = visibleRows().find(row => Number(row.dataset.row) === id);
      if (target) target.scrollIntoView({block: "nearest"});
    }

    function closePopups(returnFocus = false) {
      let closed = false;
      for (const [panel, trigger] of popups) {
        if ($(panel).hidden) continue;
        $(panel).hidden = true;
        $(trigger).setAttribute("aria-expanded", "false");
        if (returnFocus) $(trigger).focus();
        closed = true;
      }
      return closed;
    }

    function togglePopup(panel, trigger) {
      const open = $(panel).hidden;
      closePopups();
      if (!open) { $(trigger).focus(); return; }
      if (panel === "filterPanel") renderFilterOptions();
      if (panel === "toolsMenu") renderTools();
      $(panel).hidden = false;
      if (panel === "filterPanel") positionFilter();
      $(trigger).setAttribute("aria-expanded", "true");
      const choice = $(panel).querySelector('[aria-selected="true"]') || $(panel).querySelector("button");
      if (choice) choice.focus();
    }

    function openModal(title, body) {
      closePopups();
      modalReturn = document.activeElement;
      $("modalTitle").textContent = title;
      clear($("modalBody"));
      $("modalBody").appendChild(body);
      $("overlay").hidden = false;
      $("closeModal").focus();
    }

    function closeModal() {
      $("overlay").hidden = true;
      if (modalReturn && modalReturn.isConnected) modalReturn.focus();
      modalReturn = null;
    }

    function coverageModal() {
      if (!data) return;
      const coverage = legacyInfo ? legacyInfo.coverage : data.snapshot.coverage;
      if (!coverage) { openModal("Coverage details", element("p", "Coverage details unavailable for this legacy export.")); return; }
      const content = element("div", "", {class: "coverage-grid"});
      for (const [name, label] of Object.entries(coverageLabels)) {
        const item = element("div", "", {class: "coverage-item"});
        item.appendChild(element("span", label));
        item.appendChild(element("strong", coverage[name]));
        content.appendChild(item);
      }
      openModal("Coverage details", content);
    }

    function warningModal() {
      if (!data) return;
      const coverage = legacyInfo ? legacyInfo.coverage : data.snapshot.coverage;
      if (!coverage) { openModal("Scan warnings", element("p", "Warning details unavailable for this legacy export.")); return; }
      const warnings = coverage.warnings;
      openModal("Scan warnings", element("p", warnings ? `${warnings} warnings reported by this snapshot. Inspect the host scan for details.` : "No scan warnings."));
    }

    async function reload() {
      if (busy || typeof refresh !== "function") return;
      busy = true;
      const before = revision;
      status(mode === "mo2" ? "Rescanning…" : "Refreshing…");
      renderIdentity();
      updateNativeControls();
      try {
        const response = await refresh();
        const wrapped = mode === "game" && response && response.projection;
        const next = wrapped || response;
        if (!destroyed && ((before === revision && setSnapshot(next, wrapped ? response.legacy : null)) ||
            (before !== revision && next && data && next.generation === data.generation &&
              next.profile === data.profile && next.publicationId === data.publicationId))) {
          status(snapshotNotice() || "Snapshot refreshed.");
        }
      } catch (error) {
        if (!destroyed && before === revision) {
          if (mode === "game" && error.unavailable === true) clearSnapshot();
          status((data ? "Showing previous snapshot. " : "") + (error.message || error), true);
        }
      } finally {
        busy = false;
        if (!destroyed) { renderIdentity(); updateNativeControls(); }
      }
    }

    async function invoke(action, sourceIndex = 0) {
      if (!can(action) || busy) return;
      const before = revision;
      const row = rowIndex.get(state.selected);
      busy = true;
      renderIdentity();
      updateNativeControls();
      try {
        const next = await actions[action]({generation: data ? data.generation : null, rowId: row ? row.id : null,
          assumeDefaults: data ? !data.assumeDefaults : false, sourceIndex});
        if (next && !destroyed && before === revision) {
          if (typeof next.details === "string") {
            if (!row || state.selected === row.id) openModal("Binding details", element("pre", next.details, {class: "native-details"}));
          } else if (typeof next.notice === "string") status(next.notice);
          else if (next.schema === 3) setSnapshot(next);
        }
      } catch (error) {
        if (!destroyed && before === revision) status(error.message || String(error), true);
      } finally {
        busy = false;
        if (!destroyed) { renderIdentity(); updateNativeControls(); }
      }
    }

    function sortBy(column) {
      state.descending = state.sort === column ? !state.descending : false;
      state.sort = column;
      render();
      notifyPreferences();
    }

    function moveColumn(column, target, after) {
      if (column === target || !columns.includes(column) || !columns.includes(target)) return;
      const order = columns.filter(name => name !== column);
      order.splice(order.indexOf(target) + Number(after), 0, column);
      if (order.every((name, index) => name === columns[index])) return;
      columns = order;
      renderGrouping();
      if (view) renderRows();
      notifyPreferences();
    }

    function clearColumnDrop() {
      for (const heading of $("tableWrap").querySelectorAll(".drop-before, .drop-after")) {
        heading.classList.remove("drop-before", "drop-after");
      }
    }

    function endColumnDrag(event) {
      if (!columnDrag || (event && event.pointerId !== columnDrag.pointerId)) return;
      const {heading, capture, pointerId, active} = columnDrag;
      columnDrag = null;
      if (active) suppressColumnClick = true;
      heading.classList.remove("dragging");
      clearColumnDrop();
      if (typeof capture.hasPointerCapture === "function" && capture.hasPointerCapture(pointerId)) {
        capture.releasePointerCapture(pointerId);
      }
    }

    function afterHeading(event, heading) {
      const bounds = heading.getBoundingClientRect();
      return event.clientX > bounds.left + bounds.width / 2;
    }

    const table = $("tableWrap");
    // Magelight's Ultralight renderer supports pointer events but does not
    // initiate native HTML drag and drop. Both hosts use the same gesture.
    on(window, "pointerdown", event => {
      if (event.button !== 0 || event.isPrimary === false) return;
      endColumnDrag();
      suppressColumnClick = false;
      const heading = event.target.closest && event.target.closest("th[data-column]");
      if (compact || !heading || !table.contains(heading)) return;
      columnDrag = {heading, capture: event.target.closest("button") || heading, pointerId: event.pointerId,
        startX: event.clientX, startY: event.clientY, active: false};
    });
    function columnDropHeading(event) {
      // Once captured, pointer events target the source rather than the
      // element under the pointer. Hit-test against the actual drop position.
      const target = document.elementFromPoint(event.clientX, event.clientY);
      const heading = target && target.closest("th[data-column]");
      return heading && table.contains(heading) ? heading : null;
    }
    on(window, "pointermove", event => {
      if (!columnDrag || event.pointerId !== columnDrag.pointerId) return;
      if (event.pointerType === "mouse" && !(event.buttons & 1)) {
        endColumnDrag(event);
        return;
      }
      if (!columnDrag.active) {
        if (Math.hypot(event.clientX - columnDrag.startX, event.clientY - columnDrag.startY) < 5) return;
        columnDrag.active = true;
        columnDrag.heading.classList.add("dragging");
        const capture = columnDrag.capture;
        if (event.isTrusted && typeof capture.setPointerCapture === "function") capture.setPointerCapture(event.pointerId);
      }
      event.preventDefault();
      clearColumnDrop();
      const heading = columnDropHeading(event);
      if (heading && heading !== columnDrag.heading) {
        heading.classList.add(afterHeading(event, heading) ? "drop-after" : "drop-before");
      }
    });
    on(window, "pointerup", event => {
      if (!columnDrag || event.pointerId !== columnDrag.pointerId) return;
      const source = columnDrag.heading;
      const target = columnDrag.active ? columnDropHeading(event) : null;
      const after = target && afterHeading(event, target);
      endColumnDrag(event);
      if (target && target !== source) moveColumn(source.dataset.column, target.dataset.column, after);
    });
    on(window, "pointercancel", endColumnDrag);
    on(table, "lostpointercapture", endColumnDrag);
    on(window, "blur", () => endColumnDrag());
    on(table, "keydown", event => {
      const heading = event.target.closest("th[data-column]");
      if (compact || !heading || !event.altKey || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const after = event.key === "ArrowRight";
      const target = columns[columns.indexOf(heading.dataset.column) + (after ? 1 : -1)];
      if (target) {
        moveColumn(heading.dataset.column, target, after);
        heading.querySelector("button").focus();
      }
    });

    const divider = $("inspectorDivider");
    on(divider, "pointerdown", event => {
      if (event.button !== 0 || divider.hidden) return;
      event.preventDefault();
      resizeDrag = {pointerId: event.pointerId, startX: event.clientX,
        width: $("inspector").getBoundingClientRect().width};
      $("workspace").classList.add("resizing");
      if (event.isTrusted && typeof divider.setPointerCapture === "function") divider.setPointerCapture(event.pointerId);
    });
    on(window, "pointermove", event => {
      if (resizeDrag && event.pointerId === resizeDrag.pointerId) {
        if (event.pointerType === "mouse" && !(event.buttons & 1)) {
          endInspectorDrag(event);
          return;
        }
        setInspectorWidth(resizeDrag.width + resizeDrag.startX - event.clientX);
      }
    });
    function endInspectorDrag(event) {
      if (!resizeDrag || (event && event.pointerId !== resizeDrag.pointerId)) return;
      const pointerId = resizeDrag.pointerId;
      resizeDrag = null;
      $("workspace").classList.remove("resizing");
      if (typeof divider.hasPointerCapture === "function" && divider.hasPointerCapture(pointerId)) {
        divider.releasePointerCapture(pointerId);
      }
      if (!destroyed) notifyPreferences();
    }
    on(window, "pointerup", endInspectorDrag);
    on(window, "pointercancel", endInspectorDrag);
    on(divider, "lostpointercapture", endInspectorDrag);
    on(window, "blur", () => endInspectorDrag());
    on(divider, "keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const {minimum, maximum} = inspectorLimits();
      const width = Number(divider.getAttribute("aria-valuenow"));
      setInspectorWidth(event.key === "Home" ? minimum : event.key === "End" ? maximum :
        width + (event.key === "ArrowLeft" ? 16 : -16));
      notifyPreferences();
    });

    function refocusOption(facet, value, parent, groupName = "") {
      const match = Array.from(parent.querySelectorAll("[data-option]"))
        .find(control => control.dataset.option === facet && control.dataset.value === value && (control.dataset.keyGroup || "") === groupName);
      if (match) match.focus();
      else if (!$("filterPanel").hidden) $("tab-" + tab).focus();
    }

    on(app, "click", event => {
      // A completed drag may still produce a click on its captured source.
      // Suppress that pointer click, but keep keyboard/programmatic activation.
      if (suppressColumnClick && event.detail > 0) {
        suppressColumnClick = false;
        event.preventDefault();
        return;
      }
      if (document.activeElement !== $("inspectorContent")) delete $("inspectorContent").dataset.scrollFocus;
      const control = event.target.closest("button");
      const row = event.target.closest("[data-row]");
      if (row && !control) {
        closePopups();
        selectRow(Number(row.dataset.row), true, !compact);
        return;
      }
      if (!control) {
        if (!event.target.closest(".popover")) closePopups();
        if (event.target === $("overlay")) closeModal();
        return;
      }
      const d = control.dataset;
      const clickedInsidePopup = Boolean(control.closest(".popover"));
      if (d.option) {
        if (!view) return;
        const parent = control.closest("#scopePanel") || $("filterPanel");
        if (d.option === "keyGroups") toggleKeyGroup(d.value);
        else if (d.option === "keys") toggleKey(d.value, d.keyGroup);
        else setFilter(d.option, d.value);
        refocusOption(d.option, d.value, parent, d.keyGroup);
      } else if (d.facet) {
        tab = d.facet;
        renderFilterOptions();
        $("tab-" + tab).focus();
      } else if (d.finding) {
        setFilter("findings", d.finding);
        const match = Array.from($("metrics").querySelectorAll("[data-finding]")).find(item => item.dataset.finding === d.finding);
        if (match) match.focus();
      } else if (d.removeFacet) {
        if (d.removeFacet === "query") { state.query = ""; state.lastValidQuery = ""; render(); if (mode === "game") notifyPreferences(); }
        else setFilter(d.removeFacet, d.value);
        $("addFilter").focus();
      } else if (d.group) {
        state.group = d.group;
        collapsed.clear();
        closePopups(true);
        render();
        notifyPreferences();
      } else if (d.groupKey) {
        if (collapsed.has(d.groupKey)) collapsed.delete(d.groupKey); else collapsed.add(d.groupKey);
        renderRows();
        const toggle = Array.from($("rows").querySelectorAll("[data-group-key]")).find(item => item.dataset.groupKey === d.groupKey);
        if (toggle) toggle.focus();
      } else if (d.sort) {
        if (!$("sortMenu").hidden) closePopups(true);
        sortBy(d.sort);
      } else if (d.peer) jumpPeer(Number(d.peer));
      else if (d.action) { closePopups(true); invoke(d.action, Number(d.sourceIndex || 0)); }
      else if (d.reset) { closePopups(true); reset(); }
      else {
        const popup = popups.find(([, trigger]) => trigger === control.id);
        if (popup) { togglePopup(...popup); return; }
        switch (control.id) {
          case "closeFilter": case "filterDone": case "closeHelp": closePopups(true); break;
          case "pinScope": pinned = !pinned; renderScope(); renderFilterOptions(); break;
          case "unpinScope": pinned = false; renderScope(); $("addFilter").focus(); break;
          case "reset": reset(); break;
          case "inspectorToggle": if (inspectorOpen) closeInspector(); else if (state.selected !== null) selectRow(state.selected, true); break;
          case "closeInspector": closeInspector(); break;
          case "refresh": reload(); break;
          case "coverage": if (can("coverageDetails")) invoke("coverageDetails"); else coverageModal(); break;
          case "warnings": if (can("scanWarnings")) invoke("scanWarnings"); else warningModal(); break;
          case "modalDone": case "closeModal": closeModal(); break;
          case "closeApp": if (typeof close === "function") close(); break;
          case "saveBrowse": invoke("selectSave"); break;
          case "visibility": invoke("setVisibility"); break;
          case "includeAssumed": invoke("setAssumedDefaults"); break;
        }
      }
      if (!clickedInsidePopup && !popups.some(([, trigger]) => trigger === control.id)) closePopups();
    });

    on($("query"), "input", event => {
      state.query = event.target.value;
      collapsed.clear();
      render();
      if (mode === "game") notifyPreferences();
    });

    // Embedded renderers can differ in their :focus-visible heuristics.
    // Keep reading-mode focus explicit for a visible controller focus ring.
    on($("inspectorContent"), "focus", () => { $("inspectorContent").dataset.scrollFocus = "true"; });
    on($("inspectorContent"), "blur", () => { delete $("inspectorContent").dataset.scrollFocus; });

    function visibleControls(parent) {
      return Array.from(parent.querySelectorAll("button:not([disabled]), input:not([disabled])"))
        .filter(node => node.getClientRects().length);
    }

    function focusBinding() {
      const target = visibleRows().find(row => Number(row.dataset.row) === state.selected) || visibleRows()[0];
      if (target) selectRow(Number(target.dataset.row), false, true);
      else ($("rows").querySelector("[data-group-key]") || $("addFilter")).focus();
    }

    function focusNextControl(controls, target, direction) {
      const next = Math.max(0, Math.min(controls.length - 1, controls.indexOf(target) + direction));
      if (controls[next]) controls[next].focus();
    }

    on(document, "keydown", event => {
      if (event.defaultPrevented) return;
      const target = event.target;
      if (document.activeElement !== $("inspectorContent")) delete $("inspectorContent").dataset.scrollFocus;
      if (event.key === "Escape") {
        if (!$("overlay").hidden) { event.preventDefault(); closeModal(); }
        else if (closePopups(true)) event.preventDefault();
        else if (inspectorOpen) { event.preventDefault(); closeInspector(); }
        else if (typeof close === "function") { event.preventDefault(); close(); }
        return;
      }
      // Magelight maps controller buttons to keyboard events. Enter/Space must
      // activate the focused control even for a synthesized key event, including
      // modal Close buttons. A visible modal confines activation to itself.
      if (mode === "game" && target.tagName === "BUTTON" && ["Enter", " "].includes(event.key)
          && ($("overlay").hidden || $("modal").contains(target))) {
        event.preventDefault();
        target.click();
        return;
      }
      if (!$("overlay").hidden) {
        if (event.key === "Tab") {
          const controls = visibleControls($("modal"));
          const next = event.shiftKey ? controls[controls.length - 1] : controls[0];
          const boundary = event.shiftKey ? controls[0] : controls[controls.length - 1];
          if (target === boundary && next) { event.preventDefault(); next.focus(); }
        }
        return;
      }
      const popup = popups.find(([panel]) => !$(panel).hidden && $(panel).contains(target));
      if (popup && ["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
        const controls = visibleControls($(popup[0]));
        const i = controls.indexOf(target);
        const next = event.key === "Home" ? 0 : event.key === "End" ? controls.length - 1 :
          Math.max(0, Math.min(controls.length - 1, i + (["ArrowDown", "ArrowRight"].includes(event.key) ? 1 : -1)));
        if (controls[next]) { event.preventDefault(); controls[next].focus(); }
        return;
      }
      const row = target.closest && target.closest("[data-row]");
      const group = target.closest && target.closest("[data-group-key]");
      if (row || group) {
        const id = row ? Number(row.dataset.row) : state.selected;
        if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
          const controls = mode === "game" ? Array.from($("rows").querySelectorAll("[data-row], [data-group-key]")) : visibleRows();
          const current = controls.indexOf(row || group);
          const next = event.key === "Home" ? 0 : event.key === "End" ? controls.length - 1 :
            current + (event.key === "ArrowDown" ? 1 : -1);
          if (controls[next]) {
            event.preventDefault();
            if (controls[next].dataset.row) selectRow(Number(controls[next].dataset.row), false, true);
            else controls[next].focus();
          } else if (mode === "game") {
            event.preventDefault();
            if (next < 0) $("addFilter").focus();
            else $("coverage").focus();
          }
        } else if (row && ["Enter", " ", "ArrowRight"].includes(event.key)) {
          event.preventDefault();
          selectRow(id, true);
          if (event.key === "ArrowRight") $("closeInspector").focus();
        } else if (event.key === "ArrowLeft") { event.preventDefault(); $("addFilter").focus(); }
      } else if (target === $("query") && event.key === "ArrowDown") {
        if (mode === "game" || visibleRows().length) {
          event.preventDefault();
          focusBinding();
        }
      } else if (mode === "game" && event.key === "ArrowLeft" && $("inspector").contains(target)) {
        event.preventDefault(); closeInspector();
      } else if (mode === "game" && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
        const header = app.querySelector(".app-head");
        const footer = app.querySelector(".foot");
        if (header.contains(target)) {
          if (target.tagName === "INPUT" && ["ArrowLeft", "ArrowRight"].includes(event.key)) return;
          event.preventDefault();
          if (event.key === "ArrowDown") focusBinding();
          else if (event.key === "ArrowUp") $("coverage").focus();
          else focusNextControl(visibleControls(header), target, event.key === "ArrowRight" ? 1 : -1);
        } else if (footer.contains(target)) {
          event.preventDefault();
          if (event.key === "ArrowUp") focusBinding();
          else if (event.key === "ArrowDown") $("addFilter").focus();
          else focusNextControl(visibleControls(footer), target, event.key === "ArrowRight" ? 1 : -1);
        } else if ($("inspector").contains(target)) {
          event.preventDefault();
          const controls = visibleControls($("inspector"));
          const direction = event.key === "ArrowUp" ? -1 : 1;
          const next = controls.indexOf(target) + direction;
          const content = $("inspectorContent");
          const vertical = ["ArrowUp", "ArrowDown"].includes(event.key);
          // Once focus reaches a vertical boundary, scroll the details so a
          // controller can read content without activating a hidden peer.
          if (target === content && event.key === "ArrowRight") {
            const viewport = content.getBoundingClientRect();
            const visiblePeer = visibleControls(content).find(control => {
              const bounds = control.getBoundingClientRect();
              return bounds.top >= viewport.top && bounds.bottom <= viewport.bottom;
            });
            delete content.dataset.scrollFocus;
            (visiblePeer || $("closeInspector")).focus();
          } else if (vertical && (target === content || next < 0 || next >= controls.length)
              && content.scrollHeight > content.clientHeight) {
            const previous = content.scrollTop;
            if (target !== content) content.focus();
            if (document.activeElement === content) content.dataset.scrollFocus = "true";
            content.scrollTop = previous + direction * Math.max(1, content.clientHeight / 3);
          } else if (target !== content) focusNextControl(controls, target, direction);
        } else { event.preventDefault(); focusBinding(); }
      } else if ((event.key === "/" || event.ctrlKey && event.key === "f") && target.tagName !== "INPUT") {
        event.preventDefault(); $("query").focus();
      }
    });

    on(window, "resize", syncWidth);
    function destroy() {
      destroyed = true;
      endInspectorDrag();
      endColumnDrag();
      for (const remove of listeners) remove();
      delete $("inspectorContent").dataset.scrollFocus;
      closePopups();
      closeModal();
      if (active === controller) active = null;
    }
    const controller = {setSnapshot, state, render, destroy, restorePreferences, setHostNotice: status};
    active = controller;
    syncWidth();
    inspectorOpen = !compact;
    if (snapshot) {
      if (!setSnapshot(snapshot, legacy)) render();
    } else { status("No snapshot available.", true); render(); }
    if (mode === "game") focusBinding();
    return controller;
  }

  return {start};
})();
