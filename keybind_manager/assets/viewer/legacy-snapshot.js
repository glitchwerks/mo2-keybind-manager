"use strict";

// Legacy publications expose only active key labels and optional aggregate
// coverage. Keep their validation independent of either presentation.
const legacySnapshot = (() => {
  const coverageFields = ["total", "active", "unbound", "other", "saved", "hidden",
    "unread", "partial", "skipped", "warnings"];
  const string = value => typeof value === "string";
  const hasText = value => string(value) && value.trim().length > 0;

  function validUtc(value) {
    if (!string(value) || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$/.test(value)) return false;
    const timestamp = Date.parse(value);
    return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0, 19) === value.slice(0, 19);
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

  function unavailable(message) {
    return Object.assign(Error(message), {unavailable: true});
  }

  function validate(data) {
    if (data && data.unavailable === true) {
      if (data.schema === 2 && data.reason === "selection_changed") {
        throw unavailable("The MO2 save selection changed. Publish a snapshot or relaunch through MO2.");
      }
      if (data.schema === 1 || (data.schema === 2 && data.reason === "scan_failed")) {
        throw unavailable("The MO2 scan failed. Check the MO2 log and relaunch.");
      }
    }
    if (!data || ![1, 2].includes(data.schema) || !hasText(data.profile) || !validUtc(data.generatedUtc)
        || data.unavailable === true || !Array.isArray(data.binds) || !data.binds.every(validBinding)
        || (data.schema === 2 && !validSnapshot(data))) {
      throw Error("Incompatible key list. Update the MO2 exporter and relaunch.");
    }
    return data;
  }

  return {validate};
})();

if (typeof module !== "undefined" && module.exports) module.exports = legacySnapshot;
