/* Browser-only shared scenarios for the synthetic schema 3 projection.
 * Every host runs these same controls and assertions in its actual renderer.
 */
(function (global) {
  "use strict";

  const ALL_IDS = Array.from({ length: 26 }, (_, i) => i + 1).concat(28);
  const COPY = value => JSON.parse(JSON.stringify(value));
  const $ = selector => document.querySelector(selector);
  const $$ = selector => Array.from(document.querySelectorAll(selector));
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  const text = element => element.textContent.trim().replace(/\s+/g, " ");
  const visible = element => Boolean(element && element.getClientRects().length &&
    getComputedStyle(element).visibility !== "hidden");

  const summaryText = () => $$("#metrics .metric").map(text).join(" ");

  function requireCondition(condition, detail) {
    if (!condition) throw Error(detail);
  }

  function get(selector) {
    const element = $(selector);
    requireCondition(element, `Missing control ${selector}`);
    return element;
  }

  async function waitFor(condition, detail) {
    for (let i = 0; i < 30; i++) {
      if (condition()) return;
      await delay(35);
    }
    throw Error(detail);
  }

  async function click(elementOrSelector) {
    const element = typeof elementOrSelector === "string" ? get(elementOrSelector) : elementOrSelector;
    requireCondition(visible(element), `Control not visible: ${elementOrSelector}`);
    requireCondition(!element.disabled && element.getAttribute("aria-disabled") !== "true",
      `Control disabled: ${elementOrSelector}`);
    element.click();
    await delay(35);
  }

  function ids() {
    return $$("#rows [data-row]").filter(visible).map(row => Number(row.dataset.row));
  }

  function sameIds(actual, expected) {
    return JSON.stringify(actual.slice().sort((a, b) => a - b)) ===
      JSON.stringify(expected.slice().sort((a, b) => a - b));
  }

  async function expectIds(expected, label) {
    await waitFor(() => sameIds(ids(), expected), `${label}: expected ${expected}, found ${ids()}`);
  }

  async function search(query, expected) {
    const input = get("#query");
    input.value = query;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await expectIds(expected, `Query ${query}`);
  }

  async function closeFilters() {
    if (visible($("#filterPanel"))) await click("#addFilter");
  }

  async function tab(name) {
    if (!visible($("#filterPanel"))) await click("#addFilter");
    const element = $$("[data-facet]").find(node => node.dataset.facet === name && visible(node));
    requireCondition(element, `Missing facet tab ${name}`);
    await click(element);
  }

  function option(name, value) {
    const element = $$("[data-option][data-value]").find(node =>
      node.dataset.option === name && node.dataset.value === value && visible(node));
    requireCondition(element, `Missing ${name} option ${value}`);
    return element;
  }

  async function choose(name, value, facetTab = name) {
    await tab(facetTab);
    await click(option(name, value));
  }

  async function group(name) {
    await closeFilters();
    await click("#groupButton");
    const choice = $$("[data-group]").find(el => el.dataset.group === name && visible(el));
    requireCondition(choice, `Missing grouping choice ${name}`);
    await click(choice);
  }

  async function sortBy(name) {
    let control = $$(`[data-sort="${name}"]`).find(visible);
    if (!control) {
      await click("#sortButton");
      control = $$(`[data-sort="${name}"]`).find(visible);
    }
    requireCondition(control, `Missing sorting control ${name}`);
    await click(control);
  }

  async function reset() {
    await closeFilters();
    if (visible($("#reset"))) await click("#reset");
    const input = get("#query");
    if (input.value) await search("", ALL_IDS);
    await expectIds(ALL_IDS, "Reset");
  }

  async function inspector() {
    if (!visible($("#inspector")) && visible($("#inspectorToggle"))) await click("#inspectorToggle");
    requireCondition(visible($("#inspector")), "Inspector is not visible");
    return get("#inspector");
  }

  function key(element, value) {
    element.dispatchEvent(new KeyboardEvent("keydown", { key: value, bubbles: true, cancelable: true }));
  }

  function chip(facet, value) {
    const button = $$("#chips [data-remove-facet][data-value]").find(el =>
      el.dataset.removeFacet === facet && el.dataset.value === value && visible(el));
    requireCondition(button, `Missing removable filter chip ${facet}=${value}`);
    return button;
  }

  function numericCount(element) {
    // The option's visible count is distinct from its label. Support an explicit accessible count.
    if (element.dataset.count !== undefined) return Number(element.dataset.count);
    const match = text(element).match(/\b(\d+)\s*$/);
    requireCondition(match, `Missing visible option count: ${text(element)}`);
    return Number(match[1]);
  }

  /** Run the same suite in a browser, Qt WebEngine or Magelight. Use the committed synthetic fixture only. */
  async function run({ snapshot, mode = "mo2" }) {
    const result = { mode, viewport: { width: innerWidth, height: innerHeight }, checks: [], metrics: {} };
    let controller, refreshFailure = null, refreshed = false, published = 0, sourceOpened = null, closed = 0;
    const initial = COPY(snapshot);
    const replacement = COPY(snapshot);
    replacement.generation++;
    replacement.generatedUtc = "2026-12-31T00:01:00+00:00";
    const options = {
      mode, snapshot: initial,
      capabilities: { publish: true, openSource: true, selectSave: true, setVisibility: true,
        openBrowser: true, exportHtml: true },
      actions: {
        publish: () => { published++; },
        openSource: request => { sourceOpened = request; },
        selectSave: () => {},
        setVisibility: () => {},
        openBrowser: () => { throw Error("Removed browser action dispatched"); },
        exportHtml: () => { throw Error("Removed export action dispatched"); }
      },
      refresh: async () => {
        if (refreshFailure) throw Error(refreshFailure);
        refreshed = true;
        return COPY(replacement);
      },
      close: () => { closed++; }
    };

    async function check(name, test) {
      try {
        const detail = await test();
        result.checks.push({ name, passed: true, detail: detail || "" });
      } catch (error) {
        result.checks.push({ name, passed: false, detail: String(error.message || error) });
      }
    }

    await check("Bootstrap and authoritative summary", async () => {
      requireCondition(global.unifiedViewer && typeof global.unifiedViewer.start === "function",
        "The shared viewer startup API is missing");
      controller = global.unifiedViewer.start(options);
      requireCondition(controller && typeof controller.setSnapshot === "function", "Viewer does not expose its snapshot lifecycle");
      await expectIds(ALL_IDS, "Full synthetic projection");
      const summary = summaryText();
      requireCondition(/\b27\b/.test(summary) && /\b4\s+conflicts?/i.test(summary) && /\b18\s+sources?/i.test(summary),
        `Authoritative summary differs: ${summary}`);
      return "27 rows · 4 conflicts · 18 sources";
    });
    if (controller) {
      await check("Snapshot identity and freshness", () => {
        const caption = text(get("#snapshotInfo"));
        requireCondition(caption.includes("Synthetic profile") && caption.includes("Example.ess") && /UTC/.test(caption),
          `Unexpected snapshot caption: ${caption}`);
        return caption;
      });
      await check("Search grammar, modifier aliases and case folding", async () => {
        await search("mod:STRASSE", [20, 21]);
        await search("key:a OR (key:g NOT modifier:shift)", [2, 5, 20, 21, 22, 23]);
        await search("key:a modifier:shift modifier:ctrl", [23]);
        await search("key:a modifier:shift modifier:ctrl OR", [23]);
        await waitFor(() => visible($("#queryError")) && text(get("#queryError")).length > 0,
          "Invalid query must display a syntax error while keeping its last valid result");
        await search("", ALL_IDS);
        requireCondition(!visible($("#queryError")), "Valid query did not clear the syntax error");
        requireCondition(/\b4\s+conflicts?/i.test(summaryText()), "Search changed authoritative findings");
        return "casefold 2 · grouped OR/NOT 6 · dual modifiers 1";
      });
      await check("Composed facets, marginal counts and removable chips", async () => {
        await reset();
        await choose("devices", "Mouse");
        await expectIds([4, 7, 19], "Mouse facet");
        await tab("sources");
        requireCondition(numericCount(option("sources", "ENB")) === 0, "Zero-count source option was lost");
        requireCondition(numericCount(option("sources", "SKSE plugin")) === 1, "Source count ignored device facet");
        await click(option("sources", "SKSE plugin"));
        await expectIds([19], "Mouse and SKSE plugin facets");
        await closeFilters();
        await click(chip("sources", "SKSE plugin"));
        await expectIds([4, 7, 19], "Remove only source facet");
        await click(chip("devices", "Mouse"));
        await expectIds(ALL_IDS, "Remove device facet");
        return "Mouse 3 · source 1 · chip removal restores 27";
      });
      await check("Scoped mod includes global bindings", async () => {
        await reset();
        const scope = JSON.stringify(["Gameplay", "Alias"]);
        await choose("scope", scope);
        await expectIds([22, 23, 24], "Gameplay / Alias with global bindings");
        if (visible($("#pinScope"))) {
          await click("#pinScope");
          await closeFilters();
          requireCondition(visible($("#scopePanel")), "Pinned scope disappeared");
          await expectIds([22, 23, 24], "Pinned scope preserves selection");
          await click("#unpinScope");
          requireCondition(!visible($("#scopePanel")), "Unpin did not close the scope tree");
          await expectIds([22, 23, 24], "Unpin preserves selection");
        }
        await closeFilters();
        await click(chip("scope", scope));
        await expectIds(ALL_IDS, "Remove scope");
      });
      await check("Selection remains visible at zero marginal matches", async () => {
        await reset();
        await choose("keys", "A");
        await expectIds([20, 21, 22, 23], "Key A");
        await choose("devices", "Mouse");
        await expectIds([], "A and Mouse");
        await tab("keys");
        const selected = option("keys", "A");
        requireCondition(selected.getAttribute("aria-checked") === "true" && numericCount(selected) === 0,
          "Selected key A vanished or lost its zero count");
        await closeFilters();
        await click(chip("keys", "A"));
        await expectIds([4, 7, 19], "Remove unavailable key A");
        await reset();
      });
      await check("Grouping preserves numeric key identity and row count", async () => {
        await reset();
        await search("key:a", [20, 21, 22, 23]);
        await group("Key");
        const headers = $$("[data-group-key]").filter(visible);
        const keys = headers.map(el => el.dataset.groupKey);
        requireCondition(new Set(keys).size === 2, `Keyboard and controller A groups merged: ${keys}`);
        await click(headers[0]);
        requireCondition([1, 3].includes(ids().length), "Collapsing a key group did not hide exactly its bindings");
        const collapsed = $$("[data-group-key]").find(el => el.dataset.groupKey === keys[0] && visible(el));
        await click(collapsed);
        await expectIds([20, 21, 22, 23], "Re-expanded key group");
        await group("Mod");
        await expectIds([20, 21, 22, 23], "Group by mod");
        for (const [name, field, expected] of [
          ["Action", row => row.action, 4],
          ["Context", row => row.contextText, 1],
          ["Source", row => row.source.kind, 1],
          ["Set in", row => row.setInText, 1]
        ]) {
          await group(name);
          await expectIds([20, 21, 22, 23], "Group by " + name);
          const headings = $$("#rows [data-group-key]").filter(visible);
          requireCondition(headings.length === expected, name + " grouped the wrong number of bindings");
          const labels = headings.map(heading => text(heading.querySelector(".group-name"))).sort();
          const values = [...new Set(initial.rows.filter(row => [20, 21, 22, 23].includes(row.id)).map(field))].sort();
          requireCondition(JSON.stringify(labels) === JSON.stringify(values), name + " group headings differ from displayed values");
        }
        await group("None");
        await expectIds([20, 21, 22, 23], "Ungrouped rows");
        await search("", ALL_IDS);
      });
      await check("Sorting changes visible row order", async () => {
        await reset();
        await group("None");
        await sortBy("action");
        const first = ids();
        await sortBy("action");
        const second = ids();
        const action = id => initial.rows.find(row => row.id === id).sort.action;
        const sorted = order => order.every((id, index) => index === 0 || action(order[index - 1]) <= action(id));
        const reversed = order => sorted(order.slice().reverse());
        requireCondition((sorted(first) && reversed(second)) || (reversed(first) && sorted(second)),
          "Action sort is not ascending and descending");
        await expectIds(ALL_IDS, "Sorted rows");
        await group("Key");
      });
      await check("Passive counts and independent finding controls", async () => {
        await reset();
        requireCondition(!visible($("#issuesOnly")) && !$$("button").some(button => visible(button) &&
          /Issues only/i.test(text(button))), "Redundant Issues only control remains");
        const counts = get("#metrics .metric-counts");
        requireCondition(text(counts).includes("27 binds") && text(counts).includes("18 sources"),
          "Passive bind and source counts are not grouped");
        requireCondition(!counts.querySelector("button, [role=button], [tabindex]") &&
          !counts.contains(get('#metrics [data-finding="conflicts"]')),
          "Passive counts contain an interactive finding control");
        const totals = summaryText();
        for (const finding of ["conflicts", "overlaps"]) {
          await click('#metrics [data-finding="' + finding + '"]');
          await expectIds(initial.summary.rowIds[finding], finding + " rows");
          requireCondition(summaryText() === totals, finding + " changed authoritative totals");
          await click('#metrics [data-finding="' + finding + '"]');
          await expectIds(ALL_IDS, "Clear " + finding);
        }
      });
      await check("Findings filter and related binding inspector", async () => {
        await reset();
        const totals = summaryText();
        for (const [category, rows] of Object.entries(initial.summary.rowIds)) {
          const selector = '#metrics [data-finding="' + category + '"]';
          await click(selector);
          await expectIds(rows, category + " category");
          requireCondition(get(selector).getAttribute("aria-pressed") === "true",
            category + " category lost its selected state");
          requireCondition(summaryText() === totals, category + " changed authoritative totals");
          await click(selector);
          await expectIds(ALL_IDS, "Clear " + category);
        }
        await click('#metrics [data-finding="conflicts"]');
        await expectIds([1, 2, 4, 5, 7, 10, 14, 15, 19], "Conflicts category");
        await click('#rows [data-row="1"]');
        const panel = await inspector();
        requireCondition(text(panel).includes("Toggle casting mode") && text(panel).includes("MCM hotkey") &&
          text(panel).includes("Overwrite"), "Selected inspector misses binding or provenance");
        const peer = get('[data-peer="10"]');
        await click(peer);
        requireCondition(get('#rows [data-row="10"]').getAttribute("aria-selected") === "true" &&
          text(get("#inspector")).includes("Toggle POV"), "Related-binding jump did not select its peer");
        if (mode === "game") {
          const content = get("#inspectorContent");
          const originalHeight = content.style.maxHeight;
          const scrollFailures = [];
          const record = (condition, message) => { if (!condition) scrollFailures.push(message); };
          const focusedRegion = () => document.activeElement === content;
          const peerControl = () => get('[data-peer="1"]');
          const peerInViewport = () => {
            const bounds = content.getBoundingClientRect();
            const peerBounds = peerControl().getBoundingClientRect();
            return peerBounds.top >= bounds.top - 1 && peerBounds.bottom <= bounds.bottom + 1;
          };
          try {
            // Force the same real overflowing inspector at every host viewport without changing its content.
            content.style.maxHeight = "120px";
            const totalScroll = content.scrollHeight - content.clientHeight;
            requireCondition(totalScroll > 0, "Inspector fixture did not overflow");
            get("#closeInspector").focus();
            key(document.activeElement, "ArrowDown");
            await waitFor(() => document.activeElement.dataset.peer === "1", "ArrowDown did not move from Collapse to its peer control");
            const beforeDown = content.scrollTop;
            requireCondition(beforeDown < totalScroll, "Peer focus left no trailing inspector content to scroll");
            key(document.activeElement, "ArrowDown");
            await waitFor(() => content.scrollTop > beforeDown, "ArrowDown on the last peer could not scroll trailing inspector content");
            record(focusedRegion(), "Scrolling past the last peer did not transfer focus to the inspector scroll region");
            record(content.tabIndex === 0 && content.getAttribute("role") === "region" &&
              Boolean(content.getAttribute("aria-label")), "Inspector scroll region lacks accessible keyboard focus");
            const outline = getComputedStyle(content);
            record(outline.outlineStyle !== "none" && Number.parseFloat(outline.outlineWidth) > 0,
              `Focused scroll region has no visible outline (${outline.outlineStyle} ${outline.outlineWidth})`);
            for (let i = 0; i < 40 && content.scrollTop < totalScroll - 1; i++) key(document.activeElement, "ArrowDown");
            record(content.scrollTop >= totalScroll - 1, "Repeated ArrowDown could not scroll to the bottom");
            requireCondition(peerControl().getBoundingClientRect().bottom <= content.getBoundingClientRect().top + 1,
              "Fixture did not put its last peer out of view");
            key(document.activeElement, "Enter");
            await delay(35);
            const selected = get('#rows [data-row="10"]').getAttribute("aria-selected") === "true";
            record(selected && visible($("#inspector")) && text(get("#inspector")).includes("Toggle POV"),
              "Enter while reading trailing content activated a hidden peer");
            if (!selected) {
              await click('#rows [data-row="10"]');
              await inspector();
            }
            const bottom = content.scrollHeight - content.clientHeight;
            content.scrollTop = bottom;
            if (focusedRegion()) {
              key(document.activeElement, "ArrowUp");
              record(content.scrollTop < bottom && focusedRegion(), "ArrowUp did not continue scrolling within the focused region");
              const expected = peerInViewport() ? peerControl() : get("#closeInspector");
              key(document.activeElement, "ArrowRight");
              record(document.activeElement === expected, "ArrowRight did not return to a visible inspector control");
              record(getComputedStyle(content).outlineStyle === "none" || Number.parseFloat(getComputedStyle(content).outlineWidth) === 0,
                "Scroll region retained its focus ring after focus returned to a control");
            }
            get("#closeInspector").focus();
            content.scrollTop = bottom;
            key(document.activeElement, "ArrowUp");
            record(content.scrollTop < bottom && focusedRegion(), "ArrowUp on Collapse did not transfer focus and scroll upward");
            if (focusedRegion()) {
              content.scrollTop += peerControl().getBoundingClientRect().top - content.getBoundingClientRect().top - 6;
              requireCondition(peerInViewport(), "Fixture could not position its peer within the scroll region");
              key(document.activeElement, "ArrowRight");
              record(document.activeElement === peerControl(), "ArrowRight did not focus the visible peer");
              key(document.activeElement, "ArrowUp");
              record(document.activeElement.id === "closeInspector", "ArrowUp did not return from peer to Collapse");
              content.scrollTop = bottom;
              key(document.activeElement, "ArrowUp");
              record(focusedRegion(), "Inspector scroll region could not be reentered from Collapse");
            }
            key(document.activeElement, "ArrowLeft");
            await waitFor(() => !visible($("#inspector")) && document.activeElement.dataset.row === "10", "ArrowLeft did not close the inspector and restore row focus");
            key(document.activeElement, "Enter");
            await inspector();
            get("#closeInspector").focus();
            content.scrollTop = content.scrollHeight - content.clientHeight;
            key(document.activeElement, "ArrowUp");
            record(focusedRegion(), "Scroll region could not be entered before Escape");
            key(document.activeElement, "Escape");
            await waitFor(() => !visible($("#inspector")) && document.activeElement.dataset.row === "10", "Escape did not close the inspector and restore row focus");
            requireCondition(closed === 0, "Inspector navigation closed the viewer");
          } finally {
            content.style.maxHeight = originalHeight;
            content.scrollTop = 0;
          }
          requireCondition(!scrollFailures.length, scrollFailures.join("; "));
        }
        await reset();
      });
      await check("Keyboard navigation and Escape", async () => {
        await reset();
        await group("None");
        const rows = $$("#rows [data-row]").filter(visible);
        requireCondition(rows.length > 1, "Not enough visible rows");
        await click(rows[0]);
        get(`#rows [data-row="${rows[0].dataset.row}"]`).focus();
        key(document.activeElement, "ArrowDown");
        await waitFor(() => get(`#rows [data-row="${rows[1].dataset.row}"]`).getAttribute("aria-selected") === "true",
          "ArrowDown did not move row selection");
        if (mode === "game") {
          key(document.activeElement, "ArrowLeft");
          await waitFor(() => document.activeElement.id === "addFilter", "Controller-style Left did not reach filters");
          key(document.activeElement, "Enter");
        } else {
          await click("#addFilter");
        }
        requireCondition(visible($("#filterPanel")), "Filter panel did not open");
        key(document.activeElement, "Escape");
        await waitFor(() => !visible($("#filterPanel")), "Escape did not dismiss filter panel");
        requireCondition(closed === 0, "Escape closed the viewer while the filter panel was open");
        if (mode === "game") {
          key(document.activeElement, "ArrowDown");
          await waitFor(() => document.activeElement.dataset.row === rows[1].dataset.row,
            "Controller-style Down did not return focus to the selected binding");
          const modalFailures = [];
          for (const [selector, activation] of [["#closeModal", "Enter"], ["#modalDone", " "]]) {
            try {
              get("#coverage").focus();
              key(document.activeElement, "Enter");
              requireCondition(visible($("#overlay")), "Coverage modal did not open by controller-style Enter");
              get(selector).focus();
              requireCondition(document.activeElement === get(selector), `Modal control did not receive focus: ${selector}`);
              key(document.activeElement, activation);
              await waitFor(() => !visible($("#overlay")), `${selector} did not close by ${activation === " " ? "Space" : activation}`);
              requireCondition(document.activeElement.id === "coverage", "Modal close did not restore coverage button focus");
              requireCondition(closed === 0, "Modal close exited the viewer");
            } catch (error) {
              modalFailures.push(String(error.message || error));
            } finally {
              if (visible($("#overlay"))) key(document.activeElement, "Escape");
            }
          }
          requireCondition(!modalFailures.length, modalFailures.join("; "));
        }
        await group("Key");
        if (mode === "game") {
          const headings = () => $$("#rows [data-group-key]").filter(visible);
          const identities = headings().map(heading => heading.dataset.groupKey);
          requireCondition(identities.length > 1, "Grouped projection is missing headings");
          for (const identity of identities) {
            const heading = headings().find(item => item.dataset.groupKey === identity);
            if (heading.getAttribute("aria-expanded") === "true") await click(heading);
          }
          await expectIds([], "Fully collapsed groups");
          const navigationFailures = [];
          for (const [selector, direction] of [["#addFilter", "ArrowDown"], ["#coverage", "ArrowUp"], ["#query", "ArrowDown"]]) {
            try {
              get(selector).focus();
              key(document.activeElement, direction);
              await waitFor(() => document.activeElement.dataset.groupKey === identities[0],
                `${selector} ${direction} did not reach the first collapsed group`);
              key(document.activeElement, "Enter");
              await waitFor(() => ids().length > 0 && headings()[0].getAttribute("aria-expanded") === "true",
                `Controller-style Enter could not reopen the first group from ${selector}`);
            } catch (error) {
              navigationFailures.push(String(error.message || error));
            } finally {
              if (headings()[0].getAttribute("aria-expanded") === "true") await click(headings()[0]);
            }
          }
          await search("action:__no_synthetic_match__", []);
          requireCondition(headings().length === 0, "Unmatched query still rendered group headings");
          get("#coverage").focus();
          key(document.activeElement, "ArrowUp");
          await waitFor(() => document.activeElement.id === "addFilter", "Empty results did not return focus to filters");
          await reset();
          requireCondition(!navigationFailures.length, navigationFailures.join("; "));
        }
      });
      await check("Portable controls and responsive geometry", async () => {
        await reset();
        await tab("devices");
        requireCondition($$("select, input[type=checkbox]").filter(visible).length === 0,
          "Native dropdown or checkbox is visible in shared UI");
        requireCondition(option("devices", "Keyboard").getAttribute("role") === "checkbox" &&
          option("devices", "Keyboard").getAttribute("aria-checked") !== null,
          "Custom controls lack checkbox accessibility semantics");
        const panel = get("#filterPanel").getBoundingClientRect();
        requireCondition(panel.width > 0 && panel.height > 0 && panel.left >= -2 && panel.right <= innerWidth + 2 &&
          panel.top >= -2 && panel.bottom <= innerHeight + 2, "Filter panel extends beyond the viewport");
        const dropdownColor = getComputedStyle(get("#groupButton")).backgroundColor;
        const checkboxColor = getComputedStyle(option("devices", "Keyboard").querySelector(".check-mark")).backgroundColor;
        await closeFilters();
        const opaqueDark = color => {
          const channels = color.match(/[\d.]+/g)?.map(Number) || [];
          return channels.length >= 3 && channels.slice(0, 3).every(channel => channel < 128) &&
            (channels.length === 3 || channels[3] >= 0.9);
        };
        requireCondition(opaqueDark(dropdownColor) && opaqueDark(checkboxColor),
          `Custom controls lost explicit dark styling: ${dropdownColor}, ${checkboxColor}`);
        const fonts = [];
        if (document.fonts) {
          await Promise.race([document.fonts.ready, delay(1500)]);
          if (typeof document.fonts.forEach === "function") {
            document.fonts.forEach(face => fonts.push({ family: face.family, status: face.status }));
          }
          for (const family of ["Cinzel", "Barlow"]) {
            if (fonts.length) requireCondition(fonts.some(face => face.family === family && face.status === "loaded"),
              `${family} embedded font did not load`);
          }
        }
        const bounds = get("#rows").getBoundingClientRect();
        const app = get("#app").getBoundingClientRect();
        const fontPx = Number.parseFloat(getComputedStyle(get("#rows [data-row] td")).fontSize);
        result.metrics = { documentWidth: document.documentElement.scrollWidth, appWidth: app.width, appHeight: app.height,
          rowAreaWidth: bounds.width, rowAreaHeight: bounds.height, fontPx, fonts, dropdownColor, checkboxColor,
          tableOverflow: get("#tableWrap").scrollWidth - get("#tableWrap").clientWidth,
          tableViewportHeight: get("#tableWrap").clientHeight,
          devicePixelRatio: global.devicePixelRatio };
        requireCondition(result.metrics.documentWidth <= innerWidth + 2 && result.metrics.tableOverflow <= 2,
          "Document or binding table has horizontal overflow");
        requireCondition(bounds.width > 0 && result.metrics.tableViewportHeight > 0 && fontPx >= 12,
          "Binding area or text is not readable");
        if (mode === "game" && innerWidth >= 2560) {
          requireCondition(app.width <= innerWidth * .94 + 2 && app.height < innerHeight && fontPx >= 16,
            "Ultrawide game layout is not constrained or scaled");
        }
        return `${Math.round(bounds.width)}×${Math.round(bounds.height)}, ${fontPx}px, no document overflow`;
      });
      await check("Capability-specific controls and actions", async () => {
        await reset();
        await click('#rows [data-row="1"]');
        await inspector();
        await click("#toolsButton");
        const publish = $('[data-action="publish"]');
        requireCondition(!$('[data-action="openBrowser"]') && !$('[data-action="exportHtml"]'),
          "Removed external browser actions are present in Tools");
        if (mode === "mo2") {
          requireCondition(visible($("#saveBrowse")) && visible(publish), "Desktop actions unavailable with capabilities");
          await click(publish);
          requireCondition(published === 1, "Desktop publication command was not dispatched once");
          const openSource = $('[data-action="openSource"]');
          requireCondition(visible(openSource), "Desktop source action unavailable for a selected row");
          await click(openSource);
          requireCondition(sourceOpened && sourceOpened.rowId === 1 && sourceOpened.generation === initial.generation,
            "Open source command did not identify the selected binding and scan generation");
        } else {
          requireCondition(!visible($("#saveBrowse")) && !visible(publish) && !visible($('[data-action="openSource"]')),
            "Portable view exposes desktop mutation actions");
          requireCondition(published === 0 && sourceOpened === null, "Portable view invoked a desktop action");
        }
        if (get("#toolsButton").getAttribute("aria-expanded") === "true") await click("#toolsButton");
      });
      await check("Refresh failure keeps stale data; retry replaces snapshot", async () => {
        await reset();
        await choose("devices", "Mouse");
        await closeFilters();
        await expectIds([4, 7, 19], "Mouse before refresh");
        refreshFailure = "Synthetic refresh failure";
        const before = text(get("#snapshotInfo"));
        await click("#refresh");
        await waitFor(() => visible($("#snapshotStatus")) && text(get("#snapshotStatus")).includes(refreshFailure), "Refresh error is not visible");
        await expectIds([4, 7, 19], "Failed refresh keeps filtered rows");
        requireCondition(text(get("#snapshotInfo")) === before, "Failed refresh replaced displayed snapshot identity");
        refreshFailure = null;
        await click("#refresh");
        await waitFor(() => refreshed && (!visible($("#snapshotStatus")) || !text(get("#snapshotStatus")).includes("Synthetic refresh failure")) &&
          text(get("#snapshotInfo")) !== before, "Successful retry did not replace stale timestamp and clear error");
        await expectIds([4, 7, 19], "Successful refresh keeps active filters");
        await reset();
      });
      // Leave the page mounted on the original snapshot so the returned live review remains useful.
      await check("Invalid startup clears prior content and recovers", async () => {
        const invalid = COPY(snapshot);
        invalid.schema = 999;
        const before = text(get("#snapshotInfo"));
        requireCondition(controller.setSnapshot(invalid) === false, "Invalid replacement snapshot was accepted");
        await expectIds(ALL_IDS, "Invalid replacement keeps the last successful snapshot");
        requireCondition(text(get("#snapshotInfo")) === before && visible($("#snapshotStatus")),
          "Invalid update replaced valid snapshot identity or hid its error");
        controller = global.unifiedViewer.start({ ...options, snapshot: invalid });
        await expectIds([], "Invalid initial snapshot after prior viewer");
        requireCondition(text(get("#profile")).includes("No snapshot available") && !text(get("#metrics")) &&
          visible($("#snapshotStatus")) && get("#snapshotStatus").dataset.error === "true" &&
          !text(get("#inspectorContent")).includes("Toggle casting mode"),
          "Invalid initial snapshot retained prior binding data, summary or inspector");
        refreshed = false;
        await click("#refresh");
        await waitFor(() => refreshed && get("#snapshotStatus").dataset.error === "false" &&
          text(get("#profile")).includes("Synthetic profile"), "Valid retry did not recover from invalid startup");
        await expectIds(ALL_IDS, "Recovered valid snapshot");
        controller.setSnapshot(COPY(snapshot));
        await reset();
        await group("Key");
        await expectIds(ALL_IDS, "Restored synthetic projection");
      });
    }
    result.passedCount = result.checks.filter(test => test.passed).length;
    result.total = result.checks.length;
    result.passed = result.passedCount === result.total;
    return result;
  }

  /** Diagnostic overlay for hosts without a developer console or automation channel. */
  function showReport(result) {
    const old = $("#sharedBrowseReport");
    if (old) old.remove();
    const panel = document.createElement("aside");
    panel.id = "sharedBrowseReport";
    panel.setAttribute("role", "status");
    panel.style.cssText = "position:fixed;z-index:10000;right:12px;bottom:12px;width:min(440px,90vw);pointer-events:none;" +
      "max-height:68vh;overflow:hidden;padding:12px;background:#111b20;color:#eef5f2;border:2px solid " +
      (result.passed ? "#75e6a5" : "#ff9c8f") + ";border-radius:6px;font:clamp(12px,1.15vh,16px)/1.35 sans-serif;";
    const heading = document.createElement("strong");
    heading.textContent = `SHARED DOM TEST ${result.passedCount}/${result.total} ${result.passed ? "PASS" : "FAIL"}`;
    heading.style.color = result.passed ? "#75e6a5" : "#ff9c8f";
    heading.style.fontSize = "1.1em";
    panel.appendChild(heading);
    for (const check of result.checks) {
      const line = document.createElement("div");
      line.style.marginTop = "5px";
      line.textContent = `${check.passed ? "PASS" : "FAIL"} ${check.name}${!check.passed && check.detail ? ` — ${check.detail}` : ""}`;
      panel.appendChild(line);
    }
    const caption = document.createElement("p");
    caption.textContent = "Synthetic DOM interactions. Native input, lifecycle and host actions need separate verification.";
    panel.appendChild(caption);
    document.body.appendChild(panel);
    return panel;
  }

  global.sharedBrowseDom = { run, showReport };
  if (typeof module !== "undefined" && module.exports) module.exports = global.sharedBrowseDom;
})(typeof globalThis !== "undefined" ? globalThis : window);
