# Context sidebar

Use the sidebar to choose **which rows to see**. Use [Contexts…](context-overrides.md)
to change **where a binding applies**. The tree replaced the old tab strip
and visibility menu so users can see each mod and its conflicts without
opening a menu. The later Contexts… button opens the override editor (#17,
#34, `keybind_manager/ui/dialog.py:L199-L214`).

## Selection and visibility

| Action | Effect |
| --- | --- |
| Select **All** | Clear the selection. The table shows every non-hidden binding that passes the [filters](key-filtering.md). |
| Click a context or mod, or press **Enter** | Replace the selection with that whole context or that mod within it. |
| **Ctrl**-click or **Space** | Toggle a context or mod. A partially selected context shows the number of selected mods out of the total. |
| **Shift**-click | Select a range from the anchor in tree order, skipping collapsed groups. |
| Click the eye or press **H** | Toggle visibility for the context. Hidden rows can receive keyboard focus so they can be restored. They cannot be selected. |
| Toggle the checkbox on a mod or press **X** | Include or exclude that owner in conflict checks across all contexts. The mod stays selectable (#68). |
| Right-click the tree, then choose **Expand All** or **Collapse All** (#51) | Expand or collapse every context, including Global and hidden contexts. Filters, selection and visibility stay unchanged. Rescans preserve expansion until the dialog closes. |
| **Ctrl+B** or the edge arrow | Collapse or restore the entire sidebar without changing the selection or hiding contexts. |

See `keybind_manager/ui/sidebar.py:L153-L209` and `L259-L291`,
`keybind_manager/view.py:L130-L210`, `keybind_manager/ui/dialog.py:L124-L130`
and `L396-L434`, and `tests/test_dialog.py:L300-L333`, `L388-L417` and `L632-L648`.

### Why Global rows can appear in a selection

The tree starts with All, followed by Global and Gameplay when present, then
the remaining contexts alphabetically. Mods appear under each context by
owner. Selecting a non-Global context or one of its mods also shows all visible
Global bindings, so both sides of a cross-context collision are visible.
Selecting only a Global mod shows just that mod. The footer indicates when
Global rows were added (`keybind_manager/view.py:L77-L102` and `L212-L267`,
`tests/test_dialog.py:L470-L493`).

### What changes the counts

The sidebar is built from the **full scan** so hidden contexts remain reachable.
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
contexts (`keybind_manager/view.py:L198-L210` and `L268-L280`,
`keybind_manager/ui/dialog.py:L501-L510`, `L613-L640` and `L684-L696`).

### Excluding a mod from conflicts

The dialog saves excluded owner names under `excluded_mods` independently of
hidden contexts. An empty gold-outlined box marks each excluded mod. The
footer counts distinct excluded owners in the scan and lists them on hover.
The dialog checks the remaining mods for confirmed and assumed findings,
then restores the excluded rows to the table without marks. Excluding one of
three owners on a chord leaves a conflict between the other two. Excluding
another clears it. Viewer shortcut checks and the launch export are unchanged
(#68).

## State across scans

Whole-context selections survive by context name and include newly scanned
mods. Individual selections survive by context and mod. Missing or hidden
selections drop out. If none remain, the table returns to All
(`keybind_manager/view.py:L104-L124` and `L198-L222`,
`keybind_manager/ui/sidebar.py:L188-L204`).

MO2 stores the sorted hidden contexts as newline-separated names under
`hidden_contexts` as soon as visibility changes. This keeps the launch export
current while the dialog is open. Tree selection, width and collapsed state
last for the dialog session. The splitter starts at 190 px, accepts 140–400 px
and resets on double-click (#20, `keybind_manager/view.py:L37-L45`,
`keybind_manager/ui/dialog.py:L396-L434`, `L613-L617` and `L879-L911`,
`tests/test_dialog.py:L102-L124`).

[Architecture](README.md) · [Tree tests](../../tests/test_view_tree.py) · [Layout tests](../../tests/test_view_sidebar_layout.py)
