# Context sidebar

**Add filter → Scope** filters the table by context or mod. It can be pinned
beside the table in the wide layout. The separate **Visibility** editor controls
which contexts and mods participate in analysis (#113, #77). **Tools → [Context rules](context-overrides.md)**
changes where a binding applies (#34).

## Selection and visibility

| Action | Effect |
| --- | --- |
| Select **All** | Clear the selection. The table shows every non-hidden binding that passes the [filters](key-filtering.md). |
| Click a context or mod, or press **Enter** or **Space** on its focused option | Toggle that choice. Multiple choices include the union of their bindings. |
| In **Visibility → Contexts**, click the eye or press **Space**, **H** or **X** | Toggle visibility for the context. Hidden rows can be restored in Visibility. They cannot be selected in the scope tree. |
| In **Visibility → Mods**, toggle a checkbox or press **Space** or **X** | Show or hide that mod across all contexts. The mod stays in this tab for restoration (#77). |
| In **Visibility**, choose **Restore all** | Include all hidden contexts and mods in analysis. Browsing filters remain applied. |
| **Pin scope**, **Unpin scope** | Show or hide the optional scope pane on wide layouts. The chooser and pinned pane share the same selections. |

See `keybind_manager/assets/viewer/unified.js:L234-L245`, `L519-L540`,
`L585-L591` and `L857-L865`, and `keybind_manager/assets/viewer/browse-model.js:L180-L201`
for scope selection. See `keybind_manager/ui/sidebar.py:L31-L147` and
`keybind_manager/ui/filter_panel.py:L47-L114` for the native Visibility editor.

### Why Global rows can appear in a selection

The scope list starts with All, followed by Global and Gameplay when present, then
the remaining contexts alphabetically. Mods appear under each context by
owner. Selecting a non-Global context or one of its mods also shows all visible
Global bindings, so both sides of a cross-context collision are visible.
Selecting only a Global mod shows just that mod. Scope counts describe the
direct members of each context or mod (`keybind_manager/view.py:L120-L148`
and `L273-L291`, `keybind_manager/projection.py:L150-L176`,
`keybind_manager/assets/viewer/browse-model.js:L269-L276` and
`keybind_manager/assets/viewer/unified.js:L535-L541`).

### What changes the counts

The scope tree omits hidden mods and hidden contexts. Both remain available
in the Visibility editor.
Each scope choice counts bindings matching the other browsing filters. The
summary reports both conflict groups and affected bindings in the visible scan.
Two mods using the same chord in Gameplay can produce one group and two affected
bindings. A Global collision can mark rows under both Global and Gameplay
(`keybind_manager/assets/viewer/browse-model.js:L180-L207` and `L269-L281`,
`keybind_manager/projection.py:L150-L176` and `L194-L202`, `tests/test_view_tree.py:L69-L119`).

Hiding a context drops its selection and removes its bindings before conflicts
are recalculated. Selecting a mod or typing a filter changes the table and
footer while leaving those conflict results and summary counts intact.
The [viewer shortcut check](in-game-keybind-viewer.md) still considers hidden
contexts and mods (`keybind_manager/view.py:L202-L213` and `L271-L280`,
`v1.8.0:keybind_manager/ui/dialog.py:L1057-L1112`).

### Hiding a mod

The **Visibility → Mods** tab lists each owner once from the full scan, including owners
whose contexts are hidden. Clearing a checkbox removes that owner's bindings
from the table, search, Keys picker and scope tree before recalculating
confirmed and assumed findings. Hiding one of three owners on a chord leaves
a conflict between the other two. Hiding another clears it (#77).

The dialog keeps the `excluded_mods` setting introduced in #68. Existing
exclusions start hidden. Restoring a mod keeps hidden contexts hidden.
The launch export uses the saved context and mod visibility settings
(`keybind_manager/ui/native_host.py:L337-L354` and `L447-L457`,
`keybind_manager/plugin_tools.py:L120-L130`).

## State across scans

When rescanning the same profile and save, whole-context selections survive by
context name and include newly scanned mods. Individual selections survive by
context and mod. Missing or hidden selections drop out. If none remain, the
table returns to All. Changing the save clears scope selection
(`keybind_manager/assets/viewer/unified.js:L160-L199`,
`keybind_manager/projection.py:L150-L176`).

MO2 stores the sorted hidden contexts as newline-separated names under
`hidden_contexts` as soon as visibility changes. This keeps the launch export
current while the dialog is open. MO2 scope selection and pin state last for the
dialog session. The scope pane starts unpinned
(`keybind_manager/ui/native_host.py:L350-L354`,
`keybind_manager/assets/viewer/unified.js:L91-L108` and `L585-L591`).

[Architecture](README.md) · [Tree tests](../../tests/test_view_tree.py) · [Layout tests](../../tests/test_view_sidebar_layout.py)
