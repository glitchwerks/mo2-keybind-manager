# Key filtering

Design for issue #23, a query language for the filter box plus a Keys popup that filters by bare key and modifier. Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only filtering by key.

## Revision

This doc first specified a bare-key Key header list and a Modifiers menu, and said the Mod, Action and Context header filters were not changing. After the first implementation the scope changed, decided with the user:

- The table header filters are removed entirely (Key, Mod, Action, Context, Source and Set in). They were hard to use with many values, and the Key column's combined values were the original complaint. Mod and action filtering stays reachable through `mod:` and `action:` in the text box, and context filtering through the sidebar. This reverses the earlier "Header filters for Mod, Action and Context are unchanged" decision.
- The Key header list and the Modifiers menu are replaced by one **Keys** popup in the controls row.
- The device selector and Conflicts only are unchanged.

## Intent

Filtering by key is awkward in two places.

- **The key column's filter values are too long.** The header list was built from `view.column_values(binds, "key")`, which counted `view.cell_text(b, "key")`, that is `view.key_text`: the modifiers and the key joined with " + ". So `D`, `Shift + D` and `Ctrl + Shift + D` were three entries, and the list grew with every chord in the profile. The first implementation fixed this by listing bare keys; the revision moves that list into the Keys popup and drops the header filters.
- **The text box cannot target the Key column.** Before the first implementation, `Filter.accepts` in `keybind_manager/view.py` required every whitespace-split word to be a substring of `search_text`, which is key text, mod and action joined and casefolded. Typing `d` matched every action containing "d" ("Add") and every mod name containing "d". There was no way to say "the key is D".

## Decisions

These are decided by the user. The builder does not revisit them.

### Text-box fields

- `key:d` matches the bare key exactly, with any modifiers. It also takes `f5` and `mouse4`. The comparison is against the key label from `view.key_parts` (the second item), not the whole `key_text`.
- Both sides are normalized by casefolding and removing all whitespace before the exact comparison. `keycodes.label(259)` is `Mouse 4`, so `key:mouse4`, `key:"mouse 4"` and `key:Mouse4` all match it. `key:d` still matches only `D`, never `Dpad` or `Down`.
- `modifier:shift` matches binds whose chord includes Shift; other modifiers are allowed. `modifier:none` matches binds with no modifier. Other values: `ctrl`, `alt`.
- `mod:` and `action:` are substring matches on those columns (`b.mod`, `b.action`), case-insensitive. `mod:` is the mod name, which is why modifier keys use `modifier:`.
- Plain words keep today's behavior: each word is a substring of `search_text` (key, mod and action).
- Values with spaces use double quotes: `action:"open map"`. Quoting is supported.
- Field names and values are case-insensitive.

### Boolean operators

- AND (a space, or the word `AND`), `OR`, `NOT` or a `-` prefix on a single term, and parentheses.
- Precedence is NOT, then AND, then OR. So `key:d OR key:f modifier:shift` means `key:d OR (key:f AND modifier:shift)`.
- Operators are capitals only. Lowercase `and`, `or` and `not` stay plain search words, so searching an action called "Not Now" still works.
- Repeating a field requires both: `modifier:shift modifier:ctrl` means Shift and Ctrl. Any-of is explicit: `modifier:shift OR modifier:ctrl`.

### Bad syntax

Bad syntax never raises. Unbalanced parenthesis, a trailing `OR` and an unknown field all take the same path: the filter box gets a red outline and a tooltip saying what could not be read, and the table keeps the last valid filter. Clearing or fixing the text removes the outline.

### Keys popup

A **Keys** button in the controls row opens one popup with two checkbox lists side by side.

- **Keys** on the left: bare key labels with counts, for example `D 14`, `F5 3`, `Mouse 4 1`. Labels come from `view.key_parts(b)[1]`, not `key_text`. Binds with no chord land under the labels `key_parts` already returns (`?` for an unpaired modifier, an em dash for no key), so those appear as entries too.
- **Modifiers** on the right: Shift, Ctrl, Alt and None, with counts.
- Each list has its own search box that narrows the visible entries as you type. Checked entries stay checked while the search hides them.
- The popup stays open while the user clicks checkboxes. Changes apply to the table as they are made.
- A **Clear** action empties both lists.

Semantics:

- A checked box means show those binds. Nothing checked in a list means no filter from that list. This is the reverse of the removed header lists, where everything started checked.
- Checked keys are an OR: a bind passes when its bare key is any checked key, whatever its modifiers.
- Checked modifiers require all of them (a chord with Shift and Ctrl). None stands alone: checking it clears the other modifiers, and checking another clears None.
- The Keys list, the Modifiers list and the text box are ANDed together, with the device selector and Conflicts only. The text box and the popup stay separate filters with no syncing, because a popup cannot display an arbitrary expression.
- The count on each entry is how many binds match given the other active filters: the text box, device, Conflicts only, sidebar selection, and the other list. The entry's own list is excluded, so checking D does not zero every other key.
- The button label is a compact summary, for example `Keys: D, F5 + Shift`, or `Keys` when both lists are empty. A non-empty selection gives the button an active-state style.
- Checked keys and modifiers persist across sessions in the settings store (`key_filter` and `modifiers`) and are restored on start. An entry that no longer exists after a rescan stays checked, so it keeps filtering (hidden rather than shown, as before), and it is listed with count 0.

## Goals

- Filtering to one key takes one popup click or `key:d`.
- A boolean expression covers "D or F, but only with Shift" without a new control.
- A mistyped query tells the user why nothing changed.
- With many keys in the profile, the popup's search box finds one without scrolling.

## Non-goals

- No change to the conflict engine, parsers or detail pane.
- No saving of text queries between sessions. Only the popup's checked keys and modifiers persist.
- No two-way sync between the text box and the popup.
- No regex or wildcard values.
- No per-column header filters, and no replacement for them beyond `mod:` and `action:` in the text box and the sidebar.

## Design

### Where the logic lives

`view.py` is Qt-free and `ui/` only wires and paints (see `CLAUDE.md`). The query parser and evaluator are in `keybind_manager/query.py`, which is Qt-free. The parser takes the text and returns a `Query` carrying either an expression or a `ParseError` with a message and a position. `Filter.accepts` evaluates the parsed query against a bind.

`Filter` is a frozen dataclass. In this revision it loses `excluded` and gains `keys: frozenset[str]` of bare key labels, alongside the existing `modifiers`. `accepts` passes a bind when:

- `keys` is empty or the bind's bare label (`key_parts(b)[1]`) is in `keys`;
- `modifiers` is empty, or is `{"none"}` and the bind has no modifier, or is a subset of the bind's `modifier_names(b)`;
- the parsed text matches, and device and Conflicts only pass as before.

Parsing runs on the debounced text change (`_filter_timer`, started from `filter_box.textChanged` in `dialog.py`), not per row. `Filter.parsed` is derived once in `__post_init__` and `Filter.error` exposes the parse error. The popup's counts must use the last valid filter, so a half-typed query does not blank the lists.

### Evaluation

- `key:` compares the bare key label (`key_parts(b)[1]`) to the value for equality after normalizing both sides: casefold, then remove all whitespace. The label is not stored normalized; the popup shows it as-is (`Mouse 4`). `Filter.keys` is different: it holds labels exactly as `key_parts` returns them, because the popup lists those labels.
- `modifier:` tests the modifier labels from `key_parts(b)[0]`; `none` means that list is empty.
- `mod:` and `action:` test substring on `b.mod` and `b.action`.
- A plain word tests substring on `search_text(b)`.
- Quoted values are one token.

### Counts

A pure helper in `view.py` returns, for each list, the entries and their counts over the binds that pass every other active filter. `column_values(binds, "key")` already counts bare labels and can back the Keys list; the Modifiers counts are the same idea over `modifier_names`. Checked entries missing from the result are appended with count 0. The builder decides whether `column_values` stays general or narrows to keys, since the other columns lose their only caller.

### Dialog wiring

The dialog reads the box text, shows or clears the outline and tooltip, reads the popup's checked sets, and builds the `Filter` in `current_filter`. The popup is a new widget in `ui/widgets.py`, shown from the Keys button in the controls row (built in `_build_header` in `dialog.py`, where `_build_modifiers_button` is now). The outline and the button's active-state style go in `ui/theme.py` with the other dialog-scoped QSS.

`_restore` and `_save` read and write `key_filter` and `modifiers` in the store, alongside `device` and `group_by`. `jump_to` clears the popup selection together with the text box and the other filters, then selects All in the sidebar.

## Removal

The header filters were session-only and are removed whole. Found by `git grep -nE "FilterHeader|ColumnFilterMenu|excluded|column_filter_menu|set_column_filter|_excluded"` in `keybind_manager/` and `tests/` at HEAD of the `key-filter` branch (the scanner.py and theme.py hits for "excluded" are unrelated comments; leave them).

Code:

- `keybind_manager/ui/widgets.py`: `FilterHeader` and `ColumnFilterMenu`.
- `keybind_manager/ui/dialog.py`: the imports of both classes; `self._excluded`; the `FilterHeader(...)` construction and its `filter_clicked` connection in the tree setup (a plain `QHeaderView` keeps sorting through `sectionClicked`, so keep that wiring); `open_column_filter`, `column_filter_menu`, `set_column_filter` and `clear_column_filters`, plus the `clear_column_filters()` call in `jump_to`; the `not self._excluded` clause in `_refresh`'s empty-table branch; and `_build_modifiers_button`, `modifiers`, `set_modifiers` and `_modifiers_changed`, which the Keys popup replaces.
- `keybind_manager/view.py`: `Filter.excluded` and its loop in `accepts`.
- `keybind_manager/ui/paint.py`: the `funnel` and `funnel_on` icons, once nothing else draws them.
- `CLAUDE.md` mentions `FilterHeader` and `ColumnFilterMenu` and "header-column exclusions" in its project structure. It is a harness file, so the router updates it in the implementing PR.

Tests:

- `tests/test_view.py`: `test_header_filter_hides_excluded_cell_texts`. `test_column_values_count_cells_as_shown` goes or is adapted if `column_values` narrows to keys.
- `tests/test_view_key_filter.py`: the `TestExcludedBareKeys` class; `TestBareKeyList.test_other_columns_are_unchanged` if `column_values` narrows; `test_text_and_key_header_list` and `test_all_three_with_device_and_header_filters` in `TestPiecesAreAnded`, rewritten around `keys` rather than deleted; and the modifier tests in `TestModifiersMenuInFilter` stay.
- `tests/test_dialog.py`: `test_header_filter_lists_follow_the_sidebar_selection`, `test_header_filter_hides_values_and_marks_the_column`, `test_excluding_everything_keeps_the_header_to_undo_it`, `test_jump_clears_header_filters` (rewrite to assert the popup selection clears), and in `TestKeyFilterDialog`, `test_the_header_lists_keep_using_the_last_valid_filter`, `test_the_key_list_has_bare_keys_with_counts_only` and `test_excluding_a_bare_key_hides_its_modifier_variants` (rewrite against the popup), and `test_the_modifiers_menu_offers_the_four_choices_as_checkable_actions` and `test_checking_a_menu_entry_filters_the_table` (rewrite against the popup's Modifiers list).

## Left to the builder

- Exact wording of the outline tooltip and the parse error messages.
- The popup's widget structure (a `QWidgetAction` in a `QMenu`, a `Qt.Popup` frame, or similar), as long as it stays open while checkboxes are clicked.
- Exact summary format on the button when many keys are checked (for example truncating with a count).
- Whether `column_values` stays general.

## Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt. The parser, the evaluator and the counts helper must not.
- Add an `[Unreleased]` entry to the CHANGELOG in the implementing PR, covering the removal of the header filters as well as the new popup.
- Update the filter-box placeholder text and the README if it describes filtering or the header filters.

## Test plan

In `tests/test_view.py` and `tests/test_view_key_filter.py` (or `tests/test_query.py` for the parser), stdlib `unittest` style:

- Parser: precedence of NOT, AND and OR; parentheses; `NOT` and `-`; implicit AND; capitals-only operators (lowercase `or` is a word); quoted values; bad syntax messages and positions (unbalanced parenthesis, trailing `OR`, unknown field).
- `Filter` with `key:`, `modifier:`, `mod:` and `action:`, including `modifier:none`, repeated `modifier:` as all-of, and `key:d` not matching an action containing "d".
- `key:` normalization: `key:mouse4`, `key:"mouse 4"` and `key:Mouse4` each match a bind on `Mouse 4`; `key:d` matches `D` but not `Dpad` or `Down`.
- `Filter.keys` is an OR: checking `D` and `F5` passes binds on either key, whatever their modifiers; empty `keys` filters nothing; the `?` and em dash labels can be checked.
- `Filter.modifiers` requires all checked modifiers; `none` stands alone.
- `keys`, `modifiers` and text are ANDed, along with device and Conflicts only.
- Counts: each list's counts reflect the other active filters and exclude its own list; a checked entry missing after a rescan is listed with count 0 and still filters.
- Last valid filter kept on a parse error.
- No `excluded` field on `Filter` and no `column_values` caller outside the Keys list.
- Existing filter tests migrate: `Filter(text=...)` callers with plain words keep working unchanged.

In `tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`):

- The red outline and tooltip appear on bad syntax and clear when fixed; the table does not change meanwhile.
- The Keys popup lists bare keys with counts and the four modifiers.
- Checking keys and modifiers in the popup changes the table rows, and the popup stays open after a click.
- Typing in a list's search box narrows the visible entries without unchecking any, including hidden checked ones.
- In the popup, None stands alone: checking it clears the other modifiers and checking another clears None.
- Clear empties both lists and restores the rows.
- The button label summarizes the selection (`Keys: D, F5 + Shift`) and reads `Keys` when empty.
- Persistence round trip: with the `MemoryStore` in the test file, close a dialog with keys and modifiers checked, open a new one on the same store, and see the same checks and rows.
- The table header has no filter UI: the tree header is not a `FilterHeader`, the names `FilterHeader`, `ColumnFilterMenu`, `column_filter_menu` and `set_column_filter` no longer exist, and clicking a header section still sorts.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/view.py`: `Filter`, `Filter.accepts`, `key_parts`, `key_text`, `cell_text`, `search_text`, `column_values`, `modifier_names`.
- `keybind_manager/query.py`: the parser and evaluator.
- `keybind_manager/ui/widgets.py`: `FilterHeader`, `ColumnFilterMenu` (both to be removed).
- `keybind_manager/ui/dialog.py`: `filter_box`, `_filter_timer`, `current_filter`, `column_filter_menu`, `set_column_filter`, `_build_modifiers_button`, `_restore`, `_save`, `jump_to`, the controls row (built in `_build_header`).
- `keybind_manager/ui/paint.py`: the `funnel` icons.
- `CLAUDE.md` for the Qt-free boundary and the test command.
