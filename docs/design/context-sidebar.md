# Context sidebar

Use the sidebar to choose **which rows to see**. Use [Contexts…](context-overrides.md)
to change **where a binding applies**. The tree replaced the old tab strip
and visibility menu so users can see each mod and its conflicts without
opening a menu. The later Contexts… button opens the override editor (#17,
#34, `keybind_manager/ui/dialog.py:L192-L207`).

## Selection and visibility

| Action | Effect |
| --- | --- |
| Select **All** | Clear the selection. The table shows every non-hidden binding that passes the [filters](key-filtering.md). |
| Click a context or mod, or press **Enter** | Replace the selection with that whole context or that mod within it. |
| **Ctrl**-click or **Space** | Toggle a context or mod. A partially selected context shows the number of selected mods out of the total. |
| **Shift**-click | Select a range from the anchor in tree order, skipping collapsed groups. |
| Click the eye or press **H** | Toggle visibility for the context. Hidden rows can receive keyboard focus so they can be restored. They cannot be selected. |
| **Ctrl+B** or the edge arrow | Collapse or restore the entire sidebar without changing the selection or hiding contexts. |

See `keybind_manager/ui/sidebar.py:L153-L195` and `L245-L277`,
`keybind_manager/view.py:L129-L209`, `keybind_manager/ui/dialog.py:L124-L130`
and `L389-L427`, and `tests/test_dialog.py:L284-L313` and `L528-L544`.

### Why Global rows can appear in a selection

The tree starts with All, followed by Global and Gameplay when present, then
the remaining contexts alphabetically. Mods appear under each context by
owner. Selecting a non-Global context or one of its mods also shows all visible
Global bindings, so both sides of a cross-context collision are visible.
Selecting only a Global mod shows just that mod. The footer indicates when
Global rows were added (`keybind_manager/view.py:L76-L101` and `L211-L266`,
`tests/test_dialog.py:L366-L389`).

### What changes the counts

The sidebar is built from the **full scan** so hidden contexts remain reachable.
Its conflict badges count **bindings** with a Conflict mark in the visible scan.
The summary reports both conflict groups and affected bindings. Two mods using
the same chord in Gameplay can produce one group and two affected bindings.
A Global collision can mark rows under both Global and Gameplay
(`keybind_manager/view.py:L76-L101`, `keybind_manager/scanner.py:L196-L215`,
`tests/test_view_tree.py:L69-L119`).

Hiding a context drops its selection and removes its bindings before conflicts
are recalculated. Selecting a mod or typing a filter changes the table and
footer while leaving those conflict results and summary counts intact.
The [viewer shortcut check](in-game-keybind-viewer.md) still considers hidden
contexts (`keybind_manager/view.py:L197-L209` and `L267-L279`,
`keybind_manager/ui/dialog.py:L494-L503`, `L606-L628` and `L672-L684`).

## State across scans

Whole-context selections survive by context name and include newly scanned
mods. Individual selections survive by context and mod. Missing or hidden
selections drop out. If none remain, the table returns to All
(`keybind_manager/view.py:L103-L123` and `L197-L221`,
`keybind_manager/ui/sidebar.py:L174-L190`).

MO2 stores the sorted hidden contexts as newline-separated names under
`hidden_contexts` as soon as visibility changes. This keeps the launch export
current while the dialog is open. Tree selection, width and collapsed state
last for the dialog session. The splitter starts at 190 px, accepts 140–400 px
and resets on double-click (#20, `keybind_manager/view.py:L36-L44`,
`keybind_manager/ui/dialog.py:L389-L427`, `L606-L610` and `L867-L898`,
`tests/test_dialog.py:L102-L124`).

[Architecture](README.md) · [Tree tests](../../tests/test_view_tree.py) · [Layout tests](../../tests/test_view_sidebar_layout.py)
