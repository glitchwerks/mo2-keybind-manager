"use strict";

// Privileged commands are available only in the local MO2 WebChannel page.
// The portable snapshot never supplies the channel, capabilities or handles.
const mo2Adapter = (() => {
  const actions = ["selectSave", "clearSave", "setAssumedDefaults", "setVisibility", "contextRules",
    "scanWarnings", "coverageDetails", "publish", "openBrowser", "exportHtml", "viewerShortcut",
    "inspect", "openSource", "copyPath", "showFolder", "setContext"];
  const sourceActions = ["openSource", "copyPath", "showFolder"];
  const rowActions = ["inspect", "setContext", ...sourceActions];
  const operations = [...actions, "rescan", "close", "saveBrowsePreferences"];
  const contract = typeof module !== "undefined" && module.exports
    ? require("./projection-contract.js") : projectionContract;

  function object(value) {
    return value && typeof value === "object" && !Array.isArray(value);
  }

  function sameStamp(a, b) {
    return a && b && a.session === b.session && a.profile === b.profile &&
      a.saveRevision === b.saveRevision && a.generation === b.generation;
  }

  function validateEnvelope(value) {
    if (!object(value) || !object(value.stamp) || !object(value.handles) || !object(value.capabilities)) {
      throw Error("Invalid MO2 host response.");
    }
    const {stamp, snapshot, handles} = value;
    if (typeof stamp.session !== "string" || !stamp.session || typeof stamp.profile !== "string" ||
        !stamp.profile || typeof stamp.saveRevision !== "string" ||
        !Number.isSafeInteger(stamp.generation) || stamp.generation < 0) {
      throw Error("Invalid MO2 host identity.");
    }
    const data = snapshot === null ? null : contract.validateProjection(snapshot);
    if (data && (data.generation !== stamp.generation || data.profile !== stamp.profile)) {
      throw Error("MO2 snapshot identity changed.");
    }
    if (data) {
      for (const row of data.rows) {
        const entry = handles[row.id];
        if (!object(entry) || typeof entry.rowHandle !== "string" || !entry.rowHandle ||
            !Array.isArray(entry.sourceHandles) || entry.sourceHandles.length !== row.layers.length + 1 ||
            entry.sourceHandles.some(source => !object(source) || typeof source.sourceHandle !== "string" ||
              !source.sourceHandle || typeof source.canOpen !== "boolean" || typeof source.canLocate !== "boolean")) {
          throw Error("Invalid MO2 row handles.");
        }
      }
    } else if (Object.keys(handles).length) {
      throw Error("Unexpected MO2 row handles.");
    }
    return {stamp, snapshot: data, handles, capabilities: value.capabilities,
      preferences: value.preferences, notice: typeof value.notice === "string" ? value.notice : "",
      error: value.error === true};
  }

  function connect(host, startViewer) {
    const capabilities = {}, pending = new Map(), expired = new Set();
    let current = null, sequence = 0, disposed = false, restored = false;
    let preferenceIntent = null, preferenceWrite = null, preferenceWaitStamp = null, closing = null;
    const viewer = startViewer({mode: "mo2", capabilities,
      actions: Object.fromEntries(actions.map(action => [action, args => act(action, args)])),
      refresh: () => act("rescan", {}), close,
      rowCapability, onPreferences: savePreferences});

    function report(error) {
      if (!disposed) viewer.setHostNotice(error.message || String(error), true);
    }

    function accept(value) {
      const next = validateEnvelope(value);
      if (current && (next.stamp.session !== current.stamp.session || next.stamp.profile !== current.stamp.profile ||
          next.stamp.generation < current.stamp.generation ||
          (next.stamp.generation === current.stamp.generation && !sameStamp(next.stamp, current.stamp)) ||
          (sameStamp(next.stamp, current.stamp) && !current.snapshot && next.snapshot))) {
        throw Error("MO2 host identity changed.");
      }
      const changed = !current || !sameStamp(current.stamp, next.stamp);
      current = next;
      for (const operation of operations) {
        delete capabilities[operation];
        if (next.capabilities[operation] === true) capabilities[operation] = true;
      }
      // Install every new authoritative generation before returning the reply.
      // A concurrent publication can have changed the shared renderer's revision.
      if ((changed || !restored) && next.snapshot) viewer.setSnapshot(next.snapshot);
      if (!restored && next.snapshot) {
        if (next.preferences) viewer.restorePreferences(next.preferences);
        restored = true;
      }
      if (next.notice) viewer.setHostNotice(next.notice, next.error);
      viewer.render();
      flushPreferences();
      return next.snapshot;
    }

    function rowCapability(operation, rowId, sourceIndex = 0) {
      if (!current || !capabilities[operation] || !current.snapshot) return false;
      const row = current.handles[rowId];
      if (!row) return false;
      if (!sourceActions.includes(operation)) return true;
      const source = row.sourceHandles[sourceIndex];
      return Boolean(source && (operation === "openSource" ? source.canOpen : source.canLocate));
    }

    function send(operation, fields = {}) {
      if (disposed) return Promise.reject(Error("MO2 host closed."));
      const requestId = String(++sequence);
      const stamp = current ? current.stamp : null;
      const request = {...(operation === "bootstrap" ? {} : stamp), ...fields, operation, requestId};
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
          pending.delete(requestId);
          // A scan or a user-operated native dialog may finish after the UI timeout.
          // Keep only recent known IDs so late authoritative replies can resynchronize.
          expired.add(requestId);
          if (expired.size > 32) expired.delete(expired.values().next().value);
          reject(Error("MO2 action timed out. Rescan or reopen Keybind Manager."));
        }, 300000);
        pending.set(requestId, {resolve, reject, timer, stamp, operation});
        try { host.dispatch(JSON.stringify(request)); }
        catch (error) { clearTimeout(timer); pending.delete(requestId); reject(error); }
      });
    }

    async function act(operation, args) {
      if (!current || !capabilities[operation]) throw Error("MO2 action is unavailable.");
      if (args.generation != null && args.generation !== current.stamp.generation &&
          !["selectSave", "clearSave"].includes(operation)) {
        throw Error("MO2 scan changed. Select a binding from the current result.");
      }
      const fields = {};
      if (rowActions.includes(operation)) {
        if (!rowCapability(operation, args.rowId, args.sourceIndex)) throw Error("MO2 source or row is unavailable.");
        const row = current.handles[args.rowId];
        fields.rowHandle = row.rowHandle;
        if (sourceActions.includes(operation)) fields.sourceHandle = row.sourceHandles[args.sourceIndex || 0].sourceHandle;
      }
      if (operation === "setAssumedDefaults") fields.assumeDefaults = Boolean(args.assumeDefaults);
      if (operation === "saveBrowsePreferences") fields.preferences = args.preferences;
      const result = await send(operation, fields);
      return result;
    }

    function savePreferences(preferences) {
      if (!current || !capabilities.saveBrowsePreferences || !restored) return;
      preferenceIntent = preferences;
      flushPreferences();
    }

    function flushPreferences() {
      if (preferenceWrite || disposed || !current || !capabilities.saveBrowsePreferences ||
          !preferenceIntent || sameStamp(preferenceWaitStamp, current.stamp)) return preferenceWrite;
      const preferences = preferenceIntent, stamp = current.stamp;
      preferenceIntent = null;
      preferenceWaitStamp = null;
      preferenceWrite = act("saveBrowsePreferences", {preferences}).catch(error => {
        if (/identity changed/i.test(error.message) && !disposed) {
          if (!preferenceIntent) preferenceIntent = preferences;
          preferenceWaitStamp = stamp;
        } else report(error);
      }).finally(() => {
        preferenceWrite = null;
        flushPreferences();
      });
      return preferenceWrite;
    }

    function close() {
      if (!closing) closing = finishClose().catch(report).finally(() => { closing = null; });
      return closing;
    }

    async function finishClose() {
      let requestedBootstrap = false;
      while (preferenceWrite || preferenceIntent) {
        const write = flushPreferences();
        if (write) await write;
        else if (!requestedBootstrap) {
          requestedBootstrap = true;
          await send("bootstrap");
        } else throw Error("Could not save browsing preferences. Rescan to retry.");
      }
      return act("close", {});
    }

    host.published.connect(wire => {
      if (disposed) return;
      try { accept(JSON.parse(wire)); }
      catch (error) { report(error); }
    });
    host.replied.connect(wire => {
      if (disposed) return;
      let message;
      try { message = JSON.parse(wire); }
      catch (error) { report(error); return; }
      const item = pending.get(message.requestId);
      if (!item) {
        if (expired.delete(message.requestId) && !message.error && object(message.result) &&
            Object.prototype.hasOwnProperty.call(message.result, "stamp")) {
          try { accept(message.result); }
          catch (_) { /* An already superseded reply cannot change the current scan. */ }
        }
        return;
      }
      pending.delete(message.requestId);
      clearTimeout(item.timer);
      try {
        if (message.error) throw Error(message.error);
        if (object(message.result) && Object.prototype.hasOwnProperty.call(message.result, "stamp")) {
          item.resolve(accept(message.result));
        } else {
          if (item.stamp && item.operation !== "saveBrowsePreferences" &&
              (!sameStamp(item.stamp, current.stamp) ||
                (rowActions.includes(item.operation) && !current.snapshot))) throw Error("MO2 scan changed.");
          item.resolve(message.result);
        }
      } catch (error) { item.reject(error); }
    });
    host.ready();
    const ready = send("bootstrap").catch(report);
    function dispose() {
      disposed = true;
      for (const item of pending.values()) {
        clearTimeout(item.timer);
        item.reject(Error("MO2 host closed."));
      }
      pending.clear();
      expired.clear();
    }
    return {ready, dispose};
  }

  return {connect};
})();

if (typeof module !== "undefined" && module.exports) module.exports = mo2Adapter;
else new QWebChannel(qt.webChannelTransport, channel => mo2Adapter.connect(channel.objects.host, unifiedViewer.start));
