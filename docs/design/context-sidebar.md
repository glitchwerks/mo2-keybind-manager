# Context sidebar

Design for issue #17, "Replace Contexts button and tab strip with a left-side context/mod tree". Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only the context navigation.

## Intent

The dialog lets the user narrow the table by context (Gameplay, Global, menus, and so on) in two places today, and both have problems:

- The "Contexts: all" button in the filter row (`_build_controls` in `keybind_manager/ui/dialog.py`) opens a menu of checkboxes. The filter row is already crowded, and the menu hides the state it controls: the user sees only "N hidden" until the menu is opened.
- The `contextTabs` `QTabBar` above the table (`_build_body`, `_fill_tabs`) shows one tab per shown context. It scales poorly: with many contexts it overflows into scroll buttons, and each tab carries a bind count and a conflict icon in a very small space.
- Neither control says which mod a conflict comes from. A tab shows that a context has conflicts, not where.

The change replaces both with a left-side tree beside the table: an "All" row, a pinned "Global" row, then one row per other context, each expandable to the mods that bind keys in it. The detail pane on the right stays.

## Decisions

These are decided by the user. The builder does not revisit them.

- Remove the "Contexts: all" button and its menu from the filter row, and remove the top context tab strip.
- Add a sidebar tree to the left of the table. The detail pane on the right stays.
- Tree shape: an "All" row, then the pinned "Global" row, then one row per other context. Each context row, Global included, is expandable (collapse arrow) to the mods that bind keys in that context. A mod under a context is the declaring mod of its binds, `Keybind.mod`.
- Global is pinned directly below "All" and above the other contexts. It is a context row like the others: expandable to the mods that declare Global binds (ENB, ReShade and so on), selectable, and it carries its own eye icon. Among the regular contexts below it, Gameplay stays first, then the rest by name.
- Global binds are shown alongside, matching today's `view.in_tab()` rule. While Global's eye is on, selecting any context, or a set of its mods, shows that selection's own binds plus the Global binds. Selecting the Global row itself, or some of its mods, shows only those Global binds. "All" shows everything. This keeps a Global key that collides with a context's key visible next to the bind it collides with.
- Selecting a context row selects all of its mods, so the table shows every bind in that context, including mods added by a later scan.
- Right-click the sidebar for **Expand All** or **Collapse All** (#51). Both include Global and hidden contexts, preserve filters and selections, and keep the expansion state through rescans in the same session.
- Selection:
  - Plain click replaces the selection.
  - Ctrl/cmd-click adds or removes a mod, or a whole context. If every mod of the context is already selected, ctrl/cmd-click on the context removes them.
  - Shift-click selects the range between the anchor and the clicked mod in tree order. Contents of collapsed groups are not visible, so they are skipped.
  - Clicking "All" clears the selection. An empty selection means show everything.
- Partial state: a context with only some mods selected shows a dimmer selection bar and a count such as `1/2`. A fully selected context shows the normal selected style.
- Eye icon: each context row (not mod rows) has an eye icon that toggles hiding the context and its mods. Hidden shows an eye-off icon, a dimmed row and a strikethrough label.
- Keyboard: the eye toggle must be operable from the keyboard for both shown and hidden contexts, Global included. A hidden context row is not selectable, but it must still be focusable so it can be un-hidden without the mouse. The specific key is left to the builder.
- Hidden contexts stay out of the table, the header pill counts, and the conflict check, exactly as today, by going through `view.visible()`. The hidden set is still persisted under the existing `hidden_contexts` setting.
- Global's eye follows the same rule. With Global's eye off, Global binds disappear everywhere: the table, the header pill counts, and the conflict check (the engine then matches nothing against Global, as `view.visible()` already does for hidden contexts; see the note near line 57 of `view.py`). The hidden state persists in `hidden_contexts` under the name "Global" (`model.GLOBAL`).
- Hidden context rows, Global included, are not selectable. Hiding a context drops its mods from the current selection. A hidden Global row is dimmed with an eye-off icon.
- Badges: context and mod rows show an orange conflict badge with the conflict count. A mod with no conflicts shows a plain bind count. Hidden contexts show no badge.
- Badge counting: a context's badge counts conflicts involving its own binds, including conflicts against Global binds, consistent with `tab_conflicts()` counting Global binds in a tab today. The Global row's badge counts conflicts involving Global binds. A Global-versus-context collision is therefore counted on both rows.
- Footer: shows the selection summary, for example "Showing 7 · Gameplay (all mods) · RaceMenu: SKSE", and "N contexts hidden".
- Header pills (binds, conflicts, sources) recount over the visible, non-hidden contexts. "Conflicts only" and the other controls are unchanged.
- Visual: matches the dark/gold theme in `keybind_manager/ui/theme.py`. The sidebar is 190px wide by default (resizable, see Left to the builder) with the `panel` background, the selection bar uses `gold`, and the conflict badge uses the ember palette (`ember`, `ember_bg`). The eye icons are Tabler-style, drawn through `make_icon` in `keybind_manager/ui/paint.py`; add `eye` and `eye_off` there.

## Goals

- One place shows which contexts exist, which are hidden, which are selected, and where the conflicts are.
- Narrowing to a single mod inside a context takes one click.
- State is visible without opening a menu.
- No behavior change in what counts as hidden: the pills, table and conflict marks match today for the same hidden set.

## Non-goals

- No change to parsers, the conflict engine (`keybind_manager/conflicts.py`) or the detail pane.
- No new grouping field in `keybind_manager/rules/contexts.json`. Category grouping ("In the world", "Menus") was considered and deferred.
- The sidebar is resizable and collapsible (#20) but its width and collapsed state are not saved between sessions.

## Approaches considered

- **A. Flat list of contexts with eye icons.** Replaces the tab strip with a vertical list. It fixes the overflow and the hidden state, but it does not show which mod causes a conflict, so the user still has to scan the table to find the owner. Not chosen.
- **B. Category-grouped tree.** Contexts grouped under headings such as "In the world" and "Menus". It needs a grouping field in `rules/contexts.json` and an entry for every context, which is new data to write and keep current. Deferred; the tree in C can take a grouping level later without changing selection logic.
- **C. Context, then mod tree.** Chosen. It shows where a conflict lives (the badge on a mod row), and selecting a context is the same as selecting everything under it, so one selection model covers both levels. It needs no new data: contexts come from `view.contexts()` and mods from `Keybind.mod`. Global, which is active in every context, gets its own pinned row rather than sorting among the ordinary contexts.

## Design

### Where the logic lives

`view.py` is Qt-free and `ui/` only paints (see the structure notes in `CLAUDE.md`). All tree, selection and visibility logic goes in `keybind_manager/view.py` so `tests/test_view.py` covers it without Qt. `ui/` reads the results and draws them.

### Data the tree needs

Built from the full scan (`self._full`), not the visible one, so hidden contexts still appear as dimmed rows that can be un-hidden:

- Row order: "All", then Global pinned directly below it, then the other contexts with Gameplay first and the rest by name, each with a bind count. `view.contexts()` today sorts Gameplay, Global, then by name; the tree build pins Global above the others instead, so Global no longer sorts second in the plain list.
- Under each context, the distinct `Keybind.mod` values, sorted by name, with a bind count and a conflict count per mod.
- Per context, a conflict count, computed on the visible result so hidden contexts show no badge. A context's count includes conflicts against Global binds; the Global row's count covers conflicts involving Global binds.

The builder adds a function in `view.py` returning this structure (a frozen data class per row is in keeping with `model.py`).

### Selection model

The selection is a set of (context, mod) pairs, kept in `view.py` and independent of any widget:

- Empty set means All.
- A context row is selected when every one of its mods is in the set, partial when some are, unselected otherwise. The partial state provides the `1/2` count.
- Select a context stores all its current mods. Because the table filter treats "all mods of this context" as the context, a mod added later by a rescan must show without the user reselecting. The recommended representation is to store a context as selected-whole (a context name) separate from individual mods, and expand it at filter time.
- Click, ctrl/cmd-click and shift-click are pure functions over (selection, anchor, clicked row, visible row order) so the range rule is testable. Visible row order excludes collapsed children and hidden contexts.
- Hiding a context removes its entries from the selection. Hidden rows reject selection.

### Table filter

Replace `in_tab(b, tab)` with a selection test applied before `Filter.accepts`. The rule:

- Empty selection (All): every visible bind.
- Otherwise a bind passes when it is an own bind of a selected mod (its context and `Keybind.mod` match a selected pair, or its context is selected whole).
- Plus, when Global is shown (not hidden) and the selection is not itself only Global mods, every Global bind passes too. When the selection is only Global mods or the Global row, only the selected Global binds pass.

This is today's `in_tab` behaviour (a context's binds plus the Global ones) carried over to the selection model. The footer summary labels the added Global binds so the extra rows are explained.

`column_filter_menu` in `dialog.py` calls `view.in_tab` to build the header filter lists; it must use the same selection test so the lists match the table.

### Hiding and the existing `visible()`

`view.visible(result, hidden)` stays as is. The dialog keeps `self._hidden` and calls it in `_apply_contexts`. The eye icon calls what `_context_toggled` and `set_hidden` do today, minus the checkbox widgets: `context_boxes` goes away, and the "Contexts: N hidden" button text becomes the footer's "N contexts hidden". `set_hidden` keeps its public name because tests use it; keep the signature.

### Persistence

- `hidden_contexts` is kept exactly as written today (newline-joined, sorted).
- `context_tab` is no longer meaningful. Stop writing it. Reading an old value is harmless and can be ignored.
- Selection is not written to settings; only the hidden set persists across sessions. The selection does survive a rescan within the session, by this rule:
  - A whole-context selection is kept by context name and expands against the new scan, so a mod the rescan adds to a selected context (say Gameplay) appears in the table without reselecting, and the context stays whole-selected.
  - An individually selected mod is kept by its (context, mod) key and pruned when that pair no longer exists in the new scan.
  - A whole-context selection whose context no longer exists is dropped.
  - If nothing remains selected after pruning, the selection falls back to All.

### Footer

`view.footer_text()` currently returns the "may be incomplete" line. The selection summary and the hidden count are additional content: the builder decides whether to add a second label or extend the line, and puts the text builder in `view.py` with tests. Summary shape: "Showing N · <selection description>", where a whole context reads "Gameplay (all mods)" and individual mods read "RaceMenu: SKSE" (mod name, then the context). Join items with " · ". A long selection should truncate with a count rather than wrap.

### Header pills

`_apply_contexts` already computes the pills from `view.visible(self._full, self._hidden)`. Pills do not depend on the selection, so they keep counting the whole visible scan. No change beyond removing the tab refresh.

## Left to the builder

- Widget: `QTreeView` with a model, or `QTreeWidget`. The recommendation is `QTreeView` with a small model and one painting delegate, matching how `bind_model.py` works for the table, because the eye icon, badge and partial bar all need custom paint.
- Width: a `QSplitter` between the sidebar and the table (#20), 140 to 400px, 190px by default, double-click the handle to reset. The sidebar can be hidden with a slim arrow handle (a textless tool button at the left edge of the body, outside the splitter, visible whether the sidebar is open or collapsed) or Ctrl+B, and returns at its last width. The arrow points left to hide and right to show, and the tooltip says "Hide contexts" or "Show contexts".
- Keyboard navigation: arrow keys, space to toggle, enter to select. Match platform tree conventions.
- The key that operates the eye toggle from the keyboard (for example `H` on a focused context row). That it is keyboard-operable is a requirement, not a choice; see Decisions.
- The exact order of mods under a context (name, or conflict count first).

## Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt. The new logic in `view.py` must not.
- `keybind_manager/ui/theme.py` holds the palette and the dialog-scoped QSS; new styling goes there, not in widget code.
- New icons `eye` and `eye_off` go through `paint_icon` / `make_icon` in `keybind_manager/ui/paint.py`.
- Remove the `QTabBar` only. `self.stack` (a `QStackedWidget`) still switches between the table and the message label, so keep it.
- Bumping `VERSION` and the CHANGELOG follow the normal release steps in `CLAUDE.md`; add an `[Unreleased]` entry in the implementing PR.

## Test plan

New `view.py` logic gets tests in `tests/test_view.py` in the existing stdlib `unittest` style:

- Tree build: Global pinned directly below "All", then Gameplay, then the other contexts by name; mods under each from `Keybind.mod`; counts per row.
- Conflict badge counts per context and per mod; none for a hidden context. A Global-versus-context collision counts on both the context row and the Global row.
- Selection: plain click replaces; ctrl-click adds and removes a mod; ctrl-click on a context removes all its mods when all are selected; shift-click range in tree order skipping collapsed groups; "All" clears; hidden rows reject selection; hiding a context drops its entries.
- Partial state and the `n/m` count; a mod added later appears under a whole-selected context.
- Rescan: with a context (say Gameplay) whole-selected, a rescan that adds a Gameplay mod shows the new mod's binds in the table and Gameplay stays whole-selected. An individually selected mod that no longer exists is pruned; a whole-context selection whose context is gone is dropped; when pruning leaves nothing selected, the selection falls back to All.
- Keyboard: the eye toggle works from the keyboard on a shown context and on a hidden context, Global included.
- Table filter by selection: selecting a context (or some of its mods) includes the Global binds; selecting only the Global row, or only Global mods, shows only those Global binds; "All" shows everything.
- Global eye off: Global binds are absent from the table, the header pill counts and the conflict check, and "Global" is persisted in `hidden_contexts`. A hidden Global row is not selectable, and hiding it drops its mods from the selection.
- Footer summary text for All, one context, mixed mods, and the hidden count.

`tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`) has about a dozen references to the tab and menu API (`select_tab`, `current_tab`, `tabs`, `context_boxes`, `set_hidden`). Rewrite those to drive the sidebar: select a row, hide through the eye, and assert the table rows, the pills and the footer. Check that the old Contexts button and `contextTabs` no longer exist.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/ui/dialog.py`: `_build_controls`, `_build_body`, `_fill_context_menu`, `_fill_tabs`, `_apply_contexts`, `set_hidden`, `column_filter_menu`, `_restore` / `_save`.
- `keybind_manager/view.py`: `ALL_CONTEXTS`, `contexts()`, `in_tab()`, `tab_conflicts()`, `visible()`, `Filter`, `footer_text()`.
- `keybind_manager/ui/paint.py` (`make_icon`), `keybind_manager/ui/theme.py` (`PALETTE`), `keybind_manager/ui/widgets.py`.
- `CLAUDE.md` for the Qt-free boundary and the test commands.
