"use strict";

// Browsing only: projection rows, findings and aggregate analysis stay authoritative.
const browseModel = (() => {
  const fields = ["key", "modifier", "mod", "action", "source", "setin"];
  const modifierNames = ["shift", "ctrl", "alt"];
  const operators = ["AND", "OR", "NOT"];
  const severityOrder = ["CONFLICT", "OVERLAP", "MODIFIER_WARNING", "UNPAIRED", "ASSUMED", "SAME_MOD"];

  // Python str.casefold() is more than lowercase. Per-code-point upper/lower
  // performs full folding, apart from dotless I, capital sharp S and Cherokee.
  function casefold(text) {
    return Array.from(text, char => {
      if (char === "\u0131") return char;
      if (char === "\u1e9e") return "ss";
      if (/[\u13a0-\u13ff\uab70-\uabbf]/u.test(char)) return char.toUpperCase();
      return char.toUpperCase().toLowerCase();
    }).join("");
  }

  // Match Python str.isspace(), including its C0 separator characters.
  const whitespace = char => /[\t-\r\x1c-\x20\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/u.test(char);
  const normalizeKey = value => casefold(Array.from(value).filter(char => !whitespace(char)).join(""));

  // Python lexicographic ordering compares Unicode code points, not locale or UTF-16 units.
  function compareText(a, b) {
    const left = Array.from(a), right = Array.from(b);
    for (let i = 0; i < Math.min(left.length, right.length); i++) {
      const difference = left[i].codePointAt(0) - right[i].codePointAt(0);
      if (difference) return difference;
    }
    return left.length - right.length;
  }

  function queryError(message, pos) {
    throw {message, pos};
  }

  function tokenize(text) {
    const chars = Array.from(text);
    const tokens = [];
    let i = 0;
    while (i < chars.length) {
      const char = chars[i];
      if (whitespace(char)) {
        i++;
      } else if (char === "(" || char === ")") {
        tokens.push({kind: char, pos: i++});
      } else if (char === "-" && i + 1 < chars.length && !whitespace(chars[i + 1])) {
        tokens.push({kind: "NOT", pos: i++});
      } else {
        const start = i;
        let word = "", colon = -1;
        while (i < chars.length && !whitespace(chars[i]) && !["(", ")"].includes(chars[i])) {
          if (chars[i] === '"') {
            const end = chars.indexOf('"', i + 1);
            if (end < 0) queryError("Missing closing quote", i);
            word += chars.slice(i + 1, end).join("");
            i = end + 1;
            continue;
          }
          if (chars[i] === ":" && colon < 0 && word) colon = word.length;
          word += chars[i++];
        }
        const raw = chars.slice(start, i).join("");
        if (operators.includes(raw)) {
          tokens.push({kind: raw, pos: start});
        } else {
          tokens.push({
            kind: "term", pos: start, field: colon < 0 ? "" : casefold(word.slice(0, colon)),
            value: colon < 0 ? word : word.slice(colon + 1)
          });
        }
      }
    }
    return tokens;
  }

  function term(token) {
    const value = casefold(token.value);
    const field = token.field;
    if (!field) return row => row.text.includes(value);
    if (!fields.includes(field)) {
      queryError("Unknown field '" + field + "' (use " + fields.join(", ") + ")", token.pos);
    }
    if (!value) queryError("Nothing after '" + field + ":'", token.pos);
    if (field === "key") {
      const key = normalizeKey(value);
      return row => row.key === key;
    }
    if (field === "modifier") {
      if (value === "none") return row => row.modifiers.length === 0;
      if (!modifierNames.includes(value)) {
        queryError("modifier: takes shift, ctrl, alt or none", token.pos);
      }
      return row => row.modifiers.includes(value);
    }
    if (field === "source") return row => row.source === value;
    if (field === "setin") return row => row.setIn === value;
    return row => row[field].includes(value);
  }

  // The same recursive descent grammar as query.py: OR, implicit/explicit AND,
  // NOT (or minus), then words and parentheses. An invalid query accepts all.
  function parseQuery(text) {
    try {
      const tokens = tokenize(text);
      let i = 0;
      const peek = () => tokens[i];
      const take = () => tokens[i++];
      function atom() {
        const token = take();
        if (!token) queryError("Expected a search term at the end", Array.from(text).length);
        if (token.kind === "(") {
          const inner = or();
          const close = take();
          if (!close || close.kind !== ")") queryError("Missing ')' for this '('", token.pos);
          return inner;
        }
        if (token.kind === "term") return term(token);
        queryError("Expected a search term before " + (token.kind === ")" ? "')'" : token.kind), token.pos);
      }
      function not() {
        if (peek() && peek().kind === "NOT") {
          take();
          const inner = not();
          return row => !inner(row);
        }
        return atom();
      }
      function and() {
        const parts = [not()];
        while (peek() && !["OR", ")"].includes(peek().kind)) {
          if (peek().kind === "AND") take();
          parts.push(not());
        }
        return parts.length === 1 ? parts[0] : row => parts.every(predicate => predicate(row));
      }
      function or() {
        const parts = [and()];
        while (peek() && peek().kind === "OR") {
          take();
          parts.push(and());
        }
        return parts.length === 1 ? parts[0] : row => parts.some(predicate => predicate(row));
      }
      const matches = tokens.length ? or() : () => true;
      if (peek()) queryError("Unmatched ')'", peek().pos);
      return {matches, error: null};
    } catch (error) {
      // Extremely deep input can exceed the engine's recursion limit. Keep the
      // browse result usable and report that input as invalid too.
      if (error instanceof RangeError) {
        return {matches: () => true, error: {message: "Search expression is too deeply nested", pos: 0}};
      }
      if (typeof error.pos === "number") return {matches: () => true, error};
      throw error;
    }
  }

  function createState() {
    return {
      query: "", lastValidQuery: "", filters: {
        scope: [], keys: [], keyGroups: [], modifiers: [],
        devices: [], sources: [], setIns: [], findings: []
      },
      issues: false, group: "Key", sort: "key", descending: false, selected: null
    };
  }

  const scopeKey = scope => JSON.stringify([scope.context, scope.mod]);
  const hasAny = (values, predicate) => !values.length || values.some(predicate);
  const count = (counts, label) => {
    counts.set(label, (counts.get(label) || 0) + 1);
  };
  const option = (label, counts) => ({label, count: counts.get(label) || 0});

  // Each marginal count ignores the selection in its own facet. Keys and key
  // groups are a single facet (OR); modifier choices require all checked sides.
  function filtersFor(data, state, query) {
    const filter = {};
    for (const [name, values] of Object.entries(state.filters)) filter[name] = Array.from(values);
    const scopeRows = new Set();
    for (const scope of data.scopes) {
      if (filter.scope.includes(scopeKey(scope))) {
        for (const id of scope.selectedRowIds) scopeRows.add(id);
      }
    }
    const findingRows = new Set();
    for (const name of filter.findings) {
      for (const id of data.summary.rowIds[name] || []) findingRows.add(id);
    }
    const modifiers = filter.modifiers.map(casefold);
    return (row, except = "") => {
      if (except !== "scope" && filter.scope.length && !scopeRows.has(row.id)) return false;
      if (except !== "findings" && filter.findings.length && !findingRows.has(row.id)) return false;
      if (except !== "devices" && !hasAny(filter.devices, value => value === row.device)) return false;
      if (except !== "sources" && !hasAny(filter.sources, value => value === row.source.kind)) return false;
      if (except !== "setIns" && !hasAny(filter.setIns, value => row.setIns.includes(value))) return false;
      if (except !== "keys" && (filter.keys.length || filter.keyGroups.length)
          && !filter.keys.includes(row.keyLabel) && !filter.keyGroups.includes(row.keyGroup)) return false;
      if (except !== "modifiers" && modifiers.length) {
        if (modifiers.includes("none") ? row.modifierNames.length !== 0
          : !modifiers.every(name => row.modifierNames.includes(name))) return false;
      }
      if (state.issues && !severityOrder.slice(0, -1).includes(row.severity)) return false;
      return query.matches(row.query);
    };
  }

  function regularFacet(data, state, matches, name, labels) {
    const counts = new Map();
    for (const row of data.rows) {
      if (matches(row, name)) {
        for (const label of labels(row)) count(counts, label);
      }
    }
    const catalog = data.facets[name].map(item => item.label);
    if (name === "sources" || name === "setIns") {
      for (const selected of state.filters[name]) {
        if (!catalog.includes(selected)) catalog.push(selected);
      }
      catalog.sort((a, b) => compareText(casefold(a), casefold(b)));
    }
    return catalog.map(label => option(label, counts));
  }

  function keyFacets(data, state, matches) {
    const keys = new Map();
    const groupCounts = new Map();
    const groupKeys = new Map();
    for (const row of data.rows) {
      if (!matches(row, "keys")) continue;
      count(keys, row.keyLabel);
      count(groupCounts, row.keyGroup);
      if (!groupKeys.has(row.keyGroup)) groupKeys.set(row.keyGroup, new Map());
      count(groupKeys.get(row.keyGroup), row.keyLabel);
    }
    for (const value of state.filters.keys) {
      if (!keys.has(value)) keys.set(value, 0);
    }
    const compareLabels = (a, b) => compareText(casefold(a), casefold(b));
    const keyOptions = [...keys.keys()].sort(compareLabels).map(label => option(label, keys));
    const grouped = [];
    for (const group of data.facets.keyGroups) {
      const total = groupCounts.get(group.label) || 0;
      if (!total && !Array.from(state.filters.keyGroups).includes(group.label)) continue;
      const children = groupKeys.get(group.label) || new Map();
      const options = [...children.keys()].sort(compareLabels).map(label => ({
        ...option(label, children),
        codes: (group.keys.find(key => key.label === label) || {codes: []}).codes
      }));
      grouped.push({label: group.label, count: total, keys: options});
    }
    const listed = new Set(grouped.flatMap(group => group.keys.map(key => key.label)));
    const stale = Array.from(state.filters.keys).filter(label => !listed.has(label));
    if (stale.length) {
      let other = grouped.find(group => group.label === "Other");
      if (!other) {
        other = {label: "Other", count: 0, keys: []};
        grouped.push(other);
      }
      other.keys.push(...stale.map(label => ({label, count: 0, codes: []})));
      other.keys.sort((a, b) => compareLabels(a.label, b.label));
    }
    return {keys: keyOptions, keyGroups: grouped};
  }

  function scopeFacet(data, matches) {
    const eligible = new Set(data.rows.filter(row => matches(row, "scope")).map(row => row.id));
    return data.scopes.map(scope => ({
      label: scope.mod || scope.context, value: scopeKey(scope),
      count: scope.rowIds.filter(id => eligible.has(id)).length,
      kind: scope.kind, context: scope.context, mod: scope.mod
    }));
  }

  function findingFacet(data, matches) {
    const eligible = new Set(data.rows.filter(row => matches(row, "findings")).map(row => row.id));
    return Object.entries(data.summary.rowIds).map(([label, ids]) => ({
      label, count: ids.filter(id => eligible.has(id)).length
    }));
  }

  function compareSort(a, b) {
    if (!Array.isArray(a)) return compareText(a, b);
    for (let i = 0; i < a.length; i++) {
      const difference = a[i] - b[i];
      if (difference) return difference;
    }
    return 0;
  }

  function groupSeverity(rows) {
    return severityOrder.find(severity => rows.some(row => row.severity === severity)) || null;
  }

  function groupRows(data, rows, group) {
    if (group === "None") {
      return [{identity: null, title: "", device: "", rowIds: rows.map(row => row.id), rows, severity: null}];
    }
    // Key and Mod have authoritative grouping identities. The other columns
    // group by the same values that appear in the table.
    const definitions = data.groupings[group.toLowerCase()];
    if (!definitions) {
      const valueFor = {
        Action: row => row.action,
        Context: row => row.contextText,
        Source: row => row.source.kind,
        "Set in": row => row.setInText
      }[group];
      const buckets = new Map();
      for (const row of rows) {
        const title = valueFor(row);
        if (!buckets.has(title)) buckets.set(title, []);
        buckets.get(title).push(row);
      }
      return Array.from(buckets, ([title, members]) => ({
        identity: [group, title], title, device: "", rows: members,
        rowIds: members.map(row => row.id), severity: groupSeverity(members)
      })).sort((a, b) => Number(a.severity !== "CONFLICT") - Number(b.severity !== "CONFLICT")
        || compareText(casefold(a.title), casefold(b.title)));
    }
    const rowToGroup = new Map();
    for (const definition of definitions) {
      for (const id of definition.rowIds) rowToGroup.set(id, definition);
    }
    const buckets = new Map();
    for (const row of rows) {
      const definition = rowToGroup.get(row.id);
      if (!buckets.has(definition)) buckets.set(definition, []);
      buckets.get(definition).push(row);
    }
    const groups = Array.from(buckets, ([definition, members]) => ({
      identity: definition.identity, title: definition.title, device: definition.device,
      rowIds: members.map(row => row.id), rows: members, severity: groupSeverity(members)
    }));
    // Conflict headings precede ordinary headings even when a column sort is
    // descending. Numeric key groups stay ahead of unpaired/unbound.
    return groups.sort((a, b) => {
      const rank = group => Number(group.severity !== "CONFLICT");
      const left = a.identity[1], right = b.identity[1];
      if (group === "Mod") return rank(a) - rank(b) || compareText(casefold(left), casefold(right));
      const last = key => typeof key === "number" ? 0 : key === "Unpaired modifiers" ? 1 : 2;
      return last(left) - last(right) || rank(a) - rank(b)
        || (typeof left === "number" && typeof right === "number" ? left - right : 0);
    });
  }

  function project(data, state) {
    const query = parseQuery(state.query);
    // An invalid edit displays its own error but leaves the last applied query
    // in place, so rows and the marginal counts do not jump while typing.
    const applied = query.error ? parseQuery(state.lastValidQuery || "") : query;
    const matches = filtersFor(data, state, applied);
    const rows = data.rows.filter(row => matches(row));
    const column = state.sort === "set_in" ? "setIn" : state.sort;
    const direction = state.descending ? -1 : 1;
    rows.sort((a, b) => direction * compareSort(a.sort[column], b.sort[column]));
    const groups = groupRows(data, rows, state.group);
    const shown = groups.flatMap(group => group.rows);
    const selected = shown.find(row => row.id === state.selected) || shown[0] || null;
    const facets = {
      scope: scopeFacet(data, matches),
      ...keyFacets(data, state, matches),
      devices: regularFacet(data, state, matches, "devices", row => [row.device]),
      sources: regularFacet(data, state, matches, "sources", row => [row.source.kind]),
      setIns: regularFacet(data, state, matches, "setIns", row => row.setIns),
      modifiers: regularFacet(data, state, matches, "modifiers", row =>
        row.modifierNames.length ? row.modifierNames.map(name => name[0].toUpperCase() + name.slice(1)) : ["None"]),
      findings: findingFacet(data, matches)
    };
    return {rows: shown, groups, facets, error: query.error, selected};
  }

  return {createState, project, parseQuery, casefold, normalizeKey};
})();

if (typeof module !== "undefined" && module.exports) module.exports = browseModel;
