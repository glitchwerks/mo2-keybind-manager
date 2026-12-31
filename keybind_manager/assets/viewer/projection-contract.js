"use strict";

// The portable adapter has no dependency on native host commands. Keep the
// released viewer's schema 1/2 parser behind the explicit validateLegacy callback.
const projectionContract = (() => {
  const legacyPath = "SKSE/Plugins/KeybindManager/viewer.json";
  const projectionPath = "SKSE/Plugins/KeybindManager/projection.json";
  const coverageFields = ["total", "active", "unbound", "other", "saved", "hidden",
    "unread", "partial", "skipped", "warnings"];
  const summaryCounts = ["binds", "conflicts", "conflict_binds", "overlaps", "sources",
    "modifier_warnings", "unbound", "unpaired", "assumed"];
  const summaryCategories = ["conflicts", "overlaps", "modifier", "unbound", "unpaired", "assumed"];
  const severityNames = ["CONFLICT", "OVERLAP", "MODIFIER_WARNING", "UNPAIRED", "ASSUMED", "SAME_MOD"];
  const rowStrings = ["mod", "action", "context", "contextText", "status", "keyLabel",
    "keyText", "keyGroup", "setInText", "override", "detectedContext"];
  const statuses = ["Set in game", "Replaced", "Unconfirmed", "Active key unknown",
    "Default, not yet saved in game", "No key yet", "Unbound", "Uses a game control's key"];
  const string = value => typeof value === "string";
  const hasText = value => string(value) && value.trim().length > 0;
  const natural = value => Number.isSafeInteger(value) && value >= 0;
  const boolean = value => typeof value === "boolean";
  const nullableNatural = value => value === null || natural(value);
  const nullableString = value => value === null || string(value);
  const nullableSeverity = value => value === null || severityNames.includes(value);
  const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const marker = value => string(value) && /^[0-9a-f]{32}$/.test(value);
  const strings = value => Array.isArray(value) && value.every(string);
  const ids = value => Array.isArray(value) && value.every(natural) && new Set(value).size === value.length;
  const membersOf = (value, known) => ids(value) && value.every(id => known.has(id));

  function hasFields(value, required, optional = []) {
    return record(value) && required.every(key => Object.prototype.hasOwnProperty.call(value, key))
      && Object.keys(value).every(key => required.includes(key) || optional.includes(key));
  }

  function check(condition, field) {
    if (!condition) throw Error("Invalid shared projection: " + field + ".");
  }

  function validUtc(value) {
    if (!string(value) || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$/.test(value)) return false;
    const time = Date.parse(value);
    return Number.isFinite(time)
      && new Date(time).toISOString().slice(0, 19) === value.slice(0, 19);
  }

  function validSource(source) {
    return hasFields(source, ["kind", "origin", "setIn"]) && Object.values(source).every(string);
  }

  function validRow(row) {
    const queryStrings = ["key", "mod", "action", "text", "source", "setIn"];
    const sortStrings = ["mod", "action", "context", "source", "setIn"];
    return hasFields(row, [...rowStrings, "id", "contextKnown", "counts", "device", "code",
      "modifierCodes", "modifierLabels", "unpairedModifier", "modifierNames", "source", "setIns",
      "layers", "canStoreModifier", "query", "sort", "findingIds", "markIds", "severity"])
      && rowStrings.every(key => string(row[key])) && natural(row.id) && boolean(row.contextKnown)
      && boolean(row.counts) && boolean(row.canStoreModifier) && statuses.includes(row.status)
      && [null, "Keyboard", "Mouse", "Gamepad"].includes(row.device)
      && nullableNatural(row.code) && nullableNatural(row.unpairedModifier)
      && ids(row.modifierCodes) && strings(row.modifierLabels) && strings(row.modifierNames)
      && row.modifierCodes.length === row.modifierLabels.length
      && validSource(row.source) && strings(row.setIns) && Array.isArray(row.layers) && row.layers.every(validSource)
      && hasFields(row.query, [...queryStrings, "modifiers"]) && queryStrings.every(key => string(row.query[key]))
      && strings(row.query.modifiers) && hasFields(row.sort, [...sortStrings, "key"])
      && sortStrings.every(key => string(row.sort[key])) && Array.isArray(row.sort.key)
      && row.sort.key.length === 3 && row.sort.key.every(natural)
      && ids(row.findingIds) && ids(row.markIds) && nullableSeverity(row.severity)
      && row.counts === (row.code !== null && ["Set in game", "Default, not yet saved in game"].includes(row.status));
  }

  function validateFindings(data, rows) {
    const findings = new Map();
    const membership = new Map(data.rows.map(row => [row.id, new Set()]));
    for (const finding of data.findings) {
      check(hasFields(finding, ["id", "severity", "summary", "ignored", "rowIds"])
        && natural(finding.id) && !findings.has(finding.id) && severityNames.includes(finding.severity)
        && string(finding.summary) && boolean(finding.ignored)
        && membersOf(finding.rowIds, rows) && finding.rowIds.length > 0, "findings");
      findings.set(finding.id, finding);
      for (const id of finding.rowIds) membership.get(id).add(finding.id);
    }
    for (const row of data.rows) {
      const expected = membership.get(row.id);
      check(expected.size === row.findingIds.length && membersOf(row.findingIds, expected)
        && membersOf(row.markIds, expected) && row.markIds.every(id => !findings.get(id).ignored)
        && row.severity === (row.markIds.length ? findings.get(row.markIds[0]).severity : null), "row finding membership");
    }
  }

  function validateSummary(summary, rows, findings) {
    const conflictFindings = findings.filter(finding => finding.severity === "CONFLICT");
    const conflictRows = new Set();
    for (const finding of conflictFindings) {
      for (const id of finding.rowIds) conflictRows.add(id);
    }
    check(hasFields(summary, ["counts", "rowIds"]) && hasFields(summary.counts, summaryCounts)
      && summaryCounts.every(key => natural(summary.counts[key]))
      && hasFields(summary.rowIds, summaryCategories)
      && summaryCategories.every(key => membersOf(summary.rowIds[key], rows))
      && summary.counts.binds === rows.size && summary.counts.conflict_binds === summary.rowIds.conflicts.length
      && summary.rowIds.conflicts.length === conflictRows.size && membersOf(summary.rowIds.conflicts, conflictRows)
      && summary.counts.conflicts === conflictFindings.length
      && summary.counts.assumed === findings.filter(finding => finding.severity === "ASSUMED").length
      && summary.counts.overlaps === summary.rowIds.overlaps.length
      && summary.counts.modifier_warnings === summary.rowIds.modifier.length
      && summary.counts.unbound === summary.rowIds.unbound.length
      && summary.counts.unpaired === summary.rowIds.unpaired.length, "summary");
  }

  function validOptions(options, limit, withCodes = false) {
    if (!Array.isArray(options)) return false;
    const fields = withCodes ? ["label", "count", "codes"] : ["label", "count"];
    return options.every(option => hasFields(option, fields) && string(option.label)
      && natural(option.count) && option.count <= limit && (!withCodes || ids(option.codes)))
      && new Set(options.map(option => option.label)).size === options.length;
  }

  function validateFacets(facets, count) {
    const simpleFacets = ["devices", "sources", "setIns", "keys", "modifiers"];
    check(hasFields(facets, [...simpleFacets, "keyGroups"])
      && simpleFacets.every(key => validOptions(facets[key], count))
      && Array.isArray(facets.keyGroups) && facets.keyGroups.every(group =>
        hasFields(group, ["label", "count", "keys"]) && string(group.label)
        && natural(group.count) && group.count <= count && validOptions(group.keys, group.count, true))
      && new Set(facets.keyGroups.map(group => group.label)).size === facets.keyGroups.length, "facets");
  }

  function validateScopes(scopes, rows) {
    check(scopes.every(scope => hasFields(scope, ["kind", "context", "mod", "count", "conflictCount",
      "rowIds", "selectedRowIds"]) && ["all", "context", "mod"].includes(scope.kind)
      && string(scope.context) && nullableString(scope.mod) && natural(scope.count)
      && natural(scope.conflictCount) && scope.conflictCount <= scope.count
      && membersOf(scope.rowIds, rows) && scope.count === scope.rowIds.length
      && membersOf(scope.selectedRowIds, rows) && membersOf(scope.rowIds, new Set(scope.selectedRowIds))), "scopes");
  }

  function validGrouping(grouping, rows, by) {
    if (!Array.isArray(grouping)) return false;
    const members = new Set(), identities = new Set();
    for (const group of grouping) {
      if (!hasFields(group, ["identity", "title", "device", "rowIds", "severity", "sub"])
        || !Array.isArray(group.identity) || group.identity.length !== 2 || group.identity[0] !== by
        || !(string(group.identity[1]) || natural(group.identity[1])) || !string(group.title)
        || !string(group.device) || !string(group.sub) || !nullableSeverity(group.severity)
        || !membersOf(group.rowIds, rows) || group.rowIds.length === 0) return false;
      const identity = JSON.stringify(group.identity);
      if (identities.has(identity)) return false;
      identities.add(identity);
      for (const id of group.rowIds) {
        if (members.has(id)) return false;
        const row = rows.get(id);
        const keyIdentity = row.code ?? (row.unpairedModifier === null ? "Unbound" : "Unpaired modifiers");
        const expected = by === "Key" ? keyIdentity : row.mod;
        if (group.identity[1] !== expected) return false;
        if (by === "Key" && row.code !== null && group.device !== row.device) return false;
        members.add(id);
      }
    }
    return members.size === rows.size;
  }

  function validateProjection(data) {
    check(hasFields(data, ["schema", "generation", "profile", "generatedUtc", "snapshot",
      "assumeDefaults", "rows", "findings", "summary", "facets", "scopes", "groupings"],
      ["publicationId"]) && data.schema === 3 && natural(data.generation) && hasText(data.profile)
      && validUtc(data.generatedUtc) && typeof data.assumeDefaults === "boolean"
      && (!Object.prototype.hasOwnProperty.call(data, "publicationId") || marker(data.publicationId)), "identity");
    const snapshot = data.snapshot;
    check(hasFields(snapshot, ["mode", "save", "notice", "coverage"]) && string(snapshot.notice)
      && (snapshot.mode === "save" ? hasText(snapshot.save) : snapshot.mode === "profile" && snapshot.save === ""), "snapshot");
    check(Array.isArray(data.rows) && Array.isArray(data.findings) && record(data.summary)
      && record(data.facets) && Array.isArray(data.scopes) && record(data.groupings), "collections");
    check(data.rows.every(validRow), "rows");
    const rows = new Map(data.rows.map(row => [row.id, row]));
    check(rows.size === data.rows.length, "duplicate row identifiers");
    const coverage = snapshot.coverage;
    check(hasFields(coverage, coverageFields) && coverageFields.every(key => natural(coverage[key]))
      && coverage.total === data.rows.length
      && coverage.active === data.rows.filter(row => row.counts).length
      && coverage.unbound === data.rows.filter(row => row.status === "Unbound").length
      && coverage.other === coverage.total - coverage.active - coverage.unbound
      && coverage.saved === data.rows.filter(row => row.source.setIn === "Save game").length
      && (snapshot.mode === "save" || coverage.saved === 0), "coverage");
    validateFindings(data, rows);
    validateSummary(data.summary, rows, data.findings);
    validateFacets(data.facets, rows.size);
    validateScopes(data.scopes, rows);
    check(hasFields(data.groupings, ["key", "mod"]) && validGrouping(data.groupings.key, rows, "Key")
      && validGrouping(data.groupings.mod, rows, "Mod"), "groupings");
    return data;
  }

  function result(data, reducedReason = null) {
    const fullProjection = data.schema === 3;
    const capabilities = Object.freeze({readOnly: true, nativeActions: false, fullProjection,
      coverage: data.schema >= 2, findings: fullProjection, facets: fullProjection, inspector: fullProjection});
    return {data, capabilities, reducedReason};
  }

  function matchesPublication(current, legacy) {
    return current.publicationId === legacy.publicationId && current.profile === legacy.profile
      && current.generatedUtc === legacy.generatedUtc
      && ["mode", "save", "notice"].every(key => current.snapshot[key] === legacy.snapshot[key])
      && coverageFields.every(key => current.snapshot.coverage[key] === legacy.snapshot.coverage[key]);
  }

  async function readPublication(host, validateLegacy) {
    if (!host || !host.files || typeof host.files.read !== "function") throw Error("Viewer file access unavailable.");
    const legacy = validateLegacy(JSON.parse(await host.files.read(legacyPath)));
    if (legacy.schema !== 2 || !marker(legacy.publicationId)) {
      return result(legacy, "Legacy exporter. Full projection unavailable.");
    }
    let current;
    try {
      current = validateProjection(JSON.parse(await host.files.read(projectionPath)));
    } catch (_) {
      return result(legacy, "Full projection missing or invalid. Showing the last committed legacy snapshot.");
    }
    if (!matchesPublication(current, legacy)) {
      return result(legacy, "Full projection belongs to a different publication. Showing the committed legacy snapshot.");
    }
    return result(current);
  }

  function readPortable(text, validateLegacy) {
    let data;
    try {
      data = JSON.parse(text);
    } catch (_) {
      throw Error("Invalid JSON. Choose a Keybind Manager snapshot.");
    }
    if (data && data.schema === 3) return result(validateProjection(data));
    return result(validateLegacy(data), "Legacy snapshot. Full projection unavailable.");
  }

  return {validateProjection, readPublication, readPortable};
})();

if (typeof module !== "undefined" && module.exports) module.exports = projectionContract;
