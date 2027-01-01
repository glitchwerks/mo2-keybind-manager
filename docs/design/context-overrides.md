# Context overrides

A context tells the conflict engine when a binding can fire. Many files omit
that information, so some bindings start in **Gameplay (assumed)**. A user
can correct one binding or set a default for an entire mod. The choice affects
conflicts and the launch export without editing the mod's files. Skyrim
Upscaler's six hotkeys already declare Global (#34, PR #35,
`keybind_manager/rules/skse_keybinds.json:L129-L141`).

## Which context wins?

1. A binding-specific choice, keyed by `Keybind.stable_key` (owner, a vertical
   bar and the source setting).
2. The owning mod's choice, keyed by `Keybind.mod`. It also covers future
   bindings from the same owner.
3. The detected context. A matching context rule takes precedence over the
   parser's context, which may be known or assumed.

For example, set a mod to Global and one action to Gameplay. Clearing the
action's choice restores Global. Clearing the mod's choice leaves any
individual choices in force. If the winning control map changes owner,
overrides keyed to the previous owner no longer apply (#22,
`keybind_manager/model.py:L89-L113`, `keybind_manager/scanner.py:L51-L57`
and `L124-L137`, `v1.8.0:tests/test_dialog.py:L2464-L2487`).

The override changes context only. A plugin default, unbound key or
unconfirmed Favorites slot stays out of confirmed chord comparisons. The optional
assumed check includes plugin defaults in their effective context (#50).
See [conflict checks](README.md#behavior-handlers-and-conflict-checks),
`keybind_manager/model.py:L29-L45` and `tests/test_scanner.py:L160-L211`.

## Editing and reviewing choices

- The detail pane edits one binding. **Use detected** removes that binding's
  override, so an inherited mod setting can still apply. Available choices
  include Global and the detected and effective contexts in the full scan.
- **Contexts…** or **Ctrl+M** opens the modeless Mod contexts window. **All keys**
  controls the mod. **Detected** clears the mod choice. **Mod setting** clears
  an individual choice. Changes apply immediately. **Clear all** asks before
  removing entries, including ones for absent mods.
- **Group by Context** uses the mod override, otherwise the mod's common
  detected context, otherwise Mixed. A single key's choice or a text filter
  cannot move its mod into another group. Global sorts first and Mixed last.
  Search matches mods or actions. **Overridden only** includes a whole mod
  with a mod override, otherwise just its individually overridden keys.

See `keybind_manager/view.py:L415-L444` and `L869-L916`,
`keybind_manager/ui/widgets.py:L278-L298`,
`keybind_manager/ui/mod_contexts.py:L165-L199` and `L233-L292`, and
`v1.8.0:keybind_manager/ui/dialog.py:L555-L599`.

## Applying a change

The dialog keeps the full scan so edits work even for hidden contexts.
`reapply` restores each row's detected context before applying the current
choices, numbering rows and rebuilding findings. This makes overrides
reversible without reading files again. The dialog then recalculates the
[visible rows](context-sidebar.md#what-changes-the-counts). A table refresh
tries to keep the current numeric row ID if it is still visible
(`keybind_manager/scanner.py:L124-L137` and `L173-L179`,
`v1.8.0:keybind_manager/ui/dialog.py:L584-L639` and `L684-L715`).

Two timing details matter when changing the UI (#34, PR #35).

- The dropdown handlers defer changes until the activation signal returns.
  Rebuilding the controls immediately can destroy the emitting widget
  (`keybind_manager/ui/widgets.py:L278-L285`, `v1.8.0:keybind_manager/ui/dialog.py:L561-L572`).
- The worker receives the choices at scan start. When the result arrives,
  the dialog reapplies the latest choices so an edit made during a scan
  survives (`v1.8.0:keybind_manager/ui/dialog.py:L47-L66` and `L539-L552`,
  `v1.8.0:tests/test_dialog.py:L2720-L2739`).

## Storage and recovery

MO2's per-plugin store shares choices across profiles in the instance.
`context_overrides` holds a JSON string with two maps. For example, the
following mod defaults to Global except for its menu action.

```json
{"binds":{"Example Mod|Hotkeys:Menu":"Gameplay"},"mods":{"Example Mod":"Global"}}
```

Missing or malformed JSON yields empty maps. Each valid map retains only
nonempty string keys and values. Entries for absent mods survive ordinary
edits but do not count in the window's totals. The dialog writes changes
immediately so a launch while it is open uses the new values. It also saves
`contexts_group` and `contexts_overridden_only` on close (PR #35, 3236125,
`keybind_manager/plugin_tools.py:L114-L125`,
`keybind_manager/scanner.py:L140-L170`,
`v1.8.0:keybind_manager/ui/dialog.py:L601-L609` and `L899-L911`,
`v1.8.0:tests/test_dialog.py:L102-L124`).

[Architecture](README.md) · [Testing](../CONTRIBUTING.md#testing)
