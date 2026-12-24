# Context Overrides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user override where a keybind works (its context), per bind or per mod, with every override counted by the conflict engine, and make Skyrim Upscaler Global by rule (issue #34).

**Architecture:** A pure, Qt-free override step in `scanner.py` rewrites each bind's `context` after the rules have run, then numbers the binds and runs the conflict engine again (`reapply`). Each overridden bind carries its detected context, so `reapply` can undo and redo overrides on an existing `ScanResult` without a rescan. The dialog holds the overrides as plain data, loads and saves them as one JSON string in the existing `Store`, and calls `reapply` when they change. The detail pane sets per-bind overrides from a dropdown; a separate non-modal Mod contexts window (row model pure in `view.py`, painting in `ui/mod_contexts.py`) sets mod-wide and per-key overrides live.

**Tech Stack:** Python 3.11+ stdlib `unittest`, PyQt6 (offscreen in tests, `ui/` only).

**Spec:** `docs/design/context-overrides.md` (approved; its Decisions are not revisited). Run the suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Global Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt; `scanner.py`, `model.py`, `view.py` stay Qt-free.
- Precedence, highest first: per-bind override, mod override, rules (`rules/contexts.json` or an SKSE rule `context`), assumed `Gameplay`.
- Any bind can be overridden, including binds a rule already knows. An overridden bind has `context_known=True` and shows "(set by you)" where "(assumed)" shows today (table Context cell, detail pane Context row, Context cell tooltip).
- Per-bind key is `Keybind.stable_key` (`mod|setting`); mod key is `Keybind.mod` (the owner).
- Choices are Global, the contexts present in the scan, and "Use detected".
- Storage: one key in the existing `Store` (`organizer.persistent`), per MO2 instance, shared across profiles. Stale entries are kept silently. A missing, non-JSON or wrong-shaped value loads as no overrides and never raises; a non-string entry value is dropped.
- Unbound and No key yet binds never enter the conflict engine, whatever their context.
- The detail pane sets only the per-bind override; it has no "Apply to all" button and no link to the window. The window is opened by the **Contexts…** toolbar button (next to **Keys**) and **Ctrl+M**, and applies changes live (no Save or Cancel).
- Window grouping is by mod-level context only (mod override, else the context shared by all the mod's detected keys, else **Mixed**); a per-key override never moves a mod. Order: mods A to Z; groups Global first, other contexts A to Z, Mixed last.
- Window Group by and Overridden only persist in the `Store` (strings; missing or unknown restores None / off).
- No writes to mod files; no new custom context names; no import/export; no sidebar right-click shortcut.
- Add a CHANGELOG `[Unreleased]` entry; update the README where it describes contexts.

## Review Focus

- A stored override whose value is garbage (`"not json"`, `"[1]"`, `{"binds": 3}`, non-string entries) must not stop the dialog opening (Task 2 tests).
- An override on an Unbound or No key yet bind must not create a finding (Task 1 test).
- Stale entries (mod disabled, bind gone) must survive a save and reload unchanged (Task 3 test).
- A bind with its own override inside a mod that also has a mod override: the per-bind choice wins, and clearing the mod override leaves the per-bind one (Task 1 and Task 3 tests).
- A stored override naming a context no bind has any more must still appear in the combo so the pane shows the truth (Task 2 `context_choices` test).
- A mod with a mod override whose keys were detected in different contexts goes in the override's group, not Mixed; a per-key override never changes the mod's group (Task 4 tests).
- Rebuilding the window tree from inside a dropdown's own signal must not crash or lose which mods are open (Task 5 tests).
- Clear all declined must change nothing (Task 5 test).

## File Structure

- `keybind_manager/model.py`: three new `Keybind` fields.
- `keybind_manager/scanner.py`: `apply_overrides`, `reapply`, `with_override`, `load_overrides`, `dump_overrides`; `scan` calls `reapply`.
- `keybind_manager/view.py`: `context_text`, `context_tip`, `detected_label`, `detected_text`, `override_label`, `context_choices`, `Detail` fields (Task 2); the window row model, `KeyRow`, `ModRow`, `ModGroup`, `mod_rows`, `group_mods`, `override_counts`, `MOD_GROUPINGS` (Task 4).
- `keybind_manager/ui/widgets.py` (`DetailPane`), `ui/dialog.py`, `ui/bind_model.py`: pane dropdown, wiring, tooltip (Task 3).
- `keybind_manager/ui/mod_contexts.py` (new): `ModContextsWindow`; `ui/dialog.py`: button, `Ctrl+M`, persistence (Task 5).
- `keybind_manager/rules/skse_keybinds.json`: Upscaler `"context": "Global"`.
- `to_json` is deliberately unchanged, so `tests/fixtures/golden_scan.json` must not change; `tests.test_golden` passing without `UPDATE_GOLDEN` proves it.

---

### Task 1: Override step, scan split, model fields, Upscaler rule

**Files:**
- Modify: `keybind_manager/model.py:76-88` (`Keybind`), `keybind_manager/scanner.py:50-85`, `keybind_manager/rules/skse_keybinds.json:128-142`
- Test: `tests/test_scanner.py` (new `TestOverrides`), `tests/test_skse_rules.py` (`TestBehaviour`)

**Interfaces:**
- Consumes: `apply_contexts`, `conflicts.find`, `conflicts.by_bind` (existing).
- Produces:
  - `Keybind.override: str = ""` (`""`, `"bind"` or `"mod"`), `Keybind.detected_context: str = ""`, `Keybind.detected_known: bool = False` (the last two are meaningful only when `override` is set).
  - `Overrides = dict[str, dict[str, str]]`, shaped `{"binds": {stable_key: context}, "mods": {mod: context}}`.
  - `apply_overrides(b: Keybind, overrides: Overrides) -> Keybind`
  - `reapply(result: ScanResult, overrides: Overrides) -> ScanResult`

- [ ] **Step 1: Write the failing tests** in `tests/test_scanner.py`, class `TestOverrides`, using `helpers.bind` (default `Gameplay`, `context_known=False`, `stable_key` `"Mod A|setting<id>"`):
  - `test_precedence`: `b = bind(1)`; `rule = dataclasses.replace(b, context="Photo Mode", context_known=True)`. With `{"binds": {b.stable_key: "Global"}, "mods": {"Mod A": "Menu Mode"}}`, `apply_overrides(b, o).context == "Global"` and `.override == "bind"`; with `{"binds": {}, "mods": {"Mod A": "Menu Mode"}}` it is `"Menu Mode"` and `.override == "mod"` (mod beats the rule: `apply_overrides(rule, o2).context == "Menu Mode"`); with empty overrides `apply_overrides(b, {"binds": {}, "mods": {}}) is b` and `apply_overrides(rule, same) is rule`.
  - `test_override_marks_the_bind`: result of the per-bind case has `context_known is True`, `detected_context == "Gameplay"`, `detected_known is False`; for `rule` it has `detected_context == "Photo Mode"`, `detected_known is True`.
  - `test_override_is_reversible`: `apply_overrides(apply_overrides(b, o), {"binds": {}, "mods": {}}) == b`; and applying `o` then a different `o2` equals applying `o2` to `b` directly.
  - `test_stale_entries_are_ignored`: `o = {"binds": {"Gone|x": "Global"}, "mods": {"Gone": "Global"}}`; `apply_overrides(b, o) is b` and `o` is unchanged.
  - `test_reapply_uses_the_overridden_context`: `ScanResult([bind(1, 34, mod="Up"), dataclasses.replace(bind(2, 34, mod="Other", context="Menu Mode"), context_known=True)], [], {})`. `reapply(r, empty).findings == []`; with `{"binds": {}, "mods": {"Up": "Global"}}` there is exactly one finding, `Severity.CONFLICT`, `bind_ids == (1, 2)`, and `by_bind[1]` holds it; with `{"mods": {"Up": "Menu Mode"}}` the same single CONFLICT; reapplying `{}` again gives `findings == []`.
  - `test_reapply_renumbers_identically_and_restores`: `base = scan(DirVfs(MODLIST, PRIORITY))` (class fixture); `reapply(base, empty) == base`; `[b.id for b in reapply(base, o).binds] == [b.id for b in base.binds]` for `o = {"binds": {}, "mods": {"Hotkey Mod": "Menu Mode"}}`; `reapply(reapply(base, o), empty) == base`.
  - `test_unbound_and_no_key_binds_stay_out_of_the_engine`: two binds with the same key, one `status=BindStatus.UNBOUND` with `code=None`, one `NO_KEY`; override both to `"Global"`; `reapply(...).findings == []`.
  - `test_a_mod_override_covers_a_bind_added_later`: `reapply` on a `ScanResult` with `bind(1, mod="Up")` then on one with `bind(1, mod="Up")` and `bind(2, 40, mod="Up", ...)`, same overrides `{"mods": {"Up": "Global"}}`: both binds end up `context == "Global"`.

  In `tests/test_skse_rules.py` `TestBehaviour` add `test_upscaler_binds_are_global`: `r = self.upscaler("mScreenshot = CTRL+F12\nmToggleMenu = End")`; `len(r.binds) == 2` and every bind has `(b.context, b.context_known) == (GLOBAL, True)` (import `GLOBAL` from `keybind_manager.model`).

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_scanner.TestOverrides tests.test_skse_rules.TestBehaviour.test_upscaler_binds_are_global -v`
Expected: FAIL (`ImportError` for `apply_overrides`/`reapply`; the Upscaler test fails on `Gameplay`).

- [ ] **Step 3: Add the three `Keybind` fields** in `model.py` after `can_store_modifier`, with the defaults above and a one-line comment each.

- [ ] **Step 4: Implement `apply_overrides(b, overrides)` in `scanner.py`** beside `apply_contexts`. It first restores a bind with `override` set to its detected `context`/`context_known` (clearing the three fields), then applies the spec's order: `stable_key` in `overrides["binds"]`, else `mod` in `overrides["mods"]`, else return the (restored) bind unchanged (the same object when nothing changed). A bind it changes is `dataclasses.replace(...)` with `context` set, `context_known=True`, `override` `"bind"`/`"mod"`, and `detected_context`/`detected_known` copied from the bind before the change.

- [ ] **Step 5: Implement `reapply(result: ScanResult, overrides: Overrides) -> ScanResult`**: map `apply_overrides` over `result.binds`, renumber `id=i` from 1 in the existing order, run `conflicts.find`, and return `dataclasses.replace(result, binds=..., findings=..., by_bind=conflicts.by_bind(findings))`. Then change `scan` to build `ScanResult(binds, [], {}, warnings, cant_read, skipped)` after the parse loop and `return reapply(that, {"binds": {}, "mods": {}})`, removing its own numbering and `conflicts.find` lines. `scan`'s signature does not change (the dialog test that patches `dialog.scan` with a one-argument function depends on that).

- [ ] **Step 6: Add `"context": "Global"`** to each of the six Skyrim Upscaler bind entries in `rules/skse_keybinds.json`, same syntax as the Extended Hotkey System rule.

- [ ] **Step 7: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS, including `tests.test_golden` with no change to `tests/fixtures/golden_scan.json` (`git status` shows it untouched).

- [ ] **Step 8: Commit**

```bash
git add keybind_manager/model.py keybind_manager/scanner.py keybind_manager/rules/skse_keybinds.json tests/test_scanner.py tests/test_skse_rules.py
git commit -m "feat: context override step and Upscaler Global rule (#34)"
```

---

### Task 2: Storage parsing and view text

**Files:**
- Modify: `keybind_manager/scanner.py`, `keybind_manager/view.py:381-382` (`context_text`), `view.py:666-740` (`Detail`, `detail`), `keybind_manager/ui/bind_model.py:98-99`
- Test: `tests/test_scanner.py` (new `TestOverrideStorage`), `tests/test_view.py`

**Interfaces:**
- Consumes: `Overrides`, `Keybind.override/detected_context/detected_known` (Task 1).
- Produces:
  - `load_overrides(raw: object) -> Overrides`: never raises; always returns both keys.
  - `dump_overrides(overrides: Overrides) -> str`: JSON with sorted keys.
  - `with_override(overrides: Overrides, scope: str, key: str, context: str | None) -> Overrides`: `scope` is `"binds"` or `"mods"`; returns a new dict, `None` removes the entry, the input is not mutated.
  - `view.detected_text(b: Keybind) -> str`: context label of the detected context (`"Gameplay (assumed)"` when not known), `""` when `b.override == ""`.
  - `view.detected_label(b: Keybind) -> str`: the label of the bind's detected context, always (`b.detected_context` when `b.override`, else `b.context`; `"<ctx> (assumed)"` when that was not known, else the bare context). `detected_text` is `detected_label` or `""`.
  - `view.override_label(b: Keybind) -> str`: the pane dropdown's current text: `""` when not overridden, `b.context` for `override == "bind"`, `f"{b.context} (set by you, mod)"` for `"mod"`.
  - `view.context_tip(b: Keybind) -> str`: tooltip for the Context cell.
  - `view.context_choices(binds: list[Keybind]) -> list[str]`: `"Global"` first, then every other context (compared by `context` and `detected_context`) sorted by `casefold`, no duplicates.
  - `view.Detail` gains `detected: str` (= `detected_text(b)`) and `override: str` (= `b.override`).

- [ ] **Step 1: Write the failing tests.** `tests/test_scanner.py` `TestOverrideStorage`:
  - `test_load_valid`: `load_overrides('{"binds": {"A|x": "Global"}, "mods": {"A": "Menu Mode"}}') == {"binds": {"A|x": "Global"}, "mods": {"A": "Menu Mode"}}`.
  - `test_load_bad_input_is_no_overrides`: for each of `None`, `""`, `"not json"`, `"[1]"`, `"3"`, `'{"binds": 3}'`, `'{"mods": ["a"]}'`, `7`, the result is `{"binds": {}, "mods": {}}`.
  - `test_load_drops_bad_entries`: `'{"binds": {"a": 1, "b": "Global", "c": ""}, "mods": {"m": null}}'` loads as `{"binds": {"b": "Global"}, "mods": {}}` (non-string and empty values dropped).
  - `test_dump_round_trip`: `load_overrides(dump_overrides(o)) == o`, and `json.loads(dump_overrides(o))` has the keys `binds` and `mods`.
  - `test_with_override`: setting returns a new dict and leaves the original equal to its prior value; `None` removes; removing a missing key is a no-op.

  `tests/test_view.py` (use `view.detail` and `helpers.bind`, building the overridden bind with `scanner.apply_overrides`):
  - `test_context_text_for_an_override`: unknown-context bind overridden to `"Global"` gives `view.context_text(b) == "Global (set by you)"`; a plain unknown bind still gives `"Gameplay (assumed)"`; a rule-known bind `"Photo Mode"`.
  - `test_detected_text_and_tip`: overridden from the assumed Gameplay: `view.detected_text(b) == "Gameplay (assumed)"` and `view.context_tip(b) == "Set by you. Detected: Gameplay (assumed)."`; not overridden: `detected_text == ""`, `context_tip` is `"Mod files don't record where a key works; Gameplay is assumed."` for an unknown bind and `""` for a known one.
  - `test_detail_carries_the_override`: `view.detail(b, result)` has `.detected == "Gameplay (assumed)"`, `.override == "bind"`, and its grid `("Context", "Global (set by you)")`; for a plain bind `.detected == ""` and `.override == ""`.
  - `test_detected_label_and_override_label`: for the bind overridden per-bind to `"Global"` from assumed Gameplay, `detected_label == "Gameplay (assumed)"` and `override_label == "Global"`; for the same bind overridden by mod, `override_label == "Global (set by you, mod)"`; for a plain bind `override_label == ""` and `detected_label == "Gameplay (assumed)"`; for a rule-known plain `"Photo Mode"` bind `detected_label == "Photo Mode"`.
  - `test_context_choices`: binds with contexts `Gameplay`, `Menu Mode` and one overridden to `Global` from detected `Photo Mode` give `["Global", "Gameplay", "Menu Mode", "Photo Mode"]`; with no Global-involved bind the result still starts with `"Global"`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_scanner.TestOverrideStorage tests.test_view -v`
Expected: FAIL (missing names / old text).

- [ ] **Step 3: Implement the storage functions in `scanner.py`** per the Interfaces. `load_overrides` accepts a `str` (parsed with `json.loads` inside `try`) and returns the empty shape for anything that is not a JSON object; each of `binds` and `mods` is kept only if it is a dict, keeping entries whose key and value are both non-empty `str`.

- [ ] **Step 4: Implement the view functions and `Detail` fields** per the Interfaces. `context_text` returns `f"{b.context} (set by you)"` when `b.override`, else the current text. `detail` fills the two new fields (add them to the end of `Detail` with no defaults and update the one constructor call in `detail`).

- [ ] **Step 5: Make `ui/bind_model.py` use `view.context_tip(b)`** for `COL_CONTEXT` in place of its inline string. No Qt test needed; Task 3's dialog test covers the cell text, and the tip is covered above.

- [ ] **Step 6: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add keybind_manager/scanner.py keybind_manager/view.py keybind_manager/ui/bind_model.py tests/test_scanner.py tests/test_view.py
git commit -m "feat: override storage parsing and set-by-you text (#34)"
```

---

### Task 3: Dialog wiring and the detail pane dropdown

**Files:**
- Modify: `keybind_manager/ui/widgets.py:131-306` (`DetailPane`), `keybind_manager/ui/dialog.py` (`ScanWorker`, `__init__`, `_selected`, `_restore`, `_save`, new handlers)
- Test: `tests/test_dialog.py` (new `TestContextOverridesDialog`, offscreen, same skip and `open` pattern as `TestDialog`; reuse `MemoryStore`)

**Interfaces:**
- Consumes: `reapply`, `with_override`, `load_overrides`, `dump_overrides` (Tasks 1-2); `view.context_choices`, `view.override_label`, `Detail.detected/override`.
- Produces:
  - `DetailPane.context_box: QComboBox` (items: the choices, then `"Use detected"` last. Not overridden: "Use detected" is current. `override == "bind"`: the bind's context is current. `override == "mod"`: an extra first item `view.override_label(b)` (for example `"Menu Mode (set by you, mod)"`) is inserted and current; choosing that item does nothing), `DetailPane.detected_label: QLabel` (text `f"Detected: {d.detected}"`, hidden when `d.detected == ""`).
  - Signal `context_chosen = pyqtSignal(str)` (emitted from the combo's `activated`; `""` for "Use detected").
  - `DetailPane.show_detail(d, conflict=False, bound=True, choices=())`. The control is hidden when `d is None`. There is no "Apply to all" button and no signal for a mod-wide request.
  - `KeybindDialog._overrides: Overrides`; `set_bind_override(stable_key: str, context: str | None)` and `set_mod_override(mod: str, context: str | None)` (`None` clears; both update `_overrides`, call `self._full = reapply(self._full, self._overrides)` then `self._apply_contexts()`); `clear_overrides()` (resets `_overrides` to the empty shape, same refresh). Task 5's window calls these three.
  - Store key `"context_overrides"`: the `dump_overrides` string.

- [ ] **Step 1: Write the failing tests** in `tests/test_dialog.py`. Helpers inside the class: `pick(d, text)` selects `text` in `d.detail.context_box` then calls `d.detail.context_box.activated.emit(index)`; `context_of(d, mod, action)` returns `view.context_text(bind)` for the bind in `d._full.binds`; `labels(d)` returns `[l.text() for l in d.detail.findChildren(QLabel)]` (import `QLabel`). Golden bind ids: Immersive HUD "Toggle HUD" is 2 (G), True Directional Movement "Target lock" is 5 (G) and "Toggle head tracking" is 6, Wheeler "Open wheel" is 7 and "Open wheel (pad)" is 8; baseline pills are `"4 conflicts · 9 binds"` and `"19 binds"`.
  - `test_pick_sets_a_per_bind_override_without_a_rescan`: `d.jump_to(2)`; `pick(d, "Menu Mode")`. Then `d.pills["conflicts"].text() == "3 conflicts · 7 binds"`, `d.pills["binds"].text() == "19 binds"`, `context_of(d, "Immersive HUD", "Toggle HUD") == "Menu Mode (set by you)"`, `"Detected: Gameplay (assumed)"` is in `labels(d)`, `d.tree.currentIndex().data(ID_ROLE) == 2`, and `d._worker` was not restarted (record `d._worker` before and compare with `is`). `pick(d, "Use detected")` restores `"4 conflicts · 9 binds"`, `"Gameplay (assumed)"`, and `d._overrides == {"binds": {}, "mods": {}}`.
  - `test_choices_are_global_and_the_scan_contexts`: with bind 2 selected, `[c.context_box.itemText(i) for i in range(count)] == ["Global", "Gameplay", "Menu Mode", "Use detected"]`.
  - `test_the_pane_has_no_apply_to_all`: `hasattr(d.detail, "apply_all_btn")` is False and no `QPushButton` in `d.detail` has text starting `"Apply to all"`.
  - `test_the_pane_marks_a_mod_override`: `d.set_mod_override("True Directional Movement", "Menu Mode")`; `d.jump_to(5)`: `d.detail.context_box.currentText() == "Menu Mode (set by you, mod)"` and `"Detected: Gameplay (assumed)"` is in `labels(d)`; binds 5 and 6 read `"Menu Mode (set by you)"`, pills `"3 conflicts · 7 binds"`. `d.set_mod_override("True Directional Movement", None)` returns to `"4 conflicts · 9 binds"` and `"Use detected"` current.
  - `test_a_per_bind_override_beats_the_mod_override`: set the TDM mod override to `"Menu Mode"`, then `d.jump_to(6)`, `pick(d, "Global")`: bind 6 reads `"Global (set by you)"`, bind 5 `"Menu Mode (set by you)"`; `d.set_mod_override("True Directional Movement", None)` leaves bind 6 `"Global (set by you)"` and bind 5 `"Gameplay (assumed)"`.
  - `test_overrides_round_trip_through_the_store`: `store = MemoryStore()`; set bind 2 to `"Menu Mode"` via `pick`, and `d.set_mod_override("Wheeler", "Global")`; `d.accept()`; `json.loads(store.data["context_overrides"]) == {"binds": {"Immersive HUD|keybinds[ToggleHUD]": "Menu Mode"}, "mods": {"Wheeler": "Global"}}`. A new dialog on `store` shows binds 2, 7 and 8 as `"Menu Mode (set by you)"` and `"Global (set by you)"` (twice) with no user action, and its first scan used them.
  - `test_stale_entries_survive_a_save`: `MemoryStore({"context_overrides": '{"binds": {"Gone|x": "Global"}, "mods": {"Gone Mod": "Menu Mode"}}'})`; open, `accept()`; the saved JSON still contains both entries.
  - `test_bad_stored_value_opens_normally`: `MemoryStore({"context_overrides": "{{{"})` opens with `"19 binds"` and `d._overrides == {"binds": {}, "mods": {}}`.
  - `test_rescan_keeps_the_overrides`: set bind 2 to `"Menu Mode"`, `d.rescan()` and wait for the worker (as `test_selection_survives_a_rescan` does); pills still `"3 conflicts · 7 binds"`.
  - `test_clear_overrides`: after a per-bind and a mod override, `d.clear_overrides()` gives `d._overrides == {"binds": {}, "mods": {}}` and pills `"4 conflicts · 9 binds"`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_dialog.TestContextOverridesDialog -v`
Expect an `AttributeError` on `context_box` or `_overrides`. Follow the [testing instructions](../../CONTRIBUTING.md#testing) to install PyQt6 and set `REQUIRE_QT=1` so missing Qt fails the run instead of skipping these tests.

- [ ] **Step 3: Add the dropdown to `DetailPane`** in the Context row below the key/value grid and above the layers label: a `QComboBox` (`context_box`) and a `QLabel` (`detected_label`), with the signal above. `show_detail` takes the new `choices` keyword and fills them as described in Interfaces; layout and wording beyond the pinned strings are the implementer's. The pane is fixed at 340 px, so the combo takes full width.

- [ ] **Step 4: Wire `KeybindDialog`.** Load `self._overrides = load_overrides(self._store.get("context_overrides"))` in `_restore`; write `dump_overrides(self._overrides)` in `_save`; pass `self._overrides` (a deep copy) to `ScanWorker(snap, overrides)`, whose `run` emits `reapply(scan(self._snap), self._overrides)`. Connect `context_chosen` to `set_bind_override(<selected bind's stable_key>, value or None)`. Implement the three handlers per Interfaces. `_selected` passes `choices=view.context_choices(self._full.binds)` to `show_detail`. The selected bind stays selected because `reapply` renumbers identically and `_refresh` re-finds the row by id.

- [ ] **Step 5: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS, with `REQUIRE_QT=1` and `QT_QPA_PLATFORM=offscreen` set.

- [ ] **Step 6: Commit**

```bash
git add keybind_manager/ui/widgets.py keybind_manager/ui/dialog.py tests/test_dialog.py
git commit -m "feat: set a bind's context from the detail pane (#34)"
```

---

### Task 4: Mod contexts row model (pure)

**Files:**
- Modify: `keybind_manager/view.py` (new section after `Detail`/`detail`)
- Test: `tests/test_view.py` (new `TestModRows`)

**Interfaces:**
- Consumes: `Keybind.override/detected_context/detected_known/mod/stable_key/action` (Task 1), `view.detected_label`, `view.key_parts`, `Overrides` (Tasks 1-2). Input binds are the post-`reapply` binds (`d._full.binds`).
- Produces:
  - `MOD_GROUPINGS = ("None", "Context")`, `MIXED = "Mixed"`.
  - `@dataclass(frozen=True) KeyRow`: `stable_key: str`, `action: str`, `mods: tuple[str, ...]`, `key: str` (from `key_parts`), `detected: str` (`detected_label`), `own: str` (the per-bind override context, `""` when none), `effective: str` (the bind's current `context`).
  - `@dataclass(frozen=True) ModRow`: `mod: str`, `keys: tuple[KeyRow, ...]` (ordered by `action.casefold()` then `stable_key`), `detected: tuple[str, ...]` (distinct detected contexts, `Global` first then A-Z), `mod_override: str` (`""` when none), `context: str` (`mod_override`, else the one detected context, else `MIXED`), `own_count: int` (keys with `own`).
  - `@dataclass(frozen=True) ModGroup`: `name: str` (`""` when `by == "None"`), `mods: tuple[ModRow, ...]`, `key_count: int`.
  - `mod_rows(binds: list[Keybind], overrides: Overrides, text: str = "", overridden_only: bool = False) -> list[ModRow]`: mods A-Z by `casefold`. `text` is a case-insensitive substring: a mod whose name matches keeps all its keys; otherwise only keys whose action matches, and a mod with none is dropped. `overridden_only` keeps mods with a `mod_override` (all their keys) or with `own_count > 0` (only the keys with `own`); applied after the text filter.
  - `group_mods(rows: list[ModRow], by: str) -> list[ModGroup]`: `by == "None"` gives one group `name == ""`. `by == "Context"` groups by `ModRow.context`; order Global first, other contexts A-Z by `casefold`, `MIXED` last; empty groups are not returned.
  - `override_counts(binds: list[Keybind], overrides: Overrides) -> tuple[int, int]`: `(mods, keys)` = mods in the scan that have a mod override, and binds whose `override == "bind"`.
  - `group_label(g: ModGroup) -> str`: `"3 mods · 9 keys"`, singular `"1 mod · 1 key"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_view.py`, `TestModRows`, building binds with `helpers.bind(id, code, mod=..., context=..., action=...)` and `scanner.apply_overrides`/`reapply`-style overrides (apply `apply_overrides` to each bind to get post-reapply binds). Contexts used: `Gameplay`, `Menu Mode`, `Global`.
  - `test_a_mod_with_one_detected_context`: two Mod A binds, both `Gameplay`, no overrides: one `ModRow` with `context == "Gameplay"`, `detected == ("Gameplay",)`, `mod_override == ""`, `own_count == 0`, keys ordered by action.
  - `test_a_mod_with_mixed_detected_contexts`: Mod B binds in `Gameplay` and `Menu Mode`: `context == "Mixed"` and `detected == ("Gameplay", "Menu Mode")`.
  - `test_a_mod_override_replaces_mixed`: same binds with `{"mods": {"Mod B": "Global"}}`: `context == "Global"`, `mod_override == "Global"`, `detected == ("Gameplay", "Menu Mode")` (detected is not rewritten), each key's `effective == "Global"`, `own == ""`.
  - `test_a_per_key_override_does_not_move_the_mod`: Mod A (both `Gameplay`) with `{"binds": {<one stable_key>: "Global"}}`: `context == "Gameplay"`, `own_count == 1`, that key has `own == "Global"`, `effective == "Global"`, `detected == "Gameplay (assumed)"`.
  - `test_group_order`: mods in Global, Menu Mode, Gameplay and Mixed groups (and a second mod in Gameplay): `[g.name for g in group_mods(rows, "Context")] == ["Global", "Gameplay", "Menu Mode", "Mixed"]`; mods inside a group are A-Z; empty groups absent; `by == "None"` gives one group with `name == ""` holding every mod A-Z.
  - `test_group_counts`: `group_label` on a 3-mod, 9-key group is `"3 mods · 9 keys"`, on 1 and 1 `"1 mod · 1 key"`; `ModGroup.key_count` adds the keys.
  - `test_text_filter`: `text="mod a"` keeps Mod A with all keys; `text="toggle"` keeps only keys whose action contains it and drops mods with none; case-insensitive; `text=""` keeps all.
  - `test_overridden_only`: with a mod override on Mod B and a per-key override in Mod A: returns both mods; Mod B has all its keys, Mod A only the overridden key; an untouched mod is dropped; with no overrides returns `[]`.
  - `test_override_counts`: one mod override plus two per-key overrides gives `(1, 2)`; stale overrides naming no bind or mod in the scan are not counted.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_view.TestModRows -v`
Expected: FAIL (`AttributeError`: no `mod_rows`).

- [ ] **Step 3: Implement the dataclasses and functions in `view.py`** per the Interfaces. The detected context of a bind is `b.detected_context` when `b.override` else `b.context`. `own` is `b.context` only when `b.override == "bind"`. Keep it Qt-free; no new imports beyond `dataclasses`.

- [ ] **Step 4: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add keybind_manager/view.py tests/test_view.py
git commit -m "feat: row model for the Mod contexts window (#34)"
```

---

### Task 5: Mod contexts window and dialog entry points

**Files:**
- Create: `keybind_manager/ui/mod_contexts.py`
- Modify: `keybind_manager/ui/dialog.py` (controls row near `_build_keys_button`, the shortcuts beside `QShortcut(QKeySequence("Ctrl+B"), ...)`, `_restore`, `_save`, the refresh path), `keybind_manager/ui/theme.py` (QSS for the band rows only if the existing rules do not cover them)
- Test: `tests/test_dialog.py` (new `TestModContextsWindow`, offscreen, `MemoryStore`)

**Interfaces:**
- Consumes: `view.mod_rows`, `group_mods`, `group_label`, `override_counts`, `MOD_GROUPINGS`, `context_choices`, `KeyRow`/`ModRow` (Task 4); `KeybindDialog.set_bind_override`, `set_mod_override`, `clear_overrides` (Task 3); `SegmentedControl`, `KeyCaps`/`paint_chord` for key caps, `theme` constants and Cinzel `HEADING` font.
- Produces:
  - `class ModContextsWindow(QDialog)` (non-modal: `setModal(False)`, `Qt.WindowType.Tool`, parent is the dialog; shown with `show()`, never `exec()`). Constructor `ModContextsWindow(parent, group: str = "None", overridden_only: bool = False)`.
  - Widgets: `tree: QTreeWidget` (columns ACTION, KEY, DETECTED, USE; header hidden for band and group rows is not required), `grouping: SegmentedControl(view.MOD_GROUPINGS, "None")`, `filter_box: QLineEdit`, `overridden_only: QCheckBox("Overridden only")`, `summary: QLabel`, `clear_button: QPushButton("Clear all")`, `close_button: QPushButton("Close")`.
  - `set_binds(binds: list[Keybind], overrides: Overrides, choices: list[str]) -> None`: rebuilds the tree from `view.mod_rows`/`group_mods` and refreshes `summary` (`"N mods and M keys overridden"` from `override_counts`, singular "mod"/"key" at 1). It keeps the set of open mods (`open_mods: set[str]`) and the scroll position. A mod band is one `QTreeWidgetItem` with `setFirstColumnSpanned(True)` and a band widget (`setItemWidget`) holding arrow state, name, key count, "detected <ctx>" (or the detected contexts joined by ", " when mixed), a gold "mod set" badge when `mod_override`, "All keys" and a `QComboBox` with `Detected`, `Global` and `choices` (current is `mod_override` or `Detected`). A group header is a spanned item with the group name (Cinzel caps, gold) and `view.group_label`. A key row has the ACTION text, key caps in KEY, `detected` in DETECTED and a `QComboBox` in USE with first entry `Mod setting` (clears), then `Global` and `choices`; its displayed text is `f"Mod setting · {effective}"` (muted) when `own == ""`, else `f"{own} (you)"` (gold).
  - `mod_combo(mod: str) -> QComboBox`, `key_combo(stable_key: str) -> QComboBox`: look up the live widgets (used by tests).
  - Signals: `mod_chosen = pyqtSignal(str, str)` (mod, context; `""` means Detected, clear), `key_chosen = pyqtSignal(str, str)` (stable_key, context; `""` means Mod setting, clear), `clear_confirmed = pyqtSignal()`, `options_changed = pyqtSignal()` (Group by, filter and Overridden only changed).
  - `KeybindDialog.contexts_button: QPushButton("Contexts…")` in the controls row right after `keys_button`, tooltip containing `"Ctrl+M"`; `KeybindDialog.contexts_window: ModContextsWindow`; `KeybindDialog.open_contexts()` (refreshes the window, scrolls to top, `show()`, `raise_()`, `activateWindow()`); a `QShortcut(QKeySequence("Ctrl+M"), self, self.open_contexts)` beside Ctrl+B.
  - Store keys `"contexts_group"` (`"None"` or `"Context"`) and `"contexts_overridden_only"` (`"1"` or `""`).

- [ ] **Step 1: Write the failing tests** in `tests/test_dialog.py`, `TestModContextsWindow`. Helpers: `open_window(d)` calls `d.open_contexts()` and `settle()` (`processEvents`, because the tree is rebuilt after the combo's signal returns); `mod_names(d)` lists band names top to bottom; `group_names(d)` lists group header names; `use_text(d, stable_key)` is the USE combo's current text. Golden ids as in Task 3; the mod name for ids 5 and 6 is `"True Directional Movement"`.
  - `test_the_button_and_ctrl_m_open_the_window`: `d.contexts_button.text() == "Contexts…"`, `"Ctrl+M" in d.contexts_button.toolTip()`; the window starts hidden; `d.contexts_button.click()` shows it (`isVisible()`); hide it, then activate the shortcut (`next(s for s in d.findChildren(QShortcut) if s.key() == QKeySequence("Ctrl+M")).activated.emit()`) and it shows again; the button sits right after `d.keys_button` in the controls layout.
  - `test_it_is_a_non_modal_tool_window_at_the_top`: `w.isModal() is False`; `w.windowFlags() & Qt.WindowType.Tool`; after scrolling the tree down and reopening, `w.tree.verticalScrollBar().value() == 0`.
  - `test_every_mod_is_a_full_width_band`: every mod item is `isFirstColumnSpanned()` both collapsed and after `expandItem`; bands are listed A-Z.
  - `test_the_mod_dropdown_sets_and_clears_a_mod_override`: `w.mod_combo("True Directional Movement")` choose `"Menu Mode"` then settle: `d._overrides["mods"] == {"True Directional Movement": "Menu Mode"}`, binds 5 and 6 read `"Menu Mode (set by you)"` in the main table, pills `"3 conflicts · 7 binds"`, the band shows a "mod set" badge (a label with that text exists in the band), and the summary reads `"1 mod and 0 keys overridden"`. Choose `"Detected"`: overrides empty, pills `"4 conflicts · 9 binds"`, no badge.
  - `test_the_key_dropdown`: expand TDM; `key_combo` for bind 6's `stable_key` currently reads `"Mod setting · Gameplay"` (case-insensitive muted text is not asserted); choose `"Global"`: `d._overrides["binds"]` has that key, the USE text reads `"Global (you)"`, the main table shows bind 6 `"Global (set by you)"`; choose `"Mod setting"`: the entry is gone. With a mod override `"Menu Mode"` set first, an un-overridden key reads `"Mod setting · Menu Mode"`, and choosing `"Global"` on one key leaves its sibling on `"Mod setting · Menu Mode"`.
  - `test_open_mods_stay_open_after_a_change`: expand TDM, change its mod dropdown, settle: TDM is still expanded and no exception was raised (the rebuild ran after the signal returned).
  - `test_group_by_context_with_mixed`: build a `ModContextsWindow` on its own (no dialog) and call `set_binds` with hand-built binds: Mod G (all `Global`), Mod P (`Gameplay`), Mod Q (`Gameplay` and `Menu Mode`, no mod override), Mod R (`Gameplay` and `Menu Mode` with `{"mods": {"Mod R": "Global"}}` applied). With `grouping.set_value("Context")`: group header names in order `["Global", "Gameplay", "Mixed"]`; Mod R sits under Global, Mod Q under Mixed; a group header's text includes `"2 mods"`-style label from `view.group_label`. A per-key override on a Mod P key leaves Mod P under Gameplay.
  - `test_overridden_only_and_filter`: `overridden_only.setChecked(True)` lists only overridden mods; `filter_box.setText("toggle")` limits to matching keys and mods; clearing both restores the full list.
  - `test_clear_all_asks_first`: with `unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No)`, `w.clear_button.click()` changes nothing (`d._overrides` equal to before, pills unchanged); with `return_value=QMessageBox.StandardButton.Yes` every override (including a stale one loaded from the store) is removed, pills return to `"4 conflicts · 9 binds"`, and the summary reads `"0 mods and 0 keys overridden"`.
  - `test_close_hides_the_window`: `w.close_button.click()` hides it; the dialog stays open.
  - `test_group_by_and_overridden_only_persist`: on `store = MemoryStore()`: `w.grouping.set_value("Context")`, `w.overridden_only.setChecked(True)`, `d.accept()`; `store.data["contexts_group"] == "Context"` and `store.data["contexts_overridden_only"] == "1"`; a new dialog on the same store opens its window with `grouping.value() == "Context"` and `overridden_only.isChecked()`. `MemoryStore({"contexts_group": "Bogus"})` restores `"None"`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_dialog.TestModContextsWindow -v`
Expected: FAIL (`ImportError` for `ModContextsWindow` / no `contexts_button`).

- [ ] **Step 3: Implement `ModContextsWindow` in `ui/mod_contexts.py`** per the Interfaces. Follow the `KeysPopup` pattern in `ui/widgets.py` for objectName, `theme` constants and `SegmentedControl` use. The emitting dropdown is destroyed by a rebuild, so the dialog's handler must not rebuild synchronously from inside the signal; defer it with `QTimer.singleShot(0, ...)`. The window only paints `view` rows and emits signals; it holds no override data.

- [ ] **Step 4: Wire `KeybindDialog`.** Create the window in `__init__` (hidden, parent `self`), passing the restored `contexts_group`/`contexts_overridden_only` values (unknown group falls back to `"None"`). Add `contexts_button` after `keys_button` in the controls row (fixed width so it never moves the filter box, as `KEYS_BUTTON_W` does for Keys), and the `Ctrl+M` shortcut. Connect `mod_chosen` to `set_mod_override(mod, context or None)`, `key_chosen` to `set_bind_override(stable_key, context or None)`, `clear_confirmed` to `clear_overrides()`. The refresh path that `set_bind_override`/`set_mod_override`/`clear_overrides`/rescan already share also calls `contexts_window.set_binds(self._full.binds, self._overrides, view.context_choices(self._full.binds))`. The window itself asks the `QMessageBox.question` before emitting `clear_confirmed`. `_save` writes the two store keys from the window's controls.

- [ ] **Step 5: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS, with `REQUIRE_QT=1` and `QT_QPA_PLATFORM=offscreen` set.

- [ ] **Step 6: Commit**

```bash
git add keybind_manager/ui/mod_contexts.py keybind_manager/ui/dialog.py keybind_manager/ui/theme.py tests/test_dialog.py
git commit -m "feat: Mod contexts window with Contexts button and Ctrl+M (#34)"
```

---

### Task 6: CHANGELOG and README

**Files:**
- Modify: `CHANGELOG.md:6-7` (`[Unreleased]`), `README.md` (after the "Conflict levels" table, before "Adding an SKSE plugin")

**Interfaces:**
- Consumes: the behavior shipped in Tasks 1-5.
- Produces: user-facing text only.

- [ ] **Step 1: Add under `## [Unreleased]`** a `### Added` list with two items: context overrides (pick a bind's context in the detail pane; the **Contexts…** button or Ctrl+M opens a Mod contexts window to set a whole mod, including keys a later version adds, or any single key, with Group by Context and an Overridden only toggle; "Use detected" or Detected clears; overridden binds show "(set by you)" and count in conflicts; stored per MO2 instance, shared across profiles) and a `### Changed` item that Skyrim Upscaler hotkeys are now Global.

- [ ] **Step 2: Add a README section "Setting a context yourself"** (a few lines) covering the same behavior, the precedence order (bind, mod, rule, assumed Gameplay), the Contexts… button and Ctrl+M, and that mod files are never changed. Do not edit the SKSE plugin count or other rows.

- [ ] **Step 3: Check the text against the code.** Run `git grep -n "set by you\|Contexts…\|Ctrl+M\|context_overrides\|Overridden only" -- keybind_manager` and confirm each phrase the docs use appears in the code exactly.

- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md README.md
git commit -m "docs: document context overrides (#34)"
```

---

## Self-Review

- **Spec coverage:** per-bind dropdown and "(set by you, mod)" marker (Tasks 2-3), mod and per-key overrides in the window with live updates, precedence, any-bind, conflicts reflect overrides, "(set by you)" in cell, pane and tooltip, detected shown, choices, Upscaler rule, storage and keys, stale kept, no-rescan update, selection kept, bad data (Tasks 1-3); window button, Ctrl+M, full-width bands, key rows, Group by Context with Mixed and ordering, Overridden only, filter, footer counts, Clear all with confirmation, persistence (Tasks 4-5); CHANGELOG/README (Task 6). Spec Non-goals (no pane link, no sidebar right-click, no Save/Cancel) are enforced by Task 3's `test_the_pane_has_no_apply_to_all` and by the absence of such wiring.
- **Types:** `Overrides`, `apply_overrides`, `reapply`, `with_override`, `load_overrides`, `dump_overrides`, `context_choices`, `detected_label`, `detected_text`, `override_label`, `context_tip`, `KeyRow`, `ModRow`, `ModGroup`, `mod_rows`, `group_mods`, `override_counts`, `group_label`, `set_bind_override`, `set_mod_override`, `clear_overrides` and the `Keybind`/`Detail` field names are used identically across tasks.
- **Proportion:** six tasks, tests and signatures only; the algorithms given are precedence (the spec's) and the window row model's grouping rule (the spec's).
