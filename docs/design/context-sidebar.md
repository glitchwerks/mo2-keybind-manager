# Context sidebar

The **Contexts** tab filters the table by context or mod. The **Mods** tab
controls which mods appear across all contexts. Switching tabs keeps the
current selection and filters (#77). The separate [Contexts…](context-overrides.md)
button changes where a binding applies (#34).

## Selection and visibility

| Action | Effect |
| --- | --- |
| Select **All** | Clear the selection. The table shows every non-hidden binding that passes the [filters](key-filtering.md). |
| Click a context or mod, or press **Enter** | Replace the selection with that whole context or that mod within it. |
| **Ctrl**-click or **Space** | Toggle a context or mod. A partially selected context shows the number of selected mods out of the total. |
| **Shift**-click | Select a range from the anchor in tree order, skipping collapsed groups. |
| Click the eye or press **H** | Toggle visibility for the context. Hidden rows can receive keyboard focus so they can be restored. They cannot be selected. |
| In **Mods**, toggle a checkbox or press **Space** or **X** | Show or hide that mod across all contexts. The mod stays in this tab for restoration (#77). |
| Right-click the tree, then choose **Expand All** or **Collapse All** (#51) | Expand or collapse every context, including Global and hidden contexts. Filters, selection and visibility stay unchanged. Rescans preserve expansion until the dialog closes. |
| **Ctrl+B** or the edge arrow | Collapse or restore the entire sidebar without changing the selection or hiding contexts. |

See `keybind_manager/ui/sidebar.py:L137-L205` and `L281-L323`,
`keybind_manager/view.py:L133-L213`, `keybind_manager/ui/dialog.py:L369-L381`
and `L407-L457`, and `tests/test_dialog.py:L407-L429` and `L455-L571`.

### Why Global rows can appear in a selection

The tree starts with All, followed by Global and Gameplay when present, then
the remaining contexts alphabetically. Mods appear under each context by
owner. Selecting a non-Global context or one of its mods also shows all visible
Global bindings, so both sides of a cross-context collision are visible.
Selecting only a Global mod shows just that mod. The footer indicates when
Global rows were added (`keybind_manager/view.py:L77-L102` and `L212-L267`,
`tests/test_dialog.py:L673-L693`).

### What changes the counts

The tree omits hidden mods. Contexts with at least one remaining mod stay
in the tree even when the context is hidden.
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
`keybind_manager/ui/dialog.py:L526-L535` and `L641-L676`).

### Hiding a mod

The **Mods** tab lists each owner once from the full scan, including owners
whose contexts are hidden. Clearing a checkbox removes that owner's bindings
from the table, search, Keys popup and context tree before recalculating
confirmed and assumed findings. Hiding one of three owners on a chord leaves
a conflict between the other two. Hiding another clears it (#77).

The dialog keeps the `excluded_mods` setting introduced in #68. Existing
exclusions start hidden. The footer counts only hidden owners in the current
scan and lists them on hover. Restoring a mod keeps hidden contexts hidden.
Mod visibility affects only the dialog. The launch export continues to use
its own scan and the saved context settings (#77,
`tests/test_dialog.py:L108-L148`, `L455-L571`).

## State across scans

Whole-context selections survive by context name and include newly scanned
mods. Individual selections survive by context and mod. Missing or hidden
selections drop out. If none remain, the table returns to All
(`keybind_manager/view.py:L104-L124` and `L198-L222`,
`keybind_manager/ui/sidebar.py:L220-L258`).

MO2 stores the sorted hidden contexts as newline-separated names under
`hidden_contexts` as soon as visibility changes. This keeps the launch export
current while the dialog is open. Tree selection, width and collapsed state
last for the dialog session. The splitter starts at 190 px, accepts 140–400 px
and resets on double-click (#20, `keybind_manager/view.py:L37-L45`,
`keybind_manager/ui/dialog.py:L407-L441`, `L649-L653` and `L948-L963`,
`tests/test_dialog.py:L102-L124`).

[Architecture](README.md) · [Tree tests](../../tests/test_view_tree.py) · [Layout tests](../../tests/test_view_sidebar_layout.py)
