# Context Overrides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user override where a keybind works (its context), per bind or per mod, with every override counted by the conflict engine, and make Skyrim Upscaler Global by rule (issue #34).

**Architecture:** A pure, Qt-free override step in `scanner.py` rewrites each bind's `context` after the rules have run, then numbers the binds and runs the conflict engine again (`reapply`). Each overridden bind carries its detected context, so `reapply` can undo and redo overrides on an existing `ScanResult` without a rescan. The dialog holds the overrides as plain data, loads and saves them as one JSON string in the existing `Store`, and calls `reapply` when they change.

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
- No writes to mod files; no new custom context names; no import/export; no sidebar right-click shortcut.
- Add a CHANGELOG `[Unreleased]` entry; update the README where it describes contexts.

## Review Focus

- A stored override whose value is garbage (`"not json"`, `"[1]"`, `{"binds": 3}`, non-string entries) must not stop the dialog opening (Task 2 tests).
- An override on an Unbound or No key yet bind must not create a finding (Task 1 test).
- Stale entries (mod disabled, bind gone) must survive a save and reload unchanged (Task 3 test).
- A bind with its own override inside a mod that also has a mod override: the per-bind choice wins, and clearing the mod override leaves the per-bind one (Task 1 and Task 3 tests).
- A stored override naming a context no bind has any more must still appear in the combo so the pane shows the truth (Task 2 `context_choices` test).

## File Structure

- `keybind_manager/model.py`: three new `Keybind` fields.
- `keybind_manager/scanner.py`: `apply_overrides`, `reapply`, `with_override`, `load_overrides`, `dump_overrides`; `scan` calls `reapply`.
- `keybind_manager/view.py`: `context_text`, `context_tip`, `detected_text`, `context_choices`, `Detail` fields.
- `keybind_manager/ui/widgets.py` (`DetailPane`), `ui/dialog.py`, `ui/bind_model.py`: control, wiring, tooltip.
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

### Task 3: Dialog wiring and detail pane control

**Files:**
- Modify: `keybind_manager/ui/widgets.py:131-306` (`DetailPane`), `keybind_manager/ui/dialog.py` (`ScanWorker`, `__init__`, `_selected`, `_restore`, `_save`, new handlers)
- Test: `tests/test_dialog.py` (new `TestContextOverridesDialog`, offscreen, same skip and `open` pattern as `TestDialog`; reuse `MemoryStore`)

**Interfaces:**
- Consumes: `reapply`, `with_override`, `load_overrides`, `dump_overrides` (Tasks 1-2); `view.context_choices`, `Detail.detected/override`.
- Produces:
  - `DetailPane.context_box: QComboBox` (items: the choices, then `"Use detected"` last; shows the bind's `context` when `override` is set, else `"Use detected"`), `DetailPane.detected_label: QLabel` (text `f"Detected: {d.detected}"`, hidden when `d.detected == ""`), `DetailPane.apply_all_btn: QPushButton`.
  - Signals `context_chosen = pyqtSignal(str)` (emitted from the combo's `activated`; `""` for "Use detected") and `mod_override_requested = pyqtSignal(str)` (emitted by the button with the combo's current choice, `""` for "Use detected").
  - `DetailPane.show_detail(d, conflict=False, bound=True, choices=(), mod_overridden=False)`. Button text is `f"Apply to all {d.mod} binds"`, or `f"Clear {d.mod} override"` when `mod_overridden`; it is enabled when `mod_overridden` or the combo is not on "Use detected". The control is hidden when `d is None`.
  - `KeybindDialog._overrides: Overrides`, `set_context(context: str | None)` (current bind's per-bind override; `None` clears) and `apply_to_mod(context: str)` (empty string means no choice).
  - Store key `"context_overrides"`: the `dump_overrides` string.

- [ ] **Step 1: Write the failing tests** in `tests/test_dialog.py`. Helpers inside the class: `pick(d, text)` selects `text` in `d.detail.context_box` then calls `d.detail.context_box.activated.emit(index)`; `context_of(d, mod, action)` returns `view.context_text(bind)` for the bind in `d._full.binds`; `labels(d)` returns `[l.text() for l in d.detail.findChildren(QLabel)]` (import `QLabel`). Golden bind ids: Immersive HUD "Toggle HUD" is 2 (G), True Directional Movement "Target lock" is 5 (G) and "Toggle head tracking" is 6, Wheeler "Open wheel" is 7 and "Open wheel (pad)" is 8; baseline pills are `"4 conflicts · 9 binds"` and `"19 binds"`.
  - `test_pick_sets_a_per_bind_override_without_a_rescan`: `d.jump_to(2)`; `pick(d, "Menu Mode")`. Then `d.pills["conflicts"].text() == "3 conflicts · 7 binds"`, `d.pills["binds"].text() == "19 binds"`, `context_of(d, "Immersive HUD", "Toggle HUD") == "Menu Mode (set by you)"`, `"Menu Mode (set by you)"` and `"Detected: Gameplay (assumed)"` are in `labels(d)`, `d.tree.currentIndex().data(ID_ROLE) == 2`, and `d._worker` was not restarted (record `d._worker` before and compare with `is`). `pick(d, "Use detected")` restores `"4 conflicts · 9 binds"`, `"Gameplay (assumed)"`, and `d._overrides == {"binds": {}, "mods": {}}`.
  - `test_choices_are_global_and_the_scan_contexts`: with bind 2 selected, `[c.context_box.itemText(i) for i in range(count)] == ["Global", "Gameplay", "Menu Mode", "Use detected"]`.
  - `test_apply_to_all_sets_then_clears_the_mod_override`: `d.jump_to(5)`; `pick(d, "Menu Mode")`; `d.detail.apply_all_btn.text() == "Apply to all True Directional Movement binds"`; click it. Then `d._overrides == {"binds": {}, "mods": {"True Directional Movement": "Menu Mode"}}` (the redundant per-bind entry is dropped), binds 5 and 6 both read `"Menu Mode (set by you)"`, pills `"3 conflicts · 7 binds"`, button text `"Clear True Directional Movement override"`. Click again: `d._overrides == {"binds": {}, "mods": {}}`, both binds `"Gameplay (assumed)"`, pills back to `"4 conflicts · 9 binds"`.
  - `test_a_per_bind_override_beats_the_mod_override`: apply the TDM mod override to `"Menu Mode"` as above, then `d.jump_to(6)`, `pick(d, "Global")`: bind 6 reads `"Global (set by you)"`, bind 5 `"Menu Mode (set by you)"`; clearing the mod override (button) leaves bind 6 `"Global (set by you)"` and bind 5 `"Gameplay (assumed)"`.
  - `test_apply_with_nothing_chosen_is_disabled`: bind 2 with no override: `d.detail.apply_all_btn.isEnabled() is False`.
  - `test_overrides_round_trip_through_the_store`: `store = MemoryStore()`; set bind 2 to `"Menu Mode"` and, via `jump_to(7)`, `pick(d, "Global")` plus the button for Wheeler; `d.accept()`; `json.loads(store.data["context_overrides"]) == {"binds": {"Immersive HUD|keybinds[ToggleHUD]": "Menu Mode"}, "mods": {"Wheeler": "Global"}}`. A new dialog on `store` shows binds 2, 7 and 8 as `"Menu Mode (set by you)"` and `"Global (set by you)"` (twice) with no user action, and its first scan used them (pills `"3 conflicts · 7 binds"` is not asserted here because Global changes the count).
  - `test_stale_entries_survive_a_save`: `MemoryStore({"context_overrides": '{"binds": {"Gone|x": "Global"}, "mods": {"Gone Mod": "Menu Mode"}}'})`; open, `accept()`; the saved JSON still contains both entries.
  - `test_bad_stored_value_opens_normally`: `MemoryStore({"context_overrides": "{{{"})` opens with `"19 binds"` and `d._overrides == {"binds": {}, "mods": {}}`.
  - `test_rescan_keeps_the_overrides`: set bind 2 to `"Menu Mode"`, `d.rescan()` and wait for the worker (as `test_selection_survives_a_rescan` does); pills still `"3 conflicts · 7 binds"`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_dialog.TestContextOverridesDialog -v`
Expected: FAIL (`AttributeError` on `context_box` / `_overrides`). Without PyQt6 the tests skip; install it per `CLAUDE.md` and set `REQUIRE_QT=1` so a skip cannot pass for a green run.

- [ ] **Step 3: Add the control to `DetailPane`** below the key/value grid and above the layers label: a `QLabel` (`detected_label`), a `QComboBox` (`context_box`) and a small `QPushButton` (`apply_all_btn`, `objectName` `"small"`), with the two signals above. `show_detail` takes the two new keyword parameters and fills them as described in Interfaces; layout and wording beyond the pinned strings are the implementer's. Widen nothing: the pane is fixed at 340 px, so the combo and button take full width.

- [ ] **Step 4: Wire `KeybindDialog`.** Load `self._overrides = load_overrides(self._store.get("context_overrides"))` in `_restore`; write `dump_overrides(self._overrides)` in `_save`; pass `self._overrides` (a deep copy) to `ScanWorker(snap, overrides)`, whose `run` emits `reapply(scan(self._snap), self._overrides)`. Connect the pane signals to `set_context` and `apply_to_mod`. `apply_to_mod(context)`: if the current bind's mod is in `_overrides["mods"]`, clear it; else if `context` is non-empty set it and drop the current bind's per-bind entry when it names the same context; otherwise do nothing. Both handlers end by `self._full = reapply(self._full, self._overrides)` then `self._apply_contexts()`. `_selected` passes `choices=view.context_choices(self._full.binds)` and `mod_overridden=b.mod in self._overrides["mods"]` to `show_detail`. The selected bind stays selected because `reapply` renumbers identically and `_refresh` re-finds the row by id.

- [ ] **Step 5: Run the full suite**

Run: `python -m unittest discover -s tests -t . -v`
Expected: all PASS, with `REQUIRE_QT=1` and `QT_QPA_PLATFORM=offscreen` set.

- [ ] **Step 6: Commit**

```bash
git add keybind_manager/ui/widgets.py keybind_manager/ui/dialog.py tests/test_dialog.py
git commit -m "feat: set a bind or mod context from the detail pane (#34)"
```

---

### Task 4: CHANGELOG and README

**Files:**
- Modify: `CHANGELOG.md:6-7` (`[Unreleased]`), `README.md` (after the "Conflict levels" table, before "Adding an SKSE plugin")

**Interfaces:**
- Consumes: the behavior shipped in Tasks 1-3.
- Produces: user-facing text only.

- [ ] **Step 1: Add under `## [Unreleased]`** a `### Added` list with two items: context overrides (pick a bind's context in the detail pane, "Apply to all <mod> binds" for a whole mod including keys a later version adds, "Use detected" to clear; overridden binds show "(set by you)" and count in conflicts; stored per MO2 instance, shared across profiles) and a `### Changed` item that Skyrim Upscaler hotkeys are now Global.

- [ ] **Step 2: Add a README section "Setting a context yourself"** (a few lines) covering the same behavior, the precedence order (bind, mod, rule, assumed Gameplay), and that mod files are never changed. Do not edit the SKSE plugin count or other rows.

- [ ] **Step 3: Check the text against the code.** Run `git grep -n "set by you\|Apply to all\|context_overrides" -- keybind_manager` and confirm each phrase the docs use appears in the code exactly.

- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md README.md
git commit -m "docs: document context overrides (#34)"
```

---

## Self-Review

- **Spec coverage:** per-bind and mod overrides, precedence, any-bind, conflicts reflect overrides, known/"(set by you)" in cell, pane and tooltip, detected shown, choices, Upscaler rule, storage and keys, stale kept, no-rescan update, selection kept, bad data, CHANGELOG/README are each in a task above. Spec test plan items map to Task 1 (precedence, rule-known, Global, stale, later-added bind, re-run ids, engine), Task 2 (bad input), Task 3 (pane, apply/clear, text, round trip).
- **Types:** `Overrides`, `apply_overrides`, `reapply`, `with_override`, `load_overrides`, `dump_overrides`, `context_choices`, `detected_text`, `context_tip` and the `Keybind`/`Detail` field names are used identically across tasks.
- **Proportion:** four tasks, tests and signatures only; the single algorithm given (precedence) is the one the spec fixes.
