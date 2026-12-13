# Key filtering

Design for issue #23, a query language for the filter box plus a Keys popup that filters by bare key and modifier. Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only filtering by key.

## Revision

This doc first specified a bare-key Key header list and a Modifiers menu, and said the Mod, Action and Context header filters were not changing. After the first implementation the scope changed, decided with the user:

- The table header filters are removed entirely (Key, Mod, Action, Context, Source and Set in). They were hard to use with many values, and the Key column's combined values were the original complaint. Mod and action filtering stays reachable through `mod:` and `action:` in the text box, and context filtering through the sidebar. This reverses the earlier "Header filters for Mod, Action and Context are unchanged" decision.
- The Key header list and the Modifiers menu are replaced by one **Keys** popup in the controls row.
- The device selector and Conflicts only are unchanged.

Three decisions followed the first build of the Keys popup, also made with the user:

- **Label cap.** The Keys button label names at most three selections and then `+N more`, and the button has a maximum width, so a long selection cannot squeeze the filter box. The full selection is in the tooltip.
- **Popup size cap.** The popup's lists shrink to fit the screen and never grow with the item count; long lists scroll.
- **Key groups.** The Keys list becomes a tree grouped by key type (Letters, Function, Mouse and so on). A group can be checked as a whole, and that selection is its own filter state, `Filter.key_groups`, separate from `keys`.

A fourth decision followed review of the built popup, also made with the user:

- **Modifier buttons.** The Modifiers list and its search box are replaced by one row of four checkable toggle buttons (Shift, Ctrl, Alt, None) under a full-width Keys column. Four fixed entries do not need a list or a search, and the single column is no wider than the two it replaces. The semantics are unchanged.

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

A **Keys** button in the controls row opens one popup: the Keys tree on top, full width, and a row of modifier buttons under it.

- **Keys** on the left: a tree of key groups (see [Key groups](#key-groups)). Each group row has a tri-state checkbox and the group's count; its children are bare key labels with counts, for example `D 14`, `F5 3`, `Mouse 4 1`. Labels come from `view.key_parts(b)[1]`, not `key_text`. Binds with no chord land under the labels `key_parts` already returns (`?` for an unpaired modifier, an em dash for no key), so those appear as entries too.
- **Modifiers** below it: a row of four checkable buttons under a `Modifiers` caption, in `MODIFIER_CHOICES` order (Shift, Ctrl, Alt, None), each reading `Name  count`. A checked button is filled gold, so it stands apart from the Keys button. A button stays enabled at count 0 and a checked one stays checked there. There is no modifier search box.
- The Keys tree has a search box that narrows the visible entries as you type: it expands the groups that contain matches and hides the rest. Checked entries stay checked, and groups keep their expansion state, while the search hides them.
- **Size cap.** The popup never grows with the number of entries. The Keys tree shrinks to fit the screen's available geometry, with a height between 120 px and 280 px and a width of at least 100 px on a narrow screen (340 px at most, so the popup is no wider than the old two columns). A longer list scrolls. The button row follows the tree's width. `KeysPopup.fit_to(available)` applies the limits, and `dialog._available_geometry()` supplies the available rectangle of the screen the dialog is on.
- The popup stays open while the user clicks checkboxes. Changes apply to the table as they are made.
- A **Clear** button, on the `Modifiers` caption line, empties the keys, groups and modifiers.

Semantics:

- A checked box means show those binds. Nothing checked in a list means no filter from that list. This is the reverse of the removed header lists, where everything started checked.
- Checked keys and checked groups are one OR: a bind passes the key part when its bare key is any checked key, or its group is any checked group, whatever its modifiers.
- Checked modifiers require all of them (a chord with Shift and Ctrl). None stands alone: checking it clears the other modifiers, and checking another clears None.
- The Keys tree, the modifier buttons and the text box are ANDed together, with the device selector and Conflicts only. The text box and the popup stay separate filters with no syncing, because a popup cannot display an arbitrary expression.
- The count on each entry is how many binds match given the other active filters: the text box, device, Conflicts only, sidebar selection, and the other control. The entry's own control is excluded, so checking D does not zero every other key. A group's count is the number of binds in the group that pass those same filters, and it is the sum of its children's counts.
- **Button label.** A compact summary, capped so it stays short. Selected groups are named first, then individual keys, and the label shows at most three of them (`KEYS_LABEL_MAX_KEYS = 3`) followed by `+N more` for the rest. Modifiers follow after ` + ` in `MODIFIER_CHOICES` order (Shift, Ctrl, Alt, None; at most four, so they are not capped). Examples: `Keys: D, F5, G +4 more + Shift, Ctrl`, and with groups, `Keys: Letters, Function, F5 +2 more`. The label is `Keys` when everything is empty. A non-empty selection gives the button an active-state style.
- **Button tooltip and width.** The tooltip lists the full selection, so nothing is lost to the cap. The button has a maximum width of at most 260 px, so even the capped label cannot squeeze the filter box.
- Checked keys, checked groups and modifiers persist across sessions in the settings store (`key_filter`, `key_groups` and `modifiers`) and are restored on start. A key entry that no longer exists after a rescan stays checked, so it keeps filtering (hidden rather than shown, as before), and it is listed with count 0.

#### Key groups

Groups classify a bind by its key **code**, never by its label. On Windows `keycodes.label` returns layout-dependent names for printable keys (`_windows_name`), so a label such as `Z` or `;` cannot reliably say which group a key belongs to. A gamepad `A` button and the letter `A` also share a label, and only the code tells them apart. The ranges below come from `keybind_manager/keycodes.py` (`DIK_NAMES`, `MOUSE_NAMES`, `GAMEPAD_NAMES`); hex is the DIK scan code.

| Group | Codes | Keys |
| --- | --- | --- |
| Letters | `0x10-0x19`, `0x1E-0x26`, `0x2C-0x32` | A-Z (Q-P, A-L, Z-M rows) |
| Numbers | `0x02-0x0B` | 1-9, 0 (main row) |
| Symbols | `0x0C-0x0D`, `0x1A-0x1B`, `0x27-0x29`, `0x2B`, `0x33-0x35`, `0x56`, `0x7D`, `0x91-0x93` | `-` `=` `[` `]` `;` `'` `` ` `` `\` `,` `.` `/`, OEM 102, Yen, `@` `:` `_` |
| Function | `0x3B-0x44`, `0x57-0x58`, `0x64-0x66` | F1-F15, the only function keys `DIK_NAMES` defines |
| Navigation | `0xC7-0xC9`, `0xCB`, `0xCD`, `0xCF-0xD3` | Home, Up, Page Up, Left, Right, End, Down, Page Down, Insert, Delete |
| Editing | `0x01`, `0x0E`, `0x0F`, `0x1C`, `0x39`, `0x3A` | Esc, Backspace, Tab, Enter, Space, Caps Lock |
| Numpad | `0x37`, `0x45`, `0x47-0x53`, `0x8D`, `0x9C`, `0xB3`, `0xB5` | Num 0-9, Num `*` `-` `+` `.` `=` `,` `/`, Num Enter, Num Lock |
| Modifier keys | `0x1D`, `0x2A`, `0x36`, `0x38`, `0x9D`, `0xB8`, `0xDB`, `0xDC` | LCtrl, RCtrl, LShift, RShift, LAlt, RAlt, LWin, RWin; also binds with an unpaired modifier |
| Media & system | `0x46`, `0x90`, `0x95`, `0x99`, `0xA0-0xA2`, `0xA4`, `0xAE`, `0xB0`, `0xB2`, `0xB7`, `0xC5`, `0xDD-0xDF`, `0xE3`, `0xE5-0xED` | Scroll Lock, track, stop, mute, volume, play/pause, calculator, web keys, Print Screen, Pause, Apps, power, sleep, wake, My Computer, mail, media select |
| Mouse | `256-265` | buttons and wheel |
| Gamepad | `266-281` | D-pad, Start, Back, stick clicks, bumpers, A B X Y, triggers |
| Other | everything else | codes with no label (`Key N`), the international keys (Kana, Convert, No Convert, ABNT C1 and C2, Kanji, AX, `Unlabeled`), `?` and the unbound em dash |

A bind with no chord and an unpaired modifier falls in Modifier keys even though its label is `?`, because `view.key_group` takes the bind, not the label. A bind with no key at all falls in Other.

Tree behavior:

- Each group is a collapsible row with a tri-state checkbox and a rolled-up count. Checked means the group is in `key_groups`; partially checked means some, not all, of its keys are individually in `keys`; unchecked means neither.
- A group with no binds in the current scan (and no checked keys) is hidden, so the tree lists only what exists.
- Checked state and expansion survive a search.
- Checking a group row selects the whole group, **including keys not in the current scan**. The selection is stored as the group name, so it keeps working after a rescan that adds a key to the group.
- The member keys of a checked group display as checked (inherited). Unchecking one member is not supported on its own: it turns the group off and checks every other present member as an individual key, so the user's view keeps the remaining keys. Keys of that group not in the current scan are dropped by this step. The alternative, a per-member exclusion list on a checked group, was rejected as extra state and UI for a rare need.
- A `group:` field in the text box is not included. It is a possible follow-up.

## Goals

- Filtering to one key takes one popup click or `key:d`.
- A boolean expression covers "D or F, but only with Shift" without a new control.
- A mistyped query tells the user why nothing changed.
- With many keys in the profile, the popup's search box finds one without scrolling.

## Non-goals

- No change to the conflict engine, parsers or detail pane.
- No saving of text queries between sessions. Only the popup's checked keys, groups and modifiers persist.
- No two-way sync between the text box and the popup.
- No regex or wildcard values.
- No per-column header filters, and no replacement for them beyond `mod:` and `action:` in the text box and the sidebar.

## Design

### Where the logic lives

`view.py` is Qt-free and `ui/` only wires and paints (see `CLAUDE.md`). The query parser and evaluator are in `keybind_manager/query.py`, which is Qt-free. The parser takes the text and returns a `Query` carrying either an expression or a `ParseError` with a message and a position. `Filter.accepts` evaluates the parsed query against a bind.

`Filter` is a frozen dataclass. In this revision it loses `excluded` and gains `keys: frozenset[str]` of bare key labels and `key_groups: frozenset[str]` of group names, alongside the existing `modifiers`. `view.KEY_GROUPS` is the ordered tuple of group names (the table order above), and `view.key_group(bind) -> str` returns a bind's group from its chord code. `accepts` passes a bind when:

- `keys` and `key_groups` are both empty, or the bind's bare label (`key_parts(b)[1]`) is in `keys`, or `view.key_group(b)` is in `key_groups` (an OR across every checked key and group);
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

Pure helpers in `view.py` (`key_counts` and `modifier_counts` exist at HEAD) return, for each pane, the entries and their counts over the binds that pass every other active filter. For the Keys pane the helper ignores both `keys` and `key_groups`, as it ignores `keys` today. A group's count is the sum of its keys' counts, so it needs no separate query. Checked key entries missing from the result are appended with count 0.

### Label and tooltip helpers

Qt-free, in `view.py`, so tests need no widgets. `keys_button_text(flt)` builds the label from the rules in [Keys popup](#keys-popup), using the constant `KEYS_LABEL_MAX_KEYS = 3`; `keys_button_tip(flt)` returns the full selection for the tooltip. Both read the `Filter`, so the button and its tests agree on one source.

### Popup size

`KeysPopup.fit_to(available)` in `ui/widgets.py` takes the available geometry of the dialog's screen and sets the keys tree's height (120 px minimum, 280 px maximum, and less if the screen is shorter) and width (100 px minimum, 340 px maximum). `dialog._available_geometry()` returns that rectangle and is called when the popup opens. Keeping the lookup in a dialog method lets a test substitute a small rectangle.

### Dialog wiring

The dialog reads the box text, shows or clears the outline and tooltip, reads the popup's checked sets, and builds the `Filter` in `current_filter`. The popup is a new widget in `ui/widgets.py`, shown from the Keys button in the controls row (built in `_build_header` in `dialog.py`, where `_build_modifiers_button` is now). The outline and the button's active-state style go in `ui/theme.py` with the other dialog-scoped QSS.

`_restore` and `_save` read and write `key_filter`, `key_groups` and `modifiers` in the store, alongside `device` and `group_by`. `jump_to` clears the popup selection together with the text box and the other filters, then selects All in the sidebar.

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
- `tests/test_dialog.py`: `test_header_filter_lists_follow_the_sidebar_selection`, `test_header_filter_hides_values_and_marks_the_column`, `test_excluding_everything_keeps_the_header_to_undo_it`, `test_jump_clears_header_filters` (rewrite to assert the popup selection clears), and in `TestKeyFilterDialog`, `test_the_header_lists_keep_using_the_last_valid_filter`, `test_the_key_list_has_bare_keys_with_counts_only` and `test_excluding_a_bare_key_hides_its_modifier_variants` (rewrite against the popup), and `test_the_modifiers_menu_offers_the_four_choices_as_checkable_actions` and `test_checking_a_menu_entry_filters_the_table` (rewrite against the popup's modifier buttons).

## Left to the builder

- Exact wording of the outline tooltip and the parse error messages.
- The popup's widget structure (a `QWidgetAction` in a `QMenu`, a `Qt.Popup` frame, or similar), as long as it stays open while checkboxes are clicked.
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
- `Filter.key_groups` passes every bind whose `view.key_group` is checked, ORed with `keys`; empty `key_groups` and `keys` filter nothing; a checked group with no binds in the scan still filters (hides everything outside it).
- `view.key_group`: one case per row of the group table, using the codes, including the boundaries (`0x19`/`0x1E`, `0x44`/`0x45`, 255/256 and 265/266, 281); a layout-dependent label does not change the group; gamepad `A` is Gamepad and not Letters; an unpaired-modifier bind is Modifier keys; an unbound bind and an unlabeled code are Other. `KEY_GROUPS` order matches the table.
- Group counts equal the sum of their keys' counts and ignore the Keys pane's own selection.
- Label and tooltip: `view.keys_button_text` shows at most `KEYS_LABEL_MAX_KEYS` selections then `+N more`, names groups before keys, appends modifiers in `MODIFIER_CHOICES` order, and reads `Keys` when empty; `view.keys_button_tip` lists everything.
- `Filter.modifiers` requires all checked modifiers; `none` stands alone.
- `keys`, `modifiers` and text are ANDed, along with device and Conflicts only.
- Counts: each list's counts reflect the other active filters and exclude its own list; a checked entry missing after a rescan is listed with count 0 and still filters.
- Last valid filter kept on a parse error.
- No `excluded` field on `Filter` and no `column_values` caller outside the Keys list.
- Existing filter tests migrate: `Filter(text=...)` callers with plain words keep working unchanged.

In `tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`):

- The red outline and tooltip appear on bad syntax and clear when fixed; the table does not change meanwhile.
- The Keys popup lists groups with rolled-up counts and bare keys under them in a full-width tree, and shows four checkable modifier buttons (Shift, Ctrl, Alt, None, each `Name  count`) in a row below it; empty groups are hidden. The modifier list and its search box no longer exist.
- Group rows: checking one filters to the whole group and shows its members checked; partial individual checks show a partially checked group; unchecking a member of a checked group turns the group off and leaves the other present members checked; search expands matching groups, hides the rest, and keeps checks and expansion.
- A checked group still filters after a rescan that adds a key to it.
- The button label caps at three selections with `+N more`, the tooltip holds the full selection, and the button's maximum width is at most 260 px.
- `KeysPopup.fit_to` with a small available rectangle keeps the keys tree between 120 px and 280 px tall and at least 100 px wide, and the popup no wider than the old two-column one; adding many entries does not grow the popup.
- Checking keys and modifiers in the popup changes the table rows, and the popup stays open after a click.
- Typing in the key search box narrows the visible keys without unchecking any, including hidden checked ones.
- Clicking a modifier button filters the table and keeps the popup open; a button at count 0 is enabled and clickable; a checked modifier stays checked at count 0 after a rescan. None stands alone: checking it clears the other modifier buttons and checking another clears None.
- Clear unchecks the keys, groups and modifier buttons and restores the rows.
- The button label summarizes the selection (`Keys: D, F5 + Shift`) and reads `Keys` when empty.
- Persistence round trip: with the `MemoryStore` in the test file, close a dialog with keys, groups and modifiers checked, open a new one on the same store, and see the same checks and rows.
- The table header has no filter UI: the tree header is not a `FilterHeader`, the names `FilterHeader`, `ColumnFilterMenu`, `column_filter_menu` and `set_column_filter` no longer exist, and clicking a header section still sorts.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/view.py`: `Filter`, `Filter.accepts`, `key_parts`, `key_text`, `cell_text`, `search_text`, `column_values`, `modifier_names`.
- `keybind_manager/view.py` also: `MODIFIER_CHOICES`, `key_counts`, `modifier_counts`. To be added: `KEY_GROUPS`, `key_group`, `Filter.key_groups`, `keys_button_text`, `keys_button_tip`, `KEYS_LABEL_MAX_KEYS`.
- `keybind_manager/keycodes.py`: `DIK_NAMES`, `MOUSE_NAMES`, `GAMEPAD_NAMES`, `MOUSE_BASE`, `GAMEPAD_BASE`, `label`, the source of the group code ranges.
- `keybind_manager/ui/widgets.py`: `KeysPopup`, which gains `fit_to`; `dialog.py` gains `_available_geometry`.
- `keybind_manager/query.py`: the parser and evaluator.
- `keybind_manager/ui/widgets.py`: `FilterHeader`, `ColumnFilterMenu` (both to be removed).
- `keybind_manager/ui/dialog.py`: `filter_box`, `_filter_timer`, `current_filter`, `column_filter_menu`, `set_column_filter`, `_build_modifiers_button`, `_restore`, `_save`, `jump_to`, the controls row (built in `_build_header`).
- `keybind_manager/ui/paint.py`: the `funnel` icons.
- `CLAUDE.md` for the Qt-free boundary and the test command.
