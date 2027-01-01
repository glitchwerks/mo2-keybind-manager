# Key filtering

The MO2 table combines a text query, keys and modifiers, device, findings,
winning source kind and provenance,
**Issues only** and the [scope selection](context-sidebar.md). Each condition
must pass. Search is always available. **Add filter…** opens a chooser with
Scope, Keys, Device, Findings, Source and Set in pages. Active chips show the current choices.
Select a chip to edit it or use its removal button to clear that facet.
**Clear filters** restores the current analysis population, preserving save,
visibility, grouping, sort and the Include assumed setting (#113,
`v1.8.0:keybind_manager/ui/dialog.py:L468-L574`).

A text query can express alternatives and negation. Editing the query leaves
the other facets intact. Visibility exclusions are applied before browsing
filters and key counts (#77).

## Summary filters

Select a count with the mouse or press **Space** on a focused count. One
category can be active at a time. Select it again to clear it. The highlighted
category survives rescans, with matching IDs rebuilt from the new scan.
The table and Keys picker intersect these IDs with all other filters. The
Findings page and summary counts share the same category selection (#66, #113).

Conflicts select all affected bindings. Overlaps select only modified chords
outside conflict groups. Modifier warnings select the bare key. Unbound and
unpaired have separate controls. Assumed findings stay out of confirmed
counts. A zero count selects no rows. Jumping to a filtered-out binding
clears the category. See `keybind_manager/scanner.py:L196-L229` and
`keybind_manager/ui/filter_panel.py:L143-L155`.

## Query examples

| Query | What it finds |
| --- | --- |
| `key:d` | D alone or with modifiers. An exact base key match excludes Down. |
| `key:mouse4` | The same key as `key:"Mouse 4"`. Key matching ignores case and spaces. |
| `key:f modifier:shift modifier:ctrl` | F with both Shift and Ctrl, allowing additional modifiers. |
| `(key:d OR key:f) modifier:none` | D or F without modifiers. |
| `action:"open map" NOT mod:example` | An action containing “open map” whose mod name excludes “example”. |
| `source:"MCM hotkey" OR source:"SKSE plugin"` | Bindings whose winning source is either kind. |
| `setin:"Save game" NOT source:"SKSE co-save"` | Saved values or explicit clears, excluding co-save assignments. |

Plain terms search the displayed chord, mod and action. Field names and
values ignore case. `mod:` and `action:` match substrings. `source:` and `setin:`
match complete labels. `modifier:` takes
`shift`, `ctrl`, `alt` or `none`. The filter folds left and right modifier
names together. Conflict checks preserve the underlying codes
(`keybind_manager/query.py:L45-L54` and `L129-L152`,
`keybind_manager/view.py:L539-L547`, `keybind_manager/conflicts.py:L54-L67`).

The operators are uppercase. `NOT` or a leading minus binds first, then
`AND` (also implicit between terms), then `OR`. Parentheses override that order.
Ctrl+F focuses the box. Typing restarts a 150 ms timer. A malformed expression
gets an outline and tooltip with the error position. The dialog retains the
last valid query until the input is fixed or cleared. **Enter** or keypad
**Enter** applies a valid query immediately and shows a removable Search chip.
Editing the query resumes live search. Remove the chip to clear only the text query (#119)
(`tests/test_query.py:L125-L232`, `v1.8.0:keybind_manager/ui/dialog.py:L1222-L1251`). The [in-game viewer](in-game-keybind-viewer.md)
has its own search implementation.

## Device

The Device page presents Keyboard, Mouse and Gamepad as checkbox rows with
marginal counts, including zero matches. A binding matches any checked device.
An empty selection imposes no restriction, including rows without a key.
Selecting all three devices explicitly excludes rows without a key. Unpaired
modifiers are Keyboard rows. The counts honor scope and every other active
facet, ignoring the current Device checks. **Clear**, the Device chip removal
button and **Clear filters** clear these checks. The selections persist across
rescans and dialog restarts (#121).

## Keys

- **Keys and groups** form one set of alternatives. Selecting a bare label
  includes modified chords on that key. **Shift**, **Ctrl** and **Alt** require
  all selected modifiers. **None** clears the other modifiers and vice versa.
  An empty control imposes no restriction.
- **Search within Keys** expands matching groups and hides nonmatches without
  changing the checks. **Clear** resets keys, groups and modifier choices.
  The picker stays open during changes.
- **Counts** use the scope selection, device, query and Issues only.
  Key and group counts ignore the current key and group checks but honor
  modifiers. Modifier counts do the reverse. A checked key absent from the
  resulting tree stays under Other with count zero.
- **Chips** name groups before keys, show up to three choices and summarize
  the rest as `+N more`. The modifier chip is independent. Tooltips list
  the full selection (#113).

See `keybind_manager/view.py:L533-L546` and `L562-L635`,
`v1.8.0:keybind_manager/ui/dialog.py:L600-L621`,
`keybind_manager/ui/widgets.py:L359-L374`, `L425-L440` and `L548-L596`,
and `v1.8.0:tests/test_dialog.py:L1929-L1996` and `L2017-L2078`.

### Key groups

The [code table](../../keybind_manager/view.py#L323-L351) classifies scan
codes, so changing keyboard layout cannot move a physical key between groups.
Keyboard A and gamepad A can share a label. They have separate counts in
Letters and Gamepad, while checking the individual label can match both.
Use the device selector to distinguish them. An unpaired modifier appears as
`?` under Modifier keys. A row without a key or modifier appears as **—**
under Other (`keybind_manager/view.py:L332-L373` and `L573-L595`).

A checked group includes keys that appear in later scans. A partially checked
group has individual checks without a group selection. Unchecking one member
of a selected group drops the group and keeps the other listed members as
individual labels. This avoids a separate exclusion list
(`keybind_manager/ui/widgets.py:L526-L542` and `L566-L583`,
`v1.8.0:tests/test_dialog.py:L1989-L2016` and `L2096-L2128`).

## Source and Set in

Source filters `Keybind.source.kind`. Set in filters `Keybind.source.set_in`,
the provenance of the winning value. Earlier values in `layers` remain in
the inspector for comparison. An explicit clear recovered from a save has
Save game provenance and Unbound status, so it still matches a Set in
selection of Save game (#114).

File/Disk combines all disk-backed winning provenance values, including
external Papyrus JSON keymaps. Save game covers values recovered from the
save and SKSE co-save. Exact provenance and source kind remain individually
selectable, and `source:` and `setin:` still match those exact values (#122,
`keybind_manager/view.py:L43-L60`, `L625-L634`).

Choices within one facet are alternatives. Source and Set in intersect
each other, the search expression, scope, keys, device and findings.
Counts in each facet ignore that facet's own checks and honor the other
filters. The File/Disk count includes each matching disk-backed row once.
Supported choices stay visible at zero counts, and checked labels unavailable
after a rescan remain selected. Removing a chip clears its own facet. Clear
filters resets both facets along with the other browsing choices (#114,
#122, `keybind_manager/view.py:L625-L673`, `v1.8.0:keybind_manager/ui/source_filters.py:L21-L110`).

## Row marks and persistence

**Issues only** includes conflicts, overlaps, modifier warnings and unpaired
modifiers. It also includes assumed conflicts and overlaps when enabled (#50).
A bare key overlapping a combo marks the combo. A bare key used as
a modifier gets the modifier warning. Same-mod notes alone do not qualify
(`keybind_manager/view.py:L26-L29`, `L308-L329` and `L533-L540`).

MO2 remembers device, grouping, key labels, group names, modifiers, source kinds and provenance.
The text query, summary category and Issues only start fresh. A jump to a binding outside
the current filters clears them and selects All. Hidden contexts remain hidden
(`v1.8.0:keybind_manager/ui/dialog.py:L1358-L1374`, `L1558-L1603`).

[Architecture](README.md) · [Query tests](../../tests/test_query.py) · [Key filter tests](../../tests/test_view_key_filter.py)
