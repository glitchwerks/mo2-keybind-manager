# Key filtering

The MO2 table combines a text query, the Keys popup, a device, **Conflicts
only** and the [sidebar selection](context-sidebar.md). Each condition must
pass. The text query can express alternatives and negation that the popup
cannot represent, so editing either leaves the other intact. These controls
replaced per-column exclusion menus in #23
(`keybind_manager/ui/dialog.py:L192-L214` and `L649-L684`,
`keybind_manager/view.py:L490-L524`).

## Query examples

| Query | What it finds |
| --- | --- |
| `key:d` | D alone or with modifiers. An exact base key match excludes Down. |
| `key:mouse4` | The same key as `key:"Mouse 4"`. Key matching ignores case and spaces. |
| `key:f modifier:shift modifier:ctrl` | F with both Shift and Ctrl, allowing additional modifiers. |
| `(key:d OR key:f) modifier:none` | D or F without modifiers. |
| `action:"open map" NOT mod:example` | An action containing “open map” whose mod name excludes “example”. |

Plain terms search the displayed chord, mod and action. Field names and
values ignore case. `mod:` and `action:` match substrings. `modifier:` takes
`shift`, `ctrl`, `alt` or `none`. The filter folds left and right modifier
names together. Conflict checks preserve the underlying codes
(`keybind_manager/query.py:L45-L54` and `L128-L145`,
`keybind_manager/view.py:L461-L472`, `keybind_manager/conflicts.py:L54-L66`).

The operators are uppercase. `NOT` or a leading minus binds first, then
`AND` (also implicit between terms), then `OR`. Parentheses override that order.
Ctrl+F focuses the box. Typing restarts a 150 ms timer. A malformed expression
gets an outline and tooltip with the error position. The dialog retains the
last valid query until the input is fixed or cleared
(`tests/test_query.py:L125-L232`, `keybind_manager/ui/dialog.py:L124-L130`,
`L192-L197` and `L649-L671`). The [in-game viewer](in-game-keybind-viewer.md)
has its own search implementation.

## Keys popup

- **Keys and groups** form one set of alternatives. Selecting a bare label
  includes modified chords on that key. **Shift**, **Ctrl** and **Alt** require
  all selected modifiers. **None** clears the other modifiers and vice versa.
  An empty control imposes no restriction.
- **Search within Keys** expands matching groups and hides nonmatches without
  changing the checks. **Clear** resets keys, groups and modifier choices.
  The popup stays open during changes.
- **Counts** use the visible sidebar selection, device, query and Conflicts only.
  Key and group counts ignore the current key and group checks but honor
  modifiers. Modifier counts do the reverse. A checked key absent from the
  resulting tree stays under Other with count zero.
- **Button text** names groups before keys, shows up to three choices and
  summarizes the rest as `+N more`. Modifiers follow separately. The tooltip
  lists the full selection. The key tree is 120–280 px high and 100–340 px wide.

See `keybind_manager/view.py:L511-L524` and `L540-L613`,
`keybind_manager/ui/dialog.py:L270-L291`,
`keybind_manager/ui/widgets.py:L359-L374`, `L425-L440` and `L548-L596`,
and `tests/test_dialog.py:L1750-L1817` and `L1838-L1899`.

### Key groups

The [code table](../../keybind_manager/view.py#L323-L351) classifies scan
codes, so changing keyboard layout cannot move a physical key between groups.
Keyboard A and gamepad A can share a label. They have separate counts in
Letters and Gamepad, while checking the individual label can match both.
Use the device selector to distinguish them. An unpaired modifier appears as
`?` under Modifier keys. A row without a key or modifier appears as **—**
under Other (`keybind_manager/view.py:L310-L351` and `L551-L573`).

A checked group includes keys that appear in later scans. A partially checked
group has individual checks without a group selection. Unchecking one member
of a selected group drops the group and keeps the other listed members as
individual labels. This avoids a separate exclusion list
(`keybind_manager/ui/widgets.py:L526-L542` and `L566-L583`,
`tests/test_dialog.py:L1810-L1837` and `L1917-L1949`).

## Row marks and persistence

**Conflicts only** includes conflicts, overlaps, modifier warnings and unpaired
modifiers. A bare key overlapping a combo marks the combo. A bare key used as
a modifier gets the modifier warning. Same-mod notes alone do not qualify
(`keybind_manager/view.py:L26-L28`, `L286-L307` and `L511-L518`).

MO2 remembers device, grouping, key labels, group names and modifiers.
The text query and Conflicts only start fresh. A jump to a binding outside
the current filters clears them and selects All. Hidden contexts remain hidden
(`keybind_manager/ui/dialog.py:L732-L747` and `L867-L898`).

[Architecture](README.md) · [Query tests](../../tests/test_query.py) · [Key filter tests](../../tests/test_view_key_filter.py)
