`controlmap_vanilla.json` goes here: the vanilla control map as a generated
(context, event, keyboard, mouse, gamepad) table, used when no mod ships a
loose `controlmap.txt`. Build it with `tools/build_vanilla_table.py` from the
game's own file; Bethesda's file itself is never committed.

`fonts/`: Cinzel (Medium, Bold) and Barlow Semi Condensed (Regular, Medium,
SemiBold) from Google Fonts, each under the SIL Open Font License; the
license texts sit beside them (`OFL-*.txt`). The dialog registers them for
itself only (`ui/theme.py`).
