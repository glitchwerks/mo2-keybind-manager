# Context overrides

Design for issue #34, user overrides of where a keybind works (its context). Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only context overrides.

## Intent

Many mods' files do not say where their keys work. Their binds fall back to "Gameplay (assumed)" (`context_text` in `keybind_manager/view.py`, `Keybind.context_known` False). The assumption is sometimes wrong. Skyrim Upscaler's hotkeys work everywhere (Global), but nothing in `SkyrimUpscaler.ini` says so, so its binds are checked for conflicts against Gameplay keys instead of against Global ones. The user can see the mistake and cannot correct it.

The change lets the user set the context themselves, per bind or for a whole mod, and makes every such choice count in the conflict check.

## Decisions

These are decided by the user. The builder does not revisit them.

- **Per-bind override.** The detail pane has a Context control to pick a bind's context. "Use detected" clears the override.
- **Mod-level override.** One stored setting per mod moves all of that mod's binds, including keys a later version of the mod adds. It is an inherited setting, not a one-time bulk apply. The detail pane has an "Apply to all <mod> binds" action that sets or clears it.
- **Precedence**, highest first: per-bind override, mod override, rules (`rules/contexts.json`, or a `context` in an SKSE rule), assumed Gameplay.
- **Any bind can be overridden**, including ones a rule already knows.
- **Conflicts reflect overrides.** An override changes the context the conflict engine sees, not only what is displayed.
- **Known context.** An overridden bind counts as known. Where "(assumed)" shows today, an overridden bind shows "(set by you)": the table Context cell, the detail pane Context row, and the tooltip in `ui/bind_model.py` that says Gameplay is assumed. The detail pane also shows the detected context, so the user can see what they overrode.
- **Choices** are Global plus the contexts present in the scan, and "Use detected".
- **Skyrim Upscaler** gets `"context": "Global"` in its rule in `rules/skse_keybinds.json`, so everyone gets it right without an override.
- **Storage.** MO2's per-plugin persistent store, the same one that holds `hidden_contexts` (`Store.get` / `Store.set` in `ui/dialog.py`, backed by `organizer.persistent` / `setPersistent` in `plugin_tools.py`). That makes overrides per MO2 instance and shared across profiles.
- **Keys.** A per-bind override is keyed by `Keybind.stable_key` (`mod|setting`). A mod override is keyed by the mod name, the bind owner (`Keybind.mod`).
- **Stale entries are kept silently.** A bind or mod that is no longer in the scan keeps its entry, so disabling a mod and re-enabling it keeps the choice. This is the designer's call.

## Goals

- A wrong or missing context is fixed in two clicks, for one bind or for a whole mod.
- A mod with many keys needs one action, not one per key.
- Table, pills and conflict marks update as soon as the override changes, with no rescan.

## Non-goals

- No writes to mod files. v1 is read-only (`CLAUDE.md`), and these plugins have no such setting.
- No per-profile overrides.
- No new custom context names. Choices are Global and the contexts already in the scan.
- No import or export of overrides.
- No sidebar right-click shortcut for a mod-level override. It may follow later.

## Approaches considered

- **A. Display-only override.** Change the label and the sidebar placement and leave the engine alone. Rejected: conflicts would use the old context. Upscaler moved to Global would still miss clashes with Global keys from ENB or ReShade. This is the anti-goal: an override that changes only what is displayed.
- **B. Write the context into the mod's files.** Rejected: v1 is read-only, and these plugins do not read a context setting.
- **C. Apply overrides inside the scan pipeline.** Chosen. The override step runs after the frameworks and contexts rules and before bind numbering and the conflict engine. When an override changes, only the override step and the conflict engine re-run over the binds already parsed, so no file is re-read. The step is pure, so it is Qt-free and unit-testable.

Granularity: per-mod only cannot express a mod with mixed contexts (Photo Mode, say), and per-bind only is tedious for a mod with many keys. The user chose both. For the mod level, a one-time bulk apply was weighed against a stored inherited setting; the user chose the stored setting.

## Design

### Where the logic lives

`scanner.py` is Qt-free and `ui/` only paints (see `CLAUDE.md`). The override step goes in `keybind_manager/scanner.py` beside `apply_contexts`, taking the overrides as plain data, `{"binds": {stable_key: context}, "mods": {mod: context}}`.

`scan(vfs, ...)` today parses, applies rules, numbers the binds and runs `conflicts.find`. Split it so the second half is callable on its own. Roughly: `scan` parses and applies the framework and context rules, then calls a function that applies overrides, numbers the binds and runs the engine. `ScanWorker` passes the current overrides into `scan`. The dialog keeps the rule-resolved binds from the last scan so it can call the second half again when an override changes. Names and signatures are the builder's.

The override step, per bind:

1. If `stable_key` is in `binds`, use that context.
2. Else if `mod` is in `mods`, use that context.
3. Else leave the bind as the rules left it.

A bind it changes is replaced with `context` set and `context_known=True`, and it also records that the context was set by the user, so "(set by you)" can be told from "known by rule". The model field for that (a flag, or the detected context kept alongside) is the builder's choice. The detail pane needs the detected context, so the bind must carry or be able to recover it.

Binds are numbered after the step, as now, so ids stay in order. A re-run renumbers identically because the input order is unchanged.

### Detail pane

`DetailPane` in `ui/widgets.py` gains a Context control below the existing grid, sketched here:

```
Context   Global (set by you)          detected: Gameplay (assumed)
          [ Global           v ]       Choices: Global, Gameplay, Favorites menu, ..., Use detected
          [ Apply to all Skyrim Upscaler binds ]
```

- Picking a context sets the per-bind override. "Use detected" removes it.
- "Apply to all <mod> binds" sets the mod override to the control's current choice. When a mod override exists the same button clears it. Exact wording and layout are the builder's.
- `view.Detail` gains the fields the pane needs (detected context, whether the override is per-bind, whether the mod has one). `view.context_text` returns "(set by you)" for an overridden bind.

### Dialog

The dialog loads overrides from the store at start, holds them as plain data, and saves on change. After a change it re-runs the second half of the scan and refreshes the table, pills, sidebar and detail pane through the path a rescan already takes. The selected bind stays selected by `stable_key`. Sidebar counts follow, because the sidebar is built from the scan (see [context-sidebar.md](context-sidebar.md)).

### Storage

One persistent key, for example `context_overrides`, holds JSON:

```json
{"binds": {"Skyrim Upscaler|Hotkeys:mScreenshot": "Global"},
 "mods": {"Some Photo Mod": "Menus"}}
```

The key name and exact format are the builder's call within this shape. A value that is missing, not valid JSON, or the wrong shape is ignored as no overrides and never raises. An entry whose value is not a string is dropped on load.

## Left to the builder

- Exact widget layout and wording in the detail pane.
- The name of the new model field.
- Whether the scan is split into two functions or one function takes a parsed-binds argument.

## Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt. The override step must not.
- The `Keybind` owner rule in `CLAUDE.md` holds: `Keybind.mod` is the mod that first shipped the declaring file, so a mod override follows that owner, not a patch or Overwrite.
- Unbound and No key yet binds still never enter the conflict engine, whatever their context.
- Add an `[Unreleased]` entry to the CHANGELOG in the implementing PR. Update the README if it describes how contexts are decided.

## Test plan

Pure override step, in `tests/test_scanner.py` in the existing stdlib `unittest` style:

- Precedence: per-bind beats mod, mod beats a rule, a rule beats assumed.
- A bind a rule already knows can be overridden.
- Global is accepted; an overridden bind has `context_known` True and is marked as set by the user.
- Stale entries (no matching bind or mod) are ignored without error and are not dropped from the data.
- A mod override applies to a bind the mod gains in a later scan.
- Re-running the step on already-parsed binds gives the same ids and does not read the VFS.
- Bad input: an unreadable or wrong-shaped stored value loads as no overrides.

Scanner: a case where moving a mod to Global creates a conflict with another mod's Global key, and moving it away clears it, so conflicts use the overridden context.

`tests/test_skse_rules.py`: update the Skyrim Upscaler case to expect the Global context and a known context.

`tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`), with the `MemoryStore` in that file:

- The detail pane Context control sets a per-bind override and the table, pills and conflict marks update without a rescan; "Use detected" reverts it.
- "Apply to all <mod> binds" moves every bind of that mod and clears on a second use.
- "(set by you)" shows in the Context cell and detail pane; the detected context shows in the pane.
- Persistence round trip: set overrides, close, open a new dialog on the same store, and see the same contexts.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/scanner.py`: `scan`, `apply_contexts`, `load_contexts`.
- `keybind_manager/model.py`: `Keybind` (`context`, `context_known`, `stable_key`).
- `keybind_manager/view.py`: `context_text`, `visible`, `Detail`, `detail`.
- `keybind_manager/ui/widgets.py`: `DetailPane`. `keybind_manager/ui/bind_model.py`: the Context cell tooltip.
- `keybind_manager/ui/dialog.py`: `ScanWorker`, `Store`, the `hidden_contexts` read and write.
- `keybind_manager/plugin_tools.py`: the persistent store wrapper over `organizer.persistent` / `setPersistent`.
- `keybind_manager/rules/skse_keybinds.json`: the Skyrim Upscaler rule.
- `CLAUDE.md` for the invariants and the test command.
