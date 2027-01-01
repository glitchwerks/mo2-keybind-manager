# Context sidebar

**Add filter → Scope** filters the table by context or mod. It can be pinned
beside the table. The separate **Visibility** editor controls which contexts
and mods participate in analysis (#113, #77). **Tools → [Context rules…](context-overrides.md)**
changes where a binding applies (#34).

## Selection and visibility

| Action | Effect |
| --- | --- |
| Select **All** | Clear the selection. The table shows every non-hidden binding that passes the [filters](key-filtering.md). |
| Click a context or mod, or press **Enter** | Replace the selection with that whole context or that mod within it. |
| **Ctrl**-click or **Space** | Toggle a context or mod. A partially selected context shows the number of selected mods out of the total. |
| **Shift**-click | Select a range from the anchor in tree order, skipping collapsed groups. |
| In **Visibility → Contexts**, click the eye or press **Space**, **H** or **X** | Toggle visibility for the context. Hidden rows can be restored in Visibility. They cannot be selected in the scope tree. |
| In **Visibility → Mods**, toggle a checkbox or press **Space** or **X** | Show or hide that mod across all contexts. The mod stays in this tab for restoration (#77). |
| In **Visibility**, choose **Restore all** | Include all hidden contexts and mods in analysis. Browsing filters remain applied. |
| Right-click the tree, then choose **Expand All** or **Collapse All** (#51) | Expand or collapse every context, including Global when visible. Filters, selection and visibility stay unchanged. Rescans preserve expansion until the dialog closes. |
| **Pin scope**, **Unpin scope** or **Ctrl+B** | Toggle the optional scope pane without changing the selection or hiding contexts. |

See `keybind_manager/ui/sidebar.py:L274-L498`,
`keybind_manager/view.py:L133-L213`, `keybind_manager/ui/filter_panel.py:L65-L233`
and `v1.8.0:keybind_manager/ui/dialog.py:L766-L788`.

### Why Global rows can appear in a selection

The tree starts with All, followed by Global and Gameplay when present, then
the remaining contexts alphabetically. Mods appear under each context by
owner. Selecting a non-Global context or one of its mods also shows all visible
Global bindings, so both sides of a cross-context collision are visible.
Selecting only a Global mod shows just that mod. The footer indicates when
Global rows were added (`keybind_manager/view.py:L77-L102` and `L212-L267`,
`v1.8.0:tests/test_dialog.py:L673-L693`).

### What changes the counts

The scope tree omits hidden mods and hidden contexts. Both remain available
in the Visibility editor.
Its conflict badges count **bindings** with a Conflict mark in the visible scan.
The summary reports both conflict groups and affected bindings. Two mods using
the same chord in Gameplay can produce one group and two affected bindings.
A Global collision can mark rows under both Global and Gameplay
(`keybind_manager/view.py:L77-L102`, `keybind_manager/scanner.py:L196-L215`,
`tests/test_view_tree.py:L69-L119`).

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
exclusions start hidden. The footer counts only hidden owners in the current
scan and lists them on hover. Restoring a mod keeps hidden contexts hidden.
Mod visibility affects only the dialog. The launch export continues to use
its own scan and the saved context settings (#77,
`v1.8.0:tests/test_dialog.py:L108-L148`, `L455-L571`).

## State across scans

Whole-context selections survive by context name and include newly scanned
mods. Individual selections survive by context and mod. Missing or hidden
selections drop out. If none remain, the table returns to All
(`keybind_manager/view.py:L104-L124` and `L198-L222`,
`keybind_manager/ui/sidebar.py:L327-L375`).

MO2 stores the sorted hidden contexts as newline-separated names under
`hidden_contexts` as soon as visibility changes. This keeps the launch export
current while the dialog is open. Tree selection, width and collapsed state
last for the dialog session. The scope pane starts unpinned. Once pinned,
the splitter starts at 190 px, accepts 140–400 px
and resets on double-click (#20, `keybind_manager/view.py:L37-L45`,
`v1.8.0:keybind_manager/ui/dialog.py:L755-L788`).

[Architecture](README.md) · [Tree tests](../../tests/test_view_tree.py) · [Layout tests](../../tests/test_view_sidebar_layout.py)
