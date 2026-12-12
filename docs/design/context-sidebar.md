# Context sidebar

Design for issue #17, "Replace Contexts button and tab strip with a left-side context/mod tree". Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only the context navigation.

## Intent

The dialog lets the user narrow the table by context (Gameplay, Global, menus, and so on) in two places today, and both have problems:

- The "Contexts: all" button in the filter row (`_build_controls` in `keybind_manager/ui/dialog.py`) opens a menu of checkboxes. The filter row is already crowded, and the menu hides the state it controls: the user sees only "N hidden" until the menu is opened.
- The `contextTabs` `QTabBar` above the table (`_build_body`, `_fill_tabs`) shows one tab per shown context. It scales poorly: with many contexts it overflows into scroll buttons, and each tab carries a bind count and a conflict icon in a very small space.
- Neither control says which mod a conflict comes from. A tab shows that a context has conflicts, not where.

The change replaces both with a left-side tree beside the table: an "All" row, then one row per context, each expandable to the mods that bind keys in it. The detail pane on the right stays.

## Decisions

These are decided by the user. The builder does not revisit them.

- Remove the "Contexts: all" button and its menu from the filter row, and remove the top context tab strip.
- Add a sidebar tree to the left of the table. The detail pane on the right stays.
- Tree shape: an "All" row, then one row per context. Each context row is expandable (collapse arrow) to the mods that bind keys in that context. A mod under a context is the declaring mod of its binds, `Keybind.mod`.
- Selecting a context row selects all of its mods, so the table shows every bind in that context, including mods added by a later scan.
- Selection:
  - Plain click replaces the selection.
  - Ctrl/cmd-click adds or removes a mod, or a whole context. If every mod of the context is already selected, ctrl/cmd-click on the context removes them.
  - Shift-click selects the range between the anchor and the clicked mod in tree order. Contents of collapsed groups are not visible, so they are skipped.
  - Clicking "All" clears the selection. An empty selection means show everything.
- Partial state: a context with only some mods selected shows a dimmer selection bar and a count such as `1/2`. A fully selected context shows the normal selected style.
- Eye icon: each context row (not mod rows) has an eye icon that toggles hiding the context and its mods. Hidden shows an eye-off icon, a dimmed row and a strikethrough label.
- Hidden contexts stay out of the table, the header pill counts, and the conflict check, exactly as today, by going through `view.visible()`. The hidden set is still persisted under the existing `hidden_contexts` setting.
- Hidden context rows are not selectable. Hiding a context drops its mods from the current selection.
- Badges: context and mod rows show an orange conflict badge with the conflict count. A mod with no conflicts shows a plain bind count. Hidden contexts show no badge.
- Footer: shows the selection summary, for example "Showing 7 · Gameplay (all mods) · RaceMenu: SKSE", and "N contexts hidden".
- Header pills (binds, conflicts, sources) recount over the visible, non-hidden contexts. "Conflicts only" and the other controls are unchanged.
- Visual: matches the dark/gold theme in `keybind_manager/ui/theme.py`. The sidebar is about 190px wide with the `panel` background, the selection bar uses `gold`, and the conflict badge uses the ember palette (`ember`, `ember_bg`). The eye icons are Tabler-style, drawn through `make_icon` in `keybind_manager/ui/paint.py`; add `eye` and `eye_off` there.

## Goals

- One place shows which contexts exist, which are hidden, which are selected, and where the conflicts are.
- Narrowing to a single mod inside a context takes one click.
- State is visible without opening a menu.
- No behavior change in what counts as hidden: the pills, table and conflict marks match today for the same hidden set.

## Non-goals

- No change to parsers, the conflict engine (`keybind_manager/conflicts.py`) or the detail pane.
- No new grouping field in `keybind_manager/rules/contexts.json`. Category grouping ("In the world", "Menus") was considered and deferred.
- No multi-level resizing of the sidebar beyond a fixed or splitter width chosen by the builder.

## Approaches considered

- **A. Flat list of contexts with eye icons.** Replaces the tab strip with a vertical list. It fixes the overflow and the hidden state, but it does not show which mod causes a conflict, so the user still has to scan the table to find the owner. Not chosen.
- **B. Category-grouped tree.** Contexts grouped under headings such as "In the world" and "Menus". It needs a grouping field in `rules/contexts.json` and an entry for every context, which is new data to write and keep current. Deferred; the tree in C can take a grouping level later without changing selection logic.
- **C. Context, then mod tree.** Chosen. It shows where a conflict lives (the badge on a mod row), and selecting a context is the same as selecting everything under it, so one selection model covers both levels. It needs no new data: contexts come from `view.contexts()` and mods from `Keybind.mod`.

## Design

### Where the logic lives

`view.py` is Qt-free and `ui/` only paints (see the structure notes in `CLAUDE.md`). All tree, selection and visibility logic goes in `keybind_manager/view.py` so `tests/test_view.py` covers it without Qt. `ui/` reads the results and draws them.

### Data the tree needs

Built from the full scan (`self._full`), not the visible one, so hidden contexts still appear as dimmed rows that can be un-hidden:

- Context rows, in the order `view.contexts()` returns today: Gameplay, Global, then by name, with a bind count.
- Under each context, the distinct `Keybind.mod` values, sorted by name, with a bind count and a conflict count per mod.
- Per context, a conflict count, computed on the visible result so hidden contexts show no badge.

The builder adds a function in `view.py` returning this structure (a frozen data class per row is in keeping with `model.py`). `tab_conflicts()` counts a tab's Global binds too; the builder decides whether the new per-context count keeps that rule or counts only the context's own binds, and records the choice in the code comment.

### Selection model

The selection is a set of (context, mod) pairs, kept in `view.py` and independent of any widget:

- Empty set means All.
- A context row is selected when every one of its mods is in the set, partial when some are, unselected otherwise. The partial state provides the `1/2` count.
- Select a context stores all its current mods. Because the table filter treats "all mods of this context" as the context, a mod added later by a rescan must show without the user reselecting. The recommended representation is to store a context as selected-whole (a context name) separate from individual mods, and expand it at filter time.
- Click, ctrl/cmd-click and shift-click are pure functions over (selection, anchor, clicked row, visible row order) so the range rule is testable. Visible row order excludes collapsed children and hidden contexts.
- Hiding a context removes its entries from the selection. Hidden rows reject selection.

### Table filter

Replace `in_tab(b, tab)` with a selection test applied before `Filter.accepts`. Today `in_tab` returns a context's binds plus the Global ones, because Global binds are active in every context. The recommendation is to keep that rule for selections that name a non-Global context, so the table still shows the Global binds that interact with it, and to label it in the footer summary. The user's decision says the table shows "every bind in that context"; it does not say whether Global binds also appear. If this is unwanted, the change is confined to the one function. Flag it in the PR so the user can confirm.

`column_filter_menu` in `dialog.py` calls `view.in_tab` to build the header filter lists; it must use the same selection test so the lists match the table.

### Hiding and the existing `visible()`

`view.visible(result, hidden)` stays as is. The dialog keeps `self._hidden` and calls it in `_apply_contexts`. The eye icon calls what `_context_toggled` and `set_hidden` do today, minus the checkbox widgets: `context_boxes` goes away, and the "Contexts: N hidden" button text becomes the footer's "N contexts hidden". `set_hidden` keeps its public name because tests use it; keep the signature.

### Persistence

- `hidden_contexts` is kept exactly as written today (newline-joined, sorted).
- `context_tab` is no longer meaningful. Stop writing it. Reading an old value is harmless and can be ignored.
- Recommendation: do not persist the selection. After a rescan, reset the selection to All. Persisting the hidden set only keeps the settings schema small, and a restored selection of mods that no longer exist would need pruning rules. The builder may choose differently.

### Footer

`view.footer_text()` currently returns the "may be incomplete" line. The selection summary and the hidden count are additional content: the builder decides whether to add a second label or extend the line, and puts the text builder in `view.py` with tests. Summary shape: "Showing N · <selection description>", where a whole context reads "Gameplay (all mods)" and individual mods read "RaceMenu: SKSE" (mod name, then the context). Join items with " · ". A long selection should truncate with a count rather than wrap.

### Header pills

`_apply_contexts` already computes the pills from `view.visible(self._full, self._hidden)`. Pills do not depend on the selection, so they keep counting the whole visible scan. No change beyond removing the tab refresh.

## Left to the builder

- Widget: `QTreeView` with a model, or `QTreeWidget`. The recommendation is `QTreeView` with a small model and one painting delegate, matching how `bind_model.py` works for the table, because the eye icon, badge and partial bar all need custom paint.
- Fixed width or a `QSplitter`. About 190px is the target either way.
- Keyboard navigation: arrow keys, space to toggle, enter to select. Match platform tree conventions.
- Whether the eye icon is also reachable by keyboard (for example `H` on a focused context row).
- The exact order of mods under a context (name, or conflict count first).
- Selection persistence across rescans, per the recommendation above.

## Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt. The new logic in `view.py` must not.
- `keybind_manager/ui/theme.py` holds the palette and the dialog-scoped QSS; new styling goes there, not in widget code.
- New icons `eye` and `eye_off` go through `paint_icon` / `make_icon` in `keybind_manager/ui/paint.py`.
- Remove the `QTabBar` only. `self.stack` (a `QStackedWidget`) still switches between the table and the message label, so keep it.
- Bumping `VERSION` and the CHANGELOG follow the normal release steps in `CLAUDE.md`; add an `[Unreleased]` entry in the implementing PR.

## Test plan

New `view.py` logic gets tests in `tests/test_view.py` in the existing stdlib `unittest` style:

- Tree build: contexts ordered Gameplay, Global, then by name; mods under each from `Keybind.mod`; counts per row.
- Conflict badge counts per context and per mod; none for a hidden context.
- Selection: plain click replaces; ctrl-click adds and removes a mod; ctrl-click on a context removes all its mods when all are selected; shift-click range in tree order skipping collapsed groups; "All" clears; hidden rows reject selection; hiding a context drops its entries.
- Partial state and the `n/m` count; a mod added later appears under a whole-selected context.
- Table filter by selection, including the Global rule decided above.
- Footer summary text for All, one context, mixed mods, and the hidden count.

`tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`) has about a dozen references to the tab and menu API (`select_tab`, `current_tab`, `tabs`, `context_boxes`, `set_hidden`). Rewrite those to drive the sidebar: select a row, hide through the eye, and assert the table rows, the pills and the footer. Check that the old Contexts button and `contextTabs` no longer exist.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/ui/dialog.py`: `_build_controls`, `_build_body`, `_fill_context_menu`, `_fill_tabs`, `_apply_contexts`, `set_hidden`, `column_filter_menu`, `_restore` / `_save`.
- `keybind_manager/view.py`: `ALL_CONTEXTS`, `contexts()`, `in_tab()`, `tab_conflicts()`, `visible()`, `Filter`, `footer_text()`.
- `keybind_manager/ui/paint.py` (`make_icon`), `keybind_manager/ui/theme.py` (`PALETTE`), `keybind_manager/ui/widgets.py`.
- `CLAUDE.md` for the Qt-free boundary and the test commands.
