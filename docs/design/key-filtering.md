# Key filtering

Design for issue #23, a query language for the filter box plus bare-key and modifier menus. Audience: the builder who will plan and implement it. The overall dialog design lives in the technical plan linked from [README.md](README.md); this doc covers only filtering by key.

## Intent

Filtering by key is awkward in two places today.

- **The Key header list is too long.** `column_filter_menu` in `keybind_manager/ui/dialog.py` builds the list from `view.column_values(binds, "key")`, which counts `view.cell_text(b, "key")`. For the key column that is `view.key_text`: the modifiers and the key joined with " + ". So `D`, `Shift + D` and `Ctrl + Shift + D` are three entries, and the list grows with every chord in the profile.
- **The text box cannot target the Key column.** `Filter.accepts` in `keybind_manager/view.py` splits the text on whitespace and requires every word to be a substring of `search_text`, which is key text, mod and action joined and casefolded. Typing `d` matches every action containing "d" ("Add") and every mod name containing "d". There is no way to say "the key is D".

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

### Key header list

- Lists bare keys only (`D`, `F5`, `Mouse 4`) with row counts. Built from `view.key_parts(b)[1]`, not `key_text`.
- A checked set is an OR: a bind passes when its bare key is checked, whatever its modifiers.
- The excluded-values model stays: `Filter.excluded` holds unchecked values, so a rescan's new keys stay visible. For the key column the excluded set holds bare-key labels. Binds with no chord land under the labels `key_parts` already returns (`?` for an unpaired modifier, an em dash for no key).

### Modifiers menu

- New control in the controls row. Entries: Shift, Ctrl, Alt, None.
- Several checked entries require all of them (a chord with Shift and Ctrl). None stands alone: checking it clears the others, and checking another clears None.

### How the pieces combine

- The text box, the Key header list and the Modifiers menu are separate filters ANDed together. They are not synced, because a menu cannot display an arbitrary expression.
- Header filters for Mod, Action and Context are unchanged. So are the device selector and Conflicts only.

## Goals

- Filtering to one key takes one menu click or `key:d`.
- A boolean expression covers "D or F, but only with Shift" without a new control.
- A mistyped query tells the user why nothing changed.

## Non-goals

- No change to the conflict engine, parsers or detail pane.
- No saving of queries between sessions.
- No two-way sync between the text box and the menus.
- No regex or wildcard values.

## Design

### Where the logic lives

`view.py` is Qt-free and `ui/` only wires and paints (see `CLAUDE.md`). Put the query parser and evaluator in `view.py`, or in a small new Qt-free module `keybind_manager/query.py` if `view.py` gets crowded. The parser takes the text and returns either an expression object or a parse error carrying a message and a position. `Filter.accepts` evaluates the parsed expression against a bind, in place of the word-split test on `search_text`.

Parsing runs on the debounced text change (`_filter_timer`, started from `filter_box.textChanged` in `dialog.py`), not per row. `Filter` is a frozen dataclass whose `text` field is read by callers, so keep `Filter.text` working for plain words; the parsed expression can be derived from it or carried as an extra field. Both `current_filter` and `column_filter_menu` build a `Filter` from `filter_box.text()`, so they must share one parsed result, and the last-valid-filter rule applies to both.

### Evaluation

- `key:` compares the bare key label (`key_parts(b)[1]`) to the value for equality after normalizing both sides: casefold, then remove all whitespace. The label is not stored normalized; the header list still shows it as-is (`Mouse 4`).
- `modifier:` tests the modifier labels from `key_parts(b)[0]`; `none` means that list is empty.
- `mod:` and `action:` test substring on `b.mod` and `b.action`.
- A plain word tests substring on `search_text(b)`.
- Quoted values are one token.

### Header list and Modifiers menu

- `column_values` needs a key-column path that counts `key_parts(b)[1]`. `Filter.accepts` applies `excluded["key"]` against the same bare label, so the list and the table agree. Today `accepts` tests `cell_text(b, c)` for every excluded column; the key column is the exception.
- `ColumnFilterMenu` in `ui/widgets.py` already takes `(title, values, excluded)` and emits the new excluded set, so it needs no change for the Key list.
- The Modifiers menu is a new widget in `ui/widgets.py`. Its state (a set of required modifiers, or None) goes into `Filter` and is read in `current_filter`.

### Dialog wiring

The dialog only wires the pieces: it reads the box text, shows or clears the outline and tooltip, and builds the `Filter`. The outline style goes in `ui/theme.py` with the other dialog-scoped QSS.

## Left to the builder

- Exact wording of the outline tooltip and the parse error messages.
- Where the Modifiers menu sits in the controls row (built in `_build_header` in `dialog.py`, beside `filter_box`, `device`, `grouping` and `conflicts_only`).
- Whether the parser lives in `view.py` or `query.py`.

## Constraints

- Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt. The parser and evaluator must not.
- Add an `[Unreleased]` entry to the CHANGELOG in the implementing PR.
- Update the filter-box placeholder text and the README if it describes filtering.

## Test plan

In `tests/test_view.py` (or `tests/test_query.py` if the parser is its own module), stdlib `unittest` style:

- Parser: precedence of NOT, AND and OR; parentheses; `NOT` and `-`; implicit AND; capitals-only operators (lowercase `or` is a word); quoted values; bad syntax messages and positions (unbalanced parenthesis, trailing `OR`, unknown field).
- `Filter` with `key:`, `modifier:`, `mod:` and `action:`, including `modifier:none`, repeated `modifier:` as all-of, and `key:d` not matching an action containing "d".
- `key:` normalization: `key:mouse4`, `key:"mouse 4"` and `key:Mouse4` each match a bind on `Mouse 4`; `key:d` matches `D` but not `Dpad` or `Down`.
- Bare-key list values and counts from `column_values`, and the excluded set on bare keys.
- Modifiers menu: all-of, and None standing alone.
- Menus ANDed with the text box.
- Last valid filter kept on a parse error.
- Existing filter tests migrate: `Filter(text=...)` callers with plain words keep working unchanged.

In `tests/test_dialog.py` (offscreen PyQt6, skipped without it; CI sets `REQUIRE_QT=1`):

- The red outline and tooltip appear on bad syntax and clear when fixed; the table does not change meanwhile.
- Modifiers menu wiring changes the table rows.
- The Key header list contains bare keys with counts only.

Run the full suite from the repo root with `python -m unittest discover -s tests -t . -v`.

## Sources

- `keybind_manager/view.py`: `Filter`, `Filter.accepts`, `key_parts`, `key_text`, `cell_text`, `search_text`, `column_values`.
- `keybind_manager/ui/widgets.py`: `ColumnFilterMenu`.
- `keybind_manager/ui/dialog.py`: `filter_box`, `_filter_timer`, `current_filter`, `column_filter_menu`, the controls row (built in `_build_header`).
- `CLAUDE.md` for the Qt-free boundary and the test command.
